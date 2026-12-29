"""Overlay four Weston components onto a copy of the WSLg 1.0.79 x64 VHD."""

import hashlib
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import uuid

BASE_SHA256 = "e6081d2baac5f819789fc85111635e658d73f8a9908af06b19b8de8f90791bcc"
LIBRARIES = (
    "usr/lib/libweston-9/xwayland.so",
    "usr/lib/libweston-9/rdp-backend.so",
    "usr/lib/weston/rdprail-shell.so",
    "usr/lib/libweston-desktop-9.so.0.0.0",
)
IMAGE = Path("system.vhd")


def readback(name):
    return subprocess.check_output(["debugfs", "-R", f"cat /{name}", IMAGE])


def replace(name, mode):
    source = Path("stage") / name
    data = source.read_bytes()
    if not data:
        raise ValueError(f"Empty file: {source}")
    commands = (
        f"rm /{name}\nwrite {source} /{name}\nsif /{name} mode {mode}\n"
        f"sif /{name} uid 0\nsif /{name} gid 0\n"
    )
    subprocess.run(["debugfs", "-w", "-f", "-", IMAGE], input=commands.encode(),
                   stdout=subprocess.DEVNULL, check=True)
    if readback(name) != data:
        raise ValueError(f"VHD verification failed for {name}")
    print(hashlib.sha256(data).hexdigest(), name)


def main(base, commit):
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("Expected a full Weston commit ID")
    # Copy into a new file. The base image is never opened for writing.
    digest = hashlib.sha256()
    with base.open("rb") as src, IMAGE.open("xb") as dst:
        for block in iter(lambda: src.read(4 * 1024 * 1024), b""):
            digest.update(block)
            dst.write(block)
    if digest.hexdigest() != BASE_SHA256:
        raise ValueError("Expected the original WSLg 1.0.79 x64 VHD")
    with IMAGE.open("r+b") as disk:
        disk.seek(-512, 2)
        size = disk.tell()
        footer = bytearray(disk.read())
        if footer[:8] != b"conectix" or struct.unpack_from(">Q", footer, 48)[0] != size:
            raise ValueError("Unexpected fixed VHD footer")
        disk.truncate(size)

    check = subprocess.run(["e2fsck", "-fy", IMAGE])
    if check.returncode not in (0, 1):
        check.check_returncode()
    subprocess.run(["resize2fs", IMAGE, "192512"], check=True)
    version = "etc/versions.txt"
    text = readback(version).decode("utf-8")
    text, count = re.subn(r"(?m)^weston:[ \t]+[0-9a-f]{40}$", f"weston:          {commit}", text)
    if count != 1:
        raise ValueError("Missing or ambiguous Weston version")
    target = Path("stage") / version
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text + "\nCustom Weston build: PR #181 + X11 image clipboard\n",
                      encoding="utf-8")
    for name in LIBRARIES:
        replace(name, "0100755")
    replace(version, "0100644")
    subprocess.run(["e2fsck", "-fn", IMAGE], check=True)

    size = IMAGE.stat().st_size
    struct.pack_into(">QQ", footer, 40, size, size)
    footer[68:84] = uuid.uuid4().bytes
    struct.pack_into(">I", footer, 64, 0)
    struct.pack_into(">I", footer, 64, 0xffffffff - sum(footer))
    with IMAGE.open("ab") as disk:
        disk.write(footer)


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
