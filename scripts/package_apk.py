"""Sign the locally compiled browser and verify the installable artifact."""
import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile

UNSIGNED, SOURCE, METADATA = "unsigned.apk", "patched-brave-core.tar.gz", "build-metadata.json"
IDENTITY = "assets/sync_release.json"


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def signing_key(env):
    if env.get("APK_KEYSTORE"):
        if not env.get("APK_ALIAS") or not env.get("APK_STORE_PASSWORD"):
            raise ValueError("A private APK_KEYSTORE needs APK_ALIAS and APK_STORE_PASSWORD")
        env.setdefault("APK_KEY_PASSWORD", env["APK_STORE_PASSWORD"])
        return Path(env["APK_KEYSTORE"]).resolve(strict=True), "custom"
    if any(env.get(k) for k in ("APK_ALIAS", "APK_STORE_PASSWORD", "APK_KEY_PASSWORD")):
        raise ValueError("Incomplete signing configuration: missing APK_KEYSTORE")
    # Never distribute Chromium's shared test signing key as the update identity.
    home = Path.home() / ".local/share/brave-sync-android"
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = home / "development.p12"
    env.update(APK_ALIAS="development", APK_STORE_PASSWORD="android", APK_KEY_PASSWORD="android")
    if not key.exists():
        subprocess.run(["keytool", "-genkeypair", "-keystore", key, "-storetype", "PKCS12",
                        "-alias", env["APK_ALIAS"], "-keyalg", "RSA", "-keysize", "3072",
                        "-validity", "10000", "-dname", "CN=Brave Sync Android Development",
                        "-storepass:env", "APK_STORE_PASSWORD"], env=env, check=True)
        key.chmod(0o600)
    return key, "development"


def verify(apk, config, tag):
    result = subprocess.check_output(
        ["apksigner", "verify", "--print-certs", apk], text=True)
    certs = re.findall(r"^Signer #\d+ certificate SHA-256 digest: ([\da-fA-F]{64})$",
                       result, re.MULTILINE)
    if len(certs) != 1:
        raise ValueError("Expected exactly one verified APK signer")
    info = subprocess.check_output(["aapt", "dump", "badging", apk], text=True)
    name = re.search(r"^package: name='([^']+)' versionCode='(\d+)' versionName='([^']+)'",
                     info, re.MULTILINE)
    if not name or name[1] != config["package"] or name[3] != tag[1:] or int(name[2]) <= 0:
        raise ValueError("Wrong package, version code or version name")
    if f"application-label:'{config['label']}'" not in info or "application-debuggable" in info:
        raise ValueError("Wrong launcher label or debuggable APK")
    with zipfile.ZipFile(apk) as archive:
        libs = [p.split("/") for p in archive.namelist() if p.startswith("lib/") and p.endswith(".so")]
        if ({p[1] for p in libs} != {"arm64-v8a"}
                or "lib/arm64-v8a/libchrome.so" not in archive.namelist()):
            raise ValueError("Expected ARM64 native libraries only")
        if "assets/brave_resources.pak" not in archive.namelist():
            raise ValueError("Missing Brave resources")
    return {"package": name[1], "version_code": int(name[2]), "version": name[3],
            "signer_sha256": certs[0].lower(), "sha256": sha256(apk)}


def certificate(key, env):
    cert = subprocess.check_output(["keytool", "-exportcert", "-keystore", key, "-alias",
                                    env["APK_ALIAS"], "-storepass:env", "APK_STORE_PASSWORD"], env=env)
    return hashlib.sha256(cert).hexdigest()


def collect(source, folder, config, metadata, core):
    """Gather everything a separate signing step needs from the build machine."""
    if not source.is_file():
        raise FileNotFoundError(source)
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, folder / UNSIGNED)
    subprocess.run(["git", "archive", "--format=tar.gz", "--prefix=brave-core/",
                    "-o", folder / SOURCE, "HEAD"], cwd=core, check=True)
    (folder / METADATA).write_text(json.dumps(
        {**metadata, "gn": config["gn"],
         "pipeline_commit": os.environ.get("GITHUB_SHA", "local")}, indent=2) + "\n")


