"""Translate the place-name banners the HUD draws, which no text writer can reach.

WHY THEY WERE BLANK
  Entering a town draws a centred box with the place name. That string is not text-pump data: it is a
  fixed 12-byte field inline in a UI command, copied into WRAM ($1868) and drawn by $76FE, which reads
  TWO bytes per glyph - `LDA ($79)` -> $F9 (the character), `LDA ($79),Y` -> $F8 - then calls
  `EX_GETFNT` (via `$7877`, which sets $FF = 3 in the ASCII build). The stock field holds kana, the ASCII
  font rejects kana, so the box drew blank in every build.

THE CELL FORMAT (measured live on the built disc 2026-12-06, banner reading `Noor`)
  * high byte = the ASCII character; low byte = a NON-ZERO filler (0x20). A 0x00 LOW byte ends the
    string after one glyph - that mistake drew a single `N` before the filler byte was understood.
  * the terminator is a cell whose HIGH byte is 0x00 (`00 00`); a byte < 0x20 (other than 0x0D) also
    stops the drawer, so the field must end on one.
  * 12 bytes = 6 cells = FIVE characters + terminator. An English glyph is 8 px wide while the plot
    routine writes a 16x16 cell (`$7790` writes four tiles), so names read with a half-cell gap; that is
    structural and tightening it is an 8 px plot path, not a data edit.

PLAIN LETTERS, ALL 44 NAMES (2026-12-19; 44th banner Utopia added s86g; replaces the cell format above, kept in `build_bytes` for the old disc)
  `disc_glyph.asm` steps ONE byte when the byte after a letter is below 0x82, so a field written as plain
  ASCII draws at the font's own widths (and the 0x20 filler of the older names is drawn as a 3-px space).
  Seven letters then fit the same 12 bytes: no longer instruction, no shifted script, stock frame.
  Leading spaces (12 px and 3 px) centre the name. Every name proven on screen through the user's Kabachi save
  (`tr/s82_blankbox/`). RECORD_7CELL is therefore not needed and is never written by the build.

Refuses on: a span that is neither the pristine banner nor this patch, a name longer than the field, a
non-ASCII character. `tr/banner_overlap_check.py` proved all 31 spans free of every existing claim.

  python build/ui_banner_patch.py --check         # report, write nothing
  python build/ui_banner_patch.py --write         # patch build/t2_en_disc.bin in place
  python build/ui_banner_patch.py --gate          # FAIL if a banner still draws kana
"""
import argparse
import hashlib
import pathlib
import sys

ROOT = pathlib.Path('C:/AIProject')
PRIST = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
DISC = ROOT / 'build/t2_en_disc.bin'

# offset of the 12-byte field, the English name, the stock kana (the oracle for that site)
SITES = [
    (0x2628AC, 'Tokos', 'トコス'), (0x2872EF, 'Randa', 'ランダ'), (0x2BE2B4, 'Doyle', 'ドイル'),
    (0x3883F9, 'Riska', 'リスカ'), (0x39AA3C, 'Sania', 'サニア'), (0x3BF4D4, 'Arji', 'アルジ'),
    (0x3E47F7, 'Golan', 'ゴラン'), (0x489A97, 'Yamp', 'ヤンプ'), (0x49C1BA, 'Penon', 'ペノン'),
    (0x4F7C9D, 'Tomus', 'トムス'), (0x52F1AA, 'Alma', 'アルマ'), (0x6FA755, 'Musk', 'ムスク'),
    (0x743F5B, 'Talia', 'タリア'), (0x77B11D, 'Zelus', 'ゼルス'), (0x78D74D, 'Kaple', 'カプル'),
    (0x79FCC5, 'Utal', 'ウタル'), (0x7B1EB7, 'Ulba', 'ウルバ'), (0x80E41C, 'Elpa', 'エルパ'),
    (0x88EC07, 'Beran', 'ベラン'), (0x8A1186, 'Gasta', 'ガスタ'), (0x8B32D2, 'Reims', 'ランス'),
    (0x8C5DCF, 'Tark', 'タルク'), (0x8D8369, 'Tremo', 'トレモ'),
    # six letters: the field is exactly 6 cells, and the drawer stops at the instruction's 12 bytes,
    # so no terminator is needed - measured live, banner reading `Bimaal`
    (0x4D349B, 'Bimaal', 'ビマール'), (0x3AD3AA, 'Kabaro', 'カバロ'),
    (0x7561A8, 'Selina', 'セリナ'), (0x86A0F4, 'Linton', 'リントン'),
    # the ones the first scan never saw: every name containing the long vowel ー (81 5b) was skipped
    # by the old pattern, which is why 11 banners stayed kana and drew blank in the ASCII build
    (0x22B8B6, 'Noor', 'ノール'), (0x27524A, 'Eden', 'エーデン'), (0x2D1089, 'Eden', 'エーデン'),
    (0x2AC021, 'Marl', 'マール'), (0x768B45, 'Trek', 'トレーク'), (0x7C441F, 'Dale', 'デール'),
    (0x7D7170, 'Tara', 'ターラ'), (0x7FBE38, 'Rolook', 'ロールック'), (0x844FAD, 'Oga', 'オーガ'),
    (0x8579A4, 'Norton', 'ノートン'), (0x87C91B, 'Banir', 'バニール'), (0x6307B8, 'Utopia', 'ユートピア'),
]
# seven letters: written as plain ASCII, one byte a letter, in the same 12 bytes (NAME-1)
LONG = [(0x2998F8, 'Kabachi', 'カバチ'), (0x3760A8, 'Mokkoro', 'モッコロ'),
        (0x3D2136, 'Torpono', 'トルポノ'), (0x51CE1F, 'Porossa', 'ポロッサ'),
        (0x7E95C0, 'Maranze', 'マランゼ')]

