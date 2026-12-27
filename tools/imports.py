#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""imports.py <nk.raw> [module...] — list the DLLs each ROM module imports."""
import struct, sys
d = open(sys.argv[1], 'rb').read(); base = 0x88200000
romhdr = struct.unpack_from('<I', d, 0x44)[0] - base
nummods = struct.unpack_from('<17I', d, romhdr)[4]
def cstr(va): o = va - base; return d[o:d.index(0, o)].decode('latin1')
want = [w.lower() for w in sys.argv[2:]]
for i in range(nummods):
    attrs, _, _, size, name, e32, o32, load = struct.unpack_from('<8I', d, romhdr + 84 + i * 32)
    mname = cstr(name)
    if want and mname.lower() not in want: continue
    e = e32 - base
    objcnt, = struct.unpack_from('<H', d, e)
    vbase, = struct.unpack_from('<I', d, e + 8)
    imp_rva, imp_size = struct.unpack_from('<II', d, e + 44)
    secs = [struct.unpack_from('<6I', d, o32 - base + k * 24) for k in range(objcnt)]
    def rd(va, n):
        for vsize, rva, psize, dataptr, realaddr, flags in secs:
            if realaddr <= va < realaddr + min(psize, vsize) and not flags & 0x2000:
                o = dataptr - base + va - realaddr; return d[o:o + n]
        return None
    libs = []
    if imp_rva:
        p = vbase + imp_rva
        while True:
            ent = rd(p, 20)
            if ent is None: libs.append('<compressed?>'); break
            ilt, ts, fwd, nrva, iat = struct.unpack('<5I', ent)
            if nrva == 0: break
            s = rd(vbase + nrva, 64); libs.append(s[:s.index(0)].decode() if s else '?')
            p += 20
    print(f'{mname:24} {", ".join(libs)}')
