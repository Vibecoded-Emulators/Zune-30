#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Build Zune.app into zune30/dist.  The app runs the emulator, firmware, disk
# and tools of this project folder, so rebuild it if the folder moves.
# usage: build.sh [output folder]
set -eu
cd -- "$(dirname -- "$0")"
here=$(pwd -P)
root=$(dirname "$here")
out=${1:-$root/dist}
build=$(mktemp -d)
trap 'rm -rf "$build"' EXIT

# The newest SDK that the installed Swift can read
if [ -z "${SDKROOT:-}" ]; then
    for sdk in /Library/Developer/CommandLineTools/SDKs/MacOSX14.*.sdk; do SDKROOT=$sdk; done
    [ -d "${SDKROOT:-}" ] || SDKROOT=$(xcrun --show-sdk-path)
fi
overlay=
duplicate=/Library/Developer/CommandLineTools/usr/include/swift/module.modulemap
if [ -f "$duplicate" ] && [ -f "${duplicate%/*}/bridging.modulemap" ]; then
    : > "$build/empty.modulemap"
    printf '{"version":0,"case-sensitive":"false","roots":[{"type":"file","name":"%s","external-contents":"%s"}]}\n' \
        "$duplicate" "$build/empty.modulemap" > "$build/overlay.yaml"
    overlay="-vfsoverlay $build/overlay.yaml -Xcc -ivfsoverlay -Xcc $build/overlay.yaml"
fi
# shellcheck disable=SC2086
compile() { swiftc -O -sdk "$SDKROOT" -target arm64-apple-macos14.4 $overlay "$@"; }

compile -module-name Zune Sources/*.swift -o "$build/Zune"
compile Helpers/zunephoto.swift -o "$build/zunephoto"
[ -x "$root/src/ffmpeg/ffmpeg" ] || ./build-ffmpeg.sh
compile make-icon.swift -o "$build/make-icon"
"$build/make-icon" "$build/icon.iconset"
iconutil -c icns "$build/icon.iconset" -o "$build/icon.icns"

app="$build/Zune.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" "$app/Contents/Helpers" "$out"
cp "$build/Zune" "$app/Contents/MacOS/Zune"
cp "$build/zunephoto" "$root/src/ffmpeg/ffmpeg" "$app/Contents/Helpers/"
cp "$root/src/ffmpeg/COPYING.LGPLv2.1" "$app/Contents/Resources/ffmpeg-license.txt"
cp "$build/icon.icns" "$app/Contents/Resources/icon.icns"
cp Resources/Info.plist "$app/Contents/Info.plist"
plutil -replace ZuneRoot -string "$root" "$app/Contents/Info.plist"
codesign --force --sign - --timestamp=none "$app/Contents/Helpers/zunephoto" "$app/Contents/Helpers/ffmpeg"
codesign --force --sign - --timestamp=none "$app"
rm -rf "$out/Zune.app"
mv "$app" "$out/Zune.app"
echo "Built $out/Zune.app"
