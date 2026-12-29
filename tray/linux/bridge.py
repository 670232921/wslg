"""StatusNotifierWatcher on the WSL session bus. The Windows host uses stdio only."""

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import time

import dbus
import dbus.mainloop.glib
import dbus.service
from gi.repository import GLib

from icons import render
import shortcuts
from notifications import Notifications, IFACE as NOTIFICATIONS


WATCH = "org.kde.StatusNotifierWatcher"
ITEM = "org.kde.StatusNotifierItem"
PROPS = "org.freedesktop.DBus.Properties"
MENU = "com.canonical.dbusmenu"
WATCH_PATH = "/StatusNotifierWatcher"
DEFAULT_ITEM = "/StatusNotifierItem"


def log(*args):
    print(*args, flush=True)


def proxy(bus, sender, path):
    return bus.get_object(sender, path, introspect=False)


def menu_rows(children, actions, depth=0, budget=None):
    if budget is None:
        budget = [180]
    rows = []
    if depth > 6:
        return rows
    for ident, fields, subs in children:
        if budget[0] <= 0:
            break
        if not fields.get("visible", True):
            continue
        budget[0] -= 1
        if fields.get("type") == "separator":
            if rows and not rows[-1].get("separator"):
                rows.append({"separator": True})
            continue
        label = str(fields.get("label", "")).replace("__", "\0").replace("_", "").replace("\0", "_")
        if not label.strip():
            continue
        row = dict(id=int(ident), label=label[:160], enabled=bool(fields.get("enabled", True)),
                   checked=fields.get("toggle-state", 0) == 1)
        if subs:
            row["children"] = menu_rows(subs, actions, depth + 1, budget)
        if not row.get("children") and row["enabled"]:
            actions.add(int(ident))
        rows.append(row)
    if rows and rows[-1].get("separator"):
        rows.pop()
    return rows


