#!/usr/bin/env bash
# Build the Linux .deb and AppImage locally (Ubuntu/Debian).
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv buildenv
./buildenv/bin/pip install -q -r requirements.txt pyinstaller
./buildenv/bin/pyinstaller --noconfirm packaging/skywave.spec
QT_QPA_PLATFORM=offscreen dist/skywave/skywave --selftest
bash packaging/linux/build_deb.sh
bash packaging/linux/build_appimage.sh
ls -la dist/deb/*.deb dist/*.AppImage
