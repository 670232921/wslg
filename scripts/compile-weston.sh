#!/bin/bash
set -euo pipefail
cd /work/clip
meson setup --prefix=/usr --libdir=lib clipbuild \
        --buildtype=debugoptimized \
        -Dbackend-default=rdp \
        -Dbackend-drm=false \
        -Dbackend-drm-screencast-vaapi=false \
        -Dbackend-headless=false \
        -Dbackend-wayland=false \
        -Dbackend-x11=false \
        -Dbackend-fbdev=false \
        -Dcolor-management-colord=false \
        -Dscreenshare=false \
        -Dsystemd=false \
        -Dwslgd=true \
        -Dremoting=false \
        -Dpipewire=false \
        -Dshell-fullscreen=false \
        -Dcolor-management-lcms=false \
        -Dshell-ivi=false \
        -Dshell-kiosk=false \
        -Ddemo-clients=false \
        -Dsimple-clients=[] \
        -Dtools=[] \
        -Dresize-pool=false \
        -Dwcap-decode=false \
        -Dtest-junit-xml=false
ninja -C clipbuild -j8
meson test -C clipbuild --print-errorlogs config-parser timespec zuc rdp-rail-unmap rdp-teardown
DESTDIR=/work/stage meson install --no-rebuild -C clipbuild --strip

# Compile the X11 selection harness with the same objects as xwayland.so.
cd clipbuild
gcc -D_GNU_SOURCE -D_FILE_OFFSET_BITS=64 -I. -I.. -Iinclude -I../include \
    -o /work/cliptest /work/harness.c xwayland/xwayland.so.p/{image-selection,image-export,selection}.c.o \
    $(pkg-config --cflags --libs libweston-9 wayland-server xcb xcb-xfixes cairo-xcb libpng) \
    -pthread
