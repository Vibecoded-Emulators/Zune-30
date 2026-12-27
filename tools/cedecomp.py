#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Windows CE 5 ROM decompression (romimage's LZX variant), written from the
public LZX format description.

Compressed stream layout:
  u24 uncompressed size, then u24 end offsets of each block (the table has
  ((size-1)>>12)+2 entries including the first one), then per block:
  u32 window bits, u32 output size, u32 compressed size, u32 output size,
  followed by an independent LZX bitstream that decodes to <= 4096 bytes.

usage as a module: decompress(data, size) -> bytes
usage as a tool:   cedecomp.py nk.raw outdir   (extracts every ROM file)
"""
import struct, sys, os

EXTRA = [0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9,
         10, 10, 11, 11, 12, 12, 13, 13, 14, 14, 15, 15, 16, 16] + [17] * 15
BASE = [0]
for e in EXTRA[:-1]:
    BASE.append(BASE[-1] + (1 << e))
SLOTS = {15: 30, 16: 32, 17: 34, 18: 36, 19: 38, 20: 42, 21: 50}


class Bits:
    """LZX bit reader: 16-bit little-endian words, consumed MSB first."""
    def __init__(self, data, pos, end):
        self.d, self.p, self.end = data, pos, end
        self.buf, self.n = 0, 0

    def fill(self, need):
        while self.n < need:
            if self.p + 1 < self.end:
                w = self.d[self.p] | (self.d[self.p + 1] << 8)
            else:
                w = 0
            self.p += 2
            self.buf = (self.buf << 16) | w
            self.n += 16

    def peek(self, k):
        self.fill(k)
        return (self.buf >> (self.n - k)) & ((1 << k) - 1)

    def drop(self, k):
        self.n -= k
        self.buf &= (1 << self.n) - 1

    def read(self, k):
        if k == 0:
            return 0
        v = self.peek(k)
        self.drop(k)
        return v

    def align(self):
        """Discard to the next 16-bit boundary; return the byte position."""
        # Bits still buffered beyond the current word are given back.
        self.drop(self.n % 16)
        back = self.n // 16
        self.p -= 2 * back
        self.buf, self.n = 0, 0
        return self.p


class Huff:
    """Canonical Huffman decoder via a 16-bit lookup table."""
    def __init__(self, lens):
        self.tab = [None] * 65536
        code = 0
        maxl = max(lens) if lens else 0
        if maxl == 0:
            return
        for L in range(1, 17):
            for sym, l in enumerate(lens):
                if l == L:
                    lo = code << (16 - L)
                    hi = (code + 1) << (16 - L)
                    if hi > 65536:
                        raise ValueError("over-subscribed Huffman code")
                    self.tab[lo:hi] = [(sym, L)] * (hi - lo)
                    code += 1
            code <<= 1

    def sym(self, bits):
        e = self.tab[bits.peek(16)]
        if e is None:
            raise ValueError("bad Huffman code")
        bits.drop(e[1])
        return e[0]


def read_lengths(bits, lens, first, last):
    pre = Huff([bits.read(4) for _ in range(20)])
    x = first
    while x < last:
        z = pre.sym(bits)
        if z == 17:
            run = bits.read(4) + 4
            lens[x:x + run] = [0] * run
            x += run
        elif z == 18:
            run = bits.read(5) + 20
            lens[x:x + run] = [0] * run
            x += run
        elif z == 19:
            run = bits.read(1) + 4
            z = pre.sym(bits)
            v = (lens[x] + 17 - z) % 17
            lens[x:x + run] = [v] * run
            x += run
        else:
            lens[x] = (lens[x] + 17 - z) % 17
            x += 1


def lzx_block(data, pos, end, wbits, outlen):
    """Decode one independent LZX stream of outlen bytes."""
    bits = Bits(data, pos, end)
    nmain = 256 + (SLOTS[wbits] << 3)
    main_lens = [0] * nmain
    len_lens = [0] * 249
    out = bytearray()
    r0 = r1 = r2 = 1
    e8 = bits.read(1)
    e8size = 0
    if e8:
        e8size = (bits.read(16) << 16) | bits.read(16)
    while len(out) < outlen:
        btype = bits.read(3)
        blen = (bits.read(16) << 8) | bits.read(8)
        if btype in (1, 2):
            align = Huff([bits.read(3) for _ in range(8)]) if btype == 2 else None
            read_lengths(bits, main_lens, 0, 256)
            read_lengths(bits, main_lens, 256, nmain)
            main = Huff(main_lens)
            read_lengths(bits, len_lens, 0, 249)
            lent = Huff(len_lens) if any(len_lens) else None
            stop = len(out) + blen
            while len(out) < stop:
                s = main.sym(bits)
                if s < 256:
                    out.append(s)
                    continue
                s -= 256
                mlen = s & 7
                if mlen == 7:
                    mlen += lent.sym(bits)
                mlen += 2
                slot = s >> 3
                if slot > 2:
                    extra = EXTRA[slot]
                    off = BASE[slot] - 2
                    if btype == 2 and extra >= 3:
                        if extra > 3:
                            off += bits.read(extra - 3) << 3
                        off += align.sym(bits)
                    elif extra:
                        off += bits.read(extra)
                    else:
                        off = 1
                    r2, r1, r0 = r1, r0, off
                elif slot == 0:
                    off = r0
                elif slot == 1:
                    off = r1
                    r1, r0 = r0, off
                else:
                    off = r2
                    r2, r0 = r0, off
                start = len(out) - off
                if start < 0:
                    raise ValueError("match before start of block")
                for i in range(mlen):
                    out.append(out[start + i])
        elif btype == 3:
            p = bits.align()
            r0, r1, r2 = struct.unpack_from("<3I", data, p)
            p += 12
            out += data[p:p + blen]
            p += blen + (blen & 1)
            bits = Bits(data, p, end)
        else:
            raise ValueError(f"bad LZX block type {btype}")
    out = out[:outlen]
    if e8 and outlen >= 10:
        i = 0
        while i < outlen - 10:
            if out[i] == 0xE8:
                a = struct.unpack_from("<i", out, i + 1)[0]
                if -i <= a < e8size:
                    a = a - i if a >= 0 else a + e8size
                    struct.pack_into("<i", out, i + 1, a)
                i += 4
            i += 1
    return bytes(out)


def decompress(data, size):
    total = int.from_bytes(data[0:3], "little")
    nblk = ((total - 1) >> 12) + 2 if total else 2
    ends = [int.from_bytes(data[3 * i:3 * i + 3], "little") for i in range(nblk)]
    pos = 3 * nblk
    out = bytearray()
    for k in range(1, nblk):
        end = ends[k]
        wbits, olen, clen, _ = struct.unpack_from("<4I", data, pos)
        out += lzx_block(data, pos + 16, end, wbits, olen)
        pos = end
    if len(out) != size:
        raise ValueError(f"got {len(out)} bytes, expected {size}")
    return bytes(out)


def main():
    IMG = 0x88200000
    img = open(sys.argv[1], "rb").read()
    outdir = sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    romhdr = struct.unpack_from("<I", img, 0x44)[0] - IMG
    r = struct.unpack_from("<17I", img, romhdr)
    nummods, numfiles = r[4], r[12]
    ftoc = romhdr + 84 + nummods * 32
    for i in range(numfiles):
        attr, _, _, real, comp, namep, load = struct.unpack_from("<7I", img, ftoc + i * 28)
        o = namep - IMG
        name = img[o:img.index(0, o)].decode("latin1")
        data = img[load - IMG:load - IMG + comp]
        if attr & 0x800:
            try:
                data = decompress(data, real)
            except ValueError as e:
                print(f"{name}: {e}")
                continue
        open(os.path.join(outdir, name), "wb").write(data)
        print(f"{name:32} {len(data)}")


if __name__ == "__main__":
    main()
