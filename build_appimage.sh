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

# Do a pretty print (surrounded by ---------- lines)
# S1 - text to be printeded
# $2 - a bool to print --------- at the end or not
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

# appstreamcli_build
# Builds AppStream CLI on the correct version
appstreamcli_build(){
    pretty_echo "Building AppStream cli 1.2.4" false
    local APPSTREAM_VERSION=1.2.4

    curl -LsSf "https://github.com/ximion/appstream/archive/refs/tags/v${APPSTREAM_VERSION}.tar.gz" \
          -o /tmp/appstream.tar.gz || return 1
    rm -rf "/tmp/appstream-${APPSTREAM_VERSION}"
    tar -xzf /tmp/appstream.tar.gz -C /tmp || return 1

    (
      cd "/tmp/appstream-${APPSTREAM_VERSION}" || exit 1
      meson setup build \
          --prefix="$HOME/.local" \
          --buildtype=release \
          -Dapidocs=false -Dstemming=false -Dsystemd=false \
        || exit 1
      ninja -C build && ninja -C build install
    ) || return 1

    rm -rf /tmp/appstream*

    export PATH="$HOME/.local/bin:$PATH"
    command -v appstreamcli >/dev/null || return 1
    pretty_echo "AppStream cli $(appstreamcli --version)" false
}

# -------------------
# Setup & Validation
# -------------------
pretty_echo "Verifying inputs" false

if [ -z "${1:-}" ]; then
    printf "%b" "Usage: $0 <container>(bool)"
    exit 1
fi
CONTAINER="${1:-}"/bin
[[ "$CONTAINER" == true || "$CONTAINER" == false ]] || {
    echo "ERROR: $CONTAINER is not a boolean value recognized in bash" ;
    echo "Please either use \"true\" or \" false\" with lowercase and unquoted" ;
    exit 1 ;
}

pretty_echo "Inputs verified"
WORK=""

# uv is required beacause of just two steps
# a) downloading the python runtime to be embedded
# b) Help with making the lock, because pip lock (wrapped by appimage.ctl lock) is unreliable 
# for generating the pylock.toml, but is fine when creating pylock.buil.toml. 
# So we run pip lock once, then use uv to regen a good pylock.toml
# uv is also better for assuring python version without depending on distro support
# e.g. Ubuntu 22.04 does not have py3.12 on their apt repositories so it 
# would be cumbersome to fetch this version. 
# Furthermore the .python-version file (read by uv) assures that the version is respected. 
# Finally uv is faster to fetch the deps and install them then pip

# tl;dr = uv is only needed at two specific points due to pip limitations, since it is NEEDED
# (unless it won't build) not because I (Beto) want to I'll use it if pip lock ever becomes
# reliable it can be used.

pretty_echo "Veryfing if uv is isnatlled" false
command -v uv >/dev/null 2>&1 || { echo "uv not installed"; exit 1; }
pretty_echo "uv is installed"
DISTRO="$(. /etc/os-release && echo "$ID")"

