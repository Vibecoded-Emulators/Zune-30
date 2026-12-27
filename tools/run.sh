#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# run.sh [disk image] — run the Zune 30 emulator in a window.
# The disk defaults to disk/zune30.raw, created on first use (sparse, 30 GB).
# Add songs meanwhile with tools/zunemusic.py, which uses the gdb socket.
Z=$(cd "$(dirname "$0")/.." && pwd)
D=${1:-$Z/disk/zune30.raw}
[ -f "$D" ] || python3 -I "$Z/tools/mkdisk.py" "$D" 30
exec "$Z/qemu/src/build/qemu-system-arm" -M zune30,audiodev=snd \
  -audiodev coreaudio,id=snd \
  -kernel "$Z/firmware/v3.3/nk.bin" -drive file="$D",if=ide,format=raw \
  -gdb unix:"$Z/disk/.zune.sock",server=on,wait=off \
  -nic user,model=ks7010 -serial null -display cocoa,zoom-to-fit=on
