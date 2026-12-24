"""The resident 8x8 page: one codec, so no writer invents the byte layout again.

WHAT THIS FILE OWNS
  The page is 256 cells of 32 bytes (tile `n` at ud `0x93000 + (n-$80)*32`, tile `n` = code
  `n-$80`), uploaded to VRAM wholesale, and every composer draws `tile = byte + $80` from it.

  The byte layout inside a cell is the PC Engine one, and it is NOT "4 bytes per row":

      row y, planes 0/1 -> bytes 2y, 2y+1        (bit 7 = leftmost pixel)
      row y, planes 2/3 -> bytes 16+2y, 17+2y

  Measured 2026-12-10, twice, against ground truth rather than against itself:
    * our own injected lowercase `a` at page cell `$E1` (known good on screen - the panel drew
      `usery`): the 2-byte-row decode draws an `a`, the 4-byte-row decode collapses the glyph
      into its top four rows;
    * the stock kana `は` at `$14A`, `ば` at `$A2` (は + dakuten) and `ド` at `$0E` (ト + dakuten,
      body distance 0 to `$84`), which is also how the code space at the bottom of this file was
      read back.
  `place_names_patch.py` shipped a 4-byte-row encoder in s52 (its `--gate` compared the image to
  its own encoder, so it could never see this). Every writer into the page must come through here.

  python build/tr/page_font.py --sheet $00 $30      # ASCII-art dump of a code range
  python build/tr/page_font.py --ink                 # ink index of every non-blank cell
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent      # C:/AIProject
DATA, SECTOR, HEADER = 2048, 2352, 16
PAGE_UD = 0x93000        # user-data offset of code $00 (tile $080)
PAGE_FIRST = 0x80        # code c -> tile c + PAGE_FIRST
NCODES = 0x100           # every byte value 0..$FF has a cell

JP_TRACK = ROOT / 'Games' / 'Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
DISC = ROOT / 'build/t2_en_disc.bin'


def ud_to_raw(off):
    return (off // DATA) * SECTOR + HEADER + (off % DATA)


def _is_ud(img):
    """True when `img` is a deframed 2048-per-sector stream, False for a raw 2352 image.

    A raw image's length is a multiple of 2352 and a ud stream's a multiple of 2048; no realistic
    track length is divisible by both (their lcm is 301,056 and the track is 25,543 sectors).
    """
    return len(img) % DATA == 0 and len(img) % SECTOR != 0


def page_cell(img, code):
    """32 bytes of page cell `code` (0..$FF), from a raw 2352 image or a deframed ud stream."""
    off = PAGE_UD + code * 32
    if not _is_ud(img):
        off = ud_to_raw(off)
    return bytes(img[off:off + 32])


def decode(cell):
    """8 rows x 8 pixel indices 0-15."""
    g = [[0] * 8 for _ in range(8)]
    for y in range(8):
        p0, p1, p2, p3 = cell[2 * y], cell[2 * y + 1], cell[16 + 2 * y], cell[17 + 2 * y]
        for x in range(8):
            b = 7 - x
            g[y][x] = ((p0 >> b) & 1) | (((p1 >> b) & 1) << 1) \
                | (((p2 >> b) & 1) << 2) | (((p3 >> b) & 1) << 3)
    return g


def encode(grid):
    """Inverse of decode(): 8x8 pixel indices -> 32 bytes in the page layout."""
    out = bytearray(32)
    for y in range(8):
        for x in range(8):
            v = grid[y][x]
            if not v:
                continue
            b = 7 - x
            if v & 1:
                out[2 * y] |= 1 << b
            if v & 2:
                out[2 * y + 1] |= 1 << b
            if v & 4:
                out[16 + 2 * y] |= 1 << b
            if v & 8:
                out[17 + 2 * y] |= 1 << b
    return bytes(out)


def ink_index(cell):
    """The colour index a cell's ink uses (0 when blank).

    Copy this off the stock cell the writer is replacing, never invent it: the same page is drawn
    through several palettes (menu F, gold box D), and only the stock index is known good in all.
    """
    from collections import Counter
    c = Counter(v for row in decode(cell) for v in row if v)
    return c.most_common(1)[0][0] if c else 0


def grid_to_ascii(grid):
    return [''.join('#' if v else '.' for v in row) for row in grid]


def cell_ascii(cell):
    return grid_to_ascii(decode(cell))


def render_strip(text, cells, ink, top=1, gap=1):
    """Pack `text` into an 8-row strip `cells*8` px wide and slice it into cell grids.

    Glyphs come from the shared 4x7 font (`name_font4x7.glyph`, 5 px for m/w). `top=1` puts the
    glyph rows on 1..7 so the baseline lands on row 7, where the stock kana's strokes end.

    Returns (grids, width): one 8x8 list per cell, and the inked width in px (cells past it are
    blank and need no art).
    """
    from name_font4x7 import glyph
    x = 0
    px = []
    for i, ch in enumerate(text):
        if ch == ' ':
            x += 3
            continue
        g = glyph(ch)
        w = len(g[0])
        if i and x:
            x += gap
        for gy in range(7):
            for gx in range(w):
                if g[gy][gx] == '#':
                    px.append((x + gx, top + gy, ink))
        x += w
    width = x
    box = cells * 8
    if width > box:
        raise ValueError(f'{text!r} is {width} px, does not fit {box}')
    grid = [[0] * box for _ in range(8)]
    for cx, cy, v in px:
        if cx < box and 0 <= cy < 8:
            grid[cy][cx] = v
    grids = [[[grid[y][c * 8 + x] for x in range(8)] for y in range(8)] for c in range(cells)]
    return grids, width


# --- the code space, measured 2026-12-10 (see the session-53 note in tr/menu_kana_translation_s47.md)
#   $00-$0E  ガギグゲゴ ザジズゼゾ ダヂヅデド   (katakana + dakuten, rows 0-1 are the mark)
#   $0F-$13  バ ビ ブ ベ ボ
#   $14-$18  パ ピ プ ペ ポ
#   $19      ー                       $1B long bar       $1A/$1C-$1F blank
#   $20/$21  blank (pad / the composer's cursor cell)
#   $22-$26  ば び ぶ べ ぼ            $27-$2B  ぱ ぴ ぷ ぺ ぽ
#   $2C-$2F  four dense 7-row glyphs (unread - not drawn by any string in this build)
#   $30-$39  digits 0-9                $3A/$3B/$3F blank, $3C-$3E art (印 = $3D)
#   $40-$5A  @ A-Z                     $5B-$5F blank
#   $61-$7A  lowercase (OURS)          $80-$9D katakana 5 wide from $71, $9E/$9F blank
#   $A1-$DE  hiragana from $B1 (= katakana + $40; ね $C8, ん $DD, を $DE)
#   $E0-$EE  hiragana + dakuten (が..ど; ど $EE, ぐ $E2)
#   $E1-$FA  our lowercase page (separate upload)   $16F-$171 our moved compass art
DIGITS = {0x30 + i: str(i) for i in range(10)}
KATAKANA = "アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨ" \
           "ラリルレロワン"
HIRAGANA = "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよ" \
           "らりるれろわんを"

# Codes whose glyph is NOT the linear index. Measured twice, not inferred:
#   $DE (tile $15E) is the COLON the stats screen prints after each label. Proved on screen in s51
#   (BAT row 10 of states_in/s50_status_panel.state) and again from the JP rows themselves, which
#   read `fe 20 c1 b4 de` = ち え :   (0x89369). The hiragana block does not run to $DE, so the
#   linear index lies at the tail - and "debug aid only" did not stop two sessions reading it.
#   Measured points in the hiragana+dakuten block ($E0-$EE), read off the glyph bitmaps in s58
#   (Claude) and confirmed against their undakuten twins: $E3 げ = け+dakuten, $E6 じ = し+dakuten
#   ($BC), $EA だ = た+dakuten.
#   s65 (2026-12-15): the whole block measured off the pristine page bitmaps - each cell is its
#   undakuten twin (from the $B1 hiragana block) plus the two-row dakuten mark, and the order is the
#   stock gojuon: がぎぐげござじずぜぞだぢづでど ($E0-$EE, 15 cells, no gaps):
#     $E0 が か+dakuten   $E1 ぎ き+dakuten   $E2 ぐ く+dakuten   $E3 げ け+dakuten
#     $E4 ご こ+dakuten   $E5 ざ さ+dakuten   $E6 じ し+dakuten   $E7 ず す+dakuten
#     $E8 ぜ せ+dakuten   $E9 ぞ そ+dakuten   $EA だ た+dakuten   $EB ぢ ち+dakuten
#     $EC づ つ+dakuten   $ED で て+dakuten   $EE ど と+dakuten
#   The three s58 points ($E3, $E6, $EA) agree; the remaining twelve match by shape (e.g. $EE =
#   と (hiragana $CD) + mark, $EC = つ (hiragana $C2) + mark).
DAKUTEN_HIRA = dict(zip(range(0xE0, 0xEF), 'がぎぐげござじずぜぞだぢづでど'))
# The two katakana blocks + ー/$19 and the hiragana ば/ぱ rows were measured with the table (s52/s53,
# see the code-space comment above); carrying them here lets the debug readings decode the composer's
# flag-gated place lists (ud 0x9F150, s65) without a private map.
KATA_DAKU = dict(zip(range(0x00, 0x0F), 'ガギグゲゴザジズゼゾダヂヅデド'))
KATA_B = dict(zip(range(0x0F, 0x14), 'バビブベボ'))
KATA_P = dict(zip(range(0x14, 0x19), 'パピプペポ'))
HIRA_DAKU = dict(zip(range(0x22, 0x27), 'ばびぶべぼ'))
HIRA_P = dict(zip(range(0x27, 0x2C), 'ぱぴぷぺぽ'))
EXCEPTIONS = {**DAKUTEN_HIRA, **KATA_DAKU, **KATA_B, **KATA_P, **HIRA_DAKU, **HIRA_P,
              0x19: 'ー', 0xDE: ':', 0xAF: 'っ'}


def known_code(code):
    """A short reading for a code whose glyph identity is established, else ''. Debug aid only.

    Both blocks are 5 cells wide (the ヤ and ワ rows pad to 5 with blanks), so the index is linear:
    `code - $71` for katakana, `code - $B1` for hiragana, plus the dakuten blocks at $00 and $E0.
    EXCEPTIONS overrides the linear guess where it is known to be wrong.
    """
    if code in DIGITS:
        return DIGITS[code]
    if 0x41 <= code <= 0x5A or 0x61 <= code <= 0x7A:
        return chr(code)
    if code in EXCEPTIONS:
        return EXCEPTIONS[code]
    if 0x71 <= code <= 0x9D:
        return KATAKANA[code - 0x71]
    if 0xB1 <= code <= 0xDE:
        return HIRAGANA[code - 0xB1]
    return ''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--sheet', nargs=2, metavar=('LO', 'HI'), help='code range, hex (e.g. 22 2b)')
    ap.add_argument('--ink', action='store_true', help='ink index per non-blank cell')
    ap.add_argument('--pristine', action='store_true', help='read Games/…(Track 2).bin instead of the build')
    a = ap.parse_args()
    img = (JP_TRACK if a.pristine else DISC).read_bytes()
    if a.sheet:
        lo, hi = int(a.sheet[0], 16), int(a.sheet[1], 16)
        for code in range(lo, hi + 1):
            art = cell_ascii(page_cell(img, code))
            print(f'${code:02X} {known_code(code) or ""}')
            for r in art:
                print('   ' + r)
        return 0
    if a.ink:
        from collections import Counter
        for code in range(NCODES):
            cell = page_cell(img, code)
            if cell == bytes(32):
                continue
            c = Counter(v for row in decode(cell) for v in row if v)
            if len(c) > 1:
                print(f'${code:02X} {known_code(code) or "":<2} mixed ink {dict(c)}')
        return 0
    ap.print_help()
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
