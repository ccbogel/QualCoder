#!/usr/bin/env bash
# scripts/build-appimage.sh

set -e

# uv Is required beacause of just two steps
# a) downloading the python runtime to be embedded
# b) Help with making the lock (also with removing and readding pyinstaller and pefile), because
# pip lock (wrapped by appimage.ctl lock) is unreliable for generating the pylock.toml, but is fine 
# when creating pylock.buil.toml. So we run pip lock once, then use uv to regen a good pylock.toml
[ -z "$(command -v uv 2&> /dev/null )" ] && printf "%b" "uv is Installed\nProceeding...\n" || {
    printf "%b" "uv is not installed, please install it to build an AppImage\nExitting..." ;
    exit 1 ;
}

uv sync

VENV_PYTHON="$PWD"/.venv/bin/python

# Get the correct indexes mirroring requirements
# Even thou is "unorthodox"
export PIP_INDEX_URL="https://download.pytorch.org/whl/cpu"
export PIP_EXTRA_INDEX_URL="https://pypi.org/simple"

# uv_req_sync -> check if everything is allright
uv run --project dev/uv_req_sync force-req-sync

# We do not need pyinstaller as of now because I found a way to build
# native AppImage which is WAY less cumbersome then manually building it
# Also pefile is a Windows thing...
uv remove pyinstaller pefile

# Build
"${VENV_PYTHON}" -m appimage.ctl init

# appimage.ctl command lock gives an error so uv is the way
# to make the proper build
echo "Creating First lock..."
"${VENV_PYTHON}" -m appimage.ctl lock
echo "First lock done"
echo "Regenerating locks with uv..."
uv export --no-emit-project --format pylock.toml --output-file pylock.toml 2> /dev/null
echo "Locks regenerated"

echo "A final Check"
"${VENV_PYTHON}" -m appimage.ctl check

echo "Building..."
"${VENV_PYTHON}" -m appimage.ctl build --reproducible --require-pylock --require-build-pylock

[[ -f "dist/AppImage/qualcoder-x86_64.AppImage" &&\
 -f "dist/AppImage/qualcoder-x86_64.AppImage.zsync" ]] || { 
    printf "%b" "The build failed!!\nEither the AppImage or it's Zsync failed to generate" ; 
    echo "Exiting..." ;
    exit 1 ;
    } 

# Reset pyproject.toml from the user
uv run --project dev/uv_req_sync force-req-sync

# A final Rename so everything
VERSION="$(grep -oE '^version\s*=\s*"[0-9]+(\.[0-9]+)*"' pyproject.toml | grep -oE '[0-9]+(\.[0-9]+)*')"
mv dist/AppImage/qualcoder-x86_64.AppImage dist/AppImage/QualCoder-${VERSION}-x86_64.AppImage
mv dist/AppImage/qualcoder-x86_64.AppImage.zsync dist/AppImage/QualCoder-${VERSION}-x86_64.AppImage.zsync