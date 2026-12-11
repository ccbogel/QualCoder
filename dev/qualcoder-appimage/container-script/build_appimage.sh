#!/usr/bin/env bash
set -euo pipefail

if [ -z "${1:-}" ]; then
    echo "Usage: $0 <version> (ex: 4.0.0)"
    exit 1
fi

VERSION="$1"
CONTAINER="${2:-}"
DISTRO="$(. /etc/os-release && echo "$ID")"
WORK="/work/"

export NO_STRIP=true

if [[ "$DISTRO" == "ubuntu" && "$CONTAINER" == true ]]; then
    # Get dependencies
    echo "-----------------------------"
    echo "Starting to Build QC AppImage"
    echo "(container side)"
    echo "--------------------------------"
    echo "Downloading ubuntu deps from apt"
    echo "--------------------------------"
    apt-get clean
    rm -rf /var/lib/apt/lists/*
    apt-get update --fix-missing -y
    apt-get install --fix-missing -y --no-install-recommends \
        qt6-base-dev qt6-wayland file appstream \
        libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 \
        libxcb-render-util0 libxcb-xinerama0 libxcb-randr0 \
        libxkbcommon-x11-0 libgl1-mesa-dev libegl1-mesa-dev \
        patchelf binutils desktop-file-utils \
        libfuse2 fuse3 squashfs-tools \
        python3-venv python3-dev \
        build-essential pkg-config \
        git curl gnupg
    apt-get clean
    rm -rf /var/lib/apt/lists/*
    echo "-------------------------"
    echo "apt cache cleaned"
    echo "-------------------------"
    echo "Downloading uv"
    echo "-------------------------"
    curl -LsSf https://astral.sh/uv/install.sh | sh
    echo "-------------------------"
    echo "Sourcing to PATH"
    echo "-------------------------"
    source "$HOME/.local/bin/env"
    # uv is better for assuring python version without depending on distro support
    # e.g. Ubuntu 22.04 does not have py3.12 on their apt repositories so it 
    # would be cumbersome to fetch this version. 
    # Also the .python-version file (read by uv) assures that the version is respected. 
    # Also uv is faster to fetch the deps and install them then pip
else
    echo "Warning you're running this script as a test not in an ubuntu container"
    echo "Pleas assure you have all the build deps installed."
    echo "Would you like to continue?"
    echo "(Y)es or (N)o?"
    read -p "" check
        case "$check" in
            y|Y) ;;
            n|N)
            echo "Exiting..."
            exit 0
            ;;
            *)
            echo "Unrecognized option"
            echo "Aborting!"
            exit 1
            ;;
        esac

        cd ../../ # goes to root
fi

echo "Done"

if [[ "$DISTRO" == "ubuntu" && "$CONTAINER" == true ]]; then
    echo "-------------------------"
    echo "Copying /src to $WORK"
    echo "-------------------------"
    cp -a /src/* "$WORK"
    rm -rf "$WORK".venv #remove any old .venv imported
else
    WORK="" # "Unsets" work so the whole build happens inside
    # Where am I???
fi

# Run uv-req-sync -> to sync the pyproject.toml dependencies
# with requirements.txt (since that is the Truth in the project)
echo "-------------------------"
echo "Going into dev/uv-req-sync"
echo "-------------------------"
cd "$WORK"dev/uv_req_sync
export UV_LINK_MODE=copy
python3 -m venv /work/.venv
uv run uv-req-sync --force
rm -rf .venv # Removes uv-req-sync venv
echo "-------------------------"
echo "uv-req-sync-cleaned"
cd ../../ # goes back to root
echo "-------------------------"
echo "Going back to root"
echo "-------------------------"
#  Build the pyinstaller binary

python3 -m venv /work/.venv
uv sync
uv add pyinstaller
rm -rf ~/.cache # clear uv cache
echo "-------------------------"
echo "uv cache cleaned"
echo "-------------------------"
echo "Compile QualCoder"
echo "-------------------------"
source "$WORK".venv/bin/activate

# For the AppImage, using the "folder" spec results in a faster binary
uv run pyinstaller --clean --noconfirm "qualcoder.spec"
deactivate

# Build AppImage

# App Image Structure
rm -rf ~/.cache
echo "-------------------------"
echo "pyinstaller cache cleaned"
echo "-------------------------"
rm -rf "$WORK".venv
echo "-------------------------"
echo "build venv deleted"
echo "-------------------------"
echo Copying files to AppRun
echo "-------------------------"
rm -rf "$WORK"QualCoder-x86_64.AppDir #if some artifacts exist for some reason
install -d -m 755 "$WORK"QualCoder-x86_64.AppDir/
cp -r "$WORK"dist/QualCoder/. QualCoder-x86_64.AppDir/
install -D -m 755 "$WORK"dev/qualcoder-appimage/AppRun \
 QualCoder-x86_64.AppDir/AppRun

install -D -m 644 "$WORK"dev/qualcoder-appimage/usr/share/metainfo/io.github.ccbogel.qualcoder.appdata.xml \
 QualCoder-x86_64.AppDir/usr/share/metainfo/io.github.ccbogel.qualcoder.appdata.xml

install -D -m 644 "$WORK"qualcoder.png \
 QualCoder-x86_64.AppDir/qualcoder.png

# Desktop File
install -D -m 644 /dev/stdin \
    QualCoder-x86_64.AppDir/usr/share/applications/io.github.ccbogel.qualcoder.desktop << 'EOF'
[Desktop Entry]
Name=QualCoder
GenericName=QualCoder
Icon=qualcoder
Comment=Qualitative data analysis for text, images, audio, video.
Exec=QualCoder %F
Terminal=false
Type=Application
Categories=Science;
StartupWMClass=QualCoder
EOF

install -m 644 QualCoder-x86_64.AppDir/usr/share/applications/io.github.ccbogel.qualcoder.desktop \
    QualCoder-x86_64.AppDir/io.github.ccbogel.qualcoder.desktop

#Tools
AppImageTool=/tmp/appimagetool

if [[ "$DISTRO" == "ubuntu" && "$CONTAINER" == true ]]; then
    OldRuntimeFile=/runtime/runtime-x86_64
    NewRuntimeFile=/tmp/runtime-x86_64
else
    OldRuntimeFile=cache/runtime-x86_64
    NewRuntimeFile="$OldRuntimeFile"
fi

if [ ! -x "$AppImageTool" ]; then
    curl -fL -o "$AppImageTool" \
        https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
    chmod +x "$AppImageTool"
fi

cp "$OldRuntimeFile" "$NewRuntimeFile"
chmod +x "$NewRuntimeFile"

# sanity check: must be an ELF binary, not an HTML error page
if ! file "$NewRuntimeFile" | grep -q 'ELF 64-bit'; then
    echo "ERROR: runtime-x86_64 is not an ELF binary:" >&2
    file "$NewRuntimeFile" >&2
    exit 1
fi

# AppImage Gen
ARCH=x86_64 /tmp/appimagetool --appimage-extract-and-run \
    --runtime-file "$NewRuntimeFile" \
    QualCoder-x86_64.AppDir \
    QualCoder-x86_64.AppImage

if [ ! -f "QualCoder-x86_64.AppImage" ]; then
    echo "-------------------------"
    echo "ERROR: AppImage was not produced" >&2
    echo "-------------------------"
    exit 1
fi

# Keeps the AppImage not in project root only when container
OUTDIR=""
if [[ "$DISTRO" == "ubuntu" && "$CONTAINER" == true ]]; then
    OUTDIR="/out/"
fi

mv QualCoder-x86_64.AppImage "${OUTDIR}QualCoder-$VERSION-x86_64.AppImage"

echo "-------------------------"
echo "AppImage build Done"
echo "-------------------------"