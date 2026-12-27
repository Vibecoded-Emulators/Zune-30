#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""fb2png.py <raw> <out.png> [width height] — RGB565 little-endian framebuffer to PNG."""
import sys, zlib, struct
b = open(sys.argv[1], 'rb').read()
w, h = (int(sys.argv[3]), int(sys.argv[4])) if len(sys.argv) > 4 else (320, 240)
rows = []
for y in range(h):
    r = bytearray(b'\0')
    for x in range(w):
        o = 2 * (y * w + x); p = b[o] | b[o + 1] << 8
        r += bytes(((p >> 11) << 3, ((p >> 5) & 63) << 2, (p & 31) << 3))
    rows.append(bytes(r))
def ch(t, d): return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
open(sys.argv[2], 'wb').write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
                              + ch(b'IDAT', zlib.compress(b''.join(rows))) + ch(b'IEND', b''))
print('nonzero bytes:', sum(1 for x in b if x))
