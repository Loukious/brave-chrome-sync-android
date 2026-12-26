"""Build the independent ARM64 browser from a pinned brave-core checkout."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
import urllib.request

from package_apk import collect, package

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = "https://github.com/brave/brave-core.git"
TARGET = ["--target_os=android", "--target_arch=arm64"]
OUT = "AndroidSync"


def run(*args, cwd, env=None):
    print("+", *args, flush=True)
    subprocess.run(args, cwd=cwd, env=env, check=True)


def git(cwd, *args, env=None):
    return subprocess.check_output(["git", *args], cwd=cwd, env=env, text=True).strip()


def version(tag):
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        raise ValueError(f"Invalid Brave tag: {tag}")
    return tuple(map(int, tag[1:].split(".")))


def github_headers():
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "brave-chrome-sync-android"}
    if token := os.environ.get("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    return headers


def github(path):
    request = urllib.request.Request("https://api.github.com/" + path, headers=github_headers())
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def resolve_commit(tag):
    obj = github(f"repos/brave/brave-core/git/ref/tags/{tag}")["object"]
    if obj["type"] == "tag":
        obj = github(f"repos/brave/brave-core/git/tags/{obj['sha']}")["object"]
    if obj["type"] != "commit":
        raise ValueError(f"Not a commit: {tag}")
    return obj["sha"]


def newest_nightly(minimum):
    releases = github("repos/brave/brave-browser/releases?per_page=100")
    tags = [r["tag_name"] for r in releases if not r["draft"]
            and (r["name"] or "").startswith("Nightly ")
            and re.fullmatch(r"v\d+\.\d+\.\d+", r["tag_name"])
            and version(r["tag_name"]) >= version(minimum)]
    if not tags:
        raise ValueError(f"No published Nightly at or above {minimum}")
    tag = max(tags, key=version)
    return tag, resolve_commit(tag)


# Patch folders, applied in order, for each way of signing in and syncing.
BACKENDS = {
    # Google's sign-in page and desktop OAuth client. The only one that is published and updates itself.
    "google": ["", "google", "google-web", "chrome-ui", "updates"],
    "google-play": ["", "google", "chrome-ui"],  # tokens from Play services for a registered package
    "brave": [""],  # Brave's own sync chains
}
PACKAGE_SUFFIX = {"google": "", "google-play": ".play", "brave": ".chain"}


def patch_series(backend="google"):
    if backend not in BACKENDS:
        raise ValueError(f"Unknown sync backend: {backend}")
    result = []
    for name in BACKENDS[backend]:
        folder = ROOT / "patches" / name
        files = (folder / "series").read_text().splitlines()
        if not files or len(files) != len(set(files)):
            raise ValueError(f"Empty or duplicate patch series in {folder}")
        expected = {p.name for p in folder.iterdir() if p.suffix == ".patch" or p.name == "upstream.txt"}
        if set(files) != expected:
            raise ValueError(f"Patch series in {folder} must list each patch exactly once")
        result.extend(folder / file for file in files)
    return result


def patch_digest(files):
    digest = hashlib.sha256()
    for patch in files:
        digest.update(patch.name.encode() + b"\0" + patch.read_bytes() + b"\0")
    return digest.hexdigest()


def release_tag(tag, config):
    """Name of a published build. The app reads the version and revision from it, so keep the format."""
    digest = hashlib.sha256()
    paths = [ROOT / "config.json", ROOT / "scripts/build.py", ROOT / "scripts/package_apk.py",
             *(p for p in (ROOT / "patches").rglob("*") if p.is_file())]
    for path in sorted(paths, key=lambda p: p.relative_to(ROOT).as_posix()):
        digest.update(path.relative_to(ROOT).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return f"{tag}-sync.r{config['patch_revision']}.{digest.hexdigest()[:12]}"


def upstream_files(manifest):
    paths = [line for line in manifest.read_text().splitlines() if line and not line.startswith("#")]
    if (not paths or len(paths) != len(set(paths))
            or any(not p.startswith(("chromium_src/", "patches/", "rewrite/"))
                   or ".." in Path(p).parts for p in paths)):
        raise ValueError(f"Invalid upstream overlay list in {manifest}")
    return paths


def apply_series(core, files, *, base="HEAD", preview=False):
    # Stage the entire series in a private index first. A bad patch must not
    # leave a half-modified checkout or overwrite ignored/untracked local files.
    with tempfile.TemporaryDirectory(dir=core / ".git") as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp).resolve() / "index")}
        git(core, "read-tree", base, env=env)
        for patch in files:
            if patch.name == "upstream.txt":
                # Only the private index changes, so -f cannot lose a file.
                git(core, "--literal-pathspecs", "rm", "-q", "-f", "--cached", "--",
                    *upstream_files(patch), env=env)
            else:
                run("git", "apply", "--cached", "--whitespace=error", patch, cwd=core, env=env)
        if preview:
            return
        tree = git(core, "write-tree", env=env)
        head = git(core, "-c", "user.name=Android build", "-c", "user.email=android-build@localhost",
                   "commit-tree", tree, "-p", base, "-m", "Apply independent Android patches")
        if base == "HEAD":
            git(core, "merge", "--ff-only", "--no-overwrite-ignore", "--quiet", head)
            return
        # Brave copies these over Chromium's own files and cannot take a removed one back.
        removed = git(core, "diff", "--name-only", "--no-renames", "--diff-filter=D", "HEAD", head,
                      "--", "android/java/res", "app/theme")
        if removed:
            raise ValueError(f"Choose a fresh --work directory; branding files were removed:\n{removed}")
        # Unchanged files keep their timestamps, so finished build steps are reused.
        git(core, "checkout", "--quiet", "--no-overwrite-ignore", "--detach", head)


# Brave's servers refuse filter list updates and hosted extensions such as uBlock Origin without its key.
SETTINGS = {
    "google": ("BRAVE_SERVICES_KEY", "GOOGLE_API_KEY", "GOOGLE_DEFAULT_CLIENT_ID",
               "GOOGLE_DEFAULT_CLIENT_SECRET"),
    "google-play": ("BRAVE_SERVICES_KEY", "GOOGLE_API_KEY"),
    "brave": ("BRAVE_SERVICES_KEY",),
}


def build_settings(path, backend):
    """Values this backend compiles into the APK. Never evaluates the file or prints a value."""
    names = SETTINGS[backend]
    values = {}
    if path.exists():
        for line in path.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() in names:
                values[key.strip()] = value.strip()
    for key in names:
        if key in os.environ:
            values[key] = os.environ[key]
    for key, value in values.items():
        if value and not re.fullmatch(r"[A-Za-z0-9_.-]+", value):
            raise ValueError(f"Invalid {key}: expected the bare value without quotes")
    values = {key: value for key, value in values.items() if value}
    missing = [name for name in names if name not in values]
    if missing:
        print(f"Warning: {', '.join(missing)} not set; "
              + ("Google sign-in will not work in this build" if any("CLIENT" in m for m in missing)
                 else "some Google or Brave services will not work"), flush=True)
    return values


def build_env(config):
    env = {k: v for k, v in os.environ.items()
           if k not in ("GIT_CACHE_PATH", "GH_TOKEN")
           and not k.upper().startswith(("APK_", "GOOGLE_", "BRAVE_SERVICES_KEY"))}
    env["SISO_LIMITS"] = f"local={config['jobs']}"
    env["GCLIENT_JOBS"] = str(config["sync_jobs"])
    return env


def check_volume(work, full):
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("Use a Linux x86-64 build host")
    if any(c.isspace() for c in str(work)):
        raise ValueError("Chromium requires a path without spaces")
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as folder:
        probe = Path(folder) / "case"
        probe.touch()
        if probe.with_name("CASE").exists():
            raise ValueError("Use a case-sensitive filesystem for --work (e.g. ext4)")
    free = shutil.disk_usage(work).free // 2**30
    if full and not (work / "checkout/src/.git").exists() and free < 100:
        raise ValueError(f"Only {free} GiB free in {work}; a fresh Chromium checkout "
                         "requires at least 100 GiB. Plan 200+ GiB for Brave and outputs.")


def fetch_core(work, source, tag, commit, files):
    # A failed initial fetch must not leave an unmanaged checkout blocking retries.
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work, prefix=".fetch-") as staging:
        checkout = Path(staging) / "checkout"
        core = checkout / "src/brave"
        core.mkdir(parents=True)
        run("git", "init", "-q", cwd=core)
        run("git", "remote", "add", "origin", UPSTREAM, cwd=core)
        run("git", "fetch", "--quiet", "--no-tags", "--depth=1",
            source or "origin", f"refs/tags/{tag}", cwd=core)
        if git(core, "rev-parse", "FETCH_HEAD^{commit}") != commit:
            raise ValueError(f"{tag} no longer points to {commit}")
        run("git", "checkout", "--quiet", "--detach", commit, cwd=core)
        apply_series(core, files)
        checkout.rename(work / "checkout")


def prepare(work, config, source, *, preview=False):
    core = work / "checkout/src/brave"
    record = work / "source.json"
    files = patch_series(config["sync"])
    tag, commit = config["tag"], config["commit"]
    version(tag)
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("Expected a full brave-core commit SHA")
    inputs = {"tag": tag, "commit": commit, "patch_sha256": patch_digest(files),
              "sync": config["sync"]}
    changed = False
    if record.exists():
        state = json.loads(record.read_text())
        if (state["tag"] != tag or state["commit"] != commit
                or git(core, "rev-parse", "HEAD") != state["head"]
                or git(core, "status", "--porcelain", "--untracked-files=no")):
            raise ValueError("Build inputs or checkout changed; choose a fresh --work directory")
        if state["patch_sha256"] != inputs["patch_sha256"]:
            common = patch_series("brave")
            if state["patch_sha256"] == patch_digest(common) and config["sync"] != "brave":
                # The first checkout had just the two common patches. Chromium must not
                # have been patched or built with them.
                if (work / "initialized").exists() or (core.parent / "out" / OUT).exists():
                    raise ValueError("Sync backend changed; choose a fresh --work directory")
                print("Checking pre-init Android account patch upgrade", flush=True)
                apply_series(core, files[len(common):], preview=preview)
            elif state.get("sync", "brave") != config["sync"]:
                raise ValueError("Sync backend changed; choose a fresh --work directory")
            else:
                print("Replacing the Android patches", flush=True)
                apply_series(core, files, base=commit, preview=preview)
            changed = True
    else:
        if preview:
            raise ValueError("Offline preflight requires an existing managed checkout")
        if (work / "checkout").exists():
            raise ValueError("Refusing to overwrite an existing checkout without source.json")
        fetch_core(work, source, tag, commit, files)
        changed = True
    if changed and not preview:
        pending = work / "source.json.new"
        pending.write_text(json.dumps({**inputs, "head": git(core, "rev-parse", "HEAD")}))
        pending.replace(record)

    pkg = json.loads((core / "package.json").read_text())
    chromium = pkg["config"]["projects"]["chrome"]["tag"]
    if pkg["version"] != tag[1:] or (config["chromium"] and config["chromium"] != chromium):
        raise ValueError("Source versions do not match the selected build")
    # A gclient cache can populate a full mirror even for --no-history checkouts.
    settings = {
        "ignore_patch_version_number": False,
        "projects_chrome_custom_vars_checkout_clangd": False,
        "projects_chrome_custom_vars_checkout_clang_coverage_tools": False,
        "projects_chrome_custom_vars_checkout_pgo_profiles": False,
        "use_brave_hermetic_toolchain": False,
    }
    content = "".join(f"{key}={json.dumps(value)}\n" for key, value in settings.items())
    env_file = core / ".env"
    if env_file.exists() and env_file.read_text() != content:
        raise ValueError(f"Unexpected build settings in {env_file}")
    if not env_file.exists() and not preview:
        env_file.write_text(content)
    return core, {**inputs, "chromium": chromium}


def build_args(config):
    gn = {**config["gn"], "chrome_public_manifest_package": config["package"]}
    return ["Static", "-C", OUT, *TARGET, "--target_android_output_format=apk",
            "--target=brave", "--skip_signing", "--use_remoteexec=false",
            # By default report every failure, not just the first.
            f"--ninja=j:{config['jobs']}", f"--ninja=k:{int(config.get('fail_fast', False))}",
            *(f"--gn={name}:{json.dumps(value)}" for name, value in gn.items())]


def verify_chromium(src, chromium, env, *, offline=False):
    if (git(src, "rev-parse", "--is-shallow-repository") != "true"
            or not (src / "chrome/VERSION").is_file()):
        raise ValueError(f"Incomplete or non-shallow Chromium checkout; inspect {src}")
    ref = f"refs/tags/{chromium}"
    if subprocess.run(["git", "show-ref", "--verify", "--quiet", ref], cwd=src).returncode:
        if offline:
            raise ValueError(f"Missing local Chromium tag {chromium}")
        run("git", "fetch", "--depth=1", "--no-tags", "origin", f"{ref}:{ref}",
            cwd=src, env=env)
    if git(src, "rev-parse", f"{ref}^{{commit}}") != git(src, "rev-parse", "HEAD"):
        raise ValueError("Chromium checkout does not match the selected Brave version")


def interrupted_dependencies(src):
    """Only empty, never checked-out gitlinks left behind by an interrupted initial fetch."""
    if not (src / ".gitmodules").is_file():
        return []
    entries = git(src, "config", "-f", ".gitmodules", "--get-regexp",
                  r"^submodule\..*\.(path|url)$")
    modules = dict(row.split(" ", 1) for row in entries.splitlines())
    result = []
    for key, name in modules.items():
        if not key.endswith(".path"):
            continue
        dep = src / name
        repo = dep / ".git"
        if (not repo.is_dir() or repo.is_symlink() or dep.resolve() != dep
                or not dep.is_relative_to(src) or dep == src
                or any(p.name != ".git" for p in dep.iterdir())
                or not (repo / "FETCH_HEAD").is_file() or (repo / "index").exists()
                or (repo / "packed-refs").exists() or (repo / "logs").exists()
                or any(p.is_file() for p in (repo / "refs").rglob("*"))
                or any(repo.rglob("*.lock"))):
            continue
        if not git(src, "--literal-pathspecs", "ls-files", "--stage", "--", name).startswith("160000 "):
            continue
        url = modules.get(key.removesuffix(".path") + ".url", "")
        if (url and git(dep, "remote", "get-url", "origin").removesuffix(".git")
                == url.removesuffix(".git")):
            result.append(dep)
    return result


def quarantine_dependencies(src):
    # Keep even incomplete object stores recoverable, outside gclient's tree.
    deps = interrupted_dependencies(src)
    if not deps:
        return
    backup = Path(tempfile.mkdtemp(prefix="interrupted-", dir=src.parents[1]))
    print(f"Moving {len(deps)} incomplete fetches to {backup}", flush=True)
    for dep in deps:
        target = backup / dep.relative_to(src)
        target.parent.mkdir(parents=True, exist_ok=True)
        dep.rename(target)


def init_checkout(core, chromium, env):
    # Brave's --no-history only reaches gclient, not the bootstrap tools clone.
    tools = core / "vendor/depot_tools"
    if not tools.exists():
        projects = json.loads((core / "package.json").read_text())["config"]["projects"]
        run("git", "clone", "--depth=1", "--no-tags",
            projects["depot_tools"]["repository"]["url"], tools, cwd=core, env=env)
        run(tools / "ensure_bootstrap", cwd=core, env=env)

    src = core.parent
    flags = ["--no-history"]
    if (src / ".git").exists():
        # On retry gclient can fetch all branches for a tag, even with --no-history.
        # Give Brave a local tag so lean_sync reuses the verified shallow revision.
        verify_chromium(src, chromium, env)
        quarantine_dependencies(src)
        flags.append("--lean_sync")
    run("pnpm", "run", "init", *flags, *TARGET, cwd=core, env=env)
    if git(src, "rev-parse", "--is-shallow-repository") != "true":
        raise ValueError("Expected a shallow Chromium checkout")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=["preflight", "check", "init", "build"])
    parser.add_argument("--work", required=True, type=Path, help="Dedicated Linux build directory")
    parser.add_argument("--source", type=Path, help="Existing brave-core Git repo with signed or lightweight tags")
    parser.add_argument("--nightly", action="store_true", help="Use the newest published Nightly")
    parser.add_argument("--tag", help="Use this Brave version instead of the pin (needs --commit)")
    parser.add_argument("--commit", help="Commit that --tag must point to")
    parser.add_argument("--fail-fast", action="store_true", help="Stop at the first compile error")
    parser.add_argument("--unsigned", action="store_true",
                        help="Leave signing to 'package_apk.py' on another machine")
    parser.add_argument("--jobs", type=int, help="Maximum concurrent local Siso tasks")
    parser.add_argument("--sync-jobs", type=int, help="Maximum concurrent gclient jobs")
    parser.add_argument("--sync-backend", choices=list(BACKENDS))
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    config = json.loads((ROOT / "config.json").read_text())
    for name in ("jobs", "sync_jobs"):
        value = getattr(args, name)
        if value is not None:
            config[name] = value
        if config[name] < 1:
            parser.error(f"--{name.replace('_', '-')} must be positive")
    if args.sync_backend:
        config["sync"] = args.sync_backend
    if bool(args.tag) != bool(args.commit) or (args.tag and args.nightly):
        parser.error("Use --tag and --commit together, and without --nightly")
    if args.tag:
        config.update(tag=args.tag, commit=args.commit, chromium=None)
    config["fail_fast"] = args.fail_fast
    config["package"] += PACKAGE_SUFFIX[config["sync"]]
    preview = args.step == "preflight"
    if preview and args.nightly:
        parser.error("Offline preflight uses the pinned local checkout")
    work = args.work.resolve()
    check_volume(work, args.step in ("init", "build"))
    if args.nightly:
        config["tag"], config["commit"] = newest_nightly(config["tag"])
        config["chromium"] = None
    core, metadata = prepare(work, config, args.source.resolve() if args.source else None,
                             preview=preview)
    print(json.dumps(metadata, indent=2), flush=True)
    flags = build_args(config)
    env = build_env(config)
    print(f"Package: {config['package']}; gclient: {env['GCLIENT_JOBS']}; "
          f"Siso: {env['SISO_LIMITS']}", flush=True)
    if preview:
        verify_chromium(core.parent, metadata["chromium"], env, offline=True)
        build_settings(ROOT / ".env", config["sync"])
        print(f"Shallow Chromium verified; {shutil.disk_usage(work).free // 2**30} GiB free; "
              f"{len(interrupted_dependencies(core.parent))} interrupted dependencies")
        print("Initialized:", (work / "initialized").exists())
        return
    if args.step == "check":
        run("pnpm", "install", "--ignore-scripts", "--frozen-lockfile", "--yes",
            "--reporter=silent", cwd=core, env=env)
        run("node", ROOT / "tests/check_config.mjs", *flags, cwd=core,
            env={**env, "ANDROID_SYNC_BACKEND": config["sync"]})
        run("python3", ROOT / "tests/check_extensions.py", core, cwd=core, env=env)
        return
    stamp = work / "initialized"
    if not stamp.exists():
        init_checkout(core, metadata["chromium"], env)
        stamp.touch()
    if args.step == "init":
        print("Source ready:", core.parent)
        return
    # Brings Chromium in line after an Android patch changed; does nothing otherwise.
    run("pnpm", "run", "apply_patches", cwd=core, env=env)
    env.update(build_settings(ROOT / ".env", config["sync"]))
    run("pnpm", "run", "build", *flags, cwd=core, env=env)
    output = core.parent / "out" / OUT / "apks/BraveMonoarm64.apk"
    metadata["release_tag"] = release_tag(config["tag"], config)
    (collect if args.unsigned else package)(output, args.dist.resolve(), config, metadata, core)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error))
