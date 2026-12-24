"""Drive the game's own glyph blit ($7790) from an injected program and dump VRAM.

This isolates the VWF pipeline (cell -> $7915 shift -> 4-tile read-modify-write) from the
message pump, the typewriter and the box: the program fills the glyph cell, sets $1c/$1d,
the base tile, the descriptor pointer and the advance, calls $7790 for each glyph in turn,
and spins.  Then the tiles are decoded from the savestate so the erase behaviour between two
consecutive glyphs is visible.

Usage:
    python build/blit_test.py --state build/t1_font.state --text "TH" --x0 96 --base 300
"""
import argparse
import pathlib
import struct
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))

FONT = pathlib.Path('build/vwf/font8x16.bin')
WIDTHS = pathlib.Path('build/vwf/fontwidth.bin')
PROG = 0x3000
DESC = 0x3100          # fake box descriptor: byte1 = row offset, byte4 = tile-row stride
BUF = 0x3120           # 32-byte glyph cell source
CELL = 0x2620
BLIT = 0x7790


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
    raise SystemExit(f'var {name} not found')


def cell_for(ch):
    f = FONT.read_bytes()
    i = ord(ch) - 0x20
    out = bytearray()
    for r in range(16):
        out += bytes([f[i * 16 + r], 0x00])
    return bytes(out)


def adv(ch):
    return WIDTHS.read_bytes()[ord(ch) - 0x20]


def blit_one(ch, pen, x0, base):
    """bytes to: copy glyph into $2620, set the blit inputs, call $7790."""
    p = bytearray()
    p += bytes([0xA2, 0x00])                       # ldx #0
    p += bytes([0xBD, BUF & 0xFF, BUF >> 8])       # lda BUF,x
    p += bytes([0x9D, CELL & 0xFF, CELL >> 8])     # sta CELL,x
    p += bytes.fromhex('e8')                       # inx
    p += bytes([0xE0, 0x20])                       # cpx #$20
    p += bytes([0xD0, 0xF5])                       # bne -11
    p += bytes([0xA9, (x0 + pen) & 0xFF, 0x85, 0x1C])   # lda #x0+pen ; sta $1c
    p += bytes([0xA9, 0x00, 0x85, 0x1D])                # lda #0 ; sta $1d  (row)
    p += bytes([0xA9, base & 0xFF, 0x85, 0x09])         # lda #base ; sta $09
    p += bytes([0xA9, base >> 8, 0x85, 0x0A])           # lda #base>>8 ; sta $0a
    p += bytes([0xA9, adv(ch) & 0xFF, 0x8D, 0x71, 0xC6])  # lda #adv ; sta $c671
    p += bytes([0x20, BLIT & 0xFF, BLIT >> 8])          # jsr $7790
    return bytes(p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--state', required=True)
    ap.add_argument('--text', default='TH')
    ap.add_argument('--x0', type=int, default=96, help='absolute screen x of pen 0')
    ap.add_argument('--base', type=int, default=300, help='base tile index')
    ap.add_argument('--card', default='build/vendor/carddir')
    ap.add_argument('--frames', type=int, default=3)
    a = ap.parse_args()

    blob = bytearray(pathlib.Path(a.state).read_bytes())
    o, sz = var_region(bytes(blob), 'BaseRAM')
    ram = bytearray(blob[o:o + sz])

    prog = bytearray(bytes.fromhex('78'))          # sei
    # fake descriptor: byte1 = 0 (row offset in tiles), byte4 = 1 (tile rows are +1)
    ram[(DESC & 0x1FFF)] = 0
    ram[(DESC & 0x1FFF) + 1] = 0
    ram[(DESC & 0x1FFF) + 4] = 1
    ram[0x77] = DESC & 0xFF
    ram[0x78] = DESC >> 8
    ram[0x1539] = 0                                # $3539 colour index -> plane select

    pen = 0
    for ch in a.text:
        c = cell_for(ch)
        ram[(BUF & 0x1FFF):(BUF & 0x1FFF) + 32] = c
        prog += blit_one(ch, pen, a.x0, a.base)
        pen += adv(ch)

    spin = PROG + len(prog)
    prog += bytes([0x4C, spin & 0xFF, spin >> 8])   # jmp self
    ram[(PROG & 0x1FFF):(PROG & 0x1FFF) + len(prog)] = prog
    blob[o:o + sz] = ram
    po, _ = var_region(bytes(blob), 'PC')
    blob[po:po + 2] = struct.pack('<H', PROG)
    pathlib.Path('build/blit_test.raw').write_bytes(bytes(blob))

    r = subprocess.run([sys.executable, 'build/pceharness.py', '--state', 'build/blit_test.raw',
                        '--frames', str(a.frames), '--shot', 'build/blit_test.png',
                        '--sysdir', a.card, '--save-state', 'build/blit_test_out.state'],
                       cwd='C:/AIProject', capture_output=True, text=True, timeout=600)
    if 'loaded' not in (r.stdout + r.stderr):
        print(r.stdout[-600:], r.stderr[-600:])
        raise SystemExit('state rejected')

    out = pathlib.Path('build/blit_test_out.state').read_bytes()
    vo, vs = var_region(out, 'VRAM')
    vram = out[vo:vo + vs]

    print(f'text "{a.text}" x0={a.x0} base tile={a.base}; '
          f'pen positions: {[a.x0 + sum(adv(c) for c in a.text[:i]) for i in range(len(a.text))]}')
    print('(tile index, then 8 rows of 8 px per tile; # = plane0, + = plane1)\n')
    for t in range(a.base, a.base + 24):
        blk = vram[t * 32:(t + 1) * 32]
        if not any(blk):
            continue
        print(f'tile {t} (x={t * 8}):')
        for r in range(8):
            p0, p1 = blk[2 * r], blk[2 * r + 1]
            print('   ' + ''.join('#' if (p0 >> (7 - c)) & 1 else
                                  ('+' if (p1 >> (7 - c)) & 1 else '.') for c in range(8)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
