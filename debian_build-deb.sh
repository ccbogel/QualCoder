#!/bin/bash
# set -e

if [ -z "$1" ]; then
    echo "Usage: $0 <version> (ex: 3.8.3)"
    exit 1
fi

VERSION="$1"
NEW_DIR="qualcoder-${VERSION}"

# A more robust check, it checks for the presence of the binaries,
# the venv and the dist folder
if [[ -d dist && -d .venv && -n "$(ls -A dist 2>/dev/null)" && ! -d dist/QualCoder/_internal && -f dist/QualCoder]]; then
    echo "Binary exist"
else
    rm -rf dist/_internal
    echo "Compile QualCoder"
    # Compile QualCoder
    python3 -m venv ".venv"
    source .venv/bin/activate
    python3 -m pip install --upgrade pip
    pip install -r requirements.txt
    pyinstaller --clean qualcoder_onefile.spec
    deactivate
    mv dist/QualCoder dist/QualCoder_one_file
fi

#  Create .deb
echo "Copy template ${NEW_DIR}..."
cp -r "dev/qualcoder-debian" "$NEW_DIR"

mkdir -p "${NEW_DIR}/src"W

cp "dist/QualCoder_one_file" "${NEW_DIR}/src/qualcoder"
chmod +x "${NEW_DIR}/src/qualcoder"


echo "Update changelog ..."
cat > "${NEW_DIR}/debian/changelog" << EOF
qualcoder (${VERSION}) UNRELEASED; urgency=medium

  * New upstream release ${VERSION}.
  * See https://github.com/ccbogel/QualCoder/releases/tag/${VERSION}

 -- QualCoder Team <contact@qualcoder.org>  $(date -R)
EOF

sed -i "s/Standards-Version:.*/Standards-Version: ${VERSION}/" "${NEW_DIR}/debian/control"


echo "Build version ${VERSION}..."
cd "$NEW_DIR"
debuild -us -uc
cd ..
lintian qualcoder_${VERSION}_amd64.deb

echo "Package released : qualcoder_${VERSION}_amd64.deb"
