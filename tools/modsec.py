#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""modsec.py <nk.raw> <module> <outdir> — write each section of a ROM module,
decompressed, as <outdir>/<module>.sec<N>.<realaddr>.bin"""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cedecomp

IMG = 0x88200000
img = open(sys.argv[1], 'rb').read()
want, outdir = sys.argv[2].lower(), sys.argv[3]
os.makedirs(outdir, exist_ok=True)
romhdr = struct.unpack_from('<I', img, 0x44)[0] - IMG
nummods = struct.unpack_from('<17I', img, romhdr)[4]
for i in range(nummods):
    _, _, _, _, name, e32, o32, _ = struct.unpack_from('<8I', img, romhdr + 84 + i * 32)
    n = img[name - IMG:img.index(0, name - IMG)].decode()
    if n.lower() != want:
        continue
    for k in range(struct.unpack_from('<H', img, e32 - IMG)[0]):
        vsize, rva, psize, dataptr, real, flags = struct.unpack_from('<6I', img, o32 - IMG + k * 24)
        raw = img[dataptr - IMG:dataptr - IMG + psize]
        if flags & 0x2000:
            total = int.from_bytes(raw[:3], 'little')
            raw = cedecomp.decompress(raw, total)
        p = os.path.join(outdir, f'{n}.sec{k}.{real:08x}.bin')
        open(p, 'wb').write(raw)
        print(p, hex(len(raw)), hex(flags))
