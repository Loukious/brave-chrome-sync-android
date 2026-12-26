"""Compile for as long as a CI job allows, then leave the tree ready for the next job."""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import build
from upstream import output

RESERVE = 70 * 60  # seconds to archive and upload the tree before GitHub ends the job


def siso_processes(work):
    """The compiler of this work directory. pnpm moves it to another session and process group."""
    result = []
    for folder in Path("/proc").iterdir():
        if not folder.name.isdigit():
            continue
        try:
            args = (folder / "cmdline").read_bytes().split(b"\0")
            if (args[0].startswith(os.fsencode(work) + b"/") and args[0].endswith(b"/siso")
                    and b"ninja" in args):
                result.append(int(folder.name))
        except OSError:
            continue
    return result


def compile_until(command, work, deadline):
    """Return the exit code, or None if the build was stopped in time and can be continued."""
    process = subprocess.Popen(command, start_new_session=True)
    try:
        return process.wait(max(1, deadline - time.time()))
    except subprocess.TimeoutExpired:
        pass
    siso = siso_processes(work)
    if not siso:
        os.killpg(process.pid, signal.SIGKILL)
        raise RuntimeError("Time ran out before compilation started; nothing to continue from")
    print("Time is up. Stopping the build so it can continue in the next job.", flush=True)
    for pid in siso:
        # On this signal Siso finishes its records. Killing it would lose them.
        os.kill(pid, signal.SIGINT)
    try:
        code = process.wait(15 * 60)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        raise RuntimeError("The build did not stop") from None
    return 0 if code == 0 else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--dist", type=Path, default=build.ROOT / "unsigned")
    parser.add_argument("--deadline", default=os.environ.get("BUILD_JOB_DEADLINE", ""),
                        help="When the CI job has to end, as an ISO time with a zone")
    args = parser.parse_args()
    end = datetime.fromisoformat(args.deadline)
    if end.tzinfo is None:
        parser.error("--deadline needs a time zone")
    command = [sys.executable, "-u", build.ROOT / "scripts/build.py", "build", "--work", args.work,
               "--tag", args.tag, "--commit", args.commit, "--jobs", str(os.cpu_count()),
               "--fail-fast", "--unsigned", "--dist", args.dist]
    budget = end.timestamp() - RESERVE
    print(f"Compiling for up to {(budget - time.time()) / 60:.0f} minutes, "
          f"until {datetime.fromtimestamp(budget, timezone.utc):%H:%M} UTC", flush=True)
    code = compile_until(command, args.work.resolve(), budget)
    if code:
        sys.exit(f"The build failed ({code})")
    output({"finished": str(code == 0).lower()})


if __name__ == "__main__":
    main()
