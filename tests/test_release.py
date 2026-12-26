"""Exercise CI's release selection, checkpoints and time limit without GitHub or Brave."""
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.error

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build
import checkpoint
import schedule_build
import stage
import upstream

CONFIG = json.loads((ROOT / "config.json").read_text())


class SelectionTest(unittest.TestCase):
    def resolve(self, published, **kwargs):
        def github(path):
            if "/releases/tags/v" in path and path.startswith("repos/owner/"):
                if published is None:
                    raise urllib.error.HTTPError(path, 404, "", {}, io.BytesIO())
                return {"draft": not published}
            if path.startswith("repos/brave/brave-browser/releases?"):
                return [{"tag_name": tag, "name": name, "draft": False} for tag, name in (
                    ("v9.1.9", "Nightly v9.1.9"), ("v9.1.10", "Nightly v9.1.10"),
                    ("v9.2.0", "Beta v9.2.0"), ("v1.0.0", "Nightly v1.0.0"))]
            if path.startswith("repos/brave/brave-browser/releases/tags/"):
                return {"draft": False}
            return {"object": {"type": "commit", "sha": "a" * 40}}
        with patch.object(build, "github", github):
            return upstream.resolve(CONFIG, repository="owner/repo", **kwargs)

    def test_newest_nightly_is_built_until_published(self):
        result = self.resolve(None)
        self.assertEqual((result["upstream_tag"], result["build"]), ("v9.1.10", "true"))
        # The app parses this name. See AppRelease.TAG in the updates patch.
        self.assertRegex(result["release_tag"], r"^v9\.1\.10-sync\.r\d{1,6}\.[0-9a-f]{12}$")
        self.assertEqual(self.resolve(False)["build"], "true")  # An unfinished draft.
        self.assertEqual(self.resolve(True)["build"], "false")

    def test_explicit_version_must_fit_the_patches(self):
        self.assertEqual(self.resolve(None, tag="v9.1.9")["upstream_tag"], "v9.1.9")
        with self.assertRaisesRegex(ValueError, "or newer"):
            self.resolve(None, tag="v1.0.0")

    def test_patches_change_the_release_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("config.json", "scripts/build.py", "scripts/package_apk.py", "patches/a.patch"):
                (root / name).parent.mkdir(exist_ok=True)
                (root / name).write_text(name)
            with patch.object(build, "ROOT", root):
                before = build.release_tag("v1.2.3", CONFIG)
                self.assertEqual(before, build.release_tag("v1.2.3", CONFIG))
                (root / "patches/a.patch").write_text("changed")
                self.assertNotEqual(before, build.release_tag("v1.2.3", CONFIG))


class ScheduleTest(unittest.TestCase):
    def test_only_one_build_at_a_time(self):
        done = {"id": 1, "status": "completed"}
        for pages, expected in [([[done]], True), ([[done, {"id": 2, "status": "queued"}]], False),
                                ([[done] * 100, [{"id": 3, "status": "in_progress"}]], False)]:
            with patch.object(build, "github", side_effect=[{"workflow_runs": p} for p in pages]), \
                    patch.object(schedule_build, "dispatch") as dispatch:
                self.assertEqual(schedule_build.schedule("owner/repo"), expected)
                self.assertEqual(dispatch.called, expected)


class Flaky(BaseHTTPRequestHandler):
    """Serves byte ranges, but closes most connections early."""

    def do_GET(self):
        data, limit = self.server.data, self.server.limit
        start, end = map(int, self.headers["Range"].removeprefix("bytes=").split("-"))
        self.send_response(206)
        self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        self.wfile.write(data[start:min(end + 1, start + limit)])
        self.close_connection = True

    def log_message(self, *args):
        pass


class CheckpointTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        tree = self.root / "work"
        (tree / "src/.hidden").mkdir(parents=True)
        (tree / "src/a file").write_bytes(os.urandom(300_000))
        os.utime(tree / "src/a file", ns=(1, 1_700_000_000_123_456_789))
        (tree / "src/run.sh").write_text("#!/bin/sh\n")
        (tree / "src/run.sh").chmod(0o755)
        (tree / "src/absolute").symlink_to(tree / "src/run.sh")
        (tree / "src/dangling").symlink_to("nowhere")
        os.link(tree / "src/run.sh", tree / "src/hardlink")
        os.utime(tree / "src", ns=(1, 1_600_000_000_987_654_321))
        self.tree = tree
        self.before = self.describe()
        self.archive = checkpoint.save(tree, self.root / "out", 3)

    def describe(self):
        result = {}
        for path in sorted(self.tree.rglob("*")):
            info = path.lstat()
            content = (os.readlink(path) if path.is_symlink() else
                       path.read_bytes() if path.is_file() else None)
            result[str(path.relative_to(self.tree))] = (info.st_mode, info.st_mtime_ns, info.st_nlink, content)
        return result

    def test_round_trip_over_a_bad_connection(self):
        self.assertEqual(self.archive.name, "checkpoint-3.tar.zst")
        if self.tree.exists():
            self.tree.rmdir()  # Fails unless archiving freed the space.
        server = HTTPServer(("127.0.0.1", 0), Flaky)
        server.data, server.limit = self.archive.read_bytes(), 70_000
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/"
        digest = "sha256:" + hashlib.sha256(server.data).hexdigest()
        checkpoint.unpack(checkpoint.ranges(len(server.data), lambda: url, delay=0), digest, self.tree)
        self.assertEqual(self.describe(), self.before)

    def test_damaged_download_is_refused(self):
        data = self.archive.read_bytes()
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        with self.assertRaisesRegex(ValueError, "checksum"):
            checkpoint.unpack([data], "sha256:" + "0" * 64, self.root / "one")
        with self.assertRaises((ValueError, BrokenPipeError)):
            checkpoint.unpack([data[:len(data) // 2]], digest, self.root / "two")


class StageTest(unittest.TestCase):
    def build(self, siso, seconds):
        """Like pnpm, start the compiler in a session of its own."""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            script = work / "bin/siso"
            script.parent.mkdir()
            script.symlink_to(sys.executable)
            (work / "ninja").write_text(siso)
            runner = ("import subprocess, sys; sys.exit(1 if subprocess.call("
                      f"[{str(script)!r}, 'ninja'], cwd={str(work)!r}, start_new_session=True) else 0)")
            return stage.compile_until([sys.executable, "-c", runner], work, time.time() + seconds)

    def test_finished_failed_and_interrupted(self):
        self.assertEqual(self.build("", 30), 0)
        self.assertEqual(self.build("raise SystemExit(1)", 30), 1)
        self.assertIsNone(self.build("import time; time.sleep(60)", 2))


class WorkflowTest(unittest.TestCase):
    def test_generated_workflow_is_current(self):
        subprocess.run([sys.executable, ROOT / "scripts/generate_workflow.py", "--check"], check=True)


if __name__ == "__main__":
    unittest.main()
