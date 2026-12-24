"""Prove the relocated-text redirect in subs_msg (bank $68) in the emulator, without the game.

This is the companion to tramp_test.py: it executes a tiny program in BaseRAM through the real
page-1 bootstrap/dispatcher, calling index A (subs_msg) with a pointer into bank $85:

  1. source pointer $A400 holds the 5-byte stub  1E 02 65 01 A0
        -> subs_msg must return A=$00, X=$A0, BASE=$65, and restore ZP $79/$7A
  2. source pointer $A500 holds an ordinary record (no stub)
        -> subs_msg must return A=$00, X=$A5, BASE=$80 unchanged

The raw state is only a carrier for BaseRAM/machine code: bank $68 is replaced with the shipped
bank68_install.bin and card-RAM bank $6A is filled with a marker, so the test reads what the built
helpers actually do.  (The real boot loader is checked separately by reloc_boot_check2.json.)

    python build/reloc_test.py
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
    e.add(0xA9, 0x68, 0x53, 0x40)         # lda #$68 / tam #$40 (map bank $68)
    e.add(0xA9, 0xAA)
    e.abs(0x8D, OUT + 15)                 # marker: program ran

    # 1) stub at $A400 (bank $85)
    e.add(0xA9, 0x11)
    e.zp(0x85, 0x79)
    e.add(0xA9, 0x22)
    e.zp(0x85, 0x7A)
    e.add(0xA9, 0x00)                     # A = pointer low
    e.add(0xA2, 0xA4)                     # X = pointer high ($A4 -> bank $85 $A400)
    e.align(0x8)                          # site low nibble 8 -> return low nibble A -> idx A subs_msg
    e.call_boot()
    e.abs(0x8D, OUT + 0)                  # A = redirected low ($00)
    e.abs(0x8E, OUT + 1)                  # X = redirected high ($A0)
    e.abs(0xAD, 0x7933)
    e.abs(0x8D, OUT + 2)                  # BASE = $65
    e.zp(0xA5, 0x79)
    e.abs(0x8D, OUT + 3)                  # old ZP $79 restored ($11)
    e.zp(0xA5, 0x7A)
    e.abs(0x8D, OUT + 4)                  # old ZP $7A restored ($22)

    # 2) ordinary record at $A500 (bank $85)
    e.add(0xA9, 0x00)
    e.add(0xA2, 0xA5)
    e.align(0x8)
    e.call_boot()
    e.abs(0x8D, OUT + 5)                  # A = $00 unchanged
    e.abs(0x8E, OUT + 6)                  # X = $A5 unchanged
    e.abs(0xAD, 0x7933)
    e.abs(0x8D, OUT + 7)                  # BASE = $80 unchanged

    # 3) stub at $6400 (bank $81 at MPR3, page 1)
    e.add(0xA9, 0x11)
    e.zp(0x85, 0x79)
    e.add(0xA9, 0x22)
    e.zp(0x85, 0x7A)
    e.add(0xA9, 0x00)                     # A = pointer low
    e.add(0xA2, 0x64)                     # X = pointer high ($64 -> bank $81 $6400)
    e.align(0x8)
    e.call_boot()
    e.abs(0x8D, OUT + 16)                 # A = redirected low ($00)
    e.abs(0x8E, OUT + 17)                 # X = redirected high ($A0)
    e.abs(0xAD, 0x7933)
    e.abs(0x8D, OUT + 18)                 # BASE = $65
    e.zp(0xA5, 0x79)
    e.abs(0x8D, OUT + 19)                 # old ZP $79 restored
    e.zp(0xA5, 0x7A)
    e.abs(0x8D, OUT + 20)                 # old ZP $7A restored

    # 4) stub at $C400 (bank $84 at MPR6; boot saves the game's MPR6 in $792D)
    e.add(0xA9, 0x84, 0x53, 0x40)         # lda #$84 / tam #$40 (MPR6 = $84)
    e.add(0xA9, 0x11)
    e.zp(0x85, 0x79)
    e.add(0xA9, 0x22)
    e.zp(0x85, 0x7A)
    e.add(0xA9, 0x00)                     # A = pointer low
    e.add(0xA2, 0xC4)                     # X = pointer high ($C4 -> bank $84 $C400)
    e.align(0x8)
    e.call_boot()
    e.abs(0x8D, OUT + 21)                 # A = redirected low ($00)
    e.abs(0x8E, OUT + 22)                 # X = redirected high ($A0)
    e.abs(0xAD, 0x7933)
    e.abs(0x8D, OUT + 23)                 # BASE = $65
    e.zp(0xA5, 0x79)
    e.abs(0x8D, OUT + 24)                 # old ZP $79 restored
    e.zp(0xA5, 0x7A)
    e.abs(0x8D, OUT + 25)                 # old ZP $7A restored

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

    # bank $68 code/vars (offset 0 in SysCardRAM) = the shipped helper blob
    so, ssz = var_region(bytes(blob), 'SysCardRAM')
    if ssz < 24 * BANK:
        raise SystemExit(f'SysCardRAM is {ssz} B')
    blob[so:so + BANK] = bank68
    # bank $6A marker in card RAM (offset 2*8KB)
    blob[so + 2 * BANK:so + 2 * BANK + 8] = bytes.fromhex('1e 41 42 00 de ad be ef')
    # bank $85 in CDRAM: $A400 stub, $A500 ordinary record
    co, csz = var_region(bytes(blob), 'CDRAM')
    if csz != 65536:
        raise SystemExit(f'CDRAM is {csz} B')
    b85 = (0x85 - 0x80) * BANK + 0x400
    cdr = bytearray(blob[co:co + csz])
    cdr[b85:b85 + 16] = bytes.fromhex('1e 02 65 01 a0 20 20 20 20 20 20 20 20 20 20 20')
    cdr[b85 + 0x100:b85 + 0x100 + 8] = bytes.fromhex('1e 41 42 43 44 45 46 47')
    cdr[(0x81 - 0x80) * BANK + 0x400:(0x81 - 0x80) * BANK + 0x410] = bytes.fromhex(
        '1e 02 65 01 a0 20 20 20 20 20 20 20 20 20 20 20')
    cdr[(0x84 - 0x80) * BANK + 0x400:(0x84 - 0x80) * BANK + 0x410] = bytes.fromhex(
        '1e 02 65 01 a0 20 20 20 20 20 20 20 20 20 20 20')
    blob[co:co + csz] = cdr

    o, sz = var_region(bytes(blob), 'BaseRAM')
    ram = bytearray(blob[o:o + sz])
    prog = program()
    ram[PROG - WORK:PROG - WORK + len(prog)] = prog
    ram[OUT - WORK:OUT - WORK + 32] = bytes(32)
    blob[o:o + sz] = ram
    po, _ = var_region(bytes(blob), 'PC')
    blob[po:po + 2] = struct.pack('<H', PROG)
    pathlib.Path('build/reloc_test.raw').write_bytes(bytes(blob))
    print(f'program {len(prog)} B at ${PROG:04X}')

    r = subprocess.run([sys.executable, 'build/pceharness.py', '--state', 'build/reloc_test.raw',
                        '--frames', str(a.frames), '--sysdir', a.card, '--ram',
                        'build/reloc_test_ram.bin'],
                       cwd='C:/AIProject', capture_output=True, text=True, timeout=900)
    if 'loaded' not in (r.stdout + r.stderr):
        print(r.stdout[-800:], r.stderr[-800:])
        raise SystemExit('state rejected')
    got = pathlib.Path('build/reloc_test_ram.bin').read_bytes()
    res = got[OUT - WORK:OUT - WORK + 32]
    print('raw results:', res.hex(' '))
    checks = [
        ('marker $AA', res[15], 0xAA),
        ('stub low -> $01', res[0], 0x01),
        ('stub high -> $A0', res[1], 0xA0),
        ('stub BASE -> $65', res[2], 0x65),
        ('ZP $79 restored $11', res[3], 0x11),
        ('ZP $7A restored $22', res[4], 0x22),
        ('plain low unchanged $00', res[5], 0x00),
        ('plain high unchanged $A5', res[6], 0xA5),
        ('plain BASE unchanged $80', res[7], 0x80),
        ('$81 stub low -> $01', res[16], 0x01),
        ('$81 stub high -> $A0', res[17], 0xA0),
        ('$81 stub BASE -> $65', res[18], 0x65),
        ('$81 ZP $79 restored $11', res[19], 0x11),
        ('$81 ZP $7A restored $22', res[20], 0x22),
        ('$84 stub low -> $01', res[21], 0x01),
        ('$84 stub high -> $A0', res[22], 0xA0),
        ('$84 stub BASE -> $65', res[23], 0x65),
        ('$84 ZP $79 restored $11', res[24], 0x11),
        ('$84 ZP $7A restored $22', res[25], 0x22),
    ]
    bad = 0
    for name, gv, exp in checks:
        ok = gv == exp
        bad += not ok
        print(f'  {name:30s} got ${gv:02X}  want ${exp:02X}  {"ok" if ok else "FAIL"}')
    print('PASS' if not bad else f'FAIL ({bad})')
    return 0 if not bad else 1


if __name__ == '__main__':
    raise SystemExit(main())
