"""Start the daily build, unless one is still running or waiting."""
import json
import os
import urllib.request

import build

WORKFLOW = "build-release.yml"


def active_build(repository):
    page = 1
    while True:
        runs = build.github(f"repos/{repository}/actions/workflows/{WORKFLOW}/runs"
                            f"?per_page=100&page={page}")["workflow_runs"]
        for run in runs:
            # Queued and waiting runs count too, not only those in progress.
            if run["status"] != "completed":
                return run
        if len(runs) < 100:
            return None
        page += 1


def dispatch(repository):
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repository}/actions/workflows/{WORKFLOW}/dispatches",
        data=json.dumps({"ref": "main"}).encode(), method="POST",
        headers={**build.github_headers(), "Content-Type": "application/json"})
    # Never repeat this automatically: a lost answer may still have started a build.
    with urllib.request.urlopen(request, timeout=60) as response:
        if response.status not in (200, 204):
            raise RuntimeError(f"Unexpected answer: {response.status}")


def schedule(repository):
    if run := active_build(repository):
        print(f"Skipping: run {run['id']} is {run['status']}")
        return False
    dispatch(repository)
    print("Started a build of main")
    return True


if __name__ == "__main__":
    schedule(os.environ["GITHUB_REPOSITORY"])
