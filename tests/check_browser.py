"""Run the updater's and the news feed's plain Java classes from a patched checkout."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

from check_accounts import JSON_SHA256, JSON_URL, library

PACKAGE = "org.chromium.chrome.browser."
CLASSES = {"updates.AppRelease": "AppReleaseTest", "discover.DiscoverCard": "DiscoverCardTest"}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("core", type=Path, help="Patched brave-core checkout")
    parser.add_argument("--libs", type=Path, required=True, help="Where to keep a pinned library")
    args = parser.parse_args()
    # Android's own JSON implementation, packaged for the JVM.
    json_jar = library(args.libs / "android-json.jar", JSON_URL, JSON_SHA256)
    with tempfile.TemporaryDirectory() as tmp:
        files = []
        for name, test in CLASSES.items():
            files.append(args.core / "android/java" / ((PACKAGE + name).replace(".", "/") + ".java"))
            files.append(Path(__file__).parent / "browser" / (test + ".java"))
        for name in ("NullMarked", "Nullable"):
            stub = Path(tmp) / (name + ".java")
            target = "@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) "
            stub.write_text("package org.chromium.build.annotations; "
                            + (target if name == "Nullable" else "") + f"public @interface {name} {{}}\n")
            files.append(stub)
        subprocess.run(["javac", "-proc:none", "-d", tmp, "-cp", json_jar, *files], check=True)
        for name, test in CLASSES.items():
            subprocess.run(["java", "-ea", "-cp", os.pathsep.join((tmp, str(json_jar))),
                            PACKAGE + name.split(".")[0] + "." + test], check=True)
