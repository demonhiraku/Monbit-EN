"""Draw a whole ASCII string through the game's own text engine (plan A, step 2).

Injected into the 0xFF cave ($A4D9):
  $A4D9  stub: walks the string; per char sets SJIS in $F8/$F9, jsr $7877 (fetch),
         ldx = column, ldy = row, jsr $7790 (blit); then jmp back to the original target
  $A500  fetch: calls the real EX_GETFNT, then replaces the glyph with our 8x12 ASCII bitmap
         (12 rows x 2 bytes at $2626)
  $A600  table: 40 glyph records, one per SJIS code $82A0+... (game text codes 0x21+)

Usage: python build/fontpatch_str.py --text "ABCDEFGHIJ" [--row 0] [--frames 90]
"""
import argparse
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import png_measure as P
import vram_dump as V
from fontpatch_test2 import Asm, STATE, FONT8x12

STUB, FETCH, TABLE = 0xA4D9, 0xA520, 0xA600   # stub is ~45 B, keep the fetch routine clear of it
BIOS_CALL, HOOK_SITE, HOOK_ORIG = 0x78AA, 0x5EE8, 0x7E3F
REC_DST = 0x2626
NSLOTS = 40
STR_ADDR = TABLE + NSLOTS * 32 + 16
IDX = 0x2A          # zero-page scratch for the string index


def record(ch):
    out = bytearray(32)
    if ch != ' ':
        font = pathlib.Path(FONT8x12).read_bytes()
        i = ord(ch) - 0x20
        for r in range(12):
            out[r * 2] = font[i * 12 + r]
    return bytes(out)


def glyph_table():
    out = bytearray()
    for i in range(NSLOTS):
        out += record(chr(ord('A') + i) if i < 26 else ' ')
    return bytes(out)


def fetch_routine():
    a = Asm(FETCH)
    a.db(0xA5, 0xF8, 0x48)                    # lda $f8 ; pha
    a.db(0xA5, 0xF9, 0x48)                    # lda $f9 ; pha
    a.db(0x20, 0x60, 0xE0)                    # jsr $e060  (real EX_GETFNT)
    a.db(0x68, 0x85, 0x31)                    # pla ; sta $31  (sjis hi)
    a.db(0x68, 0x85, 0x30)                    # pla ; sta $30  (sjis lo)
    a.db(0xA5, 0x31, 0xC9, 0x82)
    a.branch(0xD0, 'done')                    # bne done   (not $82xx)
    a.db(0xA5, 0x30, 0x38, 0xE9, 0xA0)        # lda $30 ; sec ; sbc #$a0
    a.db(0xC9, NSLOTS)
    a.branch(0xB0, 'done')                    # bcs done   (outside table)
    a.db(0x85, 0x34, 0xA9, 0x00, 0x85, 0x35)  # sta $34 ; lda #0 ; sta $35
    for _ in range(5):
        a.db(0x06, 0x34, 0x26, 0x35)          # asl $34 ; rol $35   (*32)
    a.db(0xA5, 0x34, 0x18, 0x69, TABLE & 0xFF, 0x85, 0x34)
    a.db(0xA5, 0x35, 0x69, TABLE >> 8, 0x85, 0x35)
    a.db(0xA0, 0x00)                          # ldy #0
    a.label('copy')
    a.db(0xB1, 0x34)                          # lda ($34),y
    a.db(0x99, REC_DST & 0xFF, REC_DST >> 8)  # sta $2626,y
    a.db(0xC8, 0xC0, 24)                      # iny ; cpy #24
    a.branch(0xD0, 'copy')
    a.label('done')
    a.db(0x60)
    return a.assemble()


def stub_routine(text_len, row):
    a = Asm(STUB)
    a.db(0xA9, STR_ADDR & 0xFF, 0x85, 0x36)     # lda #<str ; sta $36
    a.db(0xA9, STR_ADDR >> 8, 0x85, 0x37)       # lda #>str ; sta $37
    a.db(0xA9, 0x00, 0x85, 0x32)                # lda #0 ; sta $32   (column)
    a.label('loop')
    a.db(0xA0, 0x00)                            # ldy #0
    a.db(0xB1, 0x36)                            # lda ($36),y
    a.branch(0xF0, 'done')                      # beq done
    a.db(0x85, 0xF8, 0xA9, 0x82, 0x85, 0xF9)    # sta $f8 ; lda #$82 ; sta $f9
    a.db(0x20, 0x77, 0x78)                      # jsr $7877   (fetch)
    a.db(0xA6, 0x32)                            # ldx $32     (column)
    a.db(0xA0, row)                             # ldy #row
    a.db(0x20, 0x90, 0x77)                      # jsr $7790   (blit)
    a.db(0xE6, 0x36, 0xE6, 0x32)                # inc $36 ; inc $32
    a.db(0xA5, 0x32, 0xC9, text_len)            # lda $32 ; cmp #len
    a.branch(0xD0, 'loop')
    a.label('done')
    a.db(0x4C, HOOK_ORIG & 0xFF, HOOK_ORIG >> 8)
    return a.assemble()


def build(text, row=0, advance=12):
    assert len(text) <= NSLOTS, 'string longer than the glyph table'
    assert all('A' <= c <= 'Z' or c == ' ' for c in text), 'A-Z only for now'
    blob = bytearray(pathlib.Path(STATE).read_bytes())
    cd = V.parse_vars(blob)['CDRAM'][0]

    def put(addr, data):
        o = cd + addr - 0x4000
        blob[o:o + len(data)] = data

    codes = bytes(0xA0 + (ord(c) - ord('A')) for c in text)
    put(TABLE, glyph_table())
    put(STR_ADDR, codes + b'\x00')
    put(FETCH, fetch_routine())
    put(STUB, stub_routine(len(text), row))
    put(BIOS_CALL + 1, bytes([FETCH & 0xFF, FETCH >> 8]))
    put(HOOK_SITE + 1, bytes([STUB & 0xFF, STUB >> 8]))
    if advance == 8:
        # 1. advance math at $78E5: (3*x)/2 -> x   (lda $1c ; asl ; adc $1c ; lsr  =>  lda $1c ; nop x3)
        put(0x78E5, bytes([0xA5, 0x1C, 0xEA, 0xEA, 0xEA]))
        # 2. odd-column 4 px shift at $7915: bbr0 $1c,$7932 -> bra $7932 (+1 opcode pad)
        put(0x7915, bytes([0x80, 0x1B, 0xEA]))
    pathlib.Path('build/fps.raw').write_bytes(blob)
    return 'build/fps.raw'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--text', default='ABCDEFGHIJ')
    ap.add_argument('--row', type=int, default=0)
    ap.add_argument('--frames', type=int, default=90)
    ap.add_argument('--advance', type=int, default=12)
    a = ap.parse_args()
    st = build(a.text, a.row, a.advance)
    png = 'build/fps.png'
    subprocess.run([sys.executable, 'build/pceharness.py', '--state', st,
                    '--frames', str(a.frames), '--shot', png],
                   cwd='C:/AIProject', capture_output=True, timeout=900)
    w, h, rows = P.read_png(png)
    print(f'"{a.text}"  screen y168-190, x24-210:')
    for y in range(168, 190):
        print(f'{y:3d} '+''.join('#' if P.lum(rows, x, y) > 110 else '.' for x in range(24, 210)))


if __name__ == '__main__':
    main()
