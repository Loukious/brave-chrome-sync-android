"""Run the updater's release selection from a patched checkout against Android's JSON classes."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

from check_accounts import JSON_SHA256, JSON_URL, library

UPDATES = "android/java/org/chromium/chrome/browser/updates"

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("core", type=Path, help="Patched brave-core checkout")
    parser.add_argument("--libs", type=Path, required=True, help="Where to keep a pinned library")
    args = parser.parse_args()
    json_jar = library(args.libs / "android-json.jar", JSON_URL, JSON_SHA256)
    with tempfile.TemporaryDirectory() as tmp:
        files = [args.core / UPDATES / "AppRelease.java",
                 Path(__file__).parent / "updates/AppReleaseTest.java"]
        for name in ("NullMarked", "Nullable"):
            stub = Path(tmp) / (name + ".java")
            target = "@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) "
            stub.write_text("package org.chromium.build.annotations; "
                            + (target if name == "Nullable" else "") + f"public @interface {name} {{}}\n")
            files.append(stub)
        subprocess.run(["javac", "-proc:none", "-d", tmp, "-cp", json_jar, *files], check=True)
        subprocess.run(["java", "-ea", "-cp", os.pathsep.join((tmp, str(json_jar))),
                        "org.chromium.chrome.browser.updates.AppReleaseTest"], check=True)
