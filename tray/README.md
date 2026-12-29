# WSLg Tray

This optional bridge displays Linux StatusNotifierItem (SNI) icons in the Windows
notification area, forwards desktop notifications to Windows Notification Center,
and can bridge selected global shortcuts from X11 applications.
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
and `python` with PyGObject, dbus-python and Pillow. The helper build needs
a C11 compiler, X11 headers and the XTEST runtime (on Ubuntu,
`build-essential libx11-dev libxtst6`). The Windows side needs the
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

## Windows shortcuts for X11 applications

The Windows host reads `%LOCALAPPDATA%\WSLgTray\shortcuts.json` at startup.
Create this file **on Windows** and restart the user service in WSL with
`systemctl --user restart wslg-tray`. A missing or invalid policy enables no
shortcuts. Older Linux-side search settings have no effect.

```json
{
  "allow": ["Ctrl+Alt+J", "Ctrl+Shift+F8"],
  "focus": {
    "Ctrl+Alt+J": ["Demo (Linux)"]
  }
}
```

- `allow` accepts up to 32 exact combinations. Use the modifiers `Ctrl+`,
  `Alt+`, `Shift+` in that order and an uppercase letter or digit. Function
  keys F1 through F24 except F12 can also stand alone. Invalid entries are
  ignored. Windows may reserve some combinations for other uses.
- `focus` is optional. Only add it if the app handles the action but leaves
  the window behind another app. Use the full Windows title including the
  distribution suffix. An initial unread count like `(3)` or `[3]` is ignored.
  The host only restores a unique matching msrdc RemoteApp window after the
  matching X11 dispatch succeeds. It stops if you switch applications.
- Configure the same shortcut as a **global** binding in the Linux app.
  The app may already be running. Its tray registration is irrelevant.
  During registration Windows reserves that combination across applications.
  Removing a binding or exiting the app releases it on the next scan.
  Setting `"allow": []` and restarting disables all probing and registration.

### How registration works

The host sends allowed names over the existing private pipe. Every 1.5 seconds
a short-lived X11 helper tests those combinations on the root window with
[GrabKey](https://man.archlinux.org/man/XGrabKey.3.en) and immediately releases
its own requests. A conflict indicates a live grab. The Windows host checks
the reported set against its own policy before calling
[RegisterHotKey](https://learn.microsoft.com/windows/win32/api/winuser/nf-winuser-registerhotkey).
Registration conflicts are retried after 30 seconds. Only Windows can supply
focus hints. There is no command, URI, arbitrary key or policy-update action
on this protocol.

On a hotkey message the helper rechecks the grab and modifier state and uses
[XTEST](https://xorg.freedesktop.org/archive/X11R7.7/doc/libXtst/xtestlib.html)
to deliver the chord through X11. A temporary input-only window supplies a
focus path even when the Windows foreground app has no X11 window. The helper
restores the previous X focus and releases only modifiers it pressed. It skips
delivery during an active keyboard grab. It never subscribes to typed input.

This supports core X11 root grabs on the current display with a conventional
keyboard mapping. It does not implement Wayland portal shortcuts, XI2-only
grabs or application-local accelerators. The policy authorizes combinations,
not the identity of an X client. Any client on the same X server can claim
an allowed combination. The policy limits bridge requests. It cannot isolate
the Windows account from WSL processes with direct write access to its files.
Keep local policy and build output outside the source tree.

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

Linux tests use a private bus and synthetic applications. The shortcut tests
require Xvfb and xauth and refuse to use a regular display.

```bash
xvfb-run -a python -B tray/tests/test_shortcuts.py
WSLG_TRAY_TEST_BUS=1 dbus-run-session -- python -B tray/tests/test_bridge.py
WSLG_TRAY_TEST_BUS=1 dbus-run-session -- python -B tray/tests/test_notifications.py
```

The Windows test creates a temporary icon and dispatches test events to its own
window. It exercises left and middle clicks, double-click suppression, the context
menu, a nested menu action and removal. It also tests the policy parser,
rejection of unlisted keys, a temporary Ctrl+Alt+Shift+F11 registration,
a simulated callback, unregistering and window matching.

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
