#!/usr/bin/env bash
# Turn PyInstaller's dist/QualCoder folder (from upstream qualcoder.spec) into an AppImage.
# Usage: installer/linux/build_appimage.sh <version>
# An AppImage installs nothing system-wide, so it cannot clash with a QualCoder .deb.
set -euo pipefail
cd "$(dirname "$0")/../.."
source installer/identity.env
VERSION="${1:?version}"
ARCH="$(uname -m)"
APPDIR="dist/AppDir"

rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin"
cp -a dist/QualCoder/. "$APPDIR/usr/bin/"
cp qualcoder.png "$APPDIR/${APP_NAME}.png"
cat > "$APPDIR/${APP_NAME}.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=${APP_DISPLAY_NAME}
Comment=Qualitative data analysis with a relation level (fork of QualCoder)
Exec=QualCoder
Icon=${APP_NAME}
Categories=Education;Science;
Terminal=false
DESKTOP
cat > "$APPDIR/AppRun" <<'APPRUN'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/QualCoder" "$@"
APPRUN
chmod +x "$APPDIR/AppRun"

TOOL="${RUNNER_TEMP:-/tmp}/appimagetool-${ARCH}.AppImage"  # not in dist/, which holds the result
if [ ! -x "$TOOL" ]; then
  curl -fsSL -o "$TOOL" "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-${ARCH}.AppImage"
  chmod +x "$TOOL"
fi
OUT="dist/${APP_NAME}-${VERSION}-linux-${ARCH}.AppImage"
ARCH="$ARCH" "$TOOL" --appimage-extract-and-run "$APPDIR" "$OUT"
echo "$OUT"
