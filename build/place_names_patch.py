"""Write the six place names (field menu + save-slot list + gold box) as English art.

WHY THIS FILE EXISTS
  `tr/menu_kana_translation_s47.md` §3a planned to write ASCII letters into the six 6-byte
  place-name fields at ud `0x89071` and then discovered they do not fit: six cells at the bold
  ASCII pitch (8 px) is six letters, and the canon names are 7-9 letters (`Yourland`, `Amerirand`).
  §6 (s52) decoded the fields, so the names are no longer guesses:

      1 95 19 71 97 9D 0E  ユーアランド    Yourland
      2 76 98 71 97 9D 0E  カリアランド    Karialand   (s57: was read ォリアランド/Orialand - `76` is カ in this
                                                     encoding (ア71 イ72 ウ73 エ74 オ75 カ76); KANA-DECODE-1)
      3 7C 19 71 97 9D 0E  シーアランド    Sealand
      4 71 92 98 97 9D 0E  アメリランド    Amerirand
      5 75 19 7D 97 9D 0E  オースランド    Ausland     (corpus: Ausland x8, Austland x0)
      6 8C 95 73 20 20 20  フユウ          Fuyuu       <- no corpus occurrence; unverified

HOW IT WORKS
  Each name is rendered at the shared 4x7 font's 5 px pitch (`tr/name_font4x7.py`, the same font the
  name-entry labels use) into a 48x8 strip, sliced into six 8x8 tiles, and those tiles are written
  into free cells of the resident page at ud `0x93000`. The six field bytes are then rewritten to
  the six tile codes (`tile = byte + $80`, so a code is a tile minus `$80`). Padding cells point at
  one shared blank tile, so the block still occupies exactly 36 bytes.

  Ink index is copied from the stock kana tile the block uses today (tile `$14A`, は), never invented:
  the field is drawn with palette row D in the gold box and row F in the save list, and only the
  stock index is known good in both.

  Geometry: the 4x7 glyph occupies rows 1-7, so the baseline sits on row 7 - the row the stock
  kana's strokes end on. A 5 px pitch means a 9-letter name is 44 px and fits the 48 px field.

  The page's byte layout lives in `tr/page_font.py` (2 bytes per row for planes 0/1, then planes
  2/3) and the ink index is copied from the stock cell, not invented. s52 wrote this file with a
  4-byte-per-row encoder; its own `--gate` compared the image to the same encoder, so it passed and
  the screen would have drawn garbage. `--gate` now decodes the image independently and compares
  PIXELS, and `--check` prints the planned strip as ASCII so the text can be read without vision.

WHICH CELLS (s55, CENSUS-1)
  The s52 allocator walked a hardcoded `RESERVED` list and a contiguous range from `$A6`; s55 proved
  that list wrong (it still offered パンチ's `$14`, おかね's `$B5`) and it would also have taken the
  labels' own art. One budget rule now: the cells come from `menu_labels_patch.pool(img, allow_wide=
  True)` - every pristine cell no drawn string reaches, measured on the disc as it stands - and
  `--write` refuses anything outside it. Short names pad with the stock space byte `$20`, the byte
  field 6 already pads with, so no shared blank tile is needed.

  python build/place_names_patch.py --check    # decode + report + ASCII art, write nothing
  python build/place_names_patch.py --write    # patch build/t2_en_disc.bin
  python build/place_names_patch.py --gate     # FAIL if a field is not its English / a tile is shared
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build' / 'tr'))
from name_font4x7 import FONT as _FONT4x7  # noqa: E402
import page_font as PF                    # noqa: E402

DISC = ROOT / 'build/t2_en_disc.bin'

DATA, SECTOR, HEADER = 2048, 2352, 16
def ud_to_raw(off):
    return (off // DATA) * SECTOR + HEADER + (off % DATA)

PAGE_UD = PF.PAGE_UD        # resident 256-glyph page, tiles $080-$17F
FIELD_UD = 0x89071         # six 6-byte place-name fields, contiguous
FIELDS = 6
CELLS = 6
PAD = 0x20                 # the space byte the block already pads with
TOP = 1                    # glyph rows land on 1..7: the stock kana's baseline is row 7

PRISTINE = [
    bytes([0x95, 0x19, 0x71, 0x97, 0x9D, 0x0E]),
    bytes([0x76, 0x98, 0x71, 0x97, 0x9D, 0x0E]),
    bytes([0x7C, 0x19, 0x71, 0x97, 0x9D, 0x0E]),
    bytes([0x71, 0x92, 0x98, 0x97, 0x9D, 0x0E]),
    bytes([0x75, 0x19, 0x7D, 0x97, 0x9D, 0x0E]),
    bytes([0x8C, 0x95, 0x73, 0x20, 0x20, 0x20]),
]
NAMES = ['Yourland', 'Karialand', 'Sealand', 'Amerirand', 'Ausland', 'Fuyuu']

INK_TILE = 0x14A           # stock は: the ink index we copy


def load_page(img):
    # the page is 256 cells; the byte layout lives in page_font (2 bytes per row, planes 0/1, then 2/3)
    def tile(t):
        return PF.page_cell(img, t - PF.PAGE_FIRST)
    return tile


def ink_index(tile_bytes):
    return PF.ink_index(tile_bytes)


def render(name, ink):
    """48x8 strip: the shared font at a 5 px pitch (m/w 5 px wide), glyphs on rows 1-7.

    The encoder and the geometry both live in page_font; this only reshapes the cells back into
    one 48-column grid so `plan()`/`--gate` keep their shape.
    """
    grids, width = PF.render_strip(name, CELLS, ink, top=TOP)
    grid = [[grids[c][y][x] for c in range(CELLS) for x in range(8)] for y in range(8)]
    return grid, width


def encode_cell(grid, cell):
    return PF.encode([[grid[y][cell * 8 + x] for x in range(8)] for y in range(8)])


def _ud_image(raw):
    """De-frame a 2352-byte-sector disc into the 2048-byte user-data image the page lives in.

    This file writes with `ud_to_raw()` on the framed file, but `menu_labels_patch` works on the
    de-framed image (its `deframe()` takes a path). Passing the framed bytes straight to `pool()`
    reads the wrong offsets and its ledger assert fires - s55 hit exactly that.
    """
    return bytearray(b''.join(bytes(raw[o + HEADER:o + HEADER + DATA])
                              for o in range(0, len(raw) - SECTOR + 1, SECTOR)))


def free_cells(img):
    """The pool, in allocation order: inked cells first, then the pristine blanks.

    `menu_labels_patch.pool()` is the single budget rule (s55 CENSUS-1): pristine, not repainted by
    this build, and no drawn string - plain row, flag-tested row, block-opening row, a place field or
    the companion name `8F 19 11 99` - reaches it. Blanks go last so they stay available for a
    writer that needs a genuinely empty cell.
    """
    import menu_labels_patch as ML
    blanks, extra = ML.pool(_ud_image(img), allow_wide=True)
    return extra + blanks


def plan(img):
    tile = load_page(img)
    ink = ink_index(tile(INK_TILE))
    free = free_cells(img)
    fields, alloc = [], []
    ptr = 0
    for name in NAMES:
        grid, width = render(name, ink)
        codes = []
        for cell in range(CELLS):
            if cell * 8 >= width:
                codes.append(PAD)          # stock pad byte, exactly as field 6 pads today
                continue
            if ptr >= len(free):
                raise SystemExit(f'not enough free page cells for {name!r} ({ptr} of {len(free)})')
            code = free[ptr]
            ptr += 1
            alloc.append((code, encode_cell(grid, cell)))
            codes.append(code)
        fields.append(bytes(codes))
    return ink, fields, alloc, PAD


def read_fields(img):
    raw = ud_to_raw(FIELD_UD)
    return [bytes(img[raw + i * CELLS: raw + (i + 1) * CELLS]) for i in range(FIELDS)]


def pre_write(img):
    """The image as this writer starts from: the six fields back to the JP bytes, and every page cell
    those fields now name back to its pristine glyph.

    `pool()` excludes cells this build has repainted, so a plan measured on the BUILT image slides to
    new codes on every run - the first wiring of this file (s55) failed its own gate that way, the
    plan naming $EE-$F8 where the disc held $80-$AD. menu_labels solves it identically.
    """
    back = bytearray(img)
    pristine = PF.JP_TRACK.read_bytes()
    for i, f in enumerate(read_fields(back)):
        if f == PRISTINE[i]:
            continue
        for code in f:
            if code == PAD:
                continue
            off = ud_to_raw(PAGE_UD + code * 32)
            back[off:off + 32] = PF.page_cell(pristine, code)
    raw = ud_to_raw(FIELD_UD)
    for i, f in enumerate(PRISTINE):
        back[raw + i * CELLS: raw + (i + 1) * CELLS] = f
    return back


def _plan_back(img):
    """Plan against the image this writer starts from, so check/write/gate agree."""
    return plan(pre_write(img))


def strip_ascii(fields, alloc):
    """The planned art as text, cells joined: the strip exactly as the six cells will draw it."""
    code2cells = dict(alloc)
    for i, f in enumerate(fields):
        grids = [PF.decode(code2cells[c]) if c in code2cells else [[0] * 8 for _ in range(8)]
                 for c in f]
        print(f'  field {i+1} "{NAMES[i]}":')
        for y in range(8):
            print('    ' + ''.join(''.join('#' if g[y][x] else '.' for x in range(8))
                                   for g in grids))


def _ours(img, codes):
    """True when every code in this field is a cell this writer painted (so the field is a stale plan of
    ours, not somebody else's data): the cell differs from the pristine page."""
    pristine = _pristine_page()
    for code in codes:
        if code == PAD:
            continue
        off = ud_to_raw(PAGE_UD + code * 32)
        if bytes(img[off:off + 32]) == PF.page_cell(pristine, code):
            return False
    return True


def _pristine_page():
    return PF.JP_TRACK.read_bytes()


def cmd_check(img):
    ink, fields, alloc, blank = _plan_back(img)
    print(f'ink index {ink} (copied from tile ${INK_TILE:03X}), blank code ${blank:02X}')
    for i, (name, codes) in enumerate(zip(NAMES, fields)):
        grid, width = render(name, ink)
        print(f'  {i+1}: {name:<10} {codes.hex(" ")}  ({len(name)} chars, {width} px of {CELLS*8})')
    print(f'  {len(alloc)} art cells, codes '
          f'${alloc[0][0]:02X}-${alloc[-1][0]:02X}')
    now = read_fields(img)
    bad = 0
    for i, (cur, want) in enumerate(zip(now, fields)):
        if cur == want:
            print(f'  field {i+1}: already English')
        elif cur == PRISTINE[i]:
            print(f'  field {i+1}: pristine JP -> would write')
        elif _ours(img, cur):
            print(f'  field {i+1}: an earlier plan of ours -> would rewrite')
        else:
            print(f'  field {i+1}: UNEXPECTED {cur.hex(" ")}')
            bad = 1
    strip_ascii(fields, alloc)
    return bad


def _pool_guard(img, alloc):
    """Refuse to paint a cell outside the pool, re-measured here rather than trusted from `plan()`."""
    free = set(free_cells(img))
    bad = sorted(c for c, _ in alloc if c not in free)
    if bad:
        raise SystemExit('refusing to write: page cells ' + ' '.join(f'${c:02X}' for c in bad) +
                         ' are outside the pool (another writer repainted them, or a drawn string '
                         'reaches them) - see build/menu_labels_patch.py --census')


def cmd_write(img):
    if cmd_check(img):
        return 1
    ink, fields, alloc, blank = _plan_back(img)
    _pool_guard(pre_write(img), alloc)
    for code, cells in alloc:
        off = ud_to_raw(PAGE_UD + code * 32)          # code c is page cell c (tile c + $80)
        img[off:off + 32] = cells
    raw = ud_to_raw(FIELD_UD)
    for i, f in enumerate(fields):
        img[raw + i * CELLS: raw + (i + 1) * CELLS] = f
    DISC.write_bytes(img)
    print(f'wrote {len(alloc)} art cells + {FIELDS} fields to {DISC}')
    return 0


def cmd_gate(img):
    fail = 0
    back = pre_write(img)
    ink, fields, alloc, blank = plan(back)
    now = read_fields(img)
    for i, (cur, want) in enumerate(zip(now, fields)):
        if cur != want:
            print(f'FAIL field {i+1}: {cur.hex(" ")} != {want.hex(" ")}')
            fail = 1
    # the art is checked as PIXELS: decode the image cell with the shared decoder and compare it to
    # what the render asked for. Comparing bytes to our own encoder would pass a wrong layout.
    for i, (name, f) in enumerate(zip(NAMES, fields)):
        grid, _ = render(name, ink)
        for cell in range(CELLS):
            code = f[cell]
            if code == blank:
                continue
            want = [[grid[y][cell * 8 + x] for x in range(8)] for y in range(8)]
            got = PF.decode(PF.page_cell(img, code))
            if got != want:
                print(f'FAIL ${code:02X} (field {i+1} cell {cell+1}): pixels differ from the render')
                for y in range(8):
                    print('   want ' + ''.join('#' if v else '.' for v in want[y])
                          + '   got ' + ''.join('#' if v else '.' for v in got[y]))
                fail = 1
    # every allocated cell must still be in the pool: a later writer (or a widened census) that
    # takes one of them turns this gate red instead of quietly corrupting a name on screen
    free = set(free_cells(back))
    stale = sorted(c for c, _ in alloc if c not in free)
    if stale:
        print('FAIL not in the pool any more: ' + ' '.join(f'${c:02X}' for c in stale))
        fail = 1
    # a run-time painter rewrites these tiles after the page loads (s56: the name-entry banner owns
    # tile $100 = code $80, and "Yourland"'s Y drew as a red block after a new game)
    import menu_labels_patch as ML
    owned = ML.RUNTIME_OWNED | ML.romaji_page_codes()
    hit = sorted({c for f in now for c in f if c in owned})
    if hit:
        print('FAIL a place name uses a run-time-owned tile: ' +
              ' '.join(f'${c:02X} (tile ${c + 0x80:03X})' for c in hit))
        fail = 1
    # a tile must belong to exactly one field cell, or a name would show fragments of another
    codes = [c for f in fields for c in f if c != blank]
    if len(set(codes)) != len(codes):
        print(f'FAIL a tile code is used twice ({len(codes)} cells, {len(set(codes))} codes)')
        fail = 1
    if not fail:
        print(f'gate OK: {FIELDS} fields, {len(alloc)} cells, blank ${blank:02X}, ink {ink}')
    return fail


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--check', action='store_true')
    g.add_argument('--write', action='store_true')
    g.add_argument('--gate', action='store_true')
    a = ap.parse_args()
    img = bytearray(DISC.read_bytes())
    if a.check:
        return cmd_check(img)
    if a.write:
        return cmd_write(img)
    return cmd_gate(img)


if __name__ == '__main__':
    raise SystemExit(main())