WORK="$PWD"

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
        ca-certificates curl xz-utils git gnupg file \
        build-essential pkg-config meson ninja-build patchelf binutils \
        desktop-file-utils squashfs-tools fuse3 libfuse2 \
        python3-venv python3-dev \
        libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 \
        libxcb-render-util0 libxcb-xinerama0 libxcb-randr0 \
        libxkbcommon-x11-0 \
        libgl1 libegl1 \
        libglib2.0-dev libgirepository1.0-dev \
        libxml2-dev libfyaml-dev libcurl4-openssl-dev libxmlb-dev \
        xsltproc docbook-xsl
    apt-get clean
    rm -rf /var/lib/apt/lists/*
    pretty_echo "apt cache cleaned" false
    pretty_echo "Downloading uv" true
    curl -LsSf https://astral.sh/uv/install.sh | sh
    pretty_echo "Sourcing uv to PATH" true
    source "$HOME/.local/bin/env"
    appstreamcli_build
else
    pretty_echo "Starting to Build QC AppImage\n(no container)" false
    printf "%b" "Warning:\nYou're running this script as a test not in an ubuntu container\n"
    echo "Please assure you have all the build deps installed. Specially AppStream CLI."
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

if [[ -z "$(command -v appstreamcli)" || "$(appstreamcli --version)" != *"1.2.4"* ]]; then
    printf "%b" "Warning:\nYou do not have Appstream CLI or it is not the version 1.2.4,\n"
    echo "which is a known good version. This utility/version is required to properly build the appimage"
    echo "This utility can be quickly installed now and it'll be installed at ~/.local/bin"
    echo "Would you like to install it?"
    echo "(Y)es or (N)o?"
    read -p "" check
        case "$check" in
            y|Y) appstreamcli_build ;;
            n|N)
            echo "As the tool is needed, the build process will be aborted."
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

# --------------------
# Build AppImage
# --------------------
if [[ "$DISTRO" == "ubuntu" && "$CONTAINER" == true ]]; then
    WORK="/work" #For container. It was defined earlier for local build
    pretty_echo "Copying /src to $WORK" true
    cp -a /src/. "$WORK"/
    [[ -d "$WORK/.venv" ]] && { rm -rf "$WORK"/.venv;
    pretty_echo "venv deleted" false; }
    #remove any old .venv imported by accident
    [[ -d "$WORK/build" ]] && { rm -rf "$WORK"/build;
    pretty_echo "build and venv deleted" false; }
    #remove any old build_dir imported by accident
    [[ -d ~/.cache ]] && { rm -rf ~/.cache ;
    pretty_echo "Cache cleaned" false ; }

fi

cd "$WORK"

uv sync

VENV_PYTHON="$WORK"/.venv/bin/python

# Get the correct indexes mirroring requirements
# Even thought is "unorthodox"
export PIP_INDEX_URL="https://download.pytorch.org/whl/cpu"
export PIP_EXTRA_INDEX_URL="https://pypi.org/simple"

# uv_req_sync -> check if everything is allright
uv run --project dev/uv_req_sync force-req-sync

# We do not need pyinstaller as of now because I found a way to build
# native AppImage which is WAY less cumbersome then manually building it
# Also pefile is a Windows thing so it was configured only for that...
uv remove pyinstaller

# Build
"${VENV_PYTHON}" -m appimage.ctl init

# appimage.ctl command lock gives an error so uv is the way
# to make the proper build
echo "Creating First lock..."
"${VENV_PYTHON}" -m appimage.ctl lock
echo "First lock done"
echo "Regenerating locks with uv..."
uv export --no-emit-project --no-dev --format pylock.toml --output-file pylock.toml >/dev/null 2>&1
echo "Locks regenerated"

echo "A final Check"

"${VENV_PYTHON}" -m appimage.ctl check

echo "Building..."
"${VENV_PYTHON}" -m appimage.ctl build --reproducible --require-pylock --require-build-pylock

OUTDIR="$WORK"/dist/AppImage
[[ -f "$OUTDIR/qualcoder-x86_64.AppImage" &&\
 -f "$OUTDIR/qualcoder-x86_64.AppImage.zsync" ]] || { 
    printf "%b" "The build failed!!\nEither the AppImage or it's Zsync failed to generate" ; 
    echo "Exiting..." ;
    exit 1 ;
    } 

# Reset pyproject.toml from the user
uv run --project dev/uv_req_sync force-req-sync

# Add it to the place it is needed

if [[ "$DISTRO" == "ubuntu" && "$CONTAINER" == true ]]; then
    OUTDIR="/out"
fi

VERSION="$(grep -oE '^version\s*=\s*"[0-9]+(\.[0-9]+)*"' pyproject.toml | grep -oE '[0-9]+(\.[0-9]+)*')"
mv "$WORK/dist/AppImage/qualcoder-x86_64.AppImage" "${OUTDIR}/QualCoder-${VERSION}-x86_64.AppImage"
mv "$WORK/dist/AppImage/qualcoder-x86_64.AppImage.zsync" "${OUTDIR}/QualCoder-${VERSION}-x86_64.AppImage.zsync"

pretty_echo "AppImage build Done" true