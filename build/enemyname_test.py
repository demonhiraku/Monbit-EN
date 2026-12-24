#!/usr/bin/env python3
"""Prove the enemy-name card-RAM trampoline (bank $68 $CC60, index 0) in the emulator.

Companion to build/reloc_test.py: runs a tiny BaseRAM program through the real page-1
bootstrap/dispatcher ($7919 -> $CD00 index 0 -> $CC60) with shipped build/bank68_install.bin
and a marker enemy-name table in bank $69 $B000:

  1. record[0] at bank $84 $D400 has tag  01 00 B0 00*11  -> must copy "Black Dragon\\0" to $9321
  2. record[1] at bank $84 $D44F has plain "Slime\\0"     -> must copy "Slime\\0" to $9330
  3. ZP $79/$7A and MPR5 must be preserved across both calls.

    python build/enemyname_test.py
"""
from __future__ import annotations

import argparse
import pathlib
import struct
import subprocess
import sys

PROG = 0x3000
OUT = 0x3A90
BOOT = 0x7919
WORK = 0x2000
BANK = 0x2000


def var_region(blob: bytes, name: str):
    pos = 0
    while pos < len(blob) - 6:
        ln = blob[pos]
        nm = blob[pos + 1:pos + 1 + ln]
        if 1 <= ln <= 64 and all(32 <= c < 127 for c in nm):
            sz = struct.unpack('<I', blob[pos + 1 + ln:pos + 5 + ln])[0]
            if sz and pos + 5 + ln + sz <= len(blob):
                if nm.decode() == name:
                    return pos + 5 + ln, sz
                pos += 5 + ln + sz
                continue
        pos += 1
    raise SystemExit(f'no {name} var')


class Emit:
    def __init__(self, base):
        self.b = bytearray()
        self.base = base

    def add(self, *bs):
        self.b += bytes(bs)

    def align(self, nibble):
        while (self.base + len(self.b)) & 0x0F != nibble:
            self.b.append(0xEA)

    def call_boot(self):
        self.add(0x20, BOOT & 0xFF, BOOT >> 8)

    def abs(self, op, addr):
        self.add(op, addr & 0xFF, addr >> 8)

    def zp(self, op, addr):
        assert 0 <= addr < 0x100
        self.add(op, addr)


