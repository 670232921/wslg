#!/usr/bin/env bash
# Build in an existing Azure Linux SDK root without modifying that root or WSL.
set -euo pipefail
if (( $# != 2 )); then
    echo "Usage: $0 SDK_ROOT ORIGINAL_SYSTEM_VHD" >&2
    exit 2
fi
sdk=$(realpath -e "$1")
base=$(realpath -e "$2")
cd "$(dirname "$0")/.."
repo=$PWD
pin=$(git rev-parse HEAD:vendor/weston)
weston=$repo/vendor/weston
if [[ ! -e "$weston/.git" || $(git -C "$weston" rev-parse HEAD) != "$pin" ||
      -n $(git -C "$weston" status --porcelain) ]]; then
    echo 'Check out the pinned, clean vendor/weston submodule first.' >&2
    exit 1
fi
mkdir -p out
work=$(mktemp -d "$repo/out/weston-${pin:0:12}.XXXXXX")
echo "Workspace: $work"
mkdir "$work/clip"
git -C "$weston" archive "$pin" | tar -xf - -C "$work/clip"
cp scripts/compile-weston.sh tests/clipboard/harness.c "$work/"
"${BWRAP:-bwrap}" --unshare-all --die-with-parent --uid 0 --gid 0 \
    --ro-bind "$sdk" / --dev /dev --proc /proc --tmpfs /tmp \
    --bind "$work" /work --chdir /work --clearenv \
    --setenv PATH /usr/bin:/usr/sbin --setenv HOME /tmp --setenv LANG C.UTF-8 \
    -- bash compile-weston.sh

cd "$work"
python "$repo/scripts/pack-vhd.py" "$base" "$pin"
mkdir runtime
# A rootless extraction cannot restore uid/gid. Keep debugfs messages for diagnosis.
debugfs -R 'rdump / runtime' system.vhd 2>rdump.log
"${BWRAP:-bwrap}" --unshare-all --die-with-parent --ro-bind "$work/runtime" / \
    --dev /dev --proc /proc --tmpfs /tmp --ro-bind "$work/clip/clipbuild/tests" /tmp/tests \
    --clearenv --setenv PATH /usr/bin:/usr/sbin --setenv HOME /tmp \
    --setenv LANG C.UTF-8 --chdir /tmp -- bash -ec '
    export LD_LIBRARY_PATH=/usr/lib/weston
    LD_BIND_NOW=1 LD_PRELOAD="/usr/lib/weston/rdprail-shell.so /usr/lib/libweston-9/xwayland.so /usr/lib/libweston-9/rdp-backend.so /usr/lib/libweston-desktop-9.so.0" weston --version
    for t in config-parser timespec zuc rdp-teardown rdp-rail-unmap; do
        /tmp/tests/test-"$t"
    done'
sha256sum system.vhd > SHA256SUMS
echo "Verified: $work/system.vhd"
