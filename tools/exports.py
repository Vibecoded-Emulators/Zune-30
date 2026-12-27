#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""exports.py <nk.raw> <module> [addr...] — list a ROM module's exports, or name the export nearest below each real address."""
import struct, sys
d = open(sys.argv[1], 'rb').read(); base = 0x88200000
romhdr = struct.unpack_from('<I', d, 0x44)[0] - base
nummods = struct.unpack_from('<17I', d, romhdr)[4]
for i in range(nummods):
    attrs, _, _, size, name, e32, o32, load = struct.unpack_from('<8I', d, romhdr + 84 + i * 32)
    if d[name - base:d.index(0, name - base)].decode() == sys.argv[2]: break
e = e32 - base
objcnt, = struct.unpack_from('<H', d, e)
vbase, = struct.unpack_from('<I', d, e + 8)
exp_rva, exp_size = struct.unpack_from('<II', d, e + 36)   # e32_unit[EXP] after timestamp
secs = [struct.unpack_from('<6I', d, o32 - base + k * 24) for k in range(objcnt)]
def rd(va, n):
    for vsize, rva, psize, dataptr, realaddr, flags in secs:
        if realaddr <= va < realaddr + psize:
            if flags & 0x2000: raise SystemExit('compressed section')
            o = dataptr - base + va - realaddr
            return d[o:o + n]
    raise SystemExit(f'unmapped {va:#x}')
ed = rd(vbase + exp_rva, 40)
_, _, _, _, nbase, nfunc, nname, afunc, aname, aord = struct.unpack_from('<10I', ed)
funcs = struct.unpack('<%dI' % nfunc, rd(vbase + afunc, 4 * nfunc))
names = struct.unpack('<%dI' % nname, rd(vbase + aname, 4 * nname))
ords = struct.unpack('<%dH' % nname, rd(vbase + aord, 2 * nname))
label = {}
for n, o in zip(names, ords):
    s = rd(vbase + n, 80); label[o] = s[:s.index(0)].decode()
table = sorted((vbase + f, label.get(i, f'#{i + nbase}')) for i, f in enumerate(funcs) if f)
if len(sys.argv) == 3:
    for a, n in table: print(f'{a:#010x} {n}')
for q in sys.argv[3:]:
    q = int(q, 16); best = max((t for t in table if t[0] <= q), default=None)
    print(hex(q), best and (hex(best[0]), best[1]))
