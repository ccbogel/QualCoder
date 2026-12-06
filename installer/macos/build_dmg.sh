#!/usr/bin/env bash
# Turn PyInstaller's dist/Qualcoder.app (from upstream qualcoder.spec) into the fork's .dmg.
# Usage: installer/macos/build_dmg.sh <version>
# Renames the app and gives it the fork's bundle id, so it never replaces a normal
# QualCoder.app. The app is ad-hoc signed only (no Apple Developer ID, see README).
set -euo pipefail
cd "$(dirname "$0")/../.."
source installer/identity.env
VERSION="${1:?version}"
ARCH="$(uname -m)"
SRC="dist/Qualcoder.app"
APP="dist/${APP_NAME}.app"

rm -rf "$APP" dist/dmg
cp -a "$SRC" "$APP"
PLIST="$APP/Contents/Info.plist"
plutil -replace CFBundleIdentifier -string "$BUNDLE_ID" "$PLIST"
plutil -replace CFBundleName -string "$APP_DISPLAY_NAME" "$PLIST"
plutil -replace CFBundleDisplayName -string "$APP_DISPLAY_NAME" "$PLIST"
plutil -replace CFBundleShortVersionString -string "$VERSION" "$PLIST"
# Changing Info.plist breaks PyInstaller's ad-hoc signature; Apple Silicon needs one to run
codesign --force --deep --sign - "$APP"

mkdir -p dist/dmg
cp -a "$APP" dist/dmg/
cp installer/README-installers.md "dist/dmg/READ ME FIRST.md"
ln -s /Applications dist/dmg/Applications
DMG="dist/${APP_NAME}-${VERSION}-macos-${ARCH}.dmg"
rm -f "$DMG"
hdiutil create -volname "$APP_DISPLAY_NAME" -srcfolder dist/dmg -ov -format UDZO "$DMG"
echo "$DMG"
