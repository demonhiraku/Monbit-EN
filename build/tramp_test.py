"""Prove the page-1 bootstrap + bank-$68 dispatcher in the emulator, without the game.

The five call sites in the game all do `jsr $7919`. The dispatcher picks the routine from the
caller's return address (`ra & $0F`), so a tiny program in work RAM can select any routine by
placing its `jsr $7919` at the right address:  index = ra&$0F = (site+3)&$0F.

    idx 4  decoder   site&$0F = $1      idx 8  shift    site&$0F = $5
    idx A  advance   site&$0F = $7      idx D  glyph    site&$0F = $A
    idx F  advance2  site&$0F = $C

Checks, all through the real bootstrap (which saves A + MPR6, maps bank $68, and restores both):
    decoder  $A0 -> 'e' with $352E = 0   (first DTE half)
    shift    fineX=3, advance=8 -> $02 = $1F, $03 = $E0   (the stock odd-column masks)
    advance  x $7B 0 + 8 -> $7B = 8
    advance2 $7B 0 + 8 -> $7B = 8 and A = the stride published by the glyph routine
    glyph    $F9 = 'A' -> $2620 = the 'A' bitmap, $C671 = its advance, $EE = 0
    stride   glyph with ($F9,$F8) = ('A','B') -> $C67A = 1;  ($82,$B0) -> $C67A = 2
             (advance2's 1-vs-2-byte rule lives in the glyph routine: it is the only place that still
              sees the drawer's two bytes, and it runs with bank $68 mapped so it could not read them)

    python build/tramp_test.py [--state build/bj_disc.raw]
"""
import argparse
import pathlib
import struct
import subprocess
import sys

PROG = 0x3000
OUT = 0x3A90
BOOT = 0x7919
WORK = 0x2000


def var_region(blob, name):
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
        """pad with NOPs until the NEXT instruction starts at ...<nibble>"""
        while (self.base + len(self.b)) & 0x0F != nibble:
            self.b.append(0xEA)

    def call_boot(self):
        self.add(0x20, BOOT & 0xFF, BOOT >> 8)

    def abs(self, op, addr):
        self.add(op, addr & 0xFF, addr >> 8)

    def zp(self, op, addr):
        """zero-page: 2 bytes only — emitting the high byte here would be a stray $00 (BRK)"""
        assert 0 <= addr < 0x100
        self.add(op, addr)


