"""Translate the status panel's (`つよさ`) label block, in place, from the disc.

WHY THIS FILE EXISTS
  Session 50 found the eight labels in the image and translated them BY HAND into
  `build/t2_en_disc.bin` + `edcre`. Nothing in the build made that edit, so the next
  `disc_only_assemble.sh` would silently wipe it and the pinned sha would then describe an image
  no script can reproduce. This is the writer for that block.

THE BLOCK (measured 2026-12-08, re-measured 2026-12-09)
  Eight byte-string composer records, contiguous, 14 bytes each, raw `0x9D8D8` (cells start at
  `0x9D8B8`/`0x9D8DB` as the session-50 card records them - the cell string is the record +3):

      FE FE 20 <7 cells> FD <lo hi> 02

  each unique in the pristine track, and each laid out by the panel's own composer; the trailing
  `FD <lo hi> 02` is the value slot and is left untouched.

THE CODE -> TILE RULE, AND THE TRAP IT SET
  The composer draws `tile = byte + $80` out of the resident 256-glyph page at ud `0x93000`
  (page covers tiles `$080-$17F`). Measured from the JP state `build/states_in/s50_status_panel.state`
  (BAT row 10, cols 2-4 = tiles `$141 $134 $15E`), and from the page bytes themselves:

      byte $C1 -> tile $141  = ち          byte $B4 -> tile $134 = え
      byte $DE -> tile $15E  = the colon   byte $57 -> tile $0D7 = `W` (ASCII page)

  So the JP colon is **byte `$DE`** (a kana-page cell), NOT ASCII `$3A`: `$3A` maps to tile `$BA`,
  which is BLANK in this page. The session-50 hand edit wrote `3a`, so the shipped labels draw
  `WIS VIT STR SPD ATK DEF` with the colon cell empty - a silent, non-crashing defect that no gate
  could see because the letters themselves are right. `--gate` now asserts every non-space cell of
  every label lands on a page tile WITH INK, which is the check that catches that class.

  (The letters need no art: page tiles `$C1-$DA` are the stock ASCII capitals, `$A0` is a blank
  space. Only the colon is a non-ASCII byte.)

Refuses on: a pristine span that is not exactly the JP record (a moved block must stop the build,
not be overwritten), a cell wider than the seven the field holds, a non-ASCII character other than
the colon. Idempotent: an image already carrying the English is left alone, and an earlier ASCII
variant (the `$3A` hand edit) is upgraded in place.

  python build/status_labels_patch.py --check   # report, write nothing
  python build/status_labels_patch.py --write   # patch build/t2_en_disc.bin in place
  python build/status_labels_patch.py --gate    # FAIL if a label is not its English, or has no ink
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PRIST = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
DISC = ROOT / 'build/t2_en_disc.bin'

# the resident 8x8 page: ud offset 0x93000, tile n at (n - 0x80) * 32 bytes
PAGE_UD = 0x93000
PAGE_FIRST = 0x80

CELLS = 7
PAD = 0x20
COLON = 0xDE            # the JP colon cell; $3A lands on a blank page tile (see the docstring)

# (pristine 7-cell string, English). The full 14-byte record is rebuilt from these + its own tail,
# so the anchor is the JP text itself and a moved block cannot be overwritten by arithmetic.
SITES = [
    ('c1 b4 de 20 20 20 20', 'WIS:'),      # ちえ:
    ('be b2 d2 b2 df de 20', 'VIT:'),      # せいめいか:   (生命力 -> VIT, the maintainer's call)
    ('c1 b6 d7 de 20 20 20', 'STR:'),      # ちから:
    ('bd 22 d4 bb de 20 20', 'SPD:'),      # すばやさ:     ($22 = ば, a TILE-1 victim tile) - SPD not AGI:
                                           # the panel abbreviates like ATK/DEF, the prose says "speed"
    ('ba b3 e3 b7 df de 20', 'ATK:'),      # こうげきか:
    ('26 b3 e1 ae df de 20', 'DEF:'),      # ぼうぎょか:   ($26 = ぼ, ditto)
    ('bb b2 ea b2 48 50 de', 'MAX HP:'),   # さいだいHP:
    ('bb b2 ea b2 4d 50 de', 'MAX MP:'),   # さいだいMP:
]

PREFIX = b'\xfe\xfe\x20'

# The status row above the stats block: `<name> : レベル <n>` - same composer block, three cells,
# anchored by `9a 12 99 fd 11 39` (unique in pristine, ud 0x89361). レベル is tiles $11A $092 $119
# (= codes $9A/$12/$99: the katakana dakuten cells live in $01-$1F, the hiragana ones in $21-$3F -
# that is why $12 is a text code here and $22 is ば in the stats labels). Measured from the live BAT
# (row 3: 09C-09F name, 15E colon, 11A 092 119 label, 0A0, 0B1 "1"). Three cells in, three cells out.
ROW_ANCHOR_JP = bytes.fromhex('9a1299')
ROW_ANCHOR_TAIL = bytes.fromhex('fd1139')
ROW_ENGLISH = b'Lvl'          # 3 cells, so no cell is left as a space before the number field


def encode(text):
    """Seven cells: `text` translated, then PAD. The colon is the game's own colon byte."""
    out = []
    for ch in text:
        if ch == ':':
            out.append(COLON)
        elif 0x20 <= ord(ch) <= 0x7E:
            out.append(ord(ch))
        else:
            raise SystemExit(f'{text!r}: {ch!r} has no code in this composer (ASCII or the colon only)')
    if len(out) > CELLS:
        raise SystemExit(f'{text!r} needs {len(out)} cells, the field holds {CELLS}')
    return bytes(out) + bytes([PAD]) * (CELLS - len(out))


