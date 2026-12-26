"""Exercise the actual Android build tools on a throwaway packaging fixture."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build
import package_apk
import verify_release


class CheckoutTest(unittest.TestCase):
    def test_moved_tag_rejected_before_patching(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            upstream = root / "upstream"
            subprocess.run(["git", "init", "-q", upstream], check=True)
            build.git(upstream, "-c", "user.name=test", "-c", "user.email=test@localhost",
                      "commit", "--no-gpg-sign", "--allow-empty", "-m", "unrelated")
            config = json.loads((ROOT / "config.json").read_text())
            build.git(upstream, "tag", config["tag"])
            with self.assertRaisesRegex(ValueError, "no longer points"):
                build.prepare(root / "work", config, upstream)
            self.assertFalse((root / "work/source.json").exists())
            self.assertFalse((root / "work/checkout").exists())

    def test_resuming_does_not_adopt_unmanaged_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            core = root / "checkout/src/brave"
            core.mkdir(parents=True)
            (core / "local").write_text("keep me")
            with self.assertRaisesRegex(ValueError, "Refusing to overwrite"):
                build.prepare(root, json.loads((ROOT / "config.json").read_text()), None)
            self.assertEqual((core / "local").read_text(), "keep me")


def commit(repo, message="fixture"):
    build.git(repo, "add", "-A")
    build.git(repo, "-c", "user.name=test", "-c", "user.email=test@localhost",
              "commit", "-q", "--no-gpg-sign", "--allow-empty", "-m", message)


class BackendTest(unittest.TestCase):
    def test_series_are_complete_and_isolated(self):
        common, play, web = map(build.patch_series, ("brave", "google-play", "google"))
        self.assertTrue(len(common) < len(play) < len(web))
        self.assertEqual(play[:len(common)], common)
        self.assertEqual([p for p in web if p.parent.name not in ("google-web", "updates")], play)
        # Only the published package may look for published updates.
        self.assertIn("updates", {p.parent.name for p in web})
        # Brave's own backend keeps Brave's interface.
        self.assertIn("chrome-ui", {p.parent.name for p in play})
        self.assertNotIn("chrome-ui", {p.parent.name for p in common})
        self.assertEqual(set(build.PACKAGE_SUFFIX), set(build.BACKENDS))
        self.assertEqual(len(set(build.PACKAGE_SUFFIX.values())), len(build.BACKENDS))
        for manifest in ROOT.glob("patches/*/upstream.txt"):
            # A rewrite and the patch generated from it must be dropped together.
            paths = set(build.upstream_files(manifest))
            for path in paths:
                if path.startswith("rewrite/"):
                    name = path.removeprefix("rewrite/").removesuffix(".yaml").replace("/", "-")
                    self.assertIn(f"patches/{name}.patch", paths)
        with self.assertRaises(ValueError):
            build.patch_series("other")

    def test_each_backend_gets_only_its_build_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            env.write_text("GOOGLE_DEFAULT_CLIENT_ID = id.apps.example\nGOOGLE_API_KEY=\n"
                           "GOOGLE_DEFAULT_CLIENT_SECRET=client-secret\nOTHER=x\n")
            with patch.dict(os.environ, {"GOOGLE_API_KEY": "key", "APK_STORE_PASSWORD": "private",
                                         "google_default_client_secret": "private"}):
                self.assertEqual(build.build_settings(env, "google"), {
                    "GOOGLE_DEFAULT_CLIENT_ID": "id.apps.example", "GOOGLE_API_KEY": "key",
                    "GOOGLE_DEFAULT_CLIENT_SECRET": "client-secret"})
                self.assertEqual(build.build_settings(env, "google-play"), {"GOOGLE_API_KEY": "key"})
                self.assertEqual(build.build_settings(env, "brave"), {})
                with patch.dict(os.environ, {"BRAVE_SERVICES_KEY": "service"}):
                    self.assertEqual(build.build_settings(env, "brave"), {"BRAVE_SERVICES_KEY": "service"})
                # Nothing leaks into dependency downloads, which run before these are added.
                self.assertFalse({"private", "key"} &
                                 set(build.build_env({"jobs": 1, "sync_jobs": 1}).values()))
            env.write_text("GOOGLE_API_KEY=$(id)\n")
            with patch.dict(os.environ):
                os.environ.pop("GOOGLE_API_KEY", None)
                with self.assertRaisesRegex(ValueError, "Invalid GOOGLE_API_KEY"):
                    build.build_settings(env, "google")


class MigrationTest(unittest.TestCase):
    """Upgrade a two-patch checkout, but never one that has been initialized or edited."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.core = self.root / "work/checkout/src/brave"
        self.core.mkdir(parents=True)
        build.git(self.core, "init", "-q")
        self.config = json.loads((ROOT / "config.json").read_text())
        (self.core / "package.json").write_text(json.dumps(
            {"version": self.config["tag"][1:],
             "config": {"projects": {"chrome": {"tag": self.config["chromium"]}}}}))
        overlay = self.core / "patches/chain.patch"
        overlay.parent.mkdir()
        overlay.write_text("overlay\n")
        (overlay.parent / "again.patch").write_text("overlay\n")
        (self.core / "browser.txt").write_text("chain\n")
        commit(self.core)
        self.config["commit"] = build.git(self.core, "rev-parse", "HEAD")
        series = self.root / "patches"
        (series / "google").mkdir(parents=True)
        (series / "google-web").mkdir()
        (series / "google-web/series").write_text("0003.patch\n")
        (series / "google-web/0003.patch").write_text(
            self.diff("web.txt", None, "page")
            # Dropped above, then added back with other contents.
            + self.diff("patches/again.patch", None, "account"))
        (series / "chrome-ui").mkdir()
        (series / "chrome-ui/series").write_text("0004.patch\n")
        (series / "chrome-ui/0004.patch").write_text(self.diff("toolbar.txt", None, "plain"))
        (series / "updates").mkdir()
        (series / "updates/series").write_text("0005.patch\n")
        (series / "updates/0005.patch").write_text(self.diff("updates.txt", None, "ours"))
        (series / "series").write_text("0001.patch\n")
        (series / "0001.patch").write_text(self.diff("label.txt", None, "ours"))
        (series / "google/series").write_text("upstream.txt\n0002.patch\n")
        (series / "google/upstream.txt").write_text("patches/chain.patch\npatches/again.patch\n")
        (series / "google/0002.patch").write_text(self.diff("browser.txt", "chain", "account"))
        self.series = series
        root = patch.object(build, "ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)
        common = build.patch_series("brave")
        build.apply_series(self.core, common)
        self.before = build.git(self.core, "rev-parse", "HEAD")
        (self.root / "work/source.json").write_text(json.dumps(
            {"tag": self.config["tag"], "commit": self.config["commit"],
             "patch_sha256": build.patch_digest(common), "head": self.before}))

    @staticmethod
    def diff(name, old, new):
        if old is None:
            return (f"diff --git a/{name} b/{name}\nnew file mode 100644\n--- /dev/null\n"
                    f"+++ b/{name}\n@@ -0,0 +1 @@\n+{new}\n")
        return f"diff --git a/{name} b/{name}\n--- a/{name}\n+++ b/{name}\n@@ -1 +1 @@\n-{old}\n+{new}\n"

    def prepare(self, **kwargs):
        return build.prepare(self.root / "work", self.config, None, **kwargs)

    def test_preview_then_upgrade_then_reuse(self):
        self.prepare(preview=True)
        self.assertEqual(build.git(self.core, "rev-parse", "HEAD"), self.before)
        self.assertFalse((self.core / ".env").exists())
        self.prepare()
        after = build.git(self.core, "rev-parse", "HEAD")
        self.assertEqual((self.core / "browser.txt").read_text(), "account\n")
        self.assertFalse((self.core / "patches/chain.patch").exists())
        self.prepare()
        self.assertEqual(build.git(self.core, "rev-parse", "HEAD"), after)
        # A corrected patch replaces the old one, even in an initialized checkout.
        (self.root / "work/initialized").touch()
        (self.series / "google/0002.patch").write_text(self.diff("browser.txt", "chain", "fixed"))
        self.prepare()
        self.assertEqual((self.core / "browser.txt").read_text(), "fixed\n")
        self.assertEqual(build.git(self.core, "rev-parse", "HEAD^"), self.config["commit"])
        # An account checkout must not silently turn back into a chain build.
        self.config["sync"] = "brave"
        with self.assertRaisesRegex(ValueError, "fresh --work"):
            self.prepare()

    def test_bad_patch_leaves_checkout_untouched(self):
        (self.series / "google/0002.patch").write_text(self.diff("browser.txt", "moved", "account"))
        with self.assertRaises(subprocess.CalledProcessError):
            self.prepare()
        self.assertEqual(build.git(self.core, "rev-parse", "HEAD"), self.before)
        self.assertEqual(build.git(self.core, "status", "--porcelain"), "")

    def test_refuses_initialized_or_edited_checkout(self):
        (self.root / "work/initialized").touch()
        with self.assertRaisesRegex(ValueError, "fresh --work"):
            self.prepare()
        (self.root / "work/initialized").unlink()
        (self.core / "browser.txt").write_text("local edit\n")
        with self.assertRaisesRegex(ValueError, "checkout changed"):
            self.prepare()
        self.assertEqual((self.core / "browser.txt").read_text(), "local edit\n")


class QuarantineTest(unittest.TestCase):
    def test_moves_only_empty_interrupted_dependencies(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp).resolve() / "work/checkout/src"
            src.mkdir(parents=True)
            build.git(src, "init", "-q")
            names = ["partial", "files", "locked", "moved"]
            modules = ""
            for name in names:
                modules += (f'[submodule "{name}"]\n\tpath = deps/{name}\n'
                            f"\turl = https://example.test/{name}.git\n")
                build.git(src, "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},deps/{name}")
                dep = src / "deps" / name
                dep.mkdir(parents=True)
                build.git(dep, "init", "-q")
                origin = "elsewhere" if name == "moved" else name
                build.git(dep, "remote", "add", "origin", f"https://example.test/{origin}")
                (dep / ".git/FETCH_HEAD").touch()
            (src / ".gitmodules").write_text(modules)
            (src / "deps/files/local").write_text("keep")
            (src / "deps/locked/.git/shallow.lock").touch()
            build.quarantine_dependencies(src)
            self.assertFalse((src / "deps/partial").exists())
            for name in names[1:]:
                self.assertTrue((src / "deps" / name / ".git").is_dir(), name)
            backups = list(src.parents[1].glob("interrupted-*/deps/partial/.git"))
            self.assertEqual(len(backups), 1)


class SigningTest(unittest.TestCase):
    def check_release(self, folder, apk, core, spec, metadata, release):
        """The route CI takes: collect on one machine, sign and check on another."""
        unsigned, dist = folder / "unsigned", folder / "release"
        package_apk.collect(apk, unsigned, spec, metadata, core)
        with self.assertRaisesRegex(ValueError, "not the release signing key"):
            package_apk.sign(unsigned, dist, spec, release=True)
        key = Path(os.environ["HOME"]) / ".local/share/brave-sync-android/development.p12"
        with patch.dict(os.environ, {"APK_KEYSTORE": str(key), "APK_ALIAS": "development",
                                     "APK_STORE_PASSWORD": "android"}):
            with self.assertRaisesRegex(ValueError, "not the release signing key"):
                package_apk.sign(unsigned, dist, {**spec, "signer_sha256": "0" * 64}, release=True)
            package_apk.sign(unsigned, dist, spec, release=True)
        info = verify_release.verify(dist, spec, release, spec["commit"])
        self.assertIn(release, " ".join(p.name for p in dist.iterdir()))
        self.assertIn(spec["commit"], verify_release.notes(info, "owner/repo"))
        with self.assertRaisesRegex(ValueError, "Unexpected commit"):
            verify_release.verify(dist, spec, release, "0" * 40)
        with (dist / "LICENSE").open("a") as stream:
            stream.write("changed")
        with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
            verify_release.verify(dist, spec, release, spec["commit"])

    def test_real_keystore_and_apk(self):
        spec = json.loads((ROOT / "config.json").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            core = folder / "core"
            subprocess.run(["git", "init", "-q", core], check=True)
            (core / "source").write_text("fixture")
            build.git(core, "add", "source")
            build.git(core, "-c", "user.name=test", "-c", "user.email=test@localhost",
                      "commit", "--no-gpg-sign", "-m", "fixture")
            (core / ".env").write_text("untracked")
            sdk = Path(os.environ["ANDROID_HOME"])
            platform = sdk / "platforms/android-35/android.jar"
            strings = folder / "res/values/strings.xml"
            strings.parent.mkdir(parents=True)
            strings.write_text(f'<resources><string name="app_name">{spec["label"]}</string></resources>')
            resources = folder / "res.zip"
            subprocess.run(["aapt2", "compile", "--dir", folder / "res", "-o", resources], check=True)
            xml = folder / "AndroidManifest.xml"
            xml.write_text(f"""<manifest xmlns:android="http://schemas.android.com/apk/res/android"
                package="{spec['package']}" android:versionCode="42" android:versionName="{spec['tag'][1:]}">
                <uses-sdk android:minSdkVersion="29" android:targetSdkVersion="35"/>
                <application android:hasCode="false" android:label="@string/app_name"/>
                </manifest>""")
            apk = folder / "fixture.apk"
            subprocess.run(["aapt2", "link", "-I", platform, "--manifest", xml,
                            "-o", apk, resources], check=True)
            with zipfile.ZipFile(apk, "a") as jar:
                jar.writestr("assets/brave_resources.pak", b"resource fixture")
                jar.writestr("lib/arm64-v8a/libchrome.so", b"alignment fixture")
            dist = folder / "artifacts"
            env = {k: v for k, v in os.environ.items() if not k.startswith("APK_")}
            env["HOME"] = tmp
            release = build.release_tag(spec["tag"], spec)
            metadata = {"tag": spec["tag"], "sync": "google", "release_tag": release,
                        "commit": spec["commit"], "chromium": spec["chromium"]}
            with patch.dict(os.environ, env, clear=True):
                # A key that is not the published one makes a build that never updates itself.
                package_apk.package(apk, dist, spec, metadata, core)
                app = next(dist.glob("*.apk"))
                with zipfile.ZipFile(app) as jar:
                    self.assertNotIn(package_apk.IDENTITY, jar.namelist())
                spec["signer_sha256"] = json.loads(
                    (dist / "build-metadata.json").read_text())["signer_sha256"]
                package_apk.package(apk, dist, spec, metadata, core)
                app = next(dist.glob("*.apk"))
                self.assertEqual(app.name, f"brave-chrome-sync-{release}-android-arm64.apk")
                info = json.loads((dist / "build-metadata.json").read_text())
                with zipfile.ZipFile(app) as jar:
                    self.assertEqual(json.loads(jar.read(package_apk.IDENTITY)),
                                     {"release_tag": release, "built_at": info["built_at"]})
                self.check_release(folder, apk, core, spec, metadata, release)
                self.assertEqual(info["version_code"], 42)
                self.assertEqual(info["sha256"], hashlib.sha256(app.read_bytes()).hexdigest())
                with tarfile.open(dist / "patched-brave-core.tar.gz") as src:
                    self.assertIn("brave-core/source", src.getnames())
                    self.assertNotIn("brave-core/.env", src.getnames())
                with self.assertRaisesRegex(ValueError, "Wrong package"):
                    package_apk.verify(app, {**spec, "package": "wrong.package"}, spec["tag"])
                with zipfile.ZipFile(app, "a") as jar:
                    jar.writestr("modified", "after signing")
                with self.assertRaises(subprocess.CalledProcessError):
                    package_apk.verify(app, spec, spec["tag"])


if __name__ == "__main__":
    unittest.main()
