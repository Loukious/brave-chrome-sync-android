#!/usr/bin/env bash
# Reuse the local Linux volume. Never launch a fresh checkout on the WSL root.
set -euo pipefail
cd "$(dirname "$0")/.."
step=build
case "${1:-}" in
  preflight|init|build) step=$1; shift ;;
esac
work="${BRAVE_ANDROID_WORK:-$HOME/brave-android}"
if [[ ! -d "$work" || ! -x "$work/tools/node_modules/.bin/pnpm" ]]; then
  echo "Mount the build volume and install pnpm in $work/tools first." >&2
  exit 1
fi
work=$(realpath "$work")
if [[ "$(findmnt -n -T "$work" -o FSTYPE)" != ext4 ||
      "$(stat -c %d "$work")" == "$(stat -c %d /)" ]]; then
  echo "Expected a separate ext4 build volume at $work. See docs/WSL.md." >&2
  exit 1
fi
exec 9>"$work/build.lock"
flock -n 9 || { echo "Build already running in $work" >&2; exit 1; }
# Non-interactive WSL sessions may start with a different Node or no SDK on PATH.
node_bin="${NVM_DIR:-$HOME/.nvm}/versions/node/v26.15.1/bin"
[[ ! -x "$node_bin/node" ]] || export PATH="$node_bin:$PATH"
export ANDROID_HOME="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}}"
export PATH="$work/tools/node_modules/.bin:$ANDROID_HOME/build-tools/35.0.0:$PATH:/usr/sbin:/sbin"
for tool in node pnpm java keytool aapt zipalign apksigner; do
  command -v "$tool" >/dev/null || { echo "Missing build tool: $tool" >&2; exit 1; }
done
node -e 'const [major, minor, patch] = process.versions.node.split(".").map(Number);
  if (major !== 26 || minor < 13 || (minor === 13 && patch < 1)) {
    console.error("Expected Node 26.13.1+ (26.x); found", process.version); process.exit(1)
  }'
export TMPDIR="$work/tmp"
export pnpm_config_store_dir="$work/pnpm-store"
export GIT_HTTP_LOW_SPEED_LIMIT=1024 GIT_HTTP_LOW_SPEED_TIME=120
mkdir -p "$TMPDIR"
python3 -u scripts/build.py "$step" --work "$work" --jobs "${JOBS:-8}" \
  --sync-jobs "${SYNC_JOBS:-3}" "$@" 2>&1 |
  tee -a "$work/build.log"
