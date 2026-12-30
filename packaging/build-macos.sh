#!/bin/bash
# Build dist/Rufina-macOS-<arch>.dmg. Run on a Mac, with python3 3.11 or newer.
set -euo pipefail
cd "$(dirname "$0")/.."
version="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' src/rufina/__init__.py)"
case "$(uname -m)" in arm64) arch=AppleSilicon ;; *) arch=Intel ;; esac
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
python3 -m venv "$work/venv"
# Newer PySide6 releases only run on the newest macOS. 6.10 runs on 13 and up.
"$work/venv/bin/pip" install --quiet --disable-pip-version-check "PySide6-Essentials~=6.10.1" pyinstaller

"$work/venv/bin/python" packaging/make_icon.py "$work/Rufina.iconset"
iconutil -c icns -o "$work/Rufina.icns" "$work/Rufina.iconset"
"$work/venv/bin/pyinstaller" --noconfirm --log-level WARN --windowed --name Rufina \
  --icon "$work/Rufina.icns" --osx-bundle-identifier io.github.bloodshedromance.rufina \
  --paths src --add-data "$PWD/src/rufina/rufina.svg:rufina" \
  --hidden-import PySide6.QtSvg --hidden-import rufina.macos \
  --distpath "$work/dist" --workpath "$work/build" --specpath "$work" packaging/launcher.py

app="$work/dist/Rufina.app"
plist="$app/Contents/Info.plist"
# The oldest system this runs on is decided by the Python and Qt builds inside.
minimum="$(find "$app/Contents" -type f \( -name '*.dylib' -o -name '*.so' -o -perm -u+x \) -print0 |
  xargs -0 -n1 otool -l 2>/dev/null | awk '$1 == "minos" {print $2}' | sort -t. -k1,1n -k2,2n | tail -n1)"
if [ "${minimum%%.*}" -gt 13 ]; then
  echo "Something in the app needs macOS $minimum; it should run on 13." >&2
  exit 1
fi
plutil -replace CFBundleShortVersionString -string "$version" "$plist"
plutil -replace CFBundleVersion -string "$version" "$plist"
plutil -replace LSMinimumSystemVersion -string "$minimum" "$plist"
plutil -replace NSHumanReadableCopyright -string "GNU GPL, version 3 or later" "$plist"
plutil -replace NSRemovableVolumesUsageDescription -string \
  "Rufina needs this to write to the USB stick you choose." "$plist"
# An ad hoc signature. Apple Silicon refuses to run code without one.
codesign --force --deep --sign - "$app"
codesign --verify --deep --strict "$app"

mkdir "$work/dmg"
cp -R "$app" "$work/dmg/"
ln -s /Applications "$work/dmg/Applications"
mkdir -p dist
out="dist/Rufina-macOS-$arch.dmg"
for try in 1 2 3; do  # hdiutil fails now and then with "resource busy"
  hdiutil create -quiet -ov -volname Rufina -srcfolder "$work/dmg" -format ULFO "$out" && break
  [ "$try" -lt 3 ] && sleep 5
done
echo "Built $out for macOS $minimum or newer"
ls -l "$out"
