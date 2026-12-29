#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
host=$(realpath -e "$1")
distro=$WSL_DISTRO_NAME
dest=$HOME/.local/lib/wslg-tray
systemd_dir=$HOME/.config/systemd/user
mkdir -p "$dest" "$systemd_dir"
install -m 755 "$2" "$dest/x11-shortcuts"
install -m 644 bridge.py icons.py notifications.py shortcuts.py "$dest/"
python - "$host" "$distro" "$systemd_dir/wslg-tray.service" <<'PY'
import sys
from pathlib import Path

def escape(value):
    if any(c in value for c in ('\n', '\r', '"', '\\', '$')):
        raise ValueError("Unexpected character in executable path or distro")
    return value.replace('%', '%%')

host, distro, destination = sys.argv[1:]
unit = Path('wslg-tray.service.in').read_text(encoding='utf-8')
unit = unit.replace('@HOST@', escape(host)).replace('@DISTRO@', escape(distro))
Path(destination).write_text(unit, encoding='utf-8')
PY
systemctl --user daemon-reload
systemctl --user enable wslg-tray.service
systemctl --user restart wslg-tray.service
