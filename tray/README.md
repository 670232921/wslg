# WSLg Tray

This optional bridge displays Linux StatusNotifierItem (SNI) icons in the Windows
notification area and forwards desktop notifications to Windows Notification Center.
It works alongside WSLg without patching Weston or rebuilding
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

## Desktop notifications

When the session bus does not already have a notification server, the bridge
provides [org.freedesktop.Notifications](https://specifications.freedesktop.org/notification/latest/protocol.html).
Other applications using this interface can also send notifications. Windows
controls banners, notification history, Do Not Disturb and lock screen previews
under **Settings → System → Notifications → WSLg Tray**.

- The bridge passes labels and plain text to Windows. It flattens markup and
  never follows links in the body. Windows can retain previews in notification
  history. The bridge does not log titles or bodies. The host caches app icons
  under `%LOCALAPPDATA%\WSLgTray\Icons`.
- Clicking a banner invokes the application's default action. If no default
  exists, the matching tray item receives an activation request when available.
  An application chooses whether it opens a conversation or its main window.
- Up to five action buttons, replacement, explicit withdrawal, expiration, and
  the silent hint are supported. The bridge keeps at most 128 active records.
  Action handles are valid only for the running session. Windows may still have
  older records after the service restarts.
- The bridge does not forward inline replies. Applications using only a custom
  popup or the portal API need their own support.

## Install

Use a WSL2 distro with systemd user services, Windows interop, a session D-Bus,
and `python` with PyGObject, dbus-python and Pillow. The Windows side needs the
.NET 9 SDK and Windows Desktop runtime. Run inside the target distribution from the root of the WSLg checkout.
The installer runs the Windows .NET SDK through WSL interop. The first build
needs the Windows SDK reference pack and Microsoft.Toolkit.Uwp.Notifications
7.1.3 from NuGet. Build files are staged under the Windows user profile and
removed after installation.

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
WSLG_TRAY_TEST_BUS=1 dbus-run-session -- python -B tray/tests/test_notifications.py
```

The Windows test creates a temporary icon and dispatches test events to its own
window. It exercises left and middle clicks, double-click suppression, the context
menu, a nested menu action and removal.

```bash
python tray/install.py --test
```

To exercise the installed bridge, run the optional live test. It displays
synthetic notifications, checks their tags and payloads in Windows history,
invokes the WSLg Tray activation handler for the test notification and removes
the test records. It never sends a chat message.

```bash
python -B tray/tests/test_live_notifications.py
```
