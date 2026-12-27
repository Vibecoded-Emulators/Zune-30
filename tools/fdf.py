#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Dump a WinCE default.fdf registry as .reg-like text. usage: fdf.py default.fdf"""
import struct, sys
d = open(sys.argv[1], "rb").read()
pos = 8; stack = []; kinds = {}
T = {0: "none", 1: "sz", 2: "expand_sz", 3: "hex", 4: "dword", 7: "multi_sz"}
def u16s(b): return b.decode("utf-16-le").rstrip("\0")
while pos + 4 <= len(d):
    ln, kind = struct.unpack_from("<HH", d, pos)
    if ln == 0: break
    rec = d[pos:pos + ln + 4]
    if kind == 1:
        depth, nl = struct.unpack_from("<HH", rec, 4)
        name = u16s(rec[8:8 + 2 * nl])
        hive = ["HKEY_CLASSES_ROOT", "HKEY_CURRENT_USER", "HKEY_LOCAL_MACHINE", "HKEY_USERS"][depth]
        print(f"\n[{hive}\\{name}]")
    elif kind == 2:
        vt, nl, dl = struct.unpack_from("<HHH", rec, 4)
        name = u16s(rec[10:10 + 2 * nl]); data = rec[10 + 2 * nl:10 + 2 * nl + dl]
        if vt in (1, 2): v = '"' + u16s(data) + '"'
        elif vt == 7: v = "multi:" + "|".join(x for x in data.decode("utf-16-le").split("\0") if x)
        elif vt == 4 and dl == 4: v = f"dword:{struct.unpack('<I', data)[0]:08x}"
        else: v = f"hex({vt}):" + data.hex(",")
        print(f'  "{name or "@"}"={v}')
    else:
        print(f"  ?? kind {kind} len {ln}: {rec[:32].hex()}")
    pos += ln + 4
print(f"; end at {pos:#x} of {len(d):#x}", file=sys.stderr)