class Item:
    def __init__(self, bridge, sender, path, service):
        self.bridge = bridge
        self.sender = sender
        self.path = path
        self.service = service
        self.key = sender + path
        self.proxy = proxy(bridge.bus, sender, path)
        pid = proxy(bridge.bus, "org.freedesktop.DBus", "/org/freedesktop/DBus").GetConnectionUnixProcessID(
            sender, dbus_interface="org.freedesktop.DBus", signature="s", timeout=1)
        self.pid = int(pid)
        self.app = Path(f"/proc/{pid}/comm").read_text(encoding="utf-8").strip()
        self.menu = None
        self.actions = set()
        self.last = None
        self.pending = False
        self.identity = ""
        self.matches = [
            bridge.bus.add_signal_receiver(self.changed, dbus_interface=iface,
                                           bus_name=sender, path=path)
            for iface in (ITEM, PROPS)
        ]

    def changed(self, *args, **kwargs):
        if not self.pending:
            self.pending = True
            GLib.timeout_add(90, self.refresh)

    def refresh(self):
        self.pending = False
        if self.key not in self.bridge.items:
            return
        try:
            props = self.proxy.GetAll(ITEM, dbus_interface=PROPS, timeout=1.2, byte_arrays=True)
            if props.get("Status") == "Passive":
                self.hide()
                return
            if not self.identity:
                appid = str(props.get("Id", self.app))
                base = self.app if self.app in ("fcitx", "feishu") else (self.app + "/" + appid)
                self.identity = self.bridge.identity(base)
            path = str(props.get("Menu", ""))
            self.menu = proxy(self.bridge.bus, self.sender, path) if path.startswith("/") and path != "/NO_DBUSMENU" else None
            title = str(props.get("Title") or props.get("Id") or self.app)
            if self.app == "fcitx":
                title = "输入法 · Fcitx"
            elif self.app == "feishu":
                title = "飞书"
            packet = dict(op="icon", key=self.key, title=title[:112] + " (WSL)",
                          identity=self.identity, pixels=render(props, self.app),
                          leftMenu=bool(props.get("ItemIsMenu", False) or self.app == "fcitx"))
            if packet != self.last:
                self.bridge.send(packet)
                self.last = packet
        except dbus.DBusException as error:
            log("refresh", self.app, error.get_dbus_name())
        except Exception as error:
            log("refresh", self.app, type(error).__name__)

    def hide(self):
        if self.last:
            self.bridge.send(dict(op="remove", key=self.key))
            self.last = None

    def close(self):
        for match in self.matches:
            match.remove()
        self.hide()

    def rows(self):
        self.actions.clear()
        if not self.menu:
            return []
        try:
            self.menu.AboutToShow(0, dbus_interface=MENU, signature="i", timeout=0.55)
        except dbus.DBusException:
            pass
        props = ["label", "type", "visible", "enabled", "toggle-state", "children-display"]
        _, root = self.menu.GetLayout(0, -1, props, dbus_interface=MENU, signature="iias",
                                      byte_arrays=True, timeout=1)
        return menu_rows(root[2], self.actions)

    def handle(self, packet):
        op = packet.get("op")
        x, y = int(packet.get("x", 0)), int(packet.get("y", 0))
        if op == "click":
            ident = packet.get("id")
            if self.menu and ident in self.actions:
                self.actions.clear()
                self.menu.Event(ident, "clicked", dbus.Int32(0, variant_level=1),
                                dbus.UInt32(int(time.monotonic() * 1000) & 0xffffffff),
                                dbus_interface=MENU, signature="isvu", timeout=1)
        elif op == "menu":
            rows = self.rows()
            if rows:
                self.bridge.send(dict(op="menu", key=self.key, rows=rows))
            else:
                self.proxy.ContextMenu(x, y, dbus_interface=ITEM, signature="ii", timeout=1)
        elif op in ("activate", "secondary"):
            method = self.proxy.Activate if op == "activate" else self.proxy.SecondaryActivate
            method(x, y, dbus_interface=ITEM, signature="ii", timeout=1)


class Watcher(dbus.service.Object):
    def __init__(self, bus, send):
        self.bus = bus
        self.send = send
        self.items = {}
        self.hosts = set()
        self.distro = os.environ.get("WSL_DISTRO_NAME", "WSL")
        super().__init__(bus, WATCH_PATH)
        bus.add_signal_receiver(self.owner_changed, "NameOwnerChanged", "org.freedesktop.DBus",
                                bus_name="org.freedesktop.DBus")
        self.name = dbus.service.BusName(WATCH, bus=bus, do_not_queue=True)
        self.StatusNotifierHostRegistered()
        for service in bus.list_names():
            if service.startswith(ITEM + "-"):
                self.register(str(service), str(bus.get_name_owner(service)))
        GLib.timeout_add_seconds(12, self.refresh_all)

    def identity(self, base):
        base = self.distro + ":" + base
        used = {item.identity for item in self.items.values()}
        value, index = base, 1
        while value in used:
            index += 1
            value = f"{base}/{index}"
        return value

    def refresh_all(self):
        for item in list(self.items.values()):
            item.changed()
        return True

    def owner_changed(self, name, old, new):
        if old and old != new:
            for key, item in list(self.items.items()):
                if name in (item.sender, item.service):
                    del self.items[key]
                    item.close()
                    self.StatusNotifierItemUnregistered(item.service + item.path)
                    log("unregistered", item.app)
            self.hosts.discard(str(name))

    def register(self, service, sender):
        path = service if service.startswith("/") else DEFAULT_ITEM
        name = sender if service.startswith("/") else service
        if sender + path in self.items:
            return
        # A path registration already belongs to the authenticated unique sender.
        if len(self.items) >= 128 or (name != sender and self.bus.get_name_owner(name) != sender):
            return
        item = Item(self, sender, path, name)
        self.items[item.key] = item
        self.StatusNotifierItemRegistered(name + path)
        log("registered", item.app, item.key)
        item.changed()

    @dbus.service.method(WATCH, in_signature="s", out_signature="", sender_keyword="sender")
    def RegisterStatusNotifierItem(self, service, sender=None):
        self.register(str(service), str(sender))

    @dbus.service.method(WATCH, in_signature="s", out_signature="")
    def RegisterStatusNotifierHost(self, service):
        self.hosts.add(str(service))
        self.StatusNotifierHostRegistered()

    @dbus.service.method(PROPS, in_signature="s", out_signature="a{sv}")
    def GetAll(self, iface):
        return dict(RegisteredStatusNotifierItems=dbus.Array(
            [i.service + i.path for i in self.items.values()], signature="s"),
            IsStatusNotifierHostRegistered=dbus.Boolean(True), ProtocolVersion=dbus.Int32(0))

    @dbus.service.method(PROPS, in_signature="ss", out_signature="v")
    def Get(self, iface, prop):
        return self.GetAll(iface)[prop]

    @dbus.service.signal(WATCH, signature="s")
    def StatusNotifierItemRegistered(self, item):
        pass

    @dbus.service.signal(WATCH, signature="s")
    def StatusNotifierItemUnregistered(self, item):
        pass

    @dbus.service.signal(WATCH, signature="")
    def StatusNotifierHostRegistered(self):
        pass

    def receive(self, packet):
        op = packet.get("op")
        item = self.items.get(packet.get("key"))
        if op in ("ready", "shown", "failed", "invalid"):
            log("host", op, item.app if item else "")
        elif item:
            try:
                item.handle(packet)
            except dbus.DBusException as error:
                log(op, item.app, error.get_dbus_name())


