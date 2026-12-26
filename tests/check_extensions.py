"""Run Brave's patched startup and Android extension policy with a fake field-trial registry."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def main(core):
    browser = core / "browser"
    android = browser / "extensions/android"
    feature = re.search(r"BASE_FEATURE\(kBraveAndroidExtensions,[^;]+;",
                        (browser / "brave_browser_features.cc").read_text())
    policy = re.search(r"bool AreAndroidExtensionsAllowed\(\) \{.*?^}",
                       (android / "brave_extension_management.cc").read_text(), re.S | re.M)
    startup = (android / "brave_extension_field_trials.cc").read_text()
    if not feature or not policy:
        raise ValueError("Brave's feature declaration or extension policy moved")
    probe = (Path(__file__).parent / "extensions.cc").read_text()
    probe = probe.replace("// FEATURE", feature[0])
    probe = probe.replace("// STARTUP", re.sub(r"^#include.*$", "", startup, flags=re.M))
    probe = probe.replace("// POLICY", policy[0])
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "extension-check"
        subprocess.run(["c++", "-std=c++20", "-Wall", "-Werror", "-x", "c++", "-", "-o", exe],
                       input=probe, text=True, check=True)
        subprocess.run([exe], check=True)
    print("Native Android extension policy OK: default, opt-in, opt-out")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