# The last disc built with the wide lettering and five blank boxes. On that image only, an old field is
# reported as PENDING; on any other disc it is a FAIL, so a rebuild cannot drop a name.
PRE_LONG_SHA1 = '50c6321ee49c03616ea1eb71d59ae252fcdc28cf'
BOX_PX = 87                        # inside of the frame, and where the text pen starts in it (measured
PEN_PX = 3                         # on renders, 2026-12-19)

CELLS = 6
FILL = 0x20

# --- the banner box itself is a 13-byte PANEL RECORD, not part of any site (measured 2026-12-06) -----
# $8C5C copies 13 bytes from ($F8) = $DD33 (bank $87, offset 0x1D33) into WRAM $33D6; $72DE/$6EFD
# consume it. Unique in the image, identical in pristine and built. Shared by ALL 43 banner sites, so
# editing it re-shapes every banner at once.
#   +0/+1 base word ($6640 = tile 0x664, the text block)   +2 pen X (cells, 12 px pitch)
#   +3 pen Y    +4 text background strip (tiles)   +5 text rows
#   +6 frame X  +7 frame Y   +8 frame WIDTH (tiles)   +9 frame HEIGHT
# Measured: 7 cells need 11 glyph tiles; stock interior is 10 and the frame is repainted AFTER the
# text, which is what clips the 7th glyph (Torpono -> Torponc). RECORD_7CELL gives an 11-tile interior
# with both borders intact. Enabling it needs the 7-letter *text* to exist too (the operand is still
# 12 bytes = 6 cells) - see work_queue card 57.
RECORD_OFF = 0x9DAA3
RECORD_STOCK = bytes.fromhex('40 66 0B 0D 09 02 0A 0C 0C 04 07 FF FF')
RECORD_7CELL = bytes.fromhex('40 66 0A 0D 0B 02 09 0C 0D 04 07 FF FF')


def build_bytes(text):
    """Six cells: [char, 0x20] each. A 6-letter name fills the field exactly (the drawer stops at
    the instruction's 12 bytes); a shorter name is FOLLOWED by space cells and a 00 00 terminator.

    The stock field opens with a space cell (`81 40`), which is what insets a JP name one cell from
    the frame - without it the text touches the border. So a name with slack gets a LEADING space
    cell (draws as a normal space), and only the remainder trails.
    """
    cells = [[ord(c), FILL] for c in text]
    if len(cells) > CELLS:
        raise SystemExit(f'{text!r} needs {len(cells)} cells, the field holds {CELLS} (NAME-1)')
    slack = CELLS - len(cells)
    lead = 1 if slack >= 2 else 0          # inset from the frame, like the stock string
    out = bytes([FILL, FILL]) * lead + bytes(b for cell in cells for b in cell)
    if slack - lead:
        out += bytes([FILL, FILL]) * (slack - lead - 1) + b'\x00\x00'
    return out


