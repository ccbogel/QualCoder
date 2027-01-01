#!/bin/bash
set -euo pipefail

if [ -z "${1:-}" ]; then
    echo "Usage: $0 <version> (ex: 3.8.3)"
    exit 1
fi

VERSION="$1"
NEW_DIR="qualcoder-${VERSION}"

if [ -e "$NEW_DIR" ]; then
    echo "Build directory already exists: $NEW_DIR" >&2
    exit 1
fi

if [ -x "dist/QualCoder/QualCoder" ]; then
    echo "Binary exists"
else
    echo "Compile QualCoder"
    # Compile QualCoder
    python3 -m venv ".env"
    source .env/bin/activate
    python3 -m pip install --upgrade pip
    pip install -r requirements.txt
    pyinstaller --noconfirm --clean qualcoder.spec
    deactivate
fi

test -x "dist/QualCoder/QualCoder"
test -d "dist/QualCoder/_internal"

#  Create .deb
echo "Copy template ${NEW_DIR}..."
cp -r "dev/qualcoder-debian" "$NEW_DIR"

mkdir -p "${NEW_DIR}/src"
cp -a "dist/QualCoder" "${NEW_DIR}/src/QualCoder"


echo "Update changelog ..."
cat > "${NEW_DIR}/debian/changelog" << EOF
qualcoder (${VERSION}) UNRELEASED; urgency=medium

  * New upstream release ${VERSION}.
  * See https://github.com/ccbogel/QualCoder/releases/tag/${VERSION}

 -- QualCoder Team <contact@qualcoder.org>  $(date -R)
EOF


echo "Build version ${VERSION}..."
cd "$NEW_DIR"
debuild -us -uc -b
cd ..
lintian "qualcoder_${VERSION}_amd64.deb"

echo "Package released : qualcoder_${VERSION}_amd64.deb"
