#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""mkdisk.py <out.raw> <size GiB> [os partition MiB]

Make a sparse raw disk image for the Zune 30 emulator: an MBR with two
FAT32 partitions, mounted by Windows CE as "\\Hard Disk" (OS partition) and
"\\Hard Disk2" (data partition).  Convert with
  qemu-img convert -f raw -O qcow2 out.raw out.qcow2
"""
import struct, sys

SECTOR = 512


def chs(lba):
    # LBA-only partitions: mark CHS as the maximum (0xFE 0xFF 0xFF).
    return b'\xfe\xff\xff'


# CE's partition driver (mspart.dll) names a partition after its volume label,
# cut at the first space, and opens partitions by that name.  Two labels with
# the same first word make it mount the first partition twice.
OS_LABEL, DATA_LABEL = 'ZUNEOS', 'ZUNEDATA'
assert OS_LABEL.split()[0] != DATA_LABEL.split()[0]


def fat32_format(f, start, nsect, label):
    spc = 64 if nsect * SECTOR > 16 * 2**30 else 8 if nsect * SECTOR < 2**30 else 32
    reserved, nfats = 32, 2
    # FAT size: solve for clusters so the FATs cover the data area.
    clusters = (nsect - reserved) // spc
    fatsz = (clusters * 4 + SECTOR - 1) // SECTOR
    while True:
        clusters = (nsect - reserved - nfats * fatsz) // spc
        need = ((clusters + 2) * 4 + SECTOR - 1) // SECTOR
        if need <= fatsz:
            break
        fatsz = need
    bs = bytearray(SECTOR)
    bs[0:3] = b'\xeb\x58\x90'
    bs[3:11] = b'MSWIN4.1'
    struct.pack_into('<HBHBHHBHHHII', bs, 11, SECTOR, spc, reserved, nfats,
                     0, 0, 0xF8, 0, 63, 255, start, nsect)
    struct.pack_into('<IHHIHH', bs, 36, fatsz, 0, 0, 2, 1, 6)
    struct.pack_into('<BBBI', bs, 64, 0x80, 0, 0x29, 0x5A554E45)
    bs[71:82] = label.encode().ljust(11)[:11]
    bs[82:90] = b'FAT32   '
    bs[510:512] = b'\x55\xaa'
    fsinfo = bytearray(SECTOR)
    struct.pack_into('<I', fsinfo, 0, 0x41615252)
    struct.pack_into('<III', fsinfo, 484, 0x61417272, clusters - 1, 3)
    fsinfo[510:512] = b'\x55\xaa'
    base = start * SECTOR
    for copy in (0, 6):                     # primary and backup boot sectors
        f.seek(base + copy * SECTOR); f.write(bs)
        f.seek(base + (copy + 1) * SECTOR); f.write(fsinfo)
    fat = struct.pack('<III', 0x0FFFFFF8, 0x0FFFFFFF, 0x0FFFFFFF)  # root = 2
    for i in range(nfats):
        f.seek(base + (reserved + i * fatsz) * SECTOR); f.write(fat)
    root = base + (reserved + nfats * fatsz) * SECTOR
    f.seek(root)
    f.write(bytes(SECTOR * spc))            # empty root directory cluster
    f.seek(root)
    ent = bytearray(32)
    ent[0:11] = label.encode().ljust(11)[:11]
    ent[11] = 0x08                          # volume label entry
    f.write(ent)
    return clusters


def main():
    out, gib = sys.argv[1], float(sys.argv[2])
    os_mib = int(sys.argv[3]) if len(sys.argv) > 3 else 512
    total = int(gib * 2**30) // SECTOR
    p1_start = 2048
    p1_len = os_mib * 2**20 // SECTOR
    p2_start = p1_start + p1_len
    p2_len = total - p2_start
    with open(out, 'wb') as f:
        f.truncate(total * SECTOR)
        mbr = bytearray(SECTOR)
        struct.pack_into('<I', mbr, 440, 0x5A554E45)
        for i, (st, ln) in enumerate(((p1_start, p1_len), (p2_start, p2_len))):
            e = b'\x00' + chs(st) + b'\x0c' + chs(st + ln - 1) + struct.pack('<II', st, ln)
            mbr[446 + 16 * i:446 + 16 * (i + 1)] = e
        mbr[510:512] = b'\x55\xaa'
        f.seek(0); f.write(mbr)
        c1 = fat32_format(f, p1_start, p1_len, OS_LABEL)
        c2 = fat32_format(f, p2_start, p2_len, DATA_LABEL)
    print(f'{out}: {total} sectors; OS {p1_len} sectors ({c1} clusters), '
          f'data {p2_len} sectors ({c2} clusters)')


main()
