#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# pcs.sh <seconds> [extra qemu args] — boot, then sample registers 5 times through the monitor
Z=$(cd "$(dirname "$0")/.." && pwd); T=$1; shift
M=$(mktemp -u "${TMPDIR:-/tmp}/zmon.XXXXXX")
"$Z/qemu/src/build/qemu-system-arm" -M zune30 -kernel "$Z/firmware/v3.3/nk.bin" \
  -display none -serial null -monitor unix:$M,server,nowait "$@" &
P=$!; sleep "$T"
for i in 1 2 3 4 5; do printf 'info registers\n' | nc -U -w 1 $M | grep -E 'R12=|PSR' | tr '\n' ' '; echo; sleep 0.5; done
kill $P; wait $P 2>/dev/null; rm -f $M
