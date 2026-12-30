#!/usr/bin/env python3
"""name_pack4 — pack a 6-letter name into the four 8-px tiles of the status panel.

WHAT IT PRODUCES (the exact bytes the CPU stub will copy, so this file is the spec)
    A name of up to 6 characters is drawn with the 4x7 font in `build/tr/name_font4x7.py`:
    4 px of ink + 1 px gap per letter, so six letters are 6*5-1 = 29 px and the four panel
    tiles hold 32 px. The result is the 128 B VRAM payload for tiles $09C-$09F (four tiles x
    16 words = 32 B each) in the measured layout (`build/notes/archive/vram_edits.md`):

        word t*16 + r      planes 0/1 of row r  (lo byte = plane 0, hi byte = plane 1)
        word t*16 + 8 + r  planes 2/3 of row r  (lo byte = plane 2, hi = plane 3)

    Ink goes in plane 0 (`p0` = the 8-px slice, bit 7 = leftmost), planes 1-3 are zero, and a
    BAT word is `(palette << 8) | tile` - the palette nibble is NOT hardcoded here because the
    panel's own colour has not been measured yet (renderer_plan_s44.md §5 #6).

WHY A SEPARATE MODULE
    The stub in `build/helpers/name4x7.asm` is a loop over the same font table; a transcription
    slip between the two would look exactly like a renderer bug. So the font table is EMITTED by
    this file (`--emit-asm`) straight from `name_font4x7.FONT`, and the sim test
    (`build/tr/name4x7_sim.py`) runs the assembled stub and compares its output to `pack()`.

USAGE
    python build/tr/name_pack4.py --name user            # ASCII proof + payload stats
    python build/tr/name_pack4.py --name user --emit-payload build/tr/_name_pack.bin
    python build/tr/name_pack4.py --emit-asm build/helpers/name4x7_font.inc
    python build/tr/name_pack4.py --selftest
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / 'build/tr'))
from name_font4x7 import FONT, CHARS   # noqa: E402  (single source of truth for the glyphs)

GLYPH_W = 4
GAP = 1
MAX_LETTERS = 6
TILES = 4
TILE_W = 8
ROWS = 7
BASE_TILE = 0x09C          # $09C-$09F: the panel's four name cells (renderer_plan_s44.md §3.4)
CONTENT = CHARS


def glyph(ch):
    """(rows) of 4 bits each, MSB = leftmost pixel, or None when the character has no glyph."""
    rows = FONT.get(ch)
    if rows is None:
        return None
    return [sum(1 << (GLYPH_W - 1 - i) for i, c in enumerate(r) if c == '#') for r in rows]


def column_mask(text):
    """32 column bytes (bit r set = ink at row r), the pixel strip that will be cut into tiles."""
    cols = [0] * (TILES * TILE_W)
    for g, ch in enumerate(text):
        rows = glyph(ch)
        if rows is None:
            # A cell with no glyph (a blank cell is $00/$8F in the name store) draws nothing.
            # The stub blanks it too, so this must not be an error - a name store can legally
            # hold the grid's unused code in a middle cell.
            continue
        for c in range(GLYPH_W):
            x = g * (GLYPH_W + GAP) + c
            if x >= len(cols):
                raise SystemExit(f'{text!r} does not fit {TILES * TILE_W} px')
            for r in range(ROWS):
                if rows[r] & (1 << (GLYPH_W - 1 - c)):
                    cols[x] |= 1 << r
    return cols


def pack(text, palette=0, base_tile=BASE_TILE):
    """(vram payload bytes, [four BAT words]) for `text`."""
    if len(text) > MAX_LETTERS:
        raise SystemExit(f'{text!r}: {len(text)} letters, the panel packs {MAX_LETTERS}')
    cols = column_mask(text)
    out = bytearray(TILES * 16 * 2)
    for t in range(TILES):
        for r in range(ROWS):
            p0 = 0
            for i in range(TILE_W):
                if cols[t * TILE_W + i] & (1 << r):
                    p0 |= 1 << (TILE_W - 1 - i)
            out[(t * 16 + r) * 2] = p0             # plane 0 (lo byte of the word)
            out[(t * 16 + r) * 2 + 1] = 0x00       # plane 1
            # planes 2/3, words 8-15, stay zero
    words = [(palette << 8) | ((base_tile + t) & 0xFF) for t in range(TILES)]
    return bytes(out), words


def proof(payload, width=None):
    """ASCII art of the payload: one line per row, '#' = ink in plane 0."""
    width = width or TILES * TILE_W
    lines = []
    for r in range(ROWS):
        line = []
        for t in range(TILES):
            p0 = payload[(t * 16 + r) * 2]
            line.append(''.join('#' if p0 & (1 << (TILE_W - 1 - i)) else '.' for i in range(TILE_W)))
        lines.append(''.join(line)[:width])
    return lines


def asm_tables():
    """The .inc the stub includes: char list, 4-column font, and the (g,c) -> (tile, bit) tables.

    Font format is TRANSPOSED relative to `FONT`: four bytes per glyph, one per pixel column, where
    bit r = ink at row r. That is what the pack loop ORs straight into the payload, so the stub never
    transposes and there is no second copy of the art to drift.
    """
    TABLE_BASE = 0xDACA        # where the asm includes this file (n4_rm2 comes first)
    n4_chars = TABLE_BASE + 8
    n4_font = n4_chars + len(CHARS)
    doff_a = n4_font + len(CHARS) * 4
    omask_a = doff_a + 24
    rm_a = omask_a + 24
    out = ['; generated by build/tr/name_pack4.py --emit-asm from name_font4x7.FONT - do not edit',
           f'; {len(CHARS)} glyphs, 4 column bytes each (bit r = ink at row r); 24 column slots',
           ';',
           '; WLA defers a `.org` label to link time, and an UNKNOWN operand makes it pick zero-page',
           '; addressing for `lda label,x` / `stx label`, which then fails at fixup. So the table',
           '; addresses are emitted as .DEFINEs (fixed constants) and the code uses those.',
           f'.define N4_CHARS_A  ${n4_chars:04X}',
           f'.define N4_FONT_A   ${n4_font:04X}',
           f'.define N4_DOFF_A   ${doff_a:04X}',
           f'.define N4_ORMASK_A ${omask_a:04X}',
           f'.define N4_RM_A     ${rm_a:04X}']
    out.append('n4_chars:')
    for i in range(0, len(CHARS), 16):
        chunk = CHARS[i:i + 16]
        out.append('    .db ' + ', '.join('$%02X' % ord(c) for c in chunk) + '   ; ' + chunk)
    out.append('n4_font:')
    for ch in CHARS:
        rows = glyph(ch)
        assert rows is not None, ch
        cols = []
        for c in range(GLYPH_W):
            m = 0
            for r in range(ROWS):
                if rows[r] & (1 << (GLYPH_W - 1 - c)):
                    m |= 1 << r
            cols.append(m)
        out.append('    .db ' + ', '.join('$%02X' % v for v in cols) + '   ; %s' % ch)
    doff, omask = [], []
    for g in range(MAX_LETTERS):
        for c in range(GLYPH_W):
            x = g * (GLYPH_W + GAP) + c
            doff.append((x // TILE_W) * 32)
            omask.append(1 << (TILE_W - 1 - (x % TILE_W)))
    out.append('; per (glyph, glyph column): payload byte offset of the tile, and the bit to OR in')
    out.append('n4_doff:')
    out.append('    .db ' + ', '.join('$%02X' % v for v in doff))
    out.append('n4_ormask:')
    out.append('    .db ' + ', '.join('$%02X' % v for v in omask))
    out.append('n4_rm:')
    out.append('    .db ' + ', '.join('$%02X' % (1 << r) for r in range(8)))
    return '\n'.join(out) + '\n'


def selftest():
    # geometry: six letters are 29 px, the strip is 32, so columns 29-31 must stay blank
    cols = column_mask('MMMMMM')
    assert len(cols) == 32, cols
    assert all(c == 0 for c in cols[29:]), 'ink past 29 px'
    # a letter that starts at x=5 straddles tiles 0 and 1 - the case a naive per-tile pack drops
    payload, words = pack('MW')
    art = proof(payload)
    assert art[0].count('#') == 2 + 2, art[0]      # M and W each ink 2 columns in row 0
    # W's first column lands at x=5, i.e. in tile 0's last pixel; the rest straddles into tile 1
    assert art[0][5] == '#', art[0]
    # every plane-1/2/3 byte is zero, and every word-8..15 byte is zero
    for t in range(TILES):
        for r in range(ROWS):
            assert payload[(t * 16 + r) * 2 + 1] == 0
        assert all(b == 0 for b in payload[(t * 16 + 8) * 2:(t * 16 + 16) * 2])
    assert words == [(0x09C + t) for t in range(TILES)], words
    assert pack('AB', palette=1)[1] == [0x019C, 0x019D, 0x019E, 0x019F]
    # round trip: re-derive the columns from the payload and compare to the source strip
    got = []
    for x in range(32):
        t, i = divmod(x, TILE_W)
        m = 0
        for r in range(ROWS):
            if payload[(t * 16 + r) * 2] & (1 << (TILE_W - 1 - i)):
                m |= 1 << r
        got.append(m)
    assert got == column_mask('MW'), 'payload does not round-trip to the column strip'
    # every character in the font table survives the trip
    for ch in CONTENT:
        p, _ = pack(ch)
        assert any('#' in line for line in proof(p)), ch
    print('selftest PASS (29 px strip, no ink in cols 29-31, planes 1-3 zero, round-trip, %d glyphs)'
          % len(FONT))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--name', default='user')
    ap.add_argument('--palette', type=lambda s: int(s, 0), default=0)
    ap.add_argument('--base-tile', type=lambda s: int(s, 0), default=BASE_TILE)
    ap.add_argument('--emit-payload')
    ap.add_argument('--emit-asm')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest() or 0
    if a.emit_asm:
        p = pathlib.Path(a.emit_asm)
        p.write_text(asm_tables(), encoding='utf-8')
        print(f'-> {p} ({len(CONTENT)} glyphs, {len(CONTENT) * 7} B table)')
        return 0
    payload, words = pack(a.name, a.palette, a.base_tile)
    print('\n'.join(proof(payload)))
    print(f'{a.name!r}: {len(payload)} B payload, BAT words '
          + ' '.join('%04X' % w for w in words))
    if a.emit_payload:
        pathlib.Path(a.emit_payload).write_bytes(payload)
        print(f'-> {a.emit_payload}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
