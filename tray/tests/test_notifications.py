"""Exercise notification lifecycle without sending desktop messages."""

from pathlib import Path
from types import SimpleNamespace
import os
import sys
import time

import dbus
import dbus.mainloop.glib
from gi.repository import GLib

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "linux"))
from notifications import IFACE, Notifications, plain_text


def main():
    assert os.environ.get("WSLG_TRAY_TEST_BUS") == "1"
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    assert not bus.name_has_owner(IFACE)
    sender = str(bus.get_unique_name())
    received, signals, activations = [], [], []
    tray = SimpleNamespace(sender=sender, app="mock", key="mock", pid=os.getpid(),
                           last={}, handle=activations.append)
    obj = Notifications(bus, SimpleNamespace(items={"mock": tray}), received.append)
    obj.ActionInvoked = lambda n, key: signals.append(("action", n, key))
    obj.NotificationClosed = lambda n, reason: signals.append(("close", n, reason))

    def show(replace=0, actions=(), timeout=-1):
        ident = obj.Notify("Demo", replace, "", "WSL", "<b>Test</b> 🐧", actions,
                           {"suppress-sound": True}, timeout, sender=sender)
        return int(ident), received[-1]

    assert plain_text("a &amp; b<br/>c < 4") == "a & b\nc < 4"
    first, old = show(actions=["default", "Open"])
    assert first and old["silent"] and old["body"] == "Test 🐧"
    ident, packet = show(first, ["default", "Open", "token-never-leaves-linux", "Accept", "malformed"])
    assert ident == first and old["key"] != packet["key"]
    assert "token-never-leaves-linux" not in str(packet)
    assert packet["rows"] == [{"id": 1, "label": "Accept"}]
    obj.receive(dict(op="invoke", id=first, key=old["key"], action=0))
    obj.receive(dict(op="invoke", id=first, key=packet["key"], action=5))
    assert not signals
    obj.receive(dict(op="invoke", id=first, key=packet["key"], action=1))
    assert signals == [("action", first, "token-never-leaves-linux"), ("close", first, 2)]
    assert received[-1]["op"] == "withdraw"
    ident, packet = show()
    obj.receive(dict(op="invoke", id=ident, key=packet["key"], action=0))
    assert activations == [{"op": "activate"}]
    ident, packet = show(timeout=30)
    ctx = GLib.MainContext.default()
    deadline = time.monotonic() + 1
    while ident in obj.entries and time.monotonic() < deadline:
        ctx.iteration(False)
        time.sleep(0.01)
    assert signals[-1] == ("close", ident, 1)
    ident, packet = show()
    obj.receive(dict(op="dismiss", id=ident, key=packet["key"], reason=2))
    assert ident not in obj.entries and signals[-1] == ("close", ident, 2)
    assert not obj.entries
    print("PASS markup, replacement, callback isolation, actions, tray fallback, expiration, dismissal")


if __name__ == "__main__":
    main()
