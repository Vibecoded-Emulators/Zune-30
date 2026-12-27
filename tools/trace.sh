#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# trace.sh <seconds> <outdir> [extra qemu args] — boot headless with code and
# device logging plus the CE debug-print plugin; summarise which modules ran,
# the CE debug output, and the most recent device accesses.
Z=$(cd "$(dirname "$0")/.." && pwd); T=$1; O=$2; shift 2
mkdir -p "$O"
B=$Z/qemu/src/build
"$B/qemu-system-arm" -M zune30 -kernel "$Z/firmware/v3.3/nk.bin" \
  -display none -monitor none -serial null \
  -plugin $B/contrib/plugins/libcedbg.dylib,addr=0x8822b438,addr=0x03f90ba8 \
  -d in_asm,unimp,guest_errors,plugin -D "$O/log" "$@" &
P=$!; sleep "$T"; kill $P 2>/dev/null; wait $P 2>/dev/null
echo "== modules (first-seen order)"
python3 -I "$Z/tools/tbmods.py" "$Z/firmware/v3.3/nk.raw" "$O/log" | awk '{print $2}' | tr '\n' ' '; echo
echo "== CE debug output"
grep '^\[ce\]' "$O/log" | cut -c1-200 | tail -30
echo "== last device accesses"
grep -E '^[a-z][a-z0-9._-]*[:\[]|^\[imx|^imx' "$O/log" | uniq -c | tail -25
