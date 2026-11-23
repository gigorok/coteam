#!/bin/sh
# Builds Coteam.app from main.swift, Info.plist and icon.png, into the given folder (default app/build).
set -eu
here=$(cd "$(dirname "$0")" && pwd)
out=${1:-$here/build}
app=$out/Coteam.app
rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
/usr/bin/swiftc -O "$here/main.swift" -o "$app/Contents/MacOS/Coteam"

cp "$here/Info.plist" "$app/Contents/Info.plist"
plutil -replace CoteamScript -string "$(dirname "$here")/coteam" "$app/Contents/Info.plist"

iconset=$(mktemp -d)/coteam.iconset
mkdir "$iconset"
for size in 16 32 128 256 512; do
  sips -z $size $size "$here/icon.png" --out "$iconset/icon_${size}x${size}.png" >/dev/null
  sips -z $((size * 2)) $((size * 2)) "$here/icon.png" --out "$iconset/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$iconset" -o "$app/Contents/Resources/coteam.icns"
rm -rf "$(dirname "$iconset")"

codesign --force --sign - "$app"
echo "$app"
