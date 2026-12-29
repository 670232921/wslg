"""Match the Windows allowlist to live X11 root grabs, independently of SNI."""

from pathlib import Path
import subprocess
import time

from gi.repository import GLib


HELPER = Path(__file__).with_name("x11-shortcuts")


class Shortcuts:
    def __init__(self, send, helper=HELPER):
        self.send = send
        self.helper = helper
        self.allowed = ()
        self.active = ()
        self.timer = None
        self.retry = 0
        self.unavailable = False

    def configure(self, names):
        if self.timer is not None:
            GLib.source_remove(self.timer)
            self.timer = None
        self.allowed = tuple(dict.fromkeys(
            name for name in names if isinstance(name, str) and 0 < len(name) <= 32
        )) if isinstance(names, list) and len(names) <= 32 else ()
        self.refresh()
        if self.allowed:
            self.timer = GLib.timeout_add(1500, self.refresh)

    def run(self, action, *names):
        try:
            proc = subprocess.run([self.helper, action, *names], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  timeout=0.75, check=False)
            if proc.returncode in (0, 1):
                self.unavailable = False
                if proc.returncode == 0:
                    return proc.stdout.decode("ascii").splitlines()
                return None
        except (OSError, subprocess.TimeoutExpired, ValueError):
            pass
        if not self.unavailable:
            print("X11 shortcut helper unavailable", flush=True)
            self.unavailable = True
        return None

    def refresh(self):
        found = self.run("probe", *self.allowed) if self.allowed else []
        active = tuple(name for name in self.allowed if found and name in found)
        if active != self.active or (self.retry and time.monotonic() >= self.retry):
            self.active = active
            self.retry = 0
            self.send(dict(op="x11-grabs", key="x11", shortcuts=list(active)))
        return True

    def receive(self, packet):
        name = packet.get("shortcut")
        if packet.get("op") == "shortcut-status":
            if packet.get("status") == "unavailable":
                self.retry = time.monotonic() + 30
            print("Windows shortcut", packet.get("status"), name, packet.get("error", ""), flush=True)
        elif name in self.active:
            if self.run("activate", name) is None:
                self.refresh()
            else:
                self.send(dict(op="x11-dispatched", key=name, id=packet.get("id", 0)))
