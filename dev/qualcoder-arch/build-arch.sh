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

# Build
building() {
  echo "Preparing checksums"
  updpkgsums
  echo "Staring build"
  makepkg -s
}

install(){
echo "Would you like to install it?"
read -r -p "(Y)es or (N)o:" INST
if [[ "$INST" == "y" || "$INST" == "Y" ]]; then
  FILE=$(/usr/bin/ls | grep "pkg.tar")
  if [[ "$INST" == "y" || "$INST" == "Y" ]]; then
    sudo pacman -U --noconfirm "./${FILE}"
  else
    echo "Failed to locate .pkg.tar.zstd on ${WORKDIR}"
    status=1
    exit "$status"
  fi
fi
}

clean() {
local mod="$1"
# Cleanup
echo "Would you like to clear build/install artifacts?"
read -r -p "(Y)es or (N)o:" CLEAR
if [[ "$CLEAR" == "y" || "$CLEAR" == "Y" ]]; then
  echo "Cleaning build directories"
  rm -rf ./src ./pkg
  echo "Cleaning .tar.gz"
  rm -rf ./*.tar.gz
  
  if [[ -z $mod ]]; then
    echo "Would you like to delete the .pkg.tar.zst?"
    read -r -p "(Y)es or (N)o:" check
    if [[ "$check" == "y" || "$check" == "Y" ]]; then
      local mod=1
    fi
  fi

  if [[ -n "$mod" ]]; then
    local FILE=$(/usr/bin/ls | grep "pkg.tar.zst")  
    echo "Cleaning ${FILE}"
    rm -rf ./"$FILE"
  fi
fi
}

print_help(){
  printf "\
Usage: bash %s <options>
------------------------------------
-b | --build: Build the .pkg.tar.zst and exit
-c | --clean: Clean Artifacts and exit
-C | --CLEAN: Clean Artifacts and .pkg.tar.zst, then exit
-i | --install: Install the .pkg.tar.zst and exit
-h | --help: Print this message and exit
[no option]: Executes the whole script\n"  $0
}

while [[ $# -gt 0 ]]; do
    case $1 in
        --clean|-c) clean; exit 0 ;;
        --CLEAN|-C) clean 1; exit 0 ;;
        --install|-i) install; exit 0 ;;
        --build|-b) build; exit 0 ;; 
        --help|-h) print_help; exit 0 ;;
        --|-) echo "unknown option: $1" >&2; exit 1 ;;
        *)  break ;;
    esac
done

WORKDIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$WORKDIR"

OS_ID="$(. /etc/os-release && echo "$ID")"

echo "Checking OS compatibility"
case "$OS_ID" in
arch | cachyos | endeavouros | manjaro)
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
sudo pacman -Syu --noconfirm --needed base-devel git pacman-contrib
less --use-color PKGBUILD

# Download PKGBUILD
pkgbuild="PKGBUILD"

if [[ ! -f "$pkgbuild" ]]; then
  echo "Downloading $pkgbuild"
  curl -L -O \
    "https://raw.githubusercontent.com/ccbogel/QualCoder/tree/master/dev/qualcoder-arch/PKGBUILD"
fi

echo "Starting QualCoder build"

status=0

if building; then
  echo "Build successful!"
else
  status=$?
  echo "Build failed!"
  exit "$status"
fi

install

clean

echo "Done"
exit "$status"
