"""Render SNI icon pixmaps or installed Linux icons to a fixed Windows BGRA bitmap."""

import base64
from pathlib import Path

from PIL import Image, ImageDraw

SIDE = 32


def from_pixmaps(entries):
    valid = [(int(w), int(h), pixels) for w, h, pixels in entries
             if 0 < w <= 1024 and 0 < h <= 1024 and len(pixels) == w * h * 4]
    if valid:
        w, h, pixels = min(valid, key=lambda p: (p[0] < SIDE, abs(p[0] - SIDE)))
        return Image.frombytes("RGBA", (w, h), bytes(pixels), "raw", "ARGB")


def load_file(path):
    try:
        if not path.is_file() or path.stat().st_size > 4 * 1024 * 1024:
            return None
        with Image.open(path, formats=["PNG", "ICO", "XPM"]) as image:
            if max(image.size) <= 2048:
                return image.convert("RGBA")
    except (ValueError, OSError, Image.DecompressionBombError):
        return None


def named_image(name, theme=""):
    if not name:
        return None
    if Path(name).is_absolute():
        return load_file(Path(name))
    if "/" in name or name.startswith("."):
        return None
    if theme and Path(theme).is_absolute():
        image = load_file(Path(theme) / (name + ".png"))
        if image:
            return image
    for size in (32, 48, 64, 24, 128, 16):
        for kind in ("apps", "status"):
            image = load_file(Path(f"/usr/share/icons/hicolor/{size}x{size}/{kind}/{name}.png"))
            if image:
                return image
    return load_file(Path("/usr/share/pixmaps") / (name + ".png"))


def render(props, app):
    image = None
    if props.get("Status") == "NeedsAttention":
        image = from_pixmaps(props.get("AttentionIconPixmap", []))
        if image is None:
            image = named_image(str(props.get("AttentionIconName", "")),
                                str(props.get("IconThemePath", "")))
    if image is None:
        image = from_pixmaps(props.get("IconPixmap", []))
    if image is None:
        image = named_image(str(props.get("IconName", "")), str(props.get("IconThemePath", "")))
    if image is None:
        image = named_image({"feishu": "bytedance-feishu", "fcitx": "fcitx"}.get(app, app))
    if image is None:
        image = Image.new("RGBA", (SIDE, SIDE))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((1, 1, 30, 30), radius=6, fill="#1b567a")
        draw.line([(8, 10), (14, 16), (8, 22)], fill="white", width=3)
        draw.line((16, 22, 24, 22), fill="white", width=3)
    canvas = Image.new("RGBA", (SIDE, SIDE))
    ratio = SIDE / max(image.size)
    image = image.resize(tuple(max(1, round(i * ratio)) for i in image.size), getattr(Image, "Resampling", Image).LANCZOS)
    canvas.alpha_composite(image, ((SIDE - image.width) // 2, (SIDE - image.height) // 2))
    return base64.b64encode(canvas.tobytes("raw", "BGRA")).decode("ascii")
