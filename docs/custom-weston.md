# Weston changes for WSLg 1.0.79 x64

The `custom/stable` branch pins [vendor/weston](../vendor/weston) as a Git submodule.
The upstream WSLg build files remain available. This branch also provides a
smaller rebuild for an existing 1.0.79 installation.

| Weston branch | Purpose |
| --- | --- |
| `working` | Microsoft's integration branch |
| `custom/stable` | Includes [PR #181](https://github.com/microsoft/weston-mirror/pull/181) for prompt window hiding and adds PNG and BMP clipboard targets |

Clipboard images travel in both directions. Windows 24-bit and 32-bit BMP
offers are available to X11 applications as PNG. For the reverse direction,
an X11 image/png offer is advertised to RDP as image/bmp. When Windows asks
for the image, a worker converts it to padded, bottom-up 24-bit BGR on a
white background. The RDP backend removes the file header to send CF_DIB.
Transparent pixels are flattened. X11 file URIs are not forwarded.

The export path supports direct and incremental transfers. It allows one
pending image request, limits each buffer to 128 MiB and expires a stalled
transfer after 15 seconds.

## Check out the source

Set WSLG_REPO to the clone URL of your WSLg fork. The relative submodule URL expects a sibling weston-mirror repository under the same owner.

```bash
git clone --branch custom/stable --recurse-submodules "$WSLG_REPO" wslg
cd wslg
git submodule status
git -C vendor/weston log -3 --oneline
```

After pulling updates, run `git submodule update --init` to select the exact
Weston commit recorded by the parent. For development, create a feature branch
inside `vendor/weston`. Push the Weston commit first, then stage `vendor/weston`
and commit the new pin in the parent repo. Keep build products under `out/`.

## Build a test image

The overlay build targets the **original fixed-size WSLg 1.0.79 x64 system.vhd**
with SHA-256 `e6081d2baac5f819789fc85111635e658d73f8a9908af06b19b8de8f90791bcc`.
Use an unmodified copy as the input. The script creates a new output and does
not change the active image or restart WSL.

Prerequisites on Linux include Bash, Git, Python 3.9+ available as `python`,
e2fsprogs, bubblewrap with user namespaces, tar and a Linux filesystem with
at least 2 GiB free. Set `BWRAP` if the binary is outside PATH.

Supply an **existing unpacked Azure Linux 3.0 x64 build root** with Meson,
Ninja, GCC, the WSLg development packages, libpng, FreeRDP 2, rdpapplist
and libweston-9 headers, libraries and pkg-config metadata. The runtime VHD
alone does not provide that SDK. For a full Docker build, follow
[the upstream instructions](../CONTRIBUTING.md) and keep the pinned Weston
checkout in place when fetching the other vendor projects.

```bash
scripts/build-custom.sh "$SDK_ROOT" "$BASE_VHD"
```

The script archives the pinned Weston source, compiles it in a read-only SDK
with an isolated workspace, runs five Meson test suites and replaces four
shared libraries in the copy. It reads each file back, checks the filesystem,
updates the fixed VHD footer, checks dynamic linking and reruns the suites
inside the extracted runtime. Use the printed workspace path as `WORK` below.
A successful build contains `system.vhd` and `SHA256SUMS`. Each image has
its own UUID. Compare the library hashes and test results across builds.

## Test the clipboard

The test uses Xvfb, xauth, xclip, Pillow and PyGObject with GTK 3. All test
images are synthetic. Xvfb isolates the selection from the desktop. The optional
browser case requires a local Chromium-based browser and xdotool.

```bash
tests/clipboard/run.sh "$WORK"
CHROME=/opt/google/chrome/chrome tests/clipboard/run.sh "$WORK"
```

The harness links the selection objects compiled for the image. It covers
UTF-8 text, BMP and PNG, padded and top-down rows, malformed data, repeated
reads, large transfers and GTK paste. The reverse tests exercise X11 TARGETS discovery, the Weston seat offer,
direct and incremental PNG reads, DIB decoding, alpha compositing, malformed
input and UTF-8 text. The optional test checks Ctrl+V on a
temporary local page with a separate browser profile. These tests do not
exercise a live Windows RDP connection.

## Measure a running instance

From Windows PowerShell in the repository, run the following against a
distribution with `python` and GTK 3 bindings installed.

```powershell
.\tests\window-delay\Measure-X11Close.ps1 -Distribution Ubuntu
```

A temporary X11 window hides after approximately two seconds. The script
estimates the delay between Linux hiding it and Windows reporting it hidden.
The measurement includes clock skew, scheduling and polling latency.
