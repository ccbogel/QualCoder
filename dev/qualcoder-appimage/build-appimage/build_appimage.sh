#!/usr/bin/env bash

# The script that the container/pywrapper will run
# ---
# This file is part of QualCoder.
# 
# QualCoder is free software: you can redistribute it and/or modify it under the
# terms of the GNU Lesser General Public License as published by the Free Software
# Foundation, either version 3 of the License, or (at your option) any later version.
# 
# QualCoder is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
# without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
# See the GNU General Public License for more details.
# 
# You should have received a copy of the GNU Lesser General Public License along with QualCoder.
# If not, see <https://www.gnu.org/licenses/>.
# 
# Author: Alberto Antonio Rebonatto Neto (BetoNetu)
# https://github.com/ccbogel/QualCoder
# https://qualcoder-org.github.io
# https://qualcoder.wordpress.com/
# https://qualcoder.org/


set -euo pipefail

# -------------------
# Setup & Validation
# -------------------
if [ -z "${1:-}" ]; then
    echo "Usage: $0 <version> (ex: 4.0) <container>(bool) <zsync URI> (\"zsync|<URL||file://path>\")"
    exit 1
fi

VERSION="${1:-}"
CONTAINER="${2:-}"
ZSYNC="${3:-}"
ZSYNC_LINE=()
WORK=""
# Adds the --updateinformation if Zsync is passed
[[ -n "$ZSYNC" ]] && ZSYNC_LINE=(--updateinformation "${ZSYNC}")

[[ "$CONTAINER" == true || "$CONTAINER" == false ]] || {
    echo "ERROR: $CONTAINER is not a boolean value recognized in bash" ;
    echo "Please either use \"true\" or \" false\" with undercase and unquoted" ;
    exit 1 ;
}

DISTRO="$(. /etc/os-release && echo "$ID")"

export NO_STRIP=true

pretty_echo(){
    local text=${1:-}
    local endline=${2:-}
    echo "-----------------------------"
    printf "%b\n" "$text"
    if [[ "$endline" == true ]]; then
        echo "-----------------------------"
    fi
    return 0
}

# To find out where the sheesh is project root on a local build
if [[ "$CONTAINER" == false && "$(basename "$PWD")" != "QualCoder" ]]; then
    ROOT=""
    target="$PWD"
    counting=0
    for n in 1 2 3 4 5; do
        echo "Testing $target"
        target="$(dirname "$target")"
        if [[ "$(basename "$target")" == "QualCoder" ]]; then
            echo "Found project root at try $n/5: $target"
            ROOT="$target"
            pretty_echo "Starting to Build QC AppImage" false
            WORK="$ROOT" # Redefines $WORK so the build happens on root when not in a container
            break
        fi
    done

    if [[ -z "$ROOT" ]]; then
        echo "Unable to find project root after going up 5 times"
        echo "Aborting"
        exit 1
    fi
else
    echo "CWD is project root: $PWD"
    WORK="$PWD"
fi

# ------
# Logic
# ------
if [[ "$DISTRO" == "ubuntu" && "$CONTAINER" == true ]]; then
    # Get dependencies
    pretty_echo "Starting to Build QC AppImage\n(container side)" false
    pretty_echo "Downloading ubuntu deps from apt" true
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
    pretty_echo "apt cache cleaned" false
    pretty_echo "Downloading uv" true
    curl -LsSf https://astral.sh/uv/install.sh | sh
    pretty_echo "Sourcing uv to PATH" true
    source "$HOME/.local/bin/env"
    # uv is better for assuring python version without depending on distro support
    # e.g. Ubuntu 22.04 does not have py3.12 on their apt repositories so it 
    # would be cumbersome to fetch this version. 
    # Also the .python-version file (read by uv) assures that the version is respected. 
    # Also uv is faster to fetch the deps and install them then pip
else
    pretty_echo "Starting to Build QC AppImage\n(no container)" false
    echo "Warning you're running this script as a test not in an ubuntu container"
    echo "Pleas assure you have all the build deps installed."
    echo "Also, this will delete your current .venv folder and generate a new one."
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
    
fi
echo "Done"

