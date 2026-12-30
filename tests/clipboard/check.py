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


def clip_command(sample=None):
    workspace = Path(os.environ["WORKSPACE"])
    return [
        os.environ.get("BWRAP", "bwrap"), "--unshare-all", "--die-with-parent",
        "--ro-bind", workspace / "runtime", "/", "--dev", "/dev", "--proc", "/proc",
        "--tmpfs", "/tmp", "--share-net",
        "--ro-bind", os.environ["XAUTHORITY"], "/tmp/authority",
        "--ro-bind", workspace / "cliptest", "/tmp/cliptest",
        *(["--ro-bind", sample, "/tmp/source"] if sample else []), "--clearenv",
        "--setenv", "PATH", "/usr/bin:/usr/sbin", "--setenv", "DISPLAY", os.environ["DISPLAY"],
        "--setenv", "XAUTHORITY", "/tmp/authority", "--setenv", "HOME", "/tmp",
        "--chdir", "/tmp", "--", "/tmp/cliptest",
    ]


@contextmanager
def offer(data, mime="image/bmp"):
    with tempfile.TemporaryDirectory() as temp:
        sample = Path(temp, "source")
        sample.write_bytes(data)
        cmd = clip_command(sample) + ["/tmp/source", mime]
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


def export_selection(data, target="image/png", mime="image/bmp"):
    """Keep the source alive across both TARGETS and the data request."""
    with sp.Popen(["xclip", "-quiet", "-i", "-selection", "clipboard", "-target", target],
                  stdin=sp.PIPE, stdout=sp.DEVNULL, stderr=sp.DEVNULL) as owner:
        try:
            owner.stdin.write(data)
            owner.stdin.close()
            for _ in range(100):
                try:
                    if target.encode() in read_selection().splitlines():
                        break
                except sp.CalledProcessError:
                    pass  # Owner has not yet claimed the selection.
                time.sleep(0.01)
            else:
                raise RuntimeError("X11 owner did not advertise the requested target")
            return sp.check_output(clip_command() + ["--export", mime], timeout=18)
        finally:
            owner.terminate()
            owner.wait(timeout=4)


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

    def test_export_png_as_dib(self):
        for image in (noise(17, 13), noise(1032, 1844),
                      Image.new("RGB", (3840, 2160), (131, 202, 249))):
            with self.subTest(size=image.size):
                raw = export_selection(encode(image, "PNG"))
                self.assertEqual(raw[:2], b"BM")
                # RDP strips the 14-byte BITMAPFILEHEADER before sending CF_DIB.
                with Image.open(io.BytesIO(raw[14:]), formats=["DIB"]) as dib:
                    self.assertEqual(dib.size, image.size)
                    self.assertTrue(dib.convert("RGB").tobytes() == image.tobytes())

    def test_export_alpha(self):
        image = Image.new("RGBA", (13, 7), (0, 4, 9, 0))
        image.putpixel((2, 6), (11, 222, 37, 255))
        raw = export_selection(encode(image, "PNG"))
        with Image.open(io.BytesIO(raw)) as bmp:
            self.assertEqual(bmp.getpixel((0, 0)), (255, 255, 255))
            self.assertEqual(bmp.getpixel((2, 6)), (11, 222, 37))

    def test_export_invalid(self):
        valid = encode(noise(17, 13), "PNG")
        for bad in (b"not PNG", valid[:32],
                    encode(Image.new("RGB", (32769, 1)), "PNG")):
            self.assertEqual(export_selection(bad), b"")

    def test_export_text(self):
        data = "UTF-8 文本".encode("utf-8")
        self.assertEqual(export_selection(data, "UTF8_STRING", "text/plain;charset=utf-8"), data)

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
