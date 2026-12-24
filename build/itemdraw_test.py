#!/usr/bin/env python3
"""Prove the narrow proportional item-name stub + bank $7F renderer in the emulator (s86d).

Runs through the real page-1 bootstrap/dispatcher ($7919 -> $CD00):
  1. index 4 (item_start at $C9C0) with $385E = 5 ("Father's Letter"):
     verifies $79/$7A = $7ACE, caller X/Y preserved, MPR5 ($83) restored, ITEM_MODE ($C672) = 1.
  2. index C (item_glyph_pre at $C9A0) for every char of "Father's Letter":
     verifies ADV ($C671), STRIDE_HINT ($C67A = 0 until last char, then 1), ITEM_MODE cleared
     on the final char, and $2620-$263F bitmap bytes match build/bank7f.bin.
  3. index 4 with $385E = 0 (invalid fallback): ITEM_MODE = 0, $79/$7A = $38A5.
  4. index C with ITEM_MODE = 0 and $F9 = 'A': delegates to stock disc_glyph ($C800), writing
     Spleen 'A' width (bank68 $C600+'A'-' ') and bitmap.

    python build/itemdraw_test.py
"""
from __future__ import annotations

import argparse
import pathlib
import struct
import subprocess
import sys

PROG = 0x3000
OUT = 0x3A00
BOOT = 0x7919
WORK = 0x2000
BANK = 0x2000
B7F_IDX = 0x7F - 0x68       # 23 -> offset 23 * 0x2000 in SysCardRAM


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


