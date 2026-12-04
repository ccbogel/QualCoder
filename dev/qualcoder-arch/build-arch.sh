#!/usr/bin/env bash

# Maintainer: BetoNetu <beto.rebonatto.neto@gmail.com>

# ---
#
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
# Author Alberto Antonio Rebonatto Neto (BetoNetu)
#
# You should have received a copy of the GNU Lesser General Public License along with QualCoder.
# If not, see <https://www.gnu.org/licenses/>.
#
# https://github.com/ccbogel/QualCoder
# https://qualcoder-org.github.io
# https://qualcoder.wordpress.com/
# https://qualcoder.org/

set -euo pipefail

VERSION=4.0

WORKDIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$WORKDIR"

OS_ID="$(. /etc/os-release && echo "$ID")"

case "$OS_ID" in
  arch|cachyos|endeavouros|manjaro)
    echo "Proceeding with $OS_ID"
    ;;
  *)
    echo "ERROR: Requires an Arch-based environment"
    echo "If using an Arch-based enviroment,
please open an Issue at https://github.com/ccbogel/QualCoder 
providing the result of the following command:
'. /etc/os-release && echo \"\$ID\""
    exit 1
    ;;
esac

# Initialize build environment

echo "Initializing local build environment"
sudo pacman -Syu --noconfirm --needed \
    base-devel git pacman-contrib python-venv
less --use-color PKGBUILD

# Download PKGBUILD
pkgbuild="PKGBUILD"

if [[ ! -f "$pkgbuild" ]]; then
  echo "Downloading $pkgbuild"
  curl -fL \
    "https://github.com/ccbogel/QualCoder/tree/master/dev/qualcoder-arch/PKGBUILD" \
    -o "$tar"
fi

# Build
building() {
  echo "Preparing checksums"
  updpkgsums
  echo "Staring build"  
  makepkg -s
}

echo "Starting QualCoder build"

status=0

if building; then
  echo "Build successful!"
else
  status=$?
  echo "Build failed!"
fi

if [[ -z $status ]]; then
  echo "Would you like to install it?"
  INST=$(read -r -p "(Y)es or (N)o:")
  if [[ "$INST" == "y" || "$INST" == "Y" ]];then
    FILE="$(ls | grep "pkg.tag.zstd")"
    if [[ -n "$FILE" ]]; then
      pacman -U --no-confirm "./${FILE}"
    else
      echo "Failed to locate .pkg.tar.zstd on ${WORKDIR}"
      status=1
      exit "$status"
    fi
  else
    exit "$status"
  fi
fi

# Cleanup
echo "Would you like to clear build/install artifacts?"
CLEAR="$(read -r -p "(Y)es or (N)o:")"
if  [[ "$CLEAR" == "y" || "$CLEAR" == "Y" ]];then
  echo "Cleaning build directories"
  rm -rf ./src/ ./pkg/
  echo "Cleaning .pkg.tag.zstd"
  rm -rf ./*.pkg.tag.zstd
  echo "Cleaning PKGBUILD"
  rm -f "./$PKGBUILD"
fi
echo "Done"
exit "$status"
