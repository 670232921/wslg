"""Freedesktop desktop notifications for the Windows session hosting this WSLg tray."""

from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
import secrets

import dbus
import dbus.service
from gi.repository import GLib

from icons import render

IFACE = "org.freedesktop.Notifications"
OBJECT = "/org/freedesktop/Notifications"
MAX_ACTIVE = 128


class BodyText(HTMLParser):
    """Flatten notification markup locally. Never dereference links or embedded images."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            self.parts.append("\n")
        if tag == "img":
            self.parts.append(dict(attrs).get("alt") or "")


def clean(text, limit):
    return "".join(c for c in str(text) if c in "\t\n" or (c >= " " and c not in "\ufffe\uffff"))[:limit]


def plain_text(text):
    parser = BodyText()
    raw = clean(text, 4096)
    try:
        parser.feed(raw)
        parser.close()
        raw = "".join(parser.parts)
    except (ValueError, AssertionError):
        pass
    return raw.strip()[:768]


def origin(bus, sender):
    try:
        daemon = bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus", introspect=False)
        pid = int(daemon.GetConnectionUnixProcessID(sender, dbus_interface="org.freedesktop.DBus",
                                                    signature="s", timeout=0.8))
        return pid, str(Path(f"/proc/{pid}/exe").resolve(strict=True))
    except (dbus.DBusException, OSError):
        return None, ""


@dataclass
class Record:
    sender: str
    exe: str
    token: str
    actions: dict
    tray_key: str
    resident: bool
    timer: int = 0


class Notifications(dbus.service.Object):
    def __init__(self, bus, watcher, send):
        self.bus, self.watcher, self.send = bus, watcher, send
        self.entries = {}
        self.next_id = 1
        super().__init__(bus, OBJECT)
        self.name = dbus.service.BusName(IFACE, bus=bus, do_not_queue=True)

    @dbus.service.method(IFACE, in_signature="", out_signature="as")
    def GetCapabilities(self):
        return ["actions", "body", "body-markup", "persistence"]

    @dbus.service.method(IFACE, in_signature="", out_signature="ssss")
    def GetServerInformation(self):
        return ("WSLg Tray", "WSLg Tray", "1.0", "1.2")

    @dbus.service.signal(IFACE, signature="us")
    def ActionInvoked(self, ident, action):
        pass

    @dbus.service.signal(IFACE, signature="uu")
    def NotificationClosed(self, ident, reason):
        pass

    def _next(self):
        while True:
            n = self.next_id
            self.next_id = n % 0xffffffff + 1
            if n not in self.entries:
                return n

    def _allowed(self, record, sender, exe):
        return record and (record.sender == sender or bool(exe and exe == record.exe))

    def _close(self, ident, reason, *, hide=True):
        current = self.entries.pop(ident, None)
        if current is None:
            return
        if current.timer:
            GLib.source_remove(current.timer)
        if hide:
            self.send(dict(op="withdraw", id=ident, key=current.token))
        self.NotificationClosed(ident, reason)

    def _expire(self, ident, token):
        current = self.entries.get(ident)
        if current and current.token == token:
            current.timer = 0
            self._close(ident, 1)
        return False

    @dbus.service.method(IFACE, in_signature="u", out_signature="", sender_keyword="sender")
    def CloseNotification(self, ident, sender=None):
        current = self.entries.get(int(ident))
        if not current:
            raise dbus.DBusException("Unknown notification", name=IFACE + ".Error.InvalidId")
        if sender != current.sender and not self._allowed(current, sender, origin(self.bus, sender)[1]):
            raise dbus.DBusException("Different application", name="org.freedesktop.DBus.Error.AccessDenied")
        self._close(int(ident), 3)

    @dbus.service.method(IFACE, in_signature="susssasa{sv}i", out_signature="u",
                         sender_keyword="sender", byte_arrays=True)
    def Notify(self, app_name, replaces_id, app_icon, summary, body, actions, hints,
               expire_timeout, sender=None):
        # Match by the bus identity or PID, never by an arbitrary notification title.
        pid, exe = origin(self.bus, sender)
        item = next((i for i in self.watcher.items.values()
                     if i.sender == sender or (pid and i.pid == pid)), None)
        if not item and exe == "/opt/bytedance/feishu/feishu":
            item = next((i for i in self.watcher.items.values() if i.app == "feishu"), None)
        ident = int(replaces_id)
        old = self.entries.get(ident)
        if self._allowed(old, sender, exe):
            if old.timer:
                GLib.source_remove(old.timer)
        else:
            ident = self._next()
            if len(self.entries) >= MAX_ACTIVE:
                self._close(next(iter(self.entries)), 4)

        # Windows sees opaque handles only. Original D-Bus action keys stay in memory here.
        buttons, callbacks = [], {}
        for raw_key, label in zip(actions[::2], actions[1::2]):
            if raw_key == "default":
                callbacks[0] = "default"
            elif raw_key and label and len(buttons) < 5:
                index = len(buttons) + 1
                callbacks[index] = str(raw_key)
                buttons.append(dict(id=index, label=clean(label, 48)))
        token = secrets.token_hex(16)
        rec = Record(str(sender), exe, token, callbacks, item.key if item else "",
                     bool(hints.get("resident", False)))
        self.entries[ident] = rec
        timeout = int(expire_timeout)
        if timeout > 0:
            rec.timer = GLib.timeout_add(timeout, self._expire, ident, token)
        app = clean(app_name or (item.app if item else "WSL"), 64)
        # Use static app artwork. Do not persist inline profile pictures or message images.
        pixels = ""
        if item and item.app == "feishu":
            app = "飞书"
            pixels = render({}, "feishu")
        elif item and item.last:
            pixels = item.last.get("pixels", "")
        elif app_icon and "/" not in app_icon and len(app_icon) < 96:
            pixels = render({"IconName": str(app_icon)}, "")
        self.send(dict(op="notify", key=token, id=ident, app=app,
                       title=clean(summary or app, 160), body=plain_text(body),
                       pixels=pixels, rows=buttons, timeout=timeout,
                       silent=bool(hints.get("suppress-sound", False)) or hints.get("urgency") == 0,
                       transient=bool(hints.get("transient", False))))
        return dbus.UInt32(ident)

    def receive(self, packet):
        ident, op = packet.get("id"), packet.get("op")
        rec = self.entries.get(ident)
        if not rec or packet.get("key") != rec.token:
            return
        if op == "dismiss":
            reason = packet.get("reason")
            self._close(ident, reason if reason in (1, 2, 4) else 4, hide=False)
        elif op == "invoke":
            choice = packet.get("action")
            if choice in rec.actions:
                self.ActionInvoked(ident, rec.actions[choice])
            elif choice == 0:
                item = self.watcher.items.get(rec.tray_key)
                if item:
                    try:
                        item.handle(dict(op="activate"))
                    except dbus.DBusException:
                        pass
            else:
                return
            if not rec.resident:
                self._close(ident, 2)
