#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""tbmods.py <nk.raw> <qemu in_asm log> — ROM modules whose code ran, in first-seen order
(by real address; XIP DLL code lives at 0x02000000-0x03ffffff, the kernel at 0x882xxxxx)."""
import re, sys, bisect
src = open(__file__.replace('tbmods.py', 'modmap.py')).read().split('if len(sys.argv) == 2')[0]
argv, sys.argv = sys.argv, sys.argv[:2]
exec(src)
code = sorted((s[4], s[4] + s[6], s[2]) for s in secs if s[5] & 0x20000000)
starts = [c[0] for c in code]
seen = {}
for n, line in enumerate(open(argv[2], errors='replace')):
    m = re.match(r'^0x([0-9a-f]{8}):', line)
    if not m: continue
    a = int(m.group(1), 16)
    i = bisect.bisect_right(starts, a) - 1
    if i >= 0 and a < code[i][1] and code[i][2] not in seen:
        seen[code[i][2]] = n
for name, n in seen.items(): print(f'{n:9} {name}')
