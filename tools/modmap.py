#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""modmap.py <nk.raw> [address...] — list ROM module sections, or name the module holding each address."""
import struct, sys
d = open(sys.argv[1], 'rb').read(); base = 0x88200000
romhdr = struct.unpack_from('<I', d, 0x44)[0] - base
nummods = struct.unpack_from('<17I', d, romhdr)[4]
toc = romhdr + 84
secs = []
for i in range(nummods):
    attrs, _, _, size, name, e32, o32, load = struct.unpack_from('<8I', d, toc + i * 32)
    n = d[name - base:d.index(0, name - base)].decode()
    objcnt = struct.unpack_from('<H', d, e32 - base)[0]
    for k in range(objcnt):
        vsize, rva, psize, dataptr, realaddr, flags = struct.unpack_from('<6I', d, o32 - base + k * 24)
        secs.append((dataptr, dataptr + psize, n, k, realaddr, flags, vsize))
if len(sys.argv) == 2:
    for s in sorted(secs): print(f'{s[0]:#010x}-{s[1]:#010x} {s[2]} sec{s[3]} real {s[4]:#010x} flags {s[5]:#x} vsize {s[6]:#x}')
for a in sys.argv[2:]:
    a = int(a, 16)
    hit = [s for s in secs if s[0] <= a < s[1]]
    print(hex(a), [(h[2], h[3], hex(h[5]), hex(a - h[0] + h[4])) for h in hit])