class Bridge:
    def __init__(self, host):
        self.loop = GLib.MainLoop()
        self.buffer = b""
        self.child = subprocess.Popen([host], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        bus = dbus.SessionBus()
        self.watcher = Watcher(bus, self.send)
        self.shortcuts = shortcuts.Shortcuts(self.send)
        self.notifications = None
        if not bus.name_has_owner(NOTIFICATIONS):
            try:
                self.notifications = Notifications(bus, self.watcher, self.send)
                log("notification service ready")
            except dbus.DBusException as error:
                log("notification service unavailable", error.get_dbus_name())
        self.status = 0
        GLib.io_add_watch(self.child.stdout, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, self.read)
        for signum in (signal.SIGTERM, signal.SIGINT):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signum, self.loop.quit)

    def send(self, packet):
        data = json.dumps(packet, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        try:
            self.child.stdin.write(data + b"\n")
            self.child.stdin.flush()
        except BrokenPipeError:
            self.status = 1
            self.loop.quit()

    def read(self, stream, condition):
        chunk = os.read(stream.fileno(), 8192)
        if not chunk:
            self.status = 1
            self.loop.quit()
            return False
        self.buffer += chunk
        while b"\n" in self.buffer:
            data, self.buffer = self.buffer.split(b"\n", 1)
            try:
                packet = json.loads(data)
                if packet.get("op") == "ready":
                    self.shortcuts.configure(packet.get("allow"))
                elif packet.get("op") in ("shortcut-status", "x11-activate"):
                    self.shortcuts.receive(packet)
                elif packet.get("op") in ("invoke", "dismiss"):
                    if self.notifications:
                        self.notifications.receive(packet)
                elif packet.get("op") == "toast-status":
                    log("Windows notifications", packet.get("status"))
                else:
                    self.watcher.receive(packet)
            except Exception as error:
                log("request failed", type(error).__name__)
        return True

    def run(self):
        try:
            self.loop.run()
        finally:
            self.child.stdin.close()
            try:
                self.child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.child.terminate()
        return self.status


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("host")
    args = parser.parse_args()
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    raise SystemExit(Bridge(args.host).run())
