#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd)"

build_dir="${ROOT}/build/AppImage"
AppDir="${build_dir}/AppDir"

OG_DESKTOP_PATH="${ROOT}/dev/qualcoder-appimage/org.qualcoder.QualCoder.desktop"
OG_XML="${ROOT}/dev/qualcoder-appimage/org.qualcoder.QualCoder.appdata.xml"

# Destination directories
DESKTOP_DIR="${AppDir}/usr/share/applications"
METAINFO_DIR="${AppDir}/usr/share/metainfo"

# Desktop entry
mkdir -p "$DESKTOP_DIR"
install -Dm644 "$OG_DESKTOP_PATH" \
    "${DESKTOP_DIR}/org.qualcoder.QualCoder.desktop"

# AppDir root-level desktop entry
ln -sf "usr/share/applications/org.qualcoder.QualCoder.desktop" \
    "${AppDir}/org.qualcoder.QualCoder.desktop"

# AppStream metadata
mkdir -p "$METAINFO_DIR"
install -Dm644 "$OG_XML" \
    "${METAINFO_DIR}/org.qualcoder.QualCoder.appdata.xml"