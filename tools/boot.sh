#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# boot.sh <seconds> <outdir> [extra qemu args]  — boot nk.bin headless, log unimplemented accesses
Z=$(cd "$(dirname "$0")/.." && pwd); T=$1; O=$2; shift 2
mkdir -p "$O"
"$Z/qemu/src/build/qemu-system-arm" -M zune30 -kernel "$Z/firmware/v3.3/nk.bin" \
  -display none -monitor none \
  -serial file:$O/uart1.txt -serial file:$O/uart2.txt -serial file:$O/uart3.txt \
  -serial file:$O/uart4.txt -serial file:$O/uart5.txt \
  -d unimp,guest_errors -D $O/unimp.log "$@" &
P=$!; sleep "$T"; kill $P 2>/dev/null; wait $P 2>/dev/null
for f in $O/uart*.txt; do [ -s $f ] && { echo "== $f"; head -c 2000 $f; echo; }; done
echo "unimp lines: $(wc -l < $O/unimp.log)"
