"""Check the signed files against what this run was asked to build, and write the release notes."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import zipfile

import build
from package_apk import IDENTITY, METADATA, sha256


def verify(folder, config, release_tag, commit):
    metadata = json.loads((folder / METADATA).read_text())
    expected = {"release_tag": release_tag, "commit": commit, "sync": config["sync"],
                "package": config["package"], "signing": "custom",
                "signer_sha256": config["signer_sha256"], "gn": config["gn"]}
    for name, value in expected.items():
        if metadata.get(name) != value:
            raise ValueError(f"Unexpected {name} in the build")
    if build.release_tag(metadata["tag"], config) != release_tag:
        raise ValueError("The release name does not match these patches")
    apk = f"brave-chrome-sync-{release_tag}-android-arm64.apk"
    sums = [line.split("  ", 1) for line in (folder / "SHA256SUMS").read_text().splitlines()]
    names = [name for _, name in sums]
    if (sorted(names) != sorted({apk, apk + ".gz", "patched-brave-core.tar.gz", METADATA, "LICENSE"})
            or {p.name for p in folder.iterdir()} != {*names, "SHA256SUMS"}):
        raise ValueError("Missing or unexpected release files")
    for digest, name in sums:
        if sha256(folder / name) != digest:
            raise ValueError(f"Checksum mismatch: {name}")
    with gzip.open(folder / (apk + ".gz")) as packed:
        if hashlib.file_digest(packed, "sha256").hexdigest() != metadata["sha256"]:
            raise ValueError("The compressed update is not the same app")
    with zipfile.ZipFile(folder / apk) as archive:
        identity = json.loads(archive.read(IDENTITY))
    if identity != {"release_tag": release_tag, "built_at": metadata["built_at"]}:
        raise ValueError("The app would not recognise its own version")
    return metadata


def notes(metadata, repository):
    return f"""\
ARM64 build for Android 10 and newer, based on Brave **{metadata['tag']}** (Chromium {metadata['chromium']}).

**First installation:** download the `.apk` file and open it on the phone. The `.apk.gz` file is the
same app, compressed for automatic updates. The browser's own texts are in English only.

**Updates:** the browser looks for a new release every six hours, downloads it on Wi-Fi and installs it
while the browser is not in use. **Settings → App updates** does it right away.

This is an unofficial build. It was compiled and its signature, package and files were checked, but it was
not started on a device before publishing. `SHA256SUMS` covers every file, and
`patched-brave-core.tar.gz` has the patched Brave source.

- Signing certificate (SHA-256): `{metadata['signer_sha256']}`
- Brave source: https://github.com/brave/brave-core/tree/{metadata['commit']}
- Patches and scripts: https://github.com/{repository}/tree/{metadata['pipeline_commit']}
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--notes", type=Path, required=True)
    args = parser.parse_args()
    settings = json.loads((build.ROOT / "config.json").read_text())
    info = verify(args.folder, settings, os.environ["RELEASE_TAG"], os.environ["UPSTREAM_SHA"])
    args.notes.write_text(notes(info, os.environ["GITHUB_REPOSITORY"]))
    print("Release files verified")