def program():
    e = Emit(PROG)
    e.add(0xA2, 0xFF, 0x9A)               # ldx #$ff / txs
    e.add(0x78)                           # sei
    e.add(0xA9, 0x84, 0x53, 0x40)         # MPR6 = $84 (record bank, saved by boot in $792D)
    e.add(0xA9, 0x82, 0x53, 0x10)         # MPR4 = $82 (cell array window $8000-$9FFF)
    e.add(0xA9, 0x83, 0x53, 0x20)         # MPR5 = $83 (sentinel battle overlay bank)
    e.add(0xA9, 0x11); e.zp(0x85, 0x79)
    e.add(0xA9, 0x22); e.zp(0x85, 0x7A)

    # Clear destination cells in BaseRAM $3A00 / $3A10 (always writable, avoids CD-RAM write quirks)
    # 1) tagged record at $D400 -> destination $3A00
    e.add(0xA9, 0x00); e.zp(0x85, 0x05)
    e.add(0xA9, 0xD4); e.zp(0x85, 0x06)
    e.add(0xA9, 0x00); e.zp(0x85, 0xF8)
    e.add(0xA9, 0x3A); e.zp(0x85, 0xF9)
    e.align(0xE)                          # site low nibble E -> return low nibble 0 -> idx 0 enemyname
    e.call_boot()
    e.add(0x43, 0x20)                     # tma #$20 -> check MPR5 restored ($83)
    e.abs(0x8D, OUT + 0)
    e.zp(0xA5, 0x79); e.abs(0x8D, OUT + 1)
    e.zp(0xA5, 0x7A); e.abs(0x8D, OUT + 2)

    # 2) plain ASCII record at $D44F -> destination $3A10
    e.add(0xA9, 0x4F); e.zp(0x85, 0x05)
    e.add(0xA9, 0xD4); e.zp(0x85, 0x06)
    e.add(0xA9, 0x10); e.zp(0x85, 0xF8)
    e.add(0xA9, 0x3A); e.zp(0x85, 0xF9)
    e.align(0xE)
    e.call_boot()
    e.add(0x43, 0x20)                     # tma #$20 -> check MPR5 restored ($83)
    e.abs(0x8D, OUT + 3)
    e.zp(0xA5, 0x79); e.abs(0x8D, OUT + 4)
    e.zp(0xA5, 0x7A); e.abs(0x8D, OUT + 5)

    e.add(0xA9, 0xAA); e.abs(0x8D, OUT + 15)  # done marker
    spin = PROG + len(e.b)
    e.abs(0x4C, spin)
    return bytes(e.b)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--state', default='build/bj_disc.raw')
    ap.add_argument('--card', default='build/vendor/stocksys')
    ap.add_argument('--frames', type=int, default=8)
    a = ap.parse_args()

    blob = bytearray(pathlib.Path(a.state).read_bytes())
    bank68 = pathlib.Path('build/bank68_install.bin').read_bytes()
    if len(bank68) != BANK:
        raise SystemExit(f'bank68_install.bin is {len(bank68)} B, expected {BANK}')

    so, ssz = var_region(bytes(blob), 'SysCardRAM')
    if ssz < 24 * BANK:
        raise SystemExit(f'SysCardRAM is {ssz} B')
    blob[so:so + BANK] = bank68
    # Bank $69 upper half ($B000) sits at SysCardRAM + BANK (bank $69) + 0x1000
    b69_tbl = so + BANK + 0x1000
    name1 = b'Black Dragon\x00'
    blob[b69_tbl:b69_tbl + len(name1)] = name1

    # Bank $84 records in CDRAM: $D400 (tagged -> $B000) and $D44F (plain "Slime")
    co, csz = var_region(bytes(blob), 'CDRAM')
    cdr = bytearray(blob[co:co + csz])
    r0 = (0x84 - 0x80) * BANK + 0x1400 + 0x41
    cdr[r0:r0 + 14] = bytes([0x01, 0x00, 0xB0]) + bytes(11)
    r1 = (0x84 - 0x80) * BANK + 0x144F + 0x41
    cdr[r1:r1 + 14] = b'Slime' + bytes(9)
    blob[co:co + csz] = cdr

    o, sz = var_region(bytes(blob), 'BaseRAM')
    ram = bytearray(blob[o:o + sz])
    prog = program()
    ram[PROG - WORK:PROG - WORK + len(prog)] = prog
    ram[0x3A00 - WORK:0x3A00 - WORK + 32] = bytes(32)
    ram[OUT - WORK:OUT - WORK + 16] = bytes(16)
    blob[o:o + sz] = ram
    po, _ = var_region(bytes(blob), 'PC')
    blob[po:po + 2] = struct.pack('<H', PROG)
    pathlib.Path('build/enemyname_test.raw').write_bytes(bytes(blob))

    r = subprocess.run([sys.executable, 'build/pceharness.py', '--state', 'build/enemyname_test.raw',
                        '--frames', str(a.frames), '--sysdir', a.card, '--ram',
                        'build/enemyname_test_ram.bin'],
                       cwd='C:/AIProject', capture_output=True, text=True, timeout=180)
    if 'loaded' not in (r.stdout + r.stderr):
        print(r.stdout[-800:], r.stderr[-800:])
        raise SystemExit('state rejected')
    got = pathlib.Path('build/enemyname_test_ram.bin').read_bytes()
    out = got[OUT - WORK:OUT - WORK + 16]
    c0 = got[0x3A00 - WORK:0x3A00 - WORK + 15]
    c1 = got[0x3A10 - WORK:0x3A10 - WORK + 15]
    checks = [
        ('marker $AA', out[15], 0xAA),
        ('tagged MPR5 restored $83', out[0], 0x83),
        ('tagged ZP $79 restored $11', out[1], 0x11),
        ('tagged ZP $7A restored $22', out[2], 0x22),
        ('tagged cell = Black Dragon\\0', c0[:13], b'Black Dragon\x00'),
        ('plain MPR5 restored $83', out[3], 0x83),
        ('plain ZP $79 restored $11', out[4], 0x11),
        ('plain ZP $7A restored $22', out[5], 0x22),
        ('plain cell = Slime\\0', c1[:6], b'Slime\x00'),
    ]
    bad = 0
    for label, gv, exp in checks:
        ok = gv == exp
        bad += not ok
        print(f'  {label:32s} got={gv!r} want={exp!r} {"ok" if ok else "FAIL"}')
    print('PASS' if not bad else f'FAIL ({bad})')
    return 0 if not bad else 1


if __name__ == '__main__':
    raise SystemExit(main())
