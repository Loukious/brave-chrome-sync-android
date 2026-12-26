"""Hand the build tree from one CI job to the next without ever storing it twice on disk."""
import argparse
import hashlib
import http.client
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

import build

CHUNK = 1024 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        return None


def signed_url(repository, artifact):
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repository}/actions/artifacts/{artifact}/zip",
        headers=build.github_headers())
    # Follow the redirect by hand, so the API token never reaches the storage server.
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=60):
            raise ValueError("Artifact API did not redirect to a download")
    except urllib.error.HTTPError as error:
        with error:
            location = error.headers.get("Location", "")
            if error.code != 302:
                raise
            if not location.startswith("https://"):
                raise ValueError("Artifact download must use HTTPS") from None
            return location


def ranges(size, get_url, *, attempts=20, delay=5):
    """Yield the whole file in order, continuing where a broken connection stopped."""
    offset = failures = 0
    while offset < size:
        try:
            request = urllib.request.Request(get_url(), headers={
                "Range": f"bytes={offset}-{size - 1}", "Accept-Encoding": "identity"})
            with urllib.request.urlopen(request, timeout=60) as response:
                if (response.status != 206
                        or response.headers.get("Content-Range") != f"bytes {offset}-{size - 1}/{size}"):
                    raise ValueError("Storage returned another byte range")
                while data := response.read1(CHUNK):
                    offset += len(data)
                    failures = 0
                    yield data
                if offset < size:
                    raise ConnectionError("Connection closed early")
        except (OSError, http.client.HTTPException) as error:
            # Do not print the exception: it can contain the signed URL.
            failures += 1
            print(f"Download stopped at {offset} of {size} ({type(error).__name__})", flush=True)
            if failures == attempts:
                raise RuntimeError("Checkpoint download failed") from None
            time.sleep(delay)


def unpack(chunks, digest, root):
    """Extract while downloading. The caller must discard ROOT if this raises."""
    root.mkdir(parents=True)
    actual = hashlib.sha256()
    zstd = subprocess.Popen(["zstd", "-d", "-q", "-c"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    tar = subprocess.Popen(["tar", "-x", "-p", "-f", "-", "-C", root], stdin=zstd.stdout)
    zstd.stdout.close()
    with zstd.stdin as stream:
        for data in chunks:
            actual.update(data)
            stream.write(data)
    if zstd.wait() or tar.wait():
        raise ValueError("Checkpoint archive is damaged")
    if f"sha256:{actual.hexdigest()}" != digest:
        raise ValueError("Checkpoint does not match GitHub's checksum")


def restore(repository, run, stage, root):
    name = file_name(stage)
    found = [a for a in build.github(
        f"repos/{repository}/actions/runs/{run}/artifacts?per_page=100&name={name}")["artifacts"]
        if a["name"] == name and not a["expired"]]
    if len(found) != 1 or not re.fullmatch(r"sha256:[0-9a-f]{64}", found[0].get("digest") or ""):
        raise ValueError(f"Expected one usable {name} in run {run}")
    item = found[0]
    print(f"Restoring {name}: {item['size_in_bytes'] / 2**30:.1f} GiB", flush=True)
    unpack(ranges(item["size_in_bytes"], lambda: signed_url(repository, item["id"])),
           item["digest"], root)


def file_name(stage):
    return f"checkpoint-{int(stage)}.tar.zst"


def save(root, folder, stage):
    """Archive ROOT and delete it on the way: a runner's disk cannot hold both."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / file_name(stage)
    with target.open("xb") as stream:
        # Siso decides what is finished by exact timestamps, which only this format keeps.
        tar = subprocess.Popen(["tar", "-c", "--format=posix", "--remove-files", "-f", "-",
                                "-C", root, "."], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        zstd = subprocess.Popen(["zstd", "-T0", "-3", "-q", "-c"], stdin=tar.stdout, stdout=stream)
        tar.stdout.close()
        # Some versions of tar cannot remove "." itself, and then exit with 2 after archiving everything.
        errors = tar.stderr.read().decode(errors="replace").splitlines()
        if zstd.wait():
            raise RuntimeError("Cannot compress the checkpoint")
        code = tar.wait()
    unexpected = [line for line in errors
                  if not any(text in line for text in
                             ("Cannot rmdir", "previous errors", "socket ignored"))]
    if (unexpected or code not in (0, 2) or (code == 2 and not errors)
            or (root.exists() and any(root.iterdir()))):
        raise RuntimeError("Cannot archive the build tree:\n" + "\n".join(errors[:20]))
    print(f"Checkpoint: {target.stat().st_size / 2**30:.1f} GiB", flush=True)
    return target


def remove(repository, run, stage):
    """Free storage once a newer checkpoint exists. GitHub also expires them."""
    for item in build.github(f"repos/{repository}/actions/runs/{run}/artifacts?per_page=100")["artifacts"]:
        if item["name"] == file_name(stage):
            request = urllib.request.Request(
                f"https://api.github.com/repos/{repository}/actions/artifacts/{item['id']}",
                method="DELETE", headers=build.github_headers())
            with urllib.request.urlopen(request, timeout=60):
                print("Removed", item["name"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=["restore", "save", "remove"])
    parser.add_argument("--run", default=os.environ.get("GITHUB_RUN_ID"))
    parser.add_argument("--stage", type=int, required=True)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--folder", type=Path, default=build.ROOT / "checkpoint")
    options = parser.parse_args()
    repo = os.environ["GITHUB_REPOSITORY"]
    if options.step == "remove":
        remove(repo, int(options.run), options.stage)
    elif options.root is None:
        parser.error("--root is required")
    elif options.step == "save":
        save(options.root, options.folder, options.stage)
    else:
        try:
            restore(repo, int(options.run), options.stage, options.root)
        except urllib.error.HTTPError as error:
            sys.exit(f"Checkpoint download failed (HTTP {error.code})")