def page_tile(img, n):
    """One 8x8 4bpp page tile out of a raw-2352 image (tile n lives at section `n-$80`)."""
    ud = PAGE_UD + (n - PAGE_FIRST) * 32
    sec, ci = divmod(ud, 2048)
    raw = sec * 2352 + 16 + ci
    return img[raw:raw + 32]


def ink(tile):
    return sum(bin(b).count('1') for b in tile)


def records(pri):
    """Locate each record in the pristine track by its own JP bytes. Returns [(off, jp7, tail)]."""
    out = []
    for jp7_hex, english in SITES:
        jp7 = bytes.fromhex(jp7_hex)
        hits = []
        i = pri.find(jp7)
        while i >= 0 and len(hits) < 4:
            hits.append(i)
            i = pri.find(jp7, i + 1)
        if len(hits) != 1:
            raise SystemExit(f'REFUSE {english}: the JP cells {jp7_hex} occur {len(hits)} times in '
                             f'pristine, want exactly 1 - the block moved, fix the anchor')
        off = hits[0]
        if pri[off - 3:off] != PREFIX:
            raise SystemExit(f'REFUSE {english}: {off - 3:06X} does not open with FE FE 20 '
                             f'({pri[off - 3:off].hex(" ")}) - the record shape changed')
        tail = pri[off + CELLS:off + CELLS + 4]          # FD <lo> <hi> 02
        if len(tail) != 4 or tail[0] != 0xFD:
            raise SystemExit(f'REFUSE {english}: no FD terminator at {off + CELLS:06X} '
                             f'({tail.hex()})')
        out.append((off, jp7, tail))
    return out


