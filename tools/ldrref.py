#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""ldrref.py <raw> <base> <literal address> — find PC-relative LDRs of a literal."""
import struct, sys
d = open(sys.argv[1], 'rb').read(); base = int(sys.argv[2], 16); t = int(sys.argv[3], 16)
lo = max(0, t - base - 4100)
for o in range(lo & ~3, t - base, 4):
    w = struct.unpack_from('<I', d, o)[0]
    if (w & 0x0F7F0000) == 0x051F0000:   # LDR Rd, [PC, #+/-imm]
        imm = w & 0xFFF
        a = base + o + 8 + (imm if w & (1 << 23) else -imm)
        if a == t: print(hex(base + o), 'r%d' % ((w >> 12) & 15))
