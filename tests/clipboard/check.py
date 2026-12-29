"""Exercise the X11 selection bridge with synthetic data inside Xvfb."""

from contextlib import contextmanager
import io
import os
from pathlib import Path
import random
import signal
import struct
import subprocess as sp
import sys
import tempfile
import time
import unittest

from PIL import Image


def encode(image, fmt="BMP"):
    stream = io.BytesIO()
    image.save(stream, fmt)
    return stream.getvalue()


def noise(width, height):
    data = random.Random(181).randbytes(width * height * 3)
    return Image.frombytes("RGB", (width, height), data)


def read_selection(target="TARGETS", *, expect_failure=False):
    result = sp.run(["xclip", "-o", "-selection", "clipboard", "-target", target],
                    capture_output=True, timeout=10, check=not expect_failure)
    if expect_failure and result.stdout:
        raise AssertionError("Malformed BMP was accepted")
    return result.stdout


@contextmanager
def offer(data, mime="image/bmp"):
    workspace = Path(os.environ["WORKSPACE"])
    with tempfile.TemporaryDirectory() as temp:
        sample = Path(temp, "source")
        sample.write_bytes(data)
        cmd = [
            os.environ.get("BWRAP", "bwrap"), "--unshare-all", "--die-with-parent",
            "--ro-bind", workspace / "runtime", "/", "--dev", "/dev", "--proc", "/proc",
            "--tmpfs", "/tmp", "--share-net",
            "--ro-bind", os.environ["XAUTHORITY"], "/tmp/authority",
            "--ro-bind", workspace / "cliptest", "/tmp/cliptest",
            "--ro-bind", sample, "/tmp/source", "--clearenv",
            "--setenv", "PATH", "/usr/bin:/usr/sbin", "--setenv", "DISPLAY", os.environ["DISPLAY"],
            "--setenv", "XAUTHORITY", "/tmp/authority", "--setenv", "HOME", "/tmp",
            "--chdir", "/tmp", "--", "/tmp/cliptest", "/tmp/source", mime,
        ]
        with sp.Popen(cmd, stdout=sp.PIPE) as server:
            try:
                if server.stdout.readline().strip() != b"ready":
                    raise RuntimeError("Selection server failed to start")
                yield
            finally:
                server.terminate()
                try:
                    server.wait(timeout=4)
                except sp.TimeoutExpired:
                    server.kill()


def xdotool(*args):
    env = os.environ.copy()
    if env.get("XDOTOOL_LIBDIR"):
        env["LD_LIBRARY_PATH"] = env["XDOTOOL_LIBDIR"]
    return sp.run([env.get("XDOTOOL", "xdotool"), *args], capture_output=True,
                  timeout=4, env=env, text=True).stdout.strip()


class ClipboardTests(unittest.TestCase):
    def check_image(self, image, data, mime="image/bmp", gtk=False):
        with offer(data, mime):
            targets = read_selection().splitlines()
            self.assertIn(b"image/png", targets)
            self.assertNotIn(b"UTF8_STRING", targets)
            if mime == "image/bmp":
                self.assertIn(b"image/bmp", targets)
                self.assertTrue(read_selection("image/bmp") == data)
            for _ in range(2):
                response = read_selection("image/png")
                with Image.open(io.BytesIO(response)) as decoded:
                    self.assertEqual(decoded.format, "PNG")
                    self.assertEqual(decoded.size, image.size)
                    self.assertTrue(decoded.convert("RGB").tobytes() == image.tobytes())
            if gtk:
                code = """
import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk
image = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_image()
print(image.get_width(), image.get_height())
"""
                size = sp.check_output([sys.executable, "-c", code], text=True, timeout=10)
                self.assertEqual(size.strip(), "%d %d" % image.size)

    def test_text(self):
        data = "普通文本 mixed".encode("utf-8")
        with offer(data, "text/plain;charset=utf-8"):
            self.assertNotIn(b"image/png", read_selection())
            self.assertEqual(read_selection("UTF8_STRING"), data)

    def test_png_and_bmp(self):
        image = noise(17, 13)
        raw = encode(image)
        self.check_image(image, raw, gtk=True)
        self.check_image(image, encode(image, "PNG"), "image/png")
        self.check_image(image, encode(image.convert("RGBA")))
        # Negative height indicates top-down rows, padded to a multiple of four.
        stride = (image.width * 3 + 3) & ~3
        rows = [raw[k:k + stride] for k in range(54, len(raw), stride)]
        header = raw[:22] + struct.pack("<i", -image.height) + raw[26:54]
        self.check_image(image, header + b"".join(reversed(rows)))

    def test_invalid_bmp(self):
        raw = encode(noise(17, 13))
        for bad in (raw[:20], raw[:-20], raw[:18] + b"\xff" * 8 + raw[26:]):
            with offer(bad):
                read_selection("image/png", expect_failure=True)

    def test_incr_and_4k(self):
        for image in (noise(1920, 1080), Image.new("RGB", (3840, 2160), (131, 202, 249))):
            self.check_image(image, encode(image), gtk=True)

    @unittest.skipUnless(os.environ.get("CHROME"), "set CHROME to run Chromium paste")
    def test_browser_paste(self):
        with tempfile.TemporaryDirectory() as temp, offer(encode(noise(1600, 900))):
            page = Path(temp, "index.html")
            page.write_text("""<!doctype html><title>ReadyClipCheck</title>
<textarea autofocus></textarea>
<script>
document.onpaste = async event => {
  event.preventDefault();
  const file = event.clipboardData.files[0];
  if (!file) { document.title = 'ClipResultMissing'; return; }
  const image = await createImageBitmap(file);
  document.title = 'ClipResult' + image.width + 'x' + image.height;
};
</script>""", encoding="utf-8")
            args = [os.environ["CHROME"], "--user-data-dir=" + temp + "/profile",
                    "--no-first-run", "--no-default-browser-check", "--disable-background-networking",
                    "--disable-sync", "--disable-gpu", "--ozone-platform=x11", "--app=" + page.as_uri()]
            with sp.Popen(args, env=dict(os.environ, HOME=temp), stdout=sp.DEVNULL,
                          stderr=sp.DEVNULL, start_new_session=True) as browser:
                try:
                    for _ in range(80):
                        windows = xdotool("search", "--onlyvisible", "--name", "ReadyClipCheck")
                        if windows or browser.poll() is not None:
                            break
                        time.sleep(0.15)
                    self.assertTrue(windows, "Test page not ready")
                    window = windows.splitlines()[0]
                    xdotool("windowfocus", window)
                    time.sleep(0.3)
                    xdotool("key", "ctrl+v")
                    for _ in range(60):
                        title = xdotool("getwindowname", window)
                        if "ClipResult" in title:
                            break
                        time.sleep(0.1)
                    self.assertIn("ClipResult1600x900", title)
                    xdotool("key", "ctrl+w")
                    try:
                        browser.wait(timeout=4)
                    except sp.TimeoutExpired:
                        pass
                finally:
                    if browser.poll() is None:
                        os.killpg(browser.pid, signal.SIGTERM)
                        try:
                            browser.wait(timeout=4)
                        except sp.TimeoutExpired:
                            os.killpg(browser.pid, signal.SIGKILL)


if __name__ == "__main__":
    display = os.environ.get("DISPLAY", "")
    if not display.startswith(":") or not display[1:].isdigit() or int(display[1:]) < 99:
        raise SystemExit("Use run.sh with a private Xvfb display")
    unittest.main(verbosity=2)
