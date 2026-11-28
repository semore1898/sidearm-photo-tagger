#!/bin/bash
# Builds "Photo Tagger.app" on a Mac.
# Run from the folder that holds photo_tagger.py:  bash build_mac_app.sh
#
# Before running, put ExifTool next to this script:
#   1. Download the "Image-ExifTool-XX.XX.tar.gz" file from https://exiftool.org
#   2. Double-click it to unpack it
#   3. Rename the unpacked folder to:  exiftool_bundle
#      (it should contain a file named "exiftool" and a folder named "lib")
#
# Optional app icon: put a square PNG named  icon.png  (1024 x 1024 is best)
# or a ready-made  icon.icns  next to this script.

set -e
HERE="$(cd "$(dirname "$0")" && pwd)"

if [ ! -f "$HERE/exiftool_bundle/exiftool" ] || [ ! -d "$HERE/exiftool_bundle/lib" ]; then
  echo "Missing exiftool_bundle/ (needs 'exiftool' and 'lib' inside)."
  echo "See the notes at the top of this script."
  exit 1
fi

if ! command -v python3 >/dev/null; then
  echo "Python 3 not found. Install it from python.org first."
  exit 1
fi

# Build in a temporary folder on the Mac's own disk (not Google Drive), and
# bundle ONLY the 'exiftool' program and its 'lib' folder. ExifTool's download
# also holds test files that confuse the packager.
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
cp "$HERE/photo_tagger.py" "$WORK/"
mkdir -p "$WORK/exiftool_bundle"
cp "$HERE/exiftool_bundle/exiftool" "$WORK/exiftool_bundle/"
cp -R "$HERE/exiftool_bundle/lib" "$WORK/exiftool_bundle/"
cd "$WORK"

# ---- App icon (optional)
ICON_ARGS=()
if [ -f "$HERE/icon.icns" ]; then
  cp "$HERE/icon.icns" "$WORK/icon.icns"
elif [ -f "$HERE/icon.png" ]; then
  echo "Making app icon from icon.png ..."
  mkdir "$WORK/icon.iconset"
  for size in 16 32 128 256 512; do
    sips -z $size $size "$HERE/icon.png" \
      --out "$WORK/icon.iconset/icon_${size}x${size}.png" >/dev/null
    sips -z $((size * 2)) $((size * 2)) "$HERE/icon.png" \
      --out "$WORK/icon.iconset/icon_${size}x${size}@2x.png" >/dev/null
  done
  iconutil -c icns "$WORK/icon.iconset" -o "$WORK/icon.icns"
else
  echo "No icon.png or icon.icns found next to the script; using the default icon."
fi
if [ -f "$WORK/icon.icns" ]; then
  ICON_ARGS=(--icon "$WORK/icon.icns")
fi

python3 -m venv venv
source venv/bin/activate
pip install --quiet --upgrade pip pyinstaller pillow certifi pyobjc-framework-Cocoa

pyinstaller --noconfirm --clean --windowed \
  --name "Photo Tagger" \
  "${ICON_ARGS[@]}" \
  --hidden-import AppKit \
  --add-data "exiftool_bundle:exiftool_bundle" \
  photo_tagger.py

deactivate

mkdir -p "$HERE/dist"
# A previous build's app has read-only files inside, which rm can't delete until
# they're made writable.
if [ -e "$HERE/dist/Photo Tagger.app" ]; then
  chflags -R nouchg "$HERE/dist/Photo Tagger.app" 2>/dev/null || true
  chmod -R u+w "$HERE/dist/Photo Tagger.app" 2>/dev/null || true
  rm -rf "$HERE/dist/Photo Tagger.app"
fi
cp -R "dist/Photo Tagger.app" "$HERE/dist/"
chmod -R u+w "$HERE/dist/Photo Tagger.app"   # so the next build can replace it

# ---- Installers (pkgbuild and hdiutil come with macOS)
# Optional: to sign the installer, run with your certificate name, e.g.
#   INSTALLER_SIGN="Developer ID Installer: Your Name (TEAMID)" bash build_mac_app.sh
PKG_VERSION="${VERSION:-1.0}"   # GitHub builds pass the release tag, e.g. v1.2
PKG_VERSION="${PKG_VERSION#v}"
SIGN_ARGS=()
if [ -n "$INSTALLER_SIGN" ]; then
  SIGN_ARGS=(--sign "$INSTALLER_SIGN")
fi
pkgbuild --component "$HERE/dist/Photo Tagger.app" \
  --install-location /Applications \
  --identifier io.github.phototagger \
  --version "$PKG_VERSION" \
  "${SIGN_ARGS[@]}" \
  "$HERE/dist/Photo Tagger.pkg"

hdiutil create -volname "Photo Tagger" \
  -srcfolder "$HERE/dist/Photo Tagger.app" \
  -ov -format UDZO "$HERE/dist/Photo Tagger.dmg" >/dev/null

echo
echo "Done. Files are in:  $HERE/dist"
echo "  Photo Tagger.app  (the app itself)"
echo "  Photo Tagger.pkg  (double-click installer)"
echo "  Photo Tagger.dmg  (drag-to-Applications disk image)"
