#!/usr/bin/env bash
# Build a .deb from the PyInstaller output in dist/skywave.  Run from the repo root:
#   pyinstaller --noconfirm packaging/skywave.spec && bash packaging/linux/build_deb.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
VERSION=$(python3 -c "import sys; sys.path.insert(0,'.'); from skywave.version import __version__; print(__version__)")
ARCH=$(dpkg --print-architecture)
DEB_REVISION=${DEB_REVISION:-1}
DEBVER=${VERSION}-${DEB_REVISION}
PKG=dist/deb/skywave-sdr_${DEBVER}_${ARCH}
rm -rf "$PKG"
mkdir -p "$PKG/DEBIAN" "$PKG/opt/skywave-sdr" "$PKG/usr/bin" "$PKG/usr/share/applications" \
         "$PKG/usr/share/icons/hicolor/256x256/apps" "$PKG/usr/share/icons/hicolor/512x512/apps" \
         "$PKG/usr/lib/udev/rules.d" "$PKG/etc/modprobe.d" "$PKG/usr/share/doc/skywave-sdr"
cp -a dist/skywave/. "$PKG/opt/skywave-sdr/"
ln -s /opt/skywave-sdr/skywave "$PKG/usr/bin/skywave"
ID=io.github.immortalvenm.skywave
cp packaging/linux/$ID.desktop "$PKG/usr/share/applications/"
mkdir -p "$PKG/usr/share/metainfo"
cp packaging/linux/$ID.appdata.xml "$PKG/usr/share/metainfo/"
cp skywave/resources/skywave-256.png "$PKG/usr/share/icons/hicolor/256x256/apps/skywave.png"
cp skywave/resources/skywave.png "$PKG/usr/share/icons/hicolor/512x512/apps/skywave.png"
cp packaging/linux/60-skywave-rtl-sdr.rules "$PKG/usr/lib/udev/rules.d/"
cp packaging/linux/skywave-blacklist-rtl.conf "$PKG/etc/modprobe.d/"
cp README.md "$PKG/usr/share/doc/skywave-sdr/"
SIZE=$(du -sk "$PKG" | cut -f1)
cat > "$PKG/DEBIAN/control" <<CTL
Package: skywave-sdr
Version: ${DEBVER}
Section: hamradio
Priority: optional
Architecture: ${ARCH}
Installed-Size: ${SIZE}
Depends: libportaudio2, libxcb-cursor0, libegl1, libxkbcommon-x11-0
Recommends: rtl-sdr
Maintainer: Skywave SDR <noreply@example.com>
Description: RTL-SDR receiver
 Spectrum/waterfall receiver for RTL-SDR dongles with multiple VFOs, a parallel
 scanner, FM stereo + RDS, APRS packet decoding, noise reduction, recording
 scheduler, time-shift, rigctl server and UDP audio streaming.
CTL
echo "/etc/modprobe.d/skywave-blacklist-rtl.conf" > "$PKG/DEBIAN/conffiles"
cat > "$PKG/DEBIAN/postinst" <<'POST'
#!/bin/sh
set -e
if command -v udevadm >/dev/null 2>&1; then udevadm control --reload-rules || true; udevadm trigger || true; fi
modprobe -r dvb_usb_rtl28xxu 2>/dev/null || true
if command -v update-desktop-database >/dev/null 2>&1; then update-desktop-database -q || true; fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then gtk-update-icon-cache -q /usr/share/icons/hicolor || true; fi
exit 0
POST
chmod 755 "$PKG/DEBIAN/postinst"
dpkg-deb --build --root-owner-group "$PKG"
echo "Built $PKG.deb"
