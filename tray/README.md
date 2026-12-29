# WSLg Tray

This optional bridge displays Linux StatusNotifierItem (SNI) icons in the Windows
notification area. It works alongside WSLg without patching Weston or rebuilding
a system image. It supports **one WSL distribution per Windows installation**.
Legacy XEmbed-only applications are outside its scope.

## How it works

- The user service owns `org.kde.StatusNotifierWatcher` on the Linux session bus.
  Use it in a WSLg session without an existing tray watcher.
- The service launches a Windows .NET host via WSL interop. They exchange icon
  pixels, labels, menu descriptions and click events over inherited pipes.
  There is no listening port. Menu IDs map back to the Linux app that supplied them.
- The Windows host uses one persistent GUID per application identity. It restores
  icons when Explorer restarts and exits when the pipe closes.
- Feishu uses its own SNI pixmap, activation callback and DBusMenu. Right-click
  to open or quit Feishu. The Fcitx input method opens its menu on either click.
  Some clients only detect a tray at application launch.
- Windows chooses which icons start under the taskbar overflow arrow. Drag an
  icon out of overflow to keep it in the visible notification area.

## Install

Use a WSL2 distro with systemd user services, Windows interop, a session D-Bus,
and `python` with PyGObject, dbus-python and Pillow. The Windows side needs the
.NET 9 SDK and Windows Desktop runtime. Run inside the target distribution from the root of the WSLg checkout.
The installer invokes the Windows SDK through WSL interop and uses a temporary
build directory in the Windows user profile.

```bash
python tray/install.py
```

Installation is per user. The Windows host is under `%LOCALAPPDATA%\WSLgTray`.
The Linux runtime is copied to `~/.local/lib/wslg-tray`, so changing Git branches
does not replace the running version. Run the installer again to update it.
The bridge starts with the WSL user manager. It does not start WSL at Windows login.

## Manage in WSL

```bash
systemctl --user status wslg-tray
journalctl --user -u wslg-tray -n 20
systemctl --user restart wslg-tray
systemctl --user disable --now wslg-tray
systemctl --user enable --now wslg-tray
```

The fourth command stops the bridge and disables automatic startup. The last one
restores both. Quitting an application from its own tray menu actually exits it.

## Test

Linux tests create a private bus and a synthetic application.

```bash
WSLG_TRAY_TEST_BUS=1 dbus-run-session -- python -B tray/tests/test_bridge.py
```

The Windows test creates a temporary icon and dispatches test events to its own
window. It exercises left and middle clicks, double-click suppression, the context
menu, a nested menu action and removal.

```bash
python tray/install.py --test
```
