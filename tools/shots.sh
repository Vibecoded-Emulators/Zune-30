#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# shots.sh <outdir> <t1> [t2 ...] [-- extra qemu args] — boot headless, take a monitor
# screendump (PNG) at each time in seconds after start, also log device accesses.
Z=$(cd "$(dirname "$0")/.." && pwd); O=$1; shift; mkdir -p "$O"
T=""; while [ $# -gt 0 ] && [ "$1" != "--" ]; do T="$T $1"; shift; done; [ "$1" = "--" ] && shift
M=$(mktemp -u "${TMPDIR:-/tmp}/zmon.XXXXXX")
"$Z/qemu/src/build/qemu-system-arm" -M zune30 -kernel "$Z/firmware/v3.3/nk.bin" \
  -display none -serial null -monitor unix:$M,server,nowait -d unimp,guest_errors -D "$O/unimp.log" "$@" &
P=$!; prev=0
for t in $T; do sleep $((t - prev)); prev=$t
  printf 'screendump "%s/shot%03d.png" -f png\n' "$O" "$t" | nc -U -w 2 $M >/dev/null; done
kill $P; wait $P 2>/dev/null; rm -f $M; ls "$O"
