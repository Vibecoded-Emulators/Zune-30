#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""List (and optionally dump raw) files in a WinCE ROM flat image.
usage: romfiles.py nk.raw [outdir]   (image base 0x88200000)"""
import struct, sys, os
BASE = 0x88200000
img = open(sys.argv[1], "rb").read()
romhdr = struct.unpack_from("<I", img, 0x44)[0] - BASE
r = struct.unpack_from("<17I", img, romhdr)
nummods, numfiles = r[4], r[12]
ftoc = romhdr + 84 + nummods * 32
def cstr(va):
    o = va - BASE; return img[o:img.index(0, o)].decode("latin1")
files = []
for i in range(numfiles):
    attr, t1, t2, real, comp, namep, load = struct.unpack_from("<7I", img, ftoc + i * 28)
    name = cstr(namep)
    files.append((name, attr, real, comp, load))
    print(f"{name:32} attr {attr:#06x} real {real:8} comp {comp:8} at {load:#010x}")
if len(sys.argv) > 2:
    os.makedirs(sys.argv[2], exist_ok=True)
    for name, attr, real, comp, load in files:
        o = load - BASE
        open(os.path.join(sys.argv[2], name), "wb").write(img[o:o + comp])
