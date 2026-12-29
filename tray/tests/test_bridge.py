"""Run under dbus-run-session. Synthetic app only, no access to desktop items."""

from pathlib import Path
import base64
import os
import subprocess
import sys
import time

import dbus
import dbus.mainloop.glib
import dbus.service
from gi.repository import GLib

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "linux"))
from bridge import ITEM, MENU, PROPS, WATCH, WATCH_PATH, Watcher
from icons import from_pixmaps

dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
bus = dbus.SessionBus()
assert os.environ.get("WSLG_TRAY_TEST_BUS") == "1"
if len(sys.argv) == 1:
    assert not bus.name_has_owner(WATCH)


class Mock(dbus.service.Object):
    def __init__(self):
        self.passive = False
        super().__init__(bus, "/DemoIcon")

    @dbus.service.method(PROPS, in_signature="s", out_signature="a{sv}")
    def GetAll(self, iface):
        assert iface == ITEM
        pixels = dbus.ByteArray(b"\xff\x2a\x15\x02" * 16 * 16)
        return {"Status": "Passive" if self.passive else "Active", "Id": "Demo",
                "IconPixmap": dbus.Array([(16, 16, pixels)], signature="(iiay)"),
                "Title": "托盘测试", "Menu": dbus.ObjectPath("/DemoIcon")}

    @dbus.service.method(ITEM, in_signature="ii", out_signature="")
    def Activate(self, x, y):
        print("activated", x, y, flush=True)

    @dbus.service.method(ITEM, in_signature="ii", out_signature="")
    def SecondaryActivate(self, x, y):
        print("secondary", x, y, flush=True)

    @dbus.service.signal(ITEM, signature="")
    def NewStatusChanged(self):
        pass

    @dbus.service.method(MENU, in_signature="i", out_signature="b")
    def AboutToShow(self, ident):
        return False

    @dbus.service.method(MENU, in_signature="iias", out_signature="u(ia{sv}av)")
    def GetLayout(self, ident, depth, props):
        def node(i, data, kids=()):
            return dbus.Struct((dbus.Int32(i), dbus.Dictionary(data, signature="sv"),
                                dbus.Array(kids, signature="v")), variant_level=1)
        return 1, node(0, {}, [node(1, {"label": "_Open"}),
                               node(2, {"label": "Disabled", "enabled": False}),
                               node(3, {"label": "Hidden", "visible": False}),
                               node(4, {"label": "Sub"}, [node(5, {"label": "Active", "toggle-state": 1})])])

    @dbus.service.method(MENU, in_signature="isvu", out_signature="")
    def Event(self, ident, action, data, stamp):
        print("event", ident, action, flush=True)
        self.passive = True
        self.NewStatusChanged()


def until(predicate):
    deadline = time.monotonic() + 4
    context = GLib.MainContext.default()
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError("Missing D-Bus event")
        context.iteration(False)
        time.sleep(0.005)


def exercise():
    received = []
    watcher = Watcher(bus, received.append)
    with subprocess.Popen([sys.executable, "-B", __file__, "mock"], stdout=subprocess.PIPE,
                          text=True) as app:
        try:
            until(lambda: received)
            icon = received.pop(0)
            key = icon["key"]
            assert icon["op"] == "icon" and "托盘测试" in icon["title"]
            assert base64.b64decode(icon["pixels"]) == b"\x02\x15\x2a\xff" * 1024
            assert len(watcher.items) == 1
            watcher.receive(dict(op="activate", key=key, x=77, y=-16))
            watcher.receive(dict(op="secondary", key=key, x=-5, y=10))
            watcher.receive(dict(op="menu", key=key))
            rows = received.pop(0)["rows"]
            assert len(rows) == 3 and rows[0]["label"] == "Open"
            assert not rows[1]["enabled"] and rows[2]["children"][0]["checked"]
            for i in (2, 3, 4, 22, 5, 5):
                watcher.receive(dict(op="click", key=key, id=i))
            until(lambda: received)
            assert received == [dict(op="remove", key=key)]
        finally:
            app.terminate()
            lines = app.communicate(timeout=4)[0].splitlines()
        assert lines == ["activated 77 -16", "secondary -5 10", "event 5 clicked"], lines
        until(lambda: not watcher.items)
    assert from_pixmaps([(4, 4, b"bad")]) is None
    print("PASS registration, BGRA, activation, menu filtering, nested click, passive and exit")


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "mock":
        mock = Mock()
        watcher = bus.get_object(WATCH, WATCH_PATH, introspect=False)
        for _ in range(2):
            watcher.RegisterStatusNotifierItem("/DemoIcon", dbus_interface=WATCH, signature="s")
        GLib.MainLoop().run()
    else:
        exercise()
