"""Run with xvfb-run -a. Never test a grab on the user's desktop."""

import ctypes as c
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import install
sys.path.insert(0, str(Path(install.__file__).parent / "linux"))
from shortcuts import Shortcuts


class ShortcutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        display = os.environ["DISPLAY"]
        pid = Path("/tmp/.X" + display[1:].split(".")[0] + "-lock").read_text(encoding="ascii").strip()
        if not pid.isdecimal() or Path(f"/proc/{pid}/exe").resolve().name != "Xvfb":
            raise RuntimeError("Use xvfb-run -a to isolate these tests")
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = Path(tmp.name) / "x11-shortcuts"
        install.build_helper(cls.exe)

    def setUp(self):
        self.x = c.CDLL("libX11.so.6")
        self.x.XOpenDisplay.restype = c.c_void_p
        self.d = c.c_void_p(self.x.XOpenDisplay(None))
        self.assertTrue(self.d)
        self.addCleanup(self.x.XCloseDisplay, self.d)
        self.root = self.x.XDefaultRootWindow(self.d)
        self.code = self.x.XKeysymToKeycode(self.d, ord("j")) & 255
        self.events = []
        self.keys = Shortcuts(self.events.append, self.exe)
        self.addCleanup(self.keys.configure, [])

    def grab(self, code, mask):
        self.x.XGrabKey(self.d, code, mask, self.root, 0, 1, 1)
        self.x.XSync(self.d, 0)

    def test_registration_and_activation(self):
        self.grab(self.code, 4)
        self.grab(self.code, 8)  # Not allowed
        self.x.XSetInputFocus(self.d, 0, 0, 0)
        self.x.XSync(self.d, 0)
        self.keys.configure(["Ctrl+J", "Ctrl+Shift+J"])
        self.assertEqual(self.events, [dict(op="x11-grabs", key="x11", shortcuts=["Ctrl+J"])])
        self.keys.receive(dict(op="x11-activate", shortcut="Alt+J"))
        self.assertEqual(self.x.XPending(self.d), 0)
        self.keys.receive(dict(op="x11-activate", shortcut="Ctrl+J", id=17))
        self.assertEqual(self.events[-1], dict(op="x11-dispatched", key="Ctrl+J", id=17))
        self.x.XSync(self.d, 0)
        class Event(c.Structure):
            _fields_ = [("kind", c.c_int), ("serial", c.c_ulong), ("sent", c.c_int),
                        ("display", c.c_void_p), ("window", c.c_ulong), ("root", c.c_ulong),
                        ("sub", c.c_ulong), ("time", c.c_ulong), ("coords", c.c_int * 4),
                        ("state", c.c_uint), ("keycode", c.c_uint), ("rest", c.c_long * 24)]
        events = []
        while self.x.XPending(self.d):
            e = Event()
            self.x.XNextEvent(self.d, c.byref(e))
            if e.kind in (2, 3):
                events.append((e.kind, e.keycode, e.state))
        self.assertEqual(events, [(2, self.code, 4), (3, self.code, 4)])
        focus = c.c_ulong()
        self.x.XGetInputFocus(self.d, c.byref(focus), c.byref(c.c_int()))
        self.assertEqual(focus.value, 0)

    def test_changes_and_stale_activation(self):
        self.keys.configure(["Ctrl+Shift+J", "Alt+J"])
        self.assertEqual(self.events, [])
        self.grab(self.code, 5)
        self.keys.refresh()
        self.assertEqual(self.events[-1]["shortcuts"], ["Ctrl+Shift+J"])
        self.grab(self.code, 8)
        self.keys.refresh()
        self.assertEqual(self.events[-1]["shortcuts"], ["Ctrl+Shift+J", "Alt+J"])
        self.x.XUngrabKey(self.d, self.code, 5, self.root)
        self.x.XSync(self.d, 0)
        self.keys.receive(dict(op="x11-activate", shortcut="Ctrl+Shift+J"))
        self.assertEqual(self.events[-1]["shortcuts"], ["Alt+J"])
        self.x.XUngrabKey(self.d, self.code, 8, self.root)
        self.x.XSync(self.d, 0)
        self.keys.refresh()
        self.assertEqual(self.events[-1]["shortcuts"], [])

    def test_empty_policy_and_invalid_keys(self):
        self.grab(self.code, 4)
        self.keys.configure([])
        self.assertEqual(self.events, [])
        self.assertIsNone(self.keys.timer)
        for name in ("J", "Ctrl+*", "F12", "Ctrl+F0", "Ctrl+F25", "Ctrl+Alt+"):
            self.assertIsNone(self.keys.run("activate", name))

    def test_active_grab_blocks_delivery(self):
        self.grab(self.code, 4)
        self.assertEqual(self.x.XGrabKeyboard(self.d, self.root, 0, 1, 1, 0), 0)
        self.assertIsNone(self.keys.run("activate", "Ctrl+J"))
        self.assertEqual(self.x.XPending(self.d), 0)


if __name__ == "__main__":
    unittest.main()