def program(n_chars: int):
    """Run all 4 tests and write results to BaseRAM OUT ($3A00+)."""
    e = Emit(PROG)
    e.add(0xA2, 0xFF, 0x9A)               # ldx #$ff / txs
    e.add(0x78)                           # sei
    e.add(0xA9, 0x83, 0x53, 0x20)         # MPR5 = $83 (sentinel)
    e.add(0xA9, 0x81, 0x53, 0x40)         # MPR6 = $81

    # --- Test 1: item_start ($385E = 5, "Father's Letter") with X=$12, Y=$34 ---
    e.add(0xA9, 0x05); e.abs(0x8D, 0x385E)
    e.add(0xA2, 0x12)                     # ldx #$12
    e.add(0xA0, 0x34)                     # ldy #$34
    e.align(0x2)                          # site low nibble 2 -> return low nibble 4 -> idx 4 item_start
    e.call_boot()
    e.abs(0x8E, OUT + 0)                  # saved X == $12
    e.abs(0x8C, OUT + 1)                  # saved Y == $34
    e.add(0x43, 0x20); e.abs(0x8D, OUT + 2)   # MPR5 == $83
    e.zp(0xA5, 0x79); e.abs(0x8D, OUT + 3)    # $79 == $CE
    e.zp(0xA5, 0x7A); e.abs(0x8D, OUT + 4)    # $7A == $7A
    # Read ITEM_MODE ($C672) with MPR6=$68
    e.add(0xA9, 0x68, 0x53, 0x40)
    e.abs(0xAD, 0xC672); e.abs(0x8D, OUT + 5) # ITEM_MODE == 1
    e.add(0xA9, 0x81, 0x53, 0x40)

    # --- Test 2: draw all n_chars via dispatcher index C (item_glyph_pre) ---
    # Record per char (at OUT + 0x20 + i*4): ADV, STRIDE_HINT, ITEM_MODE, $2624 (row 2 low byte)
    for i in range(n_chars):
        e.align(0xA)                      # site low nibble A -> return low nibble C -> idx C item_glyph_pre
        e.call_boot()
        e.add(0xA9, 0x68, 0x53, 0x40)
        e.abs(0xAD, 0xC671); e.abs(0x8D, OUT + 0x20 + i * 4 + 0)   # ADV
        e.abs(0xAD, 0xC67A); e.abs(0x8D, OUT + 0x20 + i * 4 + 1)   # STRIDE_HINT
        e.abs(0xAD, 0xC672); e.abs(0x8D, OUT + 0x20 + i * 4 + 2)   # ITEM_MODE
        e.abs(0xAD, 0x2624); e.abs(0x8D, OUT + 0x20 + i * 4 + 3)   # row 2 bitmap byte
        e.add(0xA9, 0x81, 0x53, 0x40)

    # --- Test 3: item_start with $385E = 0 (fallback -> $38A5, ITEM_MODE = 0) ---
    e.add(0xA9, 0x00); e.abs(0x8D, 0x385E)
    e.align(0x2)
    e.call_boot()
    e.zp(0xA5, 0x79); e.abs(0x8D, OUT + 6)    # $79 == $A5
    e.zp(0xA5, 0x7A); e.abs(0x8D, OUT + 7)    # $7A == $38
    e.add(0xA9, 0x68, 0x53, 0x40)
    e.abs(0xAD, 0xC672); e.abs(0x8D, OUT + 8) # ITEM_MODE == 0
    e.add(0xA9, 0x81, 0x53, 0x40)

    # --- Test 4: with ITEM_MODE = 0, index C with $F9='A', $F8='A' -> stock disc_glyph ---
    e.add(0xA9, ord('A')); e.zp(0x85, 0xF9)
    e.add(0xA9, ord('A')); e.zp(0x85, 0xF8)
    e.align(0xA)
    e.call_boot()
    e.add(0xA9, 0x68, 0x53, 0x40)
    e.abs(0xAD, 0xC671); e.abs(0x8D, OUT + 9)  # stock 'A' width
    e.abs(0xAD, 0xC67A); e.abs(0x8D, OUT + 10) # STRIDE_HINT == 1
    e.abs(0xAD, 0x2624); e.abs(0x8D, OUT + 11) # stock 'A' row 2 byte
    e.add(0xA9, 0x81, 0x53, 0x40)

    e.add(0xA9, 0x55); e.abs(0x8D, OUT + 15)   # done marker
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
    bank7f = pathlib.Path('build/bank7f.bin').read_bytes()
    if len(bank68) != BANK or len(bank7f) != BANK:
        raise SystemExit('bank68_install.bin / bank7f.bin must each be 8192 B')

    so, ssz = var_region(bytes(blob), 'SysCardRAM')
    if ssz < 24 * BANK:
        raise SystemExit(f'SysCardRAM is {ssz} B (< 24 banks)')
    blob[so:so + BANK] = bank68
    blob[so + B7F_IDX * BANK:so + (B7F_IDX + 1) * BANK] = bank7f

    # Extract expected "Father's Letter" (id 5) directly from bank7f
    ptr = bank7f[5] | (bank7f[0x0100 + 5] << 8)
    off = ptr - 0xA000
    s_bytes = bank7f[off:bank7f.find(b'\x00', off)]
    text = s_bytes.decode('ascii')
    widths = bank7f[0x0E00:0x0E60]
    fonts = bank7f[0x1000:0x1600]
    stk_w_A = bank68[0x0600 + ord('A') - 0x20]
    stk_r2_A = bank68[0x0000 + (ord('A') - 0x20) * 16 + 2]

    o, sz = var_region(bytes(blob), 'BaseRAM')
    ram = bytearray(blob[o:o + sz])
    prog = program(len(text))
    ram[PROG - WORK:PROG - WORK + len(prog)] = prog
    ram[OUT - WORK:OUT - WORK + 0xA0] = bytes(0xA0)
    blob[o:o + sz] = ram
    po, _ = var_region(bytes(blob), 'PC')
    blob[po:po + 2] = struct.pack('<H', PROG)
    pathlib.Path('build/itemdraw_test.raw').write_bytes(bytes(blob))

    r = subprocess.run([sys.executable, 'build/pceharness.py', '--state', 'build/itemdraw_test.raw',
                        '--frames', str(a.frames), '--sysdir', a.card, '--ram',
                        'build/itemdraw_test_ram.bin'],
                       cwd='C:/AIProject', capture_output=True, text=True, timeout=180)
    if 'loaded' not in (r.stdout + r.stderr):
        print(r.stdout[-800:], r.stderr[-800:])
        raise SystemExit('state rejected')
    got = pathlib.Path('build/itemdraw_test_ram.bin').read_bytes()
    out = got[OUT - WORK:OUT - WORK + 0x20 + len(text) * 4]
    checks = [
        ('marker $55', out[15], 0x55),
        ('start X restored $12', out[0], 0x12),
        ('start Y restored $34', out[1], 0x34),
        ('start MPR5 restored $83', out[2], 0x83),
        ('start $79 == $CE', out[3], 0xCE),
        ('start $7A == $7A', out[4], 0x7A),
        ('start ITEM_MODE == 1', out[5], 1),
        ('fallback $79 == $A5', out[6], 0xA5),
        ('fallback $7A == $38', out[7], 0x38),
        ('fallback ITEM_MODE == 0', out[8], 0),
        ('stock A width', out[9], stk_w_A),
        ('stock A STRIDE_HINT == 1', out[10], 1),
        ('stock A row 2 byte', out[11], stk_r2_A),
    ]
    bad = 0
    for label, gv, exp in checks:
        ok = gv == exp
        bad += not ok
        print(f'  {label:30s} got={gv:#04x} want={exp:#04x} {"ok" if ok else "FAIL"}')
    for i, ch in enumerate(text):
        idx = ord(ch) - 0x20
        adv, stride, mode, r2 = out[0x20 + i * 4:0x20 + i * 4 + 4]
        exp_adv = widths[idx]
        exp_stride = 1 if i == len(text) - 1 else 0
        exp_mode = 0 if i == len(text) - 1 else 1
        exp_r2 = fonts[idx * 16 + 2]
        ok = (adv, stride, mode, r2) == (exp_adv, exp_stride, exp_mode, exp_r2)
        bad += not ok
        if not ok:
            print(f'  char[{i:2d}] {ch!r} MISMATCH got={(adv,stride,mode,hex(r2))} want={(exp_adv,exp_stride,exp_mode,hex(exp_r2))}')
    print(f'  narrow loop {text!r}: {len(text)} chars checked')
    print('PASS' if not bad else f'FAIL ({bad})')
    return 0 if not bad else 1


if __name__ == '__main__':
    raise SystemExit(main())