def build_plain(text):
    """Plain ASCII, one byte a letter, centred: 12-px wide spaces (81 40) then 3-px spaces, then the name.

    A short name is padded with 00; a full 12 bytes needs no terminator (the instruction ends there)."""
    widths = (ROOT / 'build/vwf/fontwidth.bin').read_bytes()
    px = sum(widths[ord(c) - 0x20] for c in text)
    lead = round(((BOX_PX - px) / 2 - PEN_PX) / widths[0]) * widths[0]
    if lead < 0:
        raise SystemExit(f'{text!r} does not fit: {px} px of {BOX_PX}')
    out = b'\x81\x40' * (lead // 12) + b' ' * (lead % 12 // widths[0]) + text.encode('ascii')
    if len(out) > 12:
        raise SystemExit(f'{text!r} needs {len(out)} bytes, the field holds 12')
    return out.ljust(12, b'\0')


def all_sites():
    """(offset, name, kana, the 12 bytes we write) for all 44 boxes."""
    return [(o, n, k, build_plain(n)) for o, n, k in SITES + LONG]


def is_kana(b):
    return 0x21 <= b <= 0x72 or 0x93 <= b <= 0xE6


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--gate', action='store_true')
    ap.add_argument('--col-test', metavar='OFF:VAL', default=None,
                    help='EXPERIMENT: rewrite the byte 2 before the field at hex OFF (the `17` before '
                         '`50`) to VAL - tests whether that byte is the text start column')
    ap.add_argument('--frame', choices=('stock', '7cell'), default=None,
                    help='the shared 13-byte banner panel record: verify/set its geometry '
                         '(7cell = 13x4 frame + pen 10 + 11-tile strip, the NAME-1 shape)')
    a = ap.parse_args()

    pri = PRIST.read_bytes()
    if a.col_test:
        off_s, val_s = a.col_test.split(':')
        off, val = int(off_s, 16), int(val_s, 16)
        img = bytearray(DISC.read_bytes())
        old = img[off]
        if a.write:
            img[off] = val
            DISC.write_bytes(bytes(img))
            print(f'col-test: {off:06X} {old:02X} -> {val:02X} at {off + 2:06X}\'s command')
        else:
            print(f'col-test would set {off:06X} {old:02X} -> {val:02X}')
        return 0
    if a.gate:
        img = DISC.read_bytes()
        bad = 0
        rec = img[RECORD_OFF:RECORD_OFF + 13]
        if rec not in (RECORD_STOCK, RECORD_7CELL):
            print(f'  FAIL record {RECORD_OFF:06X} is neither stock nor 7cell: {rec.hex(" ")}')
            bad += 1
        else:
            print(f'  record {RECORD_OFF:06X} = '
                  f'{"stock (6 cells)" if rec == RECORD_STOCK else "7cell (13x4 frame)"}')
        old_disc = hashlib.sha1(img).hexdigest() == PRE_LONG_SHA1
        old = {o: build_bytes(n) for o, n, _k in SITES}
        old.update({o: pri[o:o + 12] for o, _n, _k in LONG})
        pending = 0
        for off, name, _kana, want in all_sites():
            span = img[off:off + 12]
            if old_disc and span != want and span == old[off]:
                if off not in {o for o, _n, _k in SITES}:
                    print(f'  PENDING {off:06X} {name}: still blank on this disc, written at the next rebuild')
                pending += 1
                continue
            got = ''.join(chr(span[i]) for i in range(0, 12, 2) if span[i] >= 0x20).strip()
            ok = span == want
            bad += 0 if ok else 1
            if not ok:
                print(f'  FAIL {off:06X} expected {name!r}, found {got!r} ({span.hex(" ")})')
        print(f'{"PASS" if not bad else "FAIL"}: {len(SITES) + len(LONG) - bad - pending}/{len(SITES) + len(LONG)} '
              f'banner(s) carry their English, {pending} pending')
        return 0 if not bad else 1

    if not DISC.exists():
        print(f'STOP: {DISC} missing - build the disc first')
        return 2
    img = bytearray(DISC.read_bytes())
    if a.frame:
        want = RECORD_7CELL if a.frame == '7cell' else RECORD_STOCK
        cur = bytes(img[RECORD_OFF:RECORD_OFF + 13])
        if cur not in (RECORD_STOCK, RECORD_7CELL):
            print(f'REFUSE: record {RECORD_OFF:06X} is not a known state: {cur.hex(" ")}')
            return 1
        if cur == want:
            print(f'record {RECORD_OFF:06X} already {a.frame}: {cur.hex(" ")}')
            return 0
        print(f'{"write" if a.write else "would write"} record {RECORD_OFF:06X}: '
              f'{cur.hex(" ")} -> {want.hex(" ")}')
        if a.write:
            img[RECORD_OFF:RECORD_OFF + 13] = want
            DISC.write_bytes(bytes(img))
            print('record written; edcre runs next in the build')
        return 0
    done = already = 0
    for off, name, kana, want in all_sites():
        oracle = pri[off:off + 12]
        cur = bytes(img[off:off + 12])
        if cur == want:
            print(f'  already {off:06X} {name}')
            already += 1
            continue
        if cur != oracle and cur != want:
            # an earlier version of this patch (ASCII high bytes + filler) is fine to overwrite;
            # kana, junk or a moved string is not
            ascii_shape = all((cur[i] > 0x20 and cur[i] < 0x7F) or cur[i] == 0x00 for i in range(0, 12, 2))
            if not ascii_shape and not (len(name) <= CELLS and cur == build_bytes(name)):
                print(f'  REFUSE  {off:06X}: not the pristine banner ({cur.hex()}) - a writer moved it')
                return 1
            print(f'  upgrade {off:06X} earlier patch -> {name}')
        if not any(is_kana(b) for b in oracle):
            print(f'  REFUSE  {off:06X}: {oracle.hex()} holds no kana - wrong field')
            return 1
        print(f'  {"write" if a.write else "would write"} {off:06X} {kana} -> {name}')
        if a.write:
            img[off:off + 12] = want
            done += 1
    if a.write and done:
        DISC.write_bytes(bytes(img))
        print(f'wrote {done} banner(s) into {DISC.name}; edcre runs next in the build')
    elif not a.write:
        print(f'dry run - {len(SITES) + len(LONG) - already} site(s) would change')
    return 0


if __name__ == '__main__':
    sys.exit(main())
