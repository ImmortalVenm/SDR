#!/usr/bin/env bash
# Build an AppImage from dist/skywave.  Needs appimagetool (downloaded if missing).
set -euo pipefail
cd "$(dirname "$0")/../.."
VERSION=$(python3 -c "import sys; sys.path.insert(0,'.'); from skywave.version import __version__; print(__version__)")
APPDIR=dist/AppDir
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/lib/skywave"
cp -a dist/skywave/. "$APPDIR/usr/lib/skywave/"
cp packaging/linux/skywave.desktop "$APPDIR/"
mkdir -p "$APPDIR/usr/share/metainfo"
cp packaging/linux/skywave.appdata.xml "$APPDIR/usr/share/metainfo/skywave.appdata.xml"
cp skywave/resources/skywave-256.png "$APPDIR/skywave.png"
cat > "$APPDIR/AppRun" <<'RUN'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/lib/skywave/skywave" "$@"
RUN
chmod +x "$APPDIR/AppRun"
TOOL=${APPIMAGETOOL:-}
if [ -z "$TOOL" ]; then
  TOOL=dist/appimagetool
  if [ ! -x "$TOOL" ]; then
    curl -fsSL -o "$TOOL" "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"
    chmod +x "$TOOL"
  fi
fi
ARCH=x86_64 "$TOOL" --appimage-extract-and-run "$APPDIR" "dist/SkywaveSDR-${VERSION}-x86_64.AppImage"
echo "Built dist/SkywaveSDR-${VERSION}-x86_64.AppImage"