def row_site(pri):
    """Locate the レベル row label. Returns its 3 cells' offset; refuses on a moved block."""
    anchor = ROW_ANCHOR_JP + ROW_ANCHOR_TAIL
    hits = []
    i = pri.find(anchor)
    while i >= 0:
        hits.append(i)
        i = pri.find(anchor, i + 1)
    if len(hits) != 1:
        raise SystemExit(f'REFUSE level label: anchor {anchor.hex(" ")} occurs {len(hits)} times in '
                         f'pristine, want 1 - the row moved')
    return hits[0], anchor


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--write', action='store_true', help='patch build/t2_en_disc.bin in place')
    ap.add_argument('--check', action='store_true', help='report only (default)')
    ap.add_argument('--gate', action='store_true', help='FAIL unless every label is its English AND '
                                                       'every non-space cell lands on inked page tile')
    a = ap.parse_args()

    if not PRIST.exists():
        print(f'STOP: pristine track missing: {PRIST}')
        return 2
    pri = PRIST.read_bytes()
    recs = records(pri)
    row_off, _row_anchor = row_site(pri)

    if a.gate:
        if not DISC.exists():
            print(f'STOP: {DISC} missing - build the disc first')
            return 2
        img = DISC.read_bytes()
        bad = set()
        if bytes(img[row_off:row_off + 3]) != ROW_ENGLISH:
            print(f'  FAIL {row_off:06X} level label: found {img[row_off:row_off + 3].hex(" ")}, '
                  f'want {ROW_ENGLISH.hex(" ")} ({ROW_ENGLISH.decode()!r})')
            bad.add(row_off)
        for b in ROW_ENGLISH:
            n = b + 0x80
            if b != PAD and ink(page_tile(img, n)) == 0:
                print(f'  FAIL {row_off:06X} level label: cell ${b:02X} -> page tile ${n:03X} is BLANK')
                bad.add(row_off)
        for (off, jp7, tail), (_jp_hex, english) in zip(recs, SITES):
            want = encode(english)
            span = img[off:off + CELLS + 4]
            if span[:CELLS] != want:
                got = ''.join(':' if b == COLON else (chr(b) if 0x20 <= b <= 0x7E else '?')
                              for b in span[:CELLS]).rstrip()
                print(f'  FAIL {off:06X} {english}: cells {span[:CELLS].hex(" ")} '
                      f'(read as {got!r}) != {want.hex(" ")} - note the colon byte must be '
                      f'${COLON:02X}, not $3A')
                bad.add(off)
                continue
            if span[CELLS] != 0xFD or span[CELLS + 1:] != tail[1:]:
                print(f'  FAIL {off:06X} {english}: value slot changed '
                      f'({span[CELLS:].hex(" ")}, pristine {tail.hex(" ")})')
                bad.add(off)
            for b in want:
                if b == PAD:
                    continue
                n = b + 0x80
                if ink(page_tile(img, n)) == 0:
                    print(f'  FAIL {off:06X} {english}: cell ${b:02X} -> page tile ${n:03X} is BLANK '
                          f'- that glyph would not draw (this is the $3A colon defect)')
                    bad.add(off)
        total = len(SITES) + 1
        print(f'{"PASS" if not bad else "FAIL"}: {total - len(bad)}/{total} '
              f'label(s) read back as their English and draw inked glyphs')
        return 0 if not bad else 1

    img = bytearray(DISC.read_bytes())
    wrote = already = upgraded = 0
    cur_row = bytes(img[row_off:row_off + 3])
    if cur_row == ROW_ENGLISH:
        print(f'  already {row_off:06X} level {ROW_ENGLISH.decode()!r}')
        already += 1
    elif cur_row == ROW_ANCHOR_JP or all(0x20 <= b <= 0x7E for b in cur_row):
        if cur_row != ROW_ANCHOR_JP:
            upgraded += 1
        print(f'  {"upgrade" if cur_row != ROW_ANCHOR_JP else ("write" if a.write else "would write")} '
              f'{row_off:06X} level レベル ({cur_row.hex(" ")}) -> {ROW_ENGLISH.decode()!r} '
              f'({ROW_ENGLISH.hex(" ")})')
        if a.write:
            img[row_off:row_off + 3] = ROW_ENGLISH
            wrote += 1
    else:
        print(f'  REFUSE  {row_off:06X}: level cells are {cur_row.hex(" ")} - neither the JP kana '
              f'({ROW_ANCHOR_JP.hex(" ")}) nor an ASCII variant; a writer moved the row')
        return 1
    for (off, jp7, tail), (_jp_hex, english) in zip(recs, SITES):
        want = encode(english)
        cur = bytes(img[off:off + CELLS])
        if cur == want:
            print(f'  already {off:06X} {english}')
            already += 1
            continue
        if cur != jp7:
            # an earlier ASCII variant (the s50 hand edit wrote $3A for the colon) is an upgrade;
            # kana or junk means a writer moved the field
            printable = all(0x20 <= b <= 0x7E for b in cur)
            if not printable:
                print(f'  REFUSE  {off:06X}: not the JP cells and not an ASCII variant '
                      f'({cur.hex(" ")}) - a writer moved the field')
                return 1
            print(f'  upgrade {off:06X} earlier ASCII variant ({cur.hex(" ")}) -> {english}')
            upgraded += 1
        else:
            print(f'  {"write" if a.write else "would write"} {off:06X} '
                  f'{jp7.hex(" ")} -> {english} ({want.hex(" ")})')
        if a.write:
            img[off:off + CELLS] = want
            wrote += 1
    if a.write and wrote:
        DISC.write_bytes(bytes(img))
        print(f'wrote {wrote} label(s) ({upgraded} upgrade(s)) into {DISC.name}; '
              f'edcre runs next in the build')
    elif not a.write:
        print(f'dry run - {len(SITES) - already} of {len(SITES)} label(s) would change')
    return 0


if __name__ == '__main__':
    sys.exit(main())
