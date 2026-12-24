#!/usr/bin/env python3
"""UI status badges (PSN/CRS), battle Shadow label (SHD), and 9F-BLOCK-1 Fly town names.

Found by the s85 full-disc tile/UI audit:
  1. Poison ($2C/$2D = どく, colour index 3) and Curse ($2E/$2F = のろ, colour index 6) rounded pill
     badges were overwritten by ASCII punctuation `, - . /`. Used by the field status panel routine
     at ud 0x086083..0x08609B (filling $309E/$30A4/$30AA — closes `309E-LOOK-1`) and by 231 battle
     status box entries (`4C 56 F2 06 F4 C0 2C 2D F4 F0`, 77 banks x 3 party slots).
     Fix: render crisp 16x7 rounded pill badges `PSN` (colour 3) and `CRS` (colour 6) into the four
     remaining free resident-page cells ($CC/$CF and $D0/$ED) and repoint all 233 + 2 sites.
  2. Battle Shadow Warrior label (`F9 F3 37 F8 80 F3 20 76 03 FD 24 37 02`, 77 battle banks):
     `20 76 03` = ` カゲ` drew ` vLe` because $76='v' and $03='Le'. Replaced with `SHD` (3 B ASCII).
  3. 9F-BLOCK-1 (`ud 0x09F160..0x09F2A8`, unique copy — Fly/Teleport 24 town menu):
     all 24 5-byte kana slots drew garbled repainted tiles. Replaced in place with bold ASCII
     (16 full canon names + 8 clean 5-char abbreviations; 0 art cells, 0 window-geometry risk).

Usage:
    python build/ui_badges_patch.py --check
    python build/ui_badges_patch.py --write
    python build/ui_badges_patch.py --gate
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
sys.path.insert(0, str(ROOT / 'build' / 'tr'))
import menu_labels_patch as ML  # noqa: E402
import page_font as PF          # noqa: E402

DISC = ROOT / 'build/t2_en_disc.bin'

# 4 remaining free cells on the 256-cell resident page after menu_labels (78), attr_orbs (3), place_names (30).
PSN_CODES = (0xCC, 0xCF)   # colour index 3 (matches pristine $2C/$2D)
CRS_CODES = (0xD0, 0xED)   # colour index 6 (matches pristine $2E/$2F)

# Field status badge renderer at ud 0x086083..0x08609B:
#   a9 2c 91 05 c8 a9 2d 91 05 c8  (poison -> $2C, $2D)
#   a9 2e 91 05 c8 a9 2f 91 05 c8  (curse  -> $2E, $2F)
FIELD_SITES = (
    (0x086084, 0x2C, PSN_CODES[0]),
    (0x086089, 0x2D, PSN_CODES[1]),
    (0x086096, 0x2E, CRS_CODES[0]),
    (0x08609B, 0x2F, CRS_CODES[1]),
)

# Battle poison badge (77 battle banks x 3 party members = 231 sites)
BTL_PSN_JP = bytes.fromhex('4c 56 f2 06 f4 c0 2c 2d f4 f0')
BTL_PSN_EN = bytes.fromhex(f'4c 56 f2 06 f4 c0 {PSN_CODES[0]:02x} {PSN_CODES[1]:02x} f4 f0')
BTL_PSN_COUNT = 231

# Battle Shadow Warrior label (77 battle banks)
BTL_SHD_JP = bytes.fromhex('f9 f3 37 f8 80 f3 20 76 03 fd 24 37 02')
BTL_SHD_EN = bytes.fromhex('f9 f3 37 f8 80 f3 53 48 44 fd 24 37 02')   # 'SHD'
BTL_SHD_COUNT = 77

# 9F-BLOCK-1: 24 Fly/Teleport town names (ud of first byte of the 5-byte text field, JP hex, 5-byte EN ASCII)
TOWNS_9F = (
    (0x09F168, '89 19 99 20 20', 'Noor '),
    (0x09F174, '74 19 0d 9d 20', 'Eden '),
    (0x09F182, '8f 19 99 20 20', 'Marl '),
    (0x09F18E, '93 6f 7a 9b 20', 'Mokko'),
    (0x09F19C, '84 99 18 89 20', 'Torpo'),
    (0x09F1A8, '98 7d 76 20 20', 'Riska'),
    (0x09F1B6, '04 97 9d 20 20', 'Golan'),
    (0x09F1C2, '17 89 9d 20 20', 'Penon'),
    (0x09F1D0, '10 8f 19 99 20', 'Bimal'),
    (0x09F1DC, '18 9b 6f 7b 20', 'Poros'),
    (0x09F1EA, '71 99 8f 20 20', 'Alma '),
    (0x09F1F6, '84 9a 19 78 20', 'Trek '),
    (0x09F204, '80 98 71 20 20', 'Talia'),
    (0x09F210, '73 99 0f 20 20', 'Ulba '),
    (0x09F21E, '76 16 99 20 20', 'Kaple'),
    (0x09F22A, '08 99 7d 20 20', 'Zelus'),
    (0x09F238, '8f 97 9d 08 20', 'Maran'),
    (0x09F244, '74 99 14 20 20', 'Elpa '),
    (0x09F252, '9b 19 99 6f 78', 'Rolok'),
    (0x09F25E, '89 19 84 9d 20', 'Nortn'),
    (0x09F27A, '0f 86 19 99 20', 'Banir'),
    (0x09F286, '00 7d 80 20 20', 'Gasta'),
    (0x09F294, '8c 95 73 20 20', 'Fuyuu'),
    (0x09F2A0, '93 9d 10 6f 84', 'Monbt'),
)

# 5-row inverted cutout glyphs for 16x7 rounded status pill badges ('.' = background cutout, '#' = pill ink)
_GLYPHS_5 = {
    'P': ('###', '#.#', '###', '#..', '#..'),
    'S': ('###', '#..', '###', '..#', '###'),
    'N': ('#..#', '##.#', '#.##', '#..#', '#..#'),
    'C': ('###', '#..', '#..', '#..', '###'),
    'R': ('##.', '#.#', '##.', '#.#', '#.#'),
}


def render_pill(word, color_idx):
    """Render a 16x8 rounded pill badge with inverted cutout letters -> (left_32B, right_32B)."""
    grid = [[0] * 16 for _ in range(8)]
    for y in range(7):
        lo, hi = (2, 14) if y in (0, 6) else (1, 15)
        for x in range(lo, hi):
            grid[y][x] = color_idx
    glyphs = [_GLYPHS_5[ch] for ch in word]
    total_w = sum(len(g[0]) for g in glyphs) + len(glyphs) - 1
    x0 = (16 - total_w) // 2
    cx = x0
    for g in glyphs:
        w = len(g[0])
        for ry in range(5):
            for rx in range(w):
                if g[ry][rx] == '#':
                    grid[1 + ry][cx + rx] = 0
        cx += w + 1
    left = [[grid[y][x] for x in range(8)] for y in range(8)]
    right = [[grid[y][8 + x] for x in range(8)] for y in range(8)]
    return PF.encode(left), PF.encode(right), grid


def planned_cells():
    psn_l, psn_r, psn_g = render_pill('PSN', 3)
    crs_l, crs_r, crs_g = render_pill('CRS', 6)
    return [
        (PSN_CODES[0], psn_l, 'PSN_L'),
        (PSN_CODES[1], psn_r, 'PSN_R'),
        (CRS_CODES[0], crs_l, 'CRS_L'),
        (CRS_CODES[1], crs_r, 'CRS_R'),
    ], {'PSN': psn_g, 'CRS': crs_g}


def find_all(buf, pat):
    out, i = [], 0
    while True:
        i = buf.find(pat, i)
        if i < 0:
            return out
        out.append(i)
        i += 1


def cmd_check(img, pristine):
    cells, grids = planned_cells()
    bad = 0
    # 1. Badge tiles
    for code, want, tag in cells:
        cur = PF.page_cell(img, code)
        jp_c = PF.page_cell(pristine, code)
        if cur == want:
            st = 'ours'
        elif cur == jp_c:
            st = 'pristine -> write'
        else:
            st = 'UNEXPECTED (owned by another writer!)'
            bad += 1
        print(f'  tile ${code:02X} ({tag}): {st}')
    for name, g in grids.items():
        print(f'  badge {name}:')
        for y in range(8):
            print('    ' + ''.join('#' if v else '.' for v in g[y]))

    # 2. Field badge sites
    for ud, old, new in FIELD_SITES:
        if img[ud - 1] != 0xA9 or img[ud] not in (old, new):
            print(f'  FAIL field 0x{ud:06X}: {img[ud-1]:02X} {img[ud]:02X}')
            bad += 1
        else:
            print(f'  field 0x{ud:06X}: LDA #${img[ud]:02X} ({"ours" if img[ud] == new else f"JP -> ${new:02X}"})')

    # 3. Battle poison & shadow sites
    for label, p_jp, p_en, want_n in (
        ('battle_psn', BTL_PSN_JP, BTL_PSN_EN, BTL_PSN_COUNT),
        ('battle_shd', BTL_SHD_JP, BTL_SHD_EN, BTL_SHD_COUNT),
    ):
        n_jp, n_en = len(find_all(img, p_jp)), len(find_all(img, p_en))
        ok = (n_jp + n_en == want_n)
        print(f'  {label:12s}: JP={n_jp} EN={n_en} (expect total {want_n}) {"OK" if ok else "FAIL"}')
        if not ok:
            bad += 1

    # 4. 9F-BLOCK-1 24 town names
    n_jp, n_en = 0, 0
    for ud, ja_hex, en_txt in TOWNS_9F:
        ja_b, en_b = bytes.fromhex(ja_hex), en_txt.encode('ascii')
        assert len(ja_b) == 5 and len(en_b) == 5
        cur = bytes(img[ud:ud + 5])
        if cur == en_b:
            n_en += 1
        elif cur == ja_b:
            n_jp += 1
        else:
            print(f'  FAIL 9F town 0x{ud:06X} ({en_txt.strip()}): got {cur.hex(" ")}')
            bad += 1
    print(f'  towns_9f    : JP={n_jp} EN={n_en} / {len(TOWNS_9F)}')
    return 1 if bad else 0


def cmd_write(img, pristine):
    if cmd_check(img, pristine):
        raise SystemExit('ui_badges_patch: pre-check failed, refusing to write')
    cells, _ = planned_cells()
    for code, blob, _ in cells:
        off = PF.PAGE_UD + code * 32
        img[off:off + 32] = blob
    for ud, _old, new in FIELD_SITES:
        img[ud] = new
    for p_jp, p_en in ((BTL_PSN_JP, BTL_PSN_EN), (BTL_SHD_JP, BTL_SHD_EN)):
        for off in find_all(img, p_jp):
            img[off:off + len(p_en)] = p_en
    for ud, _ja_hex, en_txt in TOWNS_9F:
        img[ud:ud + 5] = en_txt.encode('ascii')
    ML.save(img)
    print(f'wrote 4 badge tiles, {len(FIELD_SITES)} field sites, {BTL_PSN_COUNT} battle PSN, '
          f'{BTL_SHD_COUNT} battle SHD, {len(TOWNS_9F)} 9F towns -> {DISC.name}')
    return 0


def cmd_gate(img, pristine):
    cells, _ = planned_cells()
    fail = 0
    for code, want, tag in cells:
        if PF.page_cell(img, code) != want:
            print(f'FAIL tile ${code:02X} ({tag}) pixels do not match planned badge')
            fail = 1
    for ud, _old, new in FIELD_SITES:
        if img[ud - 1] != 0xA9 or img[ud] != new:
            print(f'FAIL field 0x{ud:06X}: expected A9 {new:02X}, got {img[ud-1]:02X} {img[ud]:02X}')
            fail = 1
    for label, p_jp, p_en, want_n in (
        ('battle_psn', BTL_PSN_JP, BTL_PSN_EN, BTL_PSN_COUNT),
        ('battle_shd', BTL_SHD_JP, BTL_SHD_EN, BTL_SHD_COUNT),
    ):
        n_jp, n_en = len(find_all(img, p_jp)), len(find_all(img, p_en))
        if n_jp != 0 or n_en != want_n:
            print(f'FAIL {label}: JP={n_jp} EN={n_en} (want 0 / {want_n})')
            fail = 1
    for ud, _ja_hex, en_txt in TOWNS_9F:
        want = en_txt.encode('ascii')
        got = bytes(img[ud:ud + 5])
        if got != want:
            print(f'FAIL 9F town 0x{ud:06X}: got {got.hex(" ")} != {want.hex(" ")} ({en_txt!r})')
            fail = 1
    if not fail:
        print(f'gate OK: 4 badge cells (PSN/CRS), {len(FIELD_SITES)} field + {BTL_PSN_COUNT} battle PSN, '
              f'{BTL_SHD_COUNT} battle SHD, {len(TOWNS_9F)} 9F Fly towns')
    return fail


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--check', action='store_true')
    g.add_argument('--write', action='store_true')
    g.add_argument('--gate', action='store_true')
    a = ap.parse_args()
    img = ML.deframe(DISC)
    pristine = ML._pristine()
    if a.check:
        return cmd_check(img, pristine)
    if a.write:
        return cmd_write(img, pristine)
    return cmd_gate(img, pristine)


if __name__ == '__main__':
    raise SystemExit(main())