# -------------
# Compile QC
# -------------
if [[ "$DISTRO" == "ubuntu" && "$CONTAINER" == true ]]; then
    WORK="/work" #For container it is changed latter for local build
    pretty_echo "Copying /src to $WORK" true
    cp -a /src/* "$WORK"/
    rm -rf "$WORK"/.venv #remove any old .venv imported by accident
    pretty_echo "Going into dev/uv-req-sync" true
    
    # Run uv-req-sync -> to sync the pyproject.toml dependencies
    # with requirements.txt (since that is the Truth in the project)
    cd "$WORK"/dev/uv_req_sync
    export UV_LINK_MODE=copy
    rm -rf .venv # Removes uv-req-sync venv
    /usr/bin/python3 -m venv "$WORK"/dev/uv_req_sync/.venv
    uv run uv-req-sync --force
    rm -rf .venv # Removes uv-req-sync venv
    pretty_echo "uv-req-sync-cleaned" false
    cd "$WORK" # goes back to root
    echo "Going back to root" true

    #  Build the pyinstaller binary
    python3 -m venv "$WORK".venv
    uv sync
    uv add pyinstaller
    rm -rf ~/.cache # clear uv cache
    pretty_echo "uv cache cleaned" false
    pretty_echo "Compile QualCoder" true
    source "$WORK"/.venv/bin/activate

    # For the AppImage, using the "folder" spec results in a faster binary
    uv run pyinstaller --clean --noconfirm "qualcoder.spec"
    [[ -d "$WORK"/dist/QualCoder/ ]] && mv "$WORK"/dist/QualCoder/ "$WORK"/dist/QualCoder_one_dir/
    deactivate
else
    #  Build the pyinstaller binary
    cd "$WORK"
    if [[ ! -d "$WORK/dist/QualCoder/_internal" || ! -f "$WORK/dist/QualCoder/QualCoder"  ]]; then
        rm -rf "$WORK"/.venv # nukes the old venv to prevent issues
        pretty_echo "Compile QualCoder" true
        python3 -m venv "$WORK"/.venv
        source "$WORK"/.venv/bin/activate
        pip install --upgrade pip
        pip install -r requirements.txt
        pip install pyinstaller

        # For the AppImage, using the "folder" spec results in a faster binary
        pyinstaller --clean --noconfirm "qualcoder.spec"
        [[ -d "$WORK"/dist/QualCoder/ ]] && mv "$WORK"/dist/QualCoder/ "$WORK"/dist/QualCoder_one_dir/
        deactivate    
    else
        pretty_echo "Already built binary one-dir" true
    fi
fi

# --------------------
# Build AppImage
# --------------------
# App Image Structure
# --------------------
if [[ "$DISTRO" == "ubuntu" && "$CONTAINER" == true ]]; then
    rm -rf ~/.cache
    pretty_echo "pyinstaller cache cleaned" false
    rm -rf "$WORK"/.venv
    pretty_echo "build venv deleted" false
fi

pretty_echo "Copying files to AppRun" true
rm -rf "$WORK/QualCoder-${VERSION}-x86_64.AppDir" #if some artifacts exist for some reason
install -d -m 755 "$WORK/QualCoder-${VERSION}-x86_64.AppDir/"
cp -r "$WORK"/dist/QualCoder_one_dir/. "$WORK/QualCoder-${VERSION}-x86_64.AppDir/"
install -D -m 755 "$WORK"/dev/qualcoder-appimage/AppRun \
 "$WORK/QualCoder-${VERSION}-x86_64.AppDir/AppRun"

install -D -m 644 "$WORK"/dev/qualcoder-appimage/usr/share/metainfo/io.github.ccbogel.qualcoder.appdata.xml \
 "$WORK/QualCoder-${VERSION}-x86_64.AppDir/usr/share/metainfo/io.github.ccbogel.qualcoder.appdata.xml"

install -D -m 644 "$WORK"/qualcoder.png \
 "$WORK/QualCoder-${VERSION}-x86_64.AppDir/qualcoder.png"

# Desktop File
install -D -m 644 /dev/stdin \
    "$WORK/QualCoder-${VERSION}-x86_64.AppDir/usr/share/applications/io.github.ccbogel.qualcoder.desktop" << 'EOF'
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

install -m 644 "$WORK/QualCoder-${VERSION}-x86_64.AppDir/usr/share/applications/io.github.ccbogel.qualcoder.desktop" \
    "$WORK/QualCoder-${VERSION}-x86_64.AppDir/io.github.ccbogel.qualcoder.desktop"

# ------
# Tools
# ------
AppImageTool=/tmp/appimagetool
OldRuntimeFile="$WORK"/appimage-runtime-cache/runtime-x86_64
NewRuntimeFile="$OldRuntimeFile"

# Fetch runtime
if [[ "$DISTRO" == "ubuntu" && "$CONTAINER" == true ]]; then
    OldRuntimeFile=/runtime/runtime-x86_64
    NewRuntimeFile=/tmp/runtime-x86_64
else
    # A sanity check if the user runned this script from the sh file
    echo "Downloading runtime file:"
    if [[ ! -f "$OldRuntimeFile" ]]; then
        [[ ! -d "$WORK/appimage-runtime-cache" ]] && mkdir -p "$WORK/appimage-runtime-cache"
        curl -fL --retry 5 --retry-delay 2 -o "$OldRuntimeFile" \
            "https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64"
        [[ -f "$OldRuntimeFile" ]] || {
            echo "Runtime File download Failed";
            echo "Aborting";
            exit 1;
        }
    fi
    echo ""
fi

[[ "$DISTRO" == "ubuntu" && "$CONTAINER" == true ]] && cp "$OldRuntimeFile" "$NewRuntimeFile"
# makes the copy only occurs in the container

# sanity check: must be an ELF binary, not an HTML error page
if ! file "$NewRuntimeFile" | grep -q 'ELF 64-bit'; then
    echo "ERROR: runtime-x86_64 is not an ELF binary:" >&2
    file "$NewRuntimeFile" >&2
    exit 1
fi

chmod +x "$NewRuntimeFile"

# Fetch AppImageTool
if [ ! -x "$AppImageTool" ]; then
    echo ""
    echo "Downloading AppImageTool"
    curl -fL  --retry 5 --retry-delay 2 -o "$AppImageTool" \
        https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage
    [[ -f "$AppImageTool" ]] || {
        echo "AppImageTool download Failed";
        echo "Aborting";
        exit 1;
    }
    echo ""
    chmod +x "$AppImageTool"
fi

# AppImage Gen
ARCH=x86_64 /tmp/appimagetool \
    "${ZSYNC_LINE[@]}" \
    --runtime-file "$NewRuntimeFile" \
    "QualCoder-${VERSION}-x86_64.AppDir" \
    "QualCoder-${VERSION}-x86_64.AppImage"

if [ ! -f "QualCoder-${VERSION}-x86_64.AppImage" ]; then
    pretty_echo "ERROR: AppImage was not produced" true
    exit 1
fi

OUTDIR="$WORK"/dist
if [[ "$DISTRO" == "ubuntu" && "$CONTAINER" == true ]]; then
    OUTDIR="/out"
fi

mv "QualCoder-${VERSION}-x86_64.AppImage" "${OUTDIR}/QualCoder-${VERSION}-x86_64.AppImage"

pretty_echo "AppImage build Done" true