"""Choose the Brave version to build and decide whether it still needs a release."""
import argparse
import json
import os
import urllib.error

import build


def published(repository, tag):
    try:
        return not build.github(f"repos/{repository}/releases/tags/{tag}")["draft"]
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False
        raise


def resolve(config, tag="", repository=""):
    if tag:
        if build.version(tag) < build.version(config["tag"]):
            raise ValueError(f"The patches need {config['tag']} or newer")
        if build.github(f"repos/brave/brave-browser/releases/tags/{tag}")["draft"]:
            raise ValueError("Cannot build an unpublished upstream release")
        commit = build.resolve_commit(tag)
    else:
        tag, commit = build.newest_nightly(config["tag"])
    release = build.release_tag(tag, config)
    return {"build": str(not (repository and published(repository, release))).lower(),
            "upstream_tag": tag, "upstream_sha": commit, "release_tag": release}


def output(values):
    for key, value in values.items():
        print(f"{key}={value}", flush=True)
    if path := os.environ.get("GITHUB_OUTPUT"):
        with open(path, "a") as stream:
            stream.write("".join(f"{key}={value}\n" for key, value in values.items()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", default="", help="Published Brave tag; default is the newest Nightly")
    parser.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY", ""))
    args = parser.parse_args()
    settings = json.loads((build.ROOT / "config.json").read_text())
    output(resolve(settings, args.tag, args.repository))
