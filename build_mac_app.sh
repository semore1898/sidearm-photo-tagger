#!/bin/bash
# Builds Photo Tagger.app, .pkg, and .dmg on macOS.
# Development build:  bash build_mac_app.sh
# Release build:      VERSION=3.1.1 bash build_mac_app.sh
# For a GitHub release, use VERSION matching the release tag without the leading "v".
# Example: VERSION=3.1.1 produces an app that identifies itself as 3.1.1.
#
# Before running, put ExifTool next to this script:
#   1. Download the Image-ExifTool archive from https://exiftool.org
#   2. Unpack it and rename the folder to exiftool_bundle
#   3. It should contain an "exiftool" file and a "lib" folder.
#
# Optional app icon: put icon.png (1024 x 1024 recommended) or icon.icns
# next to this script.

set -e
HERE="$(cd "$(dirname "$0")" && pwd)"

# ---- Version
APP_VERSION="${VERSION:-dev}"
APP_VERSION="${APP_VERSION#v}"

if [ "$APP_VERSION" = "dev" ]; then
  BUNDLE_VERSION="0.0.0"
  echo "Building a DEVELOPMENT copy. Do not upload this build as a GitHub release."
else
  if [[ ! "$APP_VERSION" =~ ^[0-9]+(\.[0-9]+){1,2}$ ]]; then
    echo "Invalid VERSION: $APP_VERSION"
    echo "Use a version such as VERSION=3.1.1"
    exit 1
  fi
  BUNDLE_VERSION="$APP_VERSION"
  echo "Building Photo Tagger release $APP_VERSION"
fi

if [ ! -f "$HERE/exiftool_bundle/exiftool" ] || [ ! -d "$HERE/exiftool_bundle/lib" ]; then
  echo "Missing exiftool_bundle/ (needs 'exiftool' and 'lib' inside)."
  echo "See the notes at the top of this script."
  exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 not found. Install it from python.org first."
  exit 1
fi

# Build in a temporary folder on the Mac's own disk (not Google Drive).
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
cp "$HERE/photo_tagger.py" "$WORK/"
mkdir -p "$WORK/exiftool_bundle"
cp "$HERE/exiftool_bundle/exiftool" "$WORK/exiftool_bundle/"
cp -R "$HERE/exiftool_bundle/lib" "$WORK/exiftool_bundle/"

# Change APP_VERSION only in the temporary build copy. The source file remains
# marked "dev" so ordinary local builds remain development builds.
python3 - "$WORK/photo_tagger.py" "$APP_VERSION" <<'PY'
import pathlib
import re
import sys

path = pathlib.Path(sys.argv[1])
version = sys.argv[2]
source = path.read_text(encoding="utf-8")
updated, count = re.subn(
    r'(?m)^APP_VERSION\s*=\s*["\'][^"\']*["\']',
    f'APP_VERSION = "{version}"',
    source,
    count=1,
)
if count != 1:
    raise SystemExit("Could not find the APP_VERSION assignment in photo_tagger.py")
path.write_text(updated, encoding="utf-8")
PY

cd "$WORK"

# ---- App icon (optional)
ICON_ARGS=()
if [ -f "$HERE/icon.icns" ]; then
  cp "$HERE/icon.icns" "$WORK/icon.icns"
elif [ -f "$HERE/icon.png" ]; then
  echo "Making app icon from icon.png ..."
  mkdir "$WORK/icon.iconset"
  for size in 16 32 128 256 512; do
    sips -z "$size" "$size" "$HERE/icon.png" \
      --out "$WORK/icon.iconset/icon_${size}x${size}.png" >/dev/null
    sips -z "$((size * 2))" "$((size * 2))" "$HERE/icon.png" \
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

# Keep PyInstaller's cache and build files inside this temporary, user-owned
# folder instead of the shared ~/Library cache (which may have bad permissions).
export PYINSTALLER_CONFIG_DIR="$WORK/pyinstaller_config"
mkdir -p "$PYINSTALLER_CONFIG_DIR"

pyinstaller --noconfirm --clean --windowed \
  --workpath "$WORK/pyinstaller_build" \
  --distpath "$WORK/dist" \
  --specpath "$WORK" \
  --name "Photo Tagger" \
  --osx-bundle-identifier io.github.phototagger \
  "${ICON_ARGS[@]}" \
  --hidden-import AppKit \
  --add-data "exiftool_bundle:exiftool_bundle" \
  photo_tagger.py

deactivate

mkdir -p "$HERE/dist"
# Remove a previous app build safely before copying the new one.
if [ -e "$HERE/dist/Photo Tagger.app" ]; then
  chflags -R nouchg "$HERE/dist/Photo Tagger.app" 2>/dev/null || true
  chmod -R u+w "$HERE/dist/Photo Tagger.app" 2>/dev/null || true
  rm -rf "$HERE/dist/Photo Tagger.app"
fi
cp -R "$WORK/dist/Photo Tagger.app" "$HERE/dist/"
chmod -R u+w "$HERE/dist/Photo Tagger.app"

# Set the macOS bundle version so About/Get Info display the same version
# that the in-app updater uses.
PLIST="$HERE/dist/Photo Tagger.app/Contents/Info.plist"
python3 - "$PLIST" "$BUNDLE_VERSION" <<'PY'
import pathlib
import plistlib
import sys

plist_path = pathlib.Path(sys.argv[1])
version = sys.argv[2]
with plist_path.open("rb") as f:
    info = plistlib.load(f)
info["CFBundleShortVersionString"] = version
info["CFBundleVersion"] = version
with plist_path.open("wb") as f:
    plistlib.dump(info, f)
PY

# ---- Installer package and drag-to-Applications disk image
SIGN_ARGS=()
if [ -n "${INSTALLER_SIGN:-}" ]; then
  SIGN_ARGS=(--sign "$INSTALLER_SIGN")
fi

rm -f "$HERE/dist/Photo Tagger.pkg" "$HERE/dist/Photo Tagger.dmg"
pkgbuild --component "$HERE/dist/Photo Tagger.app" \
  --install-location /Applications \
  --identifier io.github.phototagger \
  --version "$BUNDLE_VERSION" \
  "${SIGN_ARGS[@]}" \
  "$HERE/dist/Photo Tagger.pkg"

# ---- Create a drag-to-Applications DMG
DMG_STAGE="$WORK/dmg"
mkdir -p "$DMG_STAGE"

cp -R "$HERE/dist/Photo Tagger.app" "$DMG_STAGE/"
ln -s /Applications "$DMG_STAGE/Applications"

hdiutil create -volname "Photo Tagger" \
  -srcfolder "$DMG_STAGE" \
  -ov -format UDZO "$HERE/dist/Photo Tagger.dmg" >/dev/null

echo
echo "Done. Files are in: $HERE/dist"
echo "  Photo Tagger.app"
echo "  Photo Tagger.pkg"
echo "  Photo Tagger.dmg"
if [ "$APP_VERSION" = "dev" ]; then
  echo "WARNING: This is a DEVELOPMENT build. Do not upload it as a release."
else
  echo "Release version: $APP_VERSION"
  echo "GitHub release tag should be: v$APP_VERSION"
fi
