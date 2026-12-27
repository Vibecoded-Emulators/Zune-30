#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Build the small ffmpeg that Zune.app carries: it reads the usual video
# formats and writes only what the Zune plays (WMV 8 with WMA sound).
# LGPL parts only; uses nothing outside macOS.  Result: zune30/src/ffmpeg/ffmpeg
set -eu
root=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
version=9.1
sum=1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433
work=$root/src/ffmpeg
tar=$work/ffmpeg-$version.tar.xz
mkdir -p "$work"
[ -f "$tar" ] || curl -fL -o "$tar" "https://ffmpeg.org/releases/ffmpeg-$version.tar.xz"
echo "$sum  $tar" | shasum -a 256 -c -
[ -d "$work/ffmpeg-$version" ] || tar -xf "$tar" -C "$work"
cd "$work/ffmpeg-$version"
./configure --cc=clang --arch=arm64 \
    --extra-cflags=-mmacosx-version-min=14.4 --extra-ldflags=-mmacosx-version-min=14.4 \
    --disable-autodetect --enable-videotoolbox --enable-zlib --disable-network \
    --disable-doc --disable-debug --disable-ffplay --disable-ffprobe \
    --disable-encoders --enable-encoder=wmv2,wmav2,mjpeg,rawvideo,pcm_s16le \
    --disable-muxers --enable-muxer=asf,image2,rawvideo,wav,null \
    --disable-protocols --enable-protocol=file,pipe \
    --disable-indevs --disable-outdevs --enable-indev=lavfi
make -j"$(sysctl -n hw.ncpu)" ffmpeg
strip -o "$work/ffmpeg" ffmpeg
cp COPYING.LGPLv2.1 "$work/COPYING.LGPLv2.1"
"$work/ffmpeg" -hide_banner -L | head -3
otool -L "$work/ffmpeg"
