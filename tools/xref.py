#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""xref.py <raw> <base> <target> — find ARM BL/B instructions that reach target."""
import struct, sys
d = open(sys.argv[1], 'rb').read(); base = int(sys.argv[2], 16); t = int(sys.argv[3], 16)
for o in range(0, len(d) - 3, 4):
    w = struct.unpack_from('<I', d, o)[0]
    if (w >> 25) & 7 == 5 and (w >> 28) != 0xF:
        off = w & 0xFFFFFF
        if off & 0x800000: off -= 0x1000000
        if base + o + 8 + off * 4 == t:
            print(hex(base + o), 'bl' if w & (1 << 24) else 'b')
    if w == t:
        print(hex(base + o), 'literal')