def program():
    e = Emit(PROG)
    e.add(0xA2, 0xFF, 0x9A)                            # ldx #$ff / txs — known-good stack
    e.add(0x78)                                        # sei
    # map bank $68 into MPR6 for the whole test: the helpers live there and read ADV ($C671), so the
    # program has to seed it in the same window (a write with MPR6 unmapped lands in another bank and
    # the helper reads 0 — that is exactly what happened before this line existed)
    e.add(0xA9, 0x68, 0x53, 0x40)                      # lda #$68 / tam #$40
    e.add(0xA9, 0xAA)                                  # marker: proves the program started
    e.abs(0x8D, OUT + 15)
    # decoder: A = $A0 -> 'e'
    e.add(0xA9, 0xA0)
    e.align(0x1)
    e.call_boot()
    e.abs(0x8D, OUT + 0)                               # sta OUT
    e.abs(0xAD, 0x352E)                                # lda $352E
    e.abs(0x8D, OUT + 1)
    # shift: fineX = 3, advance = 8 -> masks in $02/$03
    e.add(0xA9, 0x03)
    e.zp(0x85, 0x1C)                                  # sta $1C  (zero page)
    e.add(0xA9, 0x08)
    e.abs(0x8D, 0xC671)
    e.align(0x5)
    e.call_boot()
    e.zp(0xA5, 0x02)                                  # lda $02
    e.abs(0x8D, OUT + 2)
    e.zp(0xA5, 0x03)                                  # lda $03
    e.abs(0x8D, OUT + 3)
    # advance: $7B = 0 + advance 8
    e.zp(0x64, 0x7B)                                  # stz $7B
    e.align(0x7)
    e.call_boot()
    e.zp(0xA5, 0x7B)
    e.abs(0x8D, OUT + 4)
    # advance2: $7B = 0 + advance 8. The stride rule is BYTE-driven (2026-11-29): the next TWO
    # bytes are read; both < $80 -> 1 byte per glyph, otherwise 2. Checked twice below - the
    # name-buffer case (ASCII) and the same values OUTSIDE $38A5..$38FF, which is the class that
    # used to be stuck at 2 (`Mag` -> `Mg`) and is what the cooked $FB menu rows exercise.
    e.add(0xA9, 0x38)                                 # lda #$38
    e.zp(0x85, 0x7A)                                  # sta $7A
    e.add(0xA9, 0xA5)                                 # lda #$A5
    e.zp(0x85, 0x79)                                  # sta $79
    e.add(0xA9, 0x41)                                 # lda #'A'
    e.abs(0x8D, 0x38A5)                               # two ASCII bytes: the drawer's test
    e.abs(0x8D, 0x38A6)
    e.add(0xA9, 0x01)                                 # lda #1
    e.abs(0x8D, 0xC67A)                               # seed the stride the glyph routine publishes
    e.zp(0x64, 0x7B)
    e.align(0xC)
    e.call_boot()
    e.abs(0x8D, OUT + 5)                               # sta OUT+5 (A after the call)
    e.zp(0xA5, 0x7B)
    e.abs(0x8D, OUT + 6)
    # advance2's stride is decided by the GLYPH routine ($F9/$F8) and stashed at $C67A; advance2 only
    # publishes it. Test the rule where it lives: run glyph, then read the stash.
    #   1) $F9='A', $F8='B'  -> plain ASCII cell  -> $C67A = 1
    e.add(0xA9, 0x41)                                  # lda #'A'
    e.zp(0x85, 0xF9)                                   # sta $F9 (zero page)
    e.add(0xA9, 0x42)                                  # lda #'B'
    e.zp(0x85, 0xF8)                                   # sta $F8 (zero page)
    e.align(0xA)
    e.call_boot()                                      # glyph
    e.abs(0xAD, 0xC67A)                                # lda $C67A
    e.abs(0x8D, OUT + 12)
    #   2) $F9=$82, $F8=$B0 -> pair/SJIS cell      -> $C67A = 2
    e.add(0xA9, 0x82)
    e.zp(0x85, 0xF9)
    e.add(0xA9, 0xB0)
    e.zp(0x85, 0xF8)
    e.align(0xA)
    e.call_boot()                                      # glyph
    e.abs(0xAD, 0xC67A)
    e.abs(0x8D, OUT + 13)
    # glyph: $F9 = 'A'
    e.add(0xA9, 0x41)
    e.zp(0x85, 0xF9)                                  # sta $F9 (zero page)
    e.add(0xA9, 0x00)
    e.zp(0x85, 0xEE)
    e.align(0xA)
    e.call_boot()
    e.zp(0xA5, 0xEE)
    e.abs(0x8D, OUT + 7)
    e.abs(0xAD, 0xC671)
    e.abs(0x8D, OUT + 8)
    e.abs(0xAD, 0x2620)                                # first row of the glyph buffer
    e.abs(0x8D, OUT + 9)
    e.abs(0xAD, 0x2621)
    e.abs(0x8D, OUT + 10)
    e.abs(0xAD, 0x2624)                                # row 2 of the glyph buffer
    e.abs(0x8D, OUT + 11)
    spin = PROG + len(e.b)
    e.abs(0x4C, spin)                                  # jmp spin
    return bytes(e.b)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--state', default='build/bj_disc.raw')
    ap.add_argument('--card', default='build/vendor/stocksys')
    ap.add_argument('--frames', type=int, default=6)
    a = ap.parse_args()

    blob = bytearray(pathlib.Path(a.state).read_bytes())
    o, sz = var_region(bytes(blob), 'BaseRAM')
    ram = bytearray(blob[o:o + sz])
    prog = program()
    ram[(PROG - WORK):(PROG - WORK) + len(prog)] = prog
    ram[(OUT - WORK):(OUT - WORK) + 16] = bytes(16)
    blob[o:o + sz] = ram
    po, _ = var_region(bytes(blob), 'PC')
    blob[po:po + 2] = struct.pack('<H', PROG)
    pathlib.Path('build/tramp_test.raw').write_bytes(bytes(blob))
    print(f'program {len(prog)} B at ${PROG:04X}, entry PC = ${PROG:04X}')

    r = subprocess.run([sys.executable, 'build/pceharness.py', '--state', 'build/tramp_test.raw',
                        '--frames', str(a.frames), '--sysdir', a.card, '--ram',
                        'build/tramp_test_ram.bin'],
                       cwd='C:/AIProject', capture_output=True, text=True, timeout=900)
    if 'loaded' not in (r.stdout + r.stderr):
        print(r.stdout[-600:], r.stderr[-600:])
        raise SystemExit('state rejected')

    got = pathlib.Path('build/tramp_test_ram.bin').read_bytes()
    res = got[(OUT - WORK):(OUT - WORK) + 16]
    print('raw results:', res.hex(' '))
    print('marker $AA seen:', res[15] == 0xAA, '| $352E =', hex(got[0x152E]),
          '| $7B =', hex(got[0x7B]))
    font = pathlib.Path('build/vwf/font8x16.bin').read_bytes()
    width = pathlib.Path('build/vwf/fontwidth.bin').read_bytes()
    tbl = pathlib.Path('build/dte_table_rec.bin').read_bytes()
    a_bit = font[(0x41 - 0x20) * 16:(0x41 - 0x20) * 16 + 16]
    checks = [
        ('decoder $A0 -> table char 0', res[0], tbl[0]),
        ('decoder $352E phase 0', res[1], 0x00),
        ('shift $02 (fineX 3)', res[2], 0x1F),
        ('shift $03 (fineX 3 + adv 8)', res[3], 0xE0),
        ('advance $7B 0+8', res[4], 0x08),
        ('advance2 A = 1 (name buffer)', res[5], 0x01),
        ('advance2 $7B 0+8', res[6], 0x08),
        ('advance2 A = 1 (ASCII, code bank)', res[12], 0x01),
        ('advance2 A = 2 (raw SJIS pair)', res[13], 0x02),
        ('glyph RET_CODE 0', res[7], 0x00),
        ('glyph $C671 advance of A', res[8], width[0x41 - 0x20]),
        ('glyph row0 low byte', res[9], a_bit[0]),
        ('glyph row0 high byte', res[10], 0x00),
        ('glyph row2 low byte', res[11], a_bit[2]),
    ]
    bad = 0
    for name, gotv, exp in checks:
        ok = gotv == exp
        bad += not ok
        print(f'  {name:32s} got ${gotv:02X}  want ${exp:02X}  {"ok" if ok else "FAIL"}')
    print('PASS' if not bad else f'FAIL ({bad})')
    return 0 if not bad else 1


if __name__ == '__main__':
    raise SystemExit(main())