def compress(apk):
    """Installed browsers download this instead: Android wants the APK's code uncompressed."""
    target = apk.with_name(apk.name + ".gz")
    with apk.open("rb") as source, target.open("wb") as raw, \
            gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=9, mtime=0) as packed:
        shutil.copyfileobj(source, packed, 1024 * 1024)
    return target


def sign(folder, dist, config, *, release=False):
    """Sign the collected APK. A release must use the key that installed browsers expect."""
    metadata = json.loads((folder / METADATA).read_text())
    env = os.environ.copy()
    key, signing = signing_key(env)
    signer = certificate(key, env)
    updatable = signer == config["signer_sha256"]
    if release and (not updatable or signing != "custom"):
        raise ValueError("This is not the release signing key; installed browsers would refuse it")
    dist.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dist) as staging:
        stage = Path(staging)
        if updatable:
            # The app compares this with published releases. Without it, it never updates itself.
            identity = {"release_tag": metadata["release_tag"],
                        "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
            metadata.update(identity)
            with zipfile.ZipFile(folder / UNSIGNED, "a") as archive:
                archive.writestr(IDENTITY, json.dumps(identity))
        else:
            print("Signed with another key than the releases, so this build will not update itself")
        aligned = stage / "aligned.apk"
        variant = {"google-play": "-play", "brave": "-chain"}.get(metadata["sync"], "")
        apk = stage / f"brave-chrome-sync{variant}-{metadata['release_tag']}-android-arm64.apk"
        subprocess.run(["zipalign", "-P", "16", "4", folder / UNSIGNED, aligned], check=True)
        subprocess.run(["apksigner", "sign", "--ks", key, "--ks-key-alias", env["APK_ALIAS"],
                        "--ks-pass", "env:APK_STORE_PASSWORD", "--key-pass", "env:APK_KEY_PASSWORD",
                        "--v4-signing-enabled", "false", "--out", apk, aligned], check=True, env=env)
        aligned.unlink()
        result = verify(apk, config, metadata["tag"])
        if signer != result["signer_sha256"]:
            raise ValueError("APK signer does not match the selected keystore")
        subprocess.run(["zipalign", "-c", "-P", "16", "4", apk], check=True)
        source = stage / SOURCE
        shutil.copyfile(folder / SOURCE, source)
        manifest = stage / METADATA
        manifest.write_text(json.dumps({**metadata, **result, "signing": signing}, indent=2) + "\n")
        license_file = stage / "LICENSE"
        shutil.copyfile(Path(__file__).resolve().parents[1] / "LICENSE", license_file)
        files = [apk, source, manifest, license_file]
        if release:
            files.append(compress(apk))
        sums = stage / "SHA256SUMS"
        sums.write_text("".join(f"{sha256(p)}  {p.name}\n" for p in files))
        for old in dist.glob("brave-*-arm64.apk*"):
            old.unlink()  # The previous build. SHA256SUMS describes just one.
        for path in (*files, sums):
            path.replace(dist / path.name)
    print("Verified", dist / apk.name, f"({signing} signer)", result["sha256"])


def package(source, dist, config, metadata, core):
    dist.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dist) as folder:
        collect(source, Path(folder), config, metadata, core)
        sign(Path(folder), dist, config)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sign a release from the files of an unsigned build.")
    parser.add_argument("folder", type=Path, help="Output of 'build.py build --unsigned'")
    parser.add_argument("--dist", type=Path, required=True)
    options = parser.parse_args()
    settings = json.loads((Path(__file__).resolve().parents[1] / "config.json").read_text())
    try:
        sign(options.folder, options.dist, settings, release=True)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error))
