#!/usr/bin/env bash
set -euo pipefail
if (( $# != 1 )); then
    echo "Usage: $0 BUILD_WORKSPACE" >&2
    exit 2
fi
export WORKSPACE
WORKSPACE=$(realpath -e "$1")
test -x "$WORKSPACE/cliptest"
test -f "$WORKSPACE/SHA256SUMS"
cd "$(dirname "$0")"
unset WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS DBUS_STARTER_ADDRESS XMODIFIERS
export GTK_IM_MODULE=simple GDK_BACKEND=x11 NO_AT_BRIDGE=1
exec xvfb-run -a -s '-screen 0 1280x800x24 -nolisten tcp' python -u check.py
