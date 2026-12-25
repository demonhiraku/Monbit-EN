#!/usr/bin/env python3
"""ATTR-ORBS-1: the attribute screen's pip meters drew `a` and `b` instead of round orbs.

Measured 2026-12-10 (ud 0x8DC8B / 0x8DC94, file build/t2_en_disc.bin):

    a0 61 ad 5e 38 c9 0e f0 02      LDY #$61 ...      (the filled pip)
    a0 62 ...                       LDY #$62          (the empty pip)

The page at ud 0x93000 holds the game's own 8x8 font, and codes $61/$62 there are ROUND ORB ART,
not letters: cell $61 is a filled disc, $62 a hollow one. The English lowercase upload repainted
$61/$62 with `a` and `b`, so every 5-pip meter on the attribute screen (seven rows: ゆうき / うん /
ちえ / あい …) draws two letters where it used to draw orbs. Nothing else on that screen broke: the
row labels are kana in the ledger's blind spot, which is a separate job (see the handoff).

The fix keeps one page codec and one budget rule: copy the two ORB cells, bit for bit, into two page
cells that nothing else draws, and repoint the two `LDY #` operands at them. Nothing is invented and
nothing is overwritten - the pristine art is the source.

PCE page geometry (build/tr/page_font.py): a cell's row y is planes 0/1 = bytes 2y, 2y+1 and planes
2/3 = bytes 16+2y, 17+2y; bit 7 is the leftmost pixel; the colour of a lit pixel is the OR of the
planes, so this copies the ORB exactly as the game draws it.

Usage
    python build/attr_orbs_patch.py --check     # what it would do, plus every `a0 61`/`a0 62` site
    python build/attr_orbs_patch.py --write     # copy the orbs, repoint the operands
    python build/attr_orbs_patch.py --gate      # decode the BUILT image, compare PIXELS to pristine

Runs as a disc-stage writer: before edcre in build/disc_only_assemble.sh, --gate after it.
"""
import argparse
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / 'tr'))
import page_font as PF                      # noqa: E402  # type: ignore[import-not-found]
import menu_labels_patch as ML              # noqa: E402  (deframe/save/pristine/pool - one codec)

DISC = HERE / 't2_en_disc.bin'
CODE_LO, CODE_HI = 0x80000, 0x8F000         # where the attribute screen's rows live (ud)
SCAN = (0x0, None)                          # immediates are counted over the whole image

# (operand ud, opcode, the page code it loads in pristine).
#   * 0x8DC8C / 0x8DC95: `LDY #$61` / `LDY #$62` — Dora Fruit row ($38C2) filled/empty fruit orbs
#     (clobbered by lowercase `a` / `b`).
#   * 0x91A71: `LDA #$70` — attribute bar ($38C8..$38E6) full 2-pip bar cell (clobbered by lowercase `p`;
#     ATTR-PAGE-1, s85).
SITES = ((0x8DC8C, 0xA0, 0x61), (0x8DC95, 0xA0, 0x62), (0x91A71, 0xA9, 0x70))

# Cells whose pristine bar art must remain IN PLACE (not repointed, gated pixel-exact against pristine):
#   * 0x91A7D: `LDA #$60` — half 2-pip bar (1 lit + 1 empty), stays untouched at $60.
#   * 0x91A53: `LDA #$B0` — empty 2-pip bar (0 lit), protected by menu_labels_patch.ART_OWNED.
PRISTINE_SITES = ((0x91A7D, 0xA9, 0x60), (0x91A53, 0xA9, 0xB0))


def plan(img, pristine):
    """-> (ink, alloc, sites) where alloc = [(old code, new code, cell)] and sites = [(ud, old, new)]."""
    free = []
    blanks, extra = ML.pool(img, allow_wide=True)
    for code in blanks + extra:
        if PF.page_cell(img, code) != PF.page_cell(pristine, code):
            continue
        free.append(code)
    # prefer a genuinely blank cell over an inked one so the choice is stable
    # A cell some routine still loads by immediate is not free, whatever the composer census says -
    # that is how the orb itself was found. Cells with no immediate anywhere in the image win, and
    # among equals the lowest code wins, so the choice is stable across runs.
    free.sort(key=lambda c: (c not in blanks, c))
    need = len({old for _, _, old in SITES})
    if len(free) < need:
        raise SystemExit(f'the page has {len(free)} spare cell(s) that hold art, {need} needed')

    new_for = {}
    alloc = []
    for old in sorted({old for _, _, old in SITES}):
        src = PF.page_cell(pristine, old)
        if not any(src):
            raise SystemExit(f'pristine ${old:02X} is blank - the operand is not the orb/bar it was')
        new = free[len(alloc)]
        new_for[old] = new
        alloc.append((old, new, src))
    sites = []
    for ud, op, old in SITES:
        if ud == 0 or img[ud - 1] != op:
            raise SystemExit(f'ud 0x{ud:05X}: no `${op:02X}` opcode before the operand - the site moved')
        if img[ud] != old:
            raise SystemExit(f'ud 0x{ud:05X}: operand is ${img[ud]:02X}, expected ${old:02X}')
        sites.append((ud, op, old, new_for[old]))
    return alloc, sites


def immediate_refs(img, code):
    """Every `LDY/LDA/LDX #code` in the code region -> [ud]. A free cell that some routine still
    selects by immediate is not free: that is how the orb itself was found, and it is the cheap
    static test for a screen the composer census cannot see."""
    out = []
    for op in (0xA0, 0xA2, 0xA9):
        i, pat = CODE_LO, bytes((op, code))
        while True:
            i = img.find(pat, i, CODE_HI)
            if i < 0:
                break
            out.append(i + 1)
            i += 2
    return sorted(out)


def other_sites(img, old):
    """Every other `LDY #old` in the code region - reported so a second meter cannot be missed."""
    out, i, pat = [], CODE_LO, bytes((0xA0, old))
    while True:
        i = img.find(pat, i, CODE_HI)
        if i < 0:
            return out
        out.append(i + 1)
        i += 2


def cmd_check(img, pristine):
    alloc, sites = plan(img, pristine)
    print(f'pristine orb cells: $61 ink {sum(sum(r) for r in PF.decode(PF.page_cell(pristine, 0x61)))} px, '
          f'$62 ink {sum(sum(r) for r in PF.decode(PF.page_cell(pristine, 0x62)))} px')
    for old, new, cell in alloc:
        print(f'  copy ${old:02X} -> ${new:02X}  ("{PF.cell_ascii(cell) if hasattr(PF, "cell_ascii") else ""}")')
    for ud, op, old, new in sites:
        mnem = {0xA0: 'LDY', 0xA9: 'LDA'}.get(op, f'${op:02X}')
        print(f'  ud 0x{ud:05X}: {mnem} #${old:02X} -> {mnem} #${new:02X}   '
              f'(context {bytes(img[ud-3:ud+4]).hex(" ")})')
    # informational: most of these are address high bytes (`4c a5 61` = JMP $61A5, `a9 85 a9 61` =
    # push $6185), not tile loads - only the two meter sites read as LDY #. Printed so the next
    # person does not have to re-derive which hits are real.
    for old in (0x61, 0x62, 0x63):
        where = [f'0x{u:05X}' for u in immediate_refs(img, old)]
        print(f'  immediates loading ${old:02X}: {", ".join(where) if where else "none"}')
    for old, new, _cell in alloc:
        was = PF.known_code(new)
        print(f'  ${new:02X} becomes the ${old:02X} orb (it was {was!r} in the Japanese page, '
              f'drawn by nothing this census can see)')
    return 0


def cmd_write(img, pristine):
    alloc, sites = plan(img, pristine)
    for _, new, cell in alloc:
        off = PF.PAGE_UD + new * 32
        img[off:off + 32] = cell
    for ud, _op, _old, new in sites:
        img[ud] = new
    ML.save(img)
    print(f'copied {len(alloc)} orb/bar cell(s) to page cells ' +
          ' '.join(f'${new:02X}' for _, new, _ in alloc) +
          f' and repointed {len(sites)} operand(s); {DISC.name} is {DISC.stat().st_size} B')
    print('run edcre afterwards (disc-stage writer) and then --gate')
    return 0


def cmd_gate(img, pristine):
    fail = 0
    for ud, op, old in SITES:
        cur = img[ud]
        src = PF.page_cell(pristine, old)
        if cur == old:
            print(f'FAIL ud 0x{ud:05X} still loads ${old:02X} (the cell that now holds a letter)')
            fail = 1
            continue
        got = PF.page_cell(img, cur)
        if got != src:
            print(f'FAIL ud 0x{ud:05X} loads ${cur:02X}, whose pixels are not pristine ${old:02X}')
            fail = 1
        if img[ud - 1] != op:
            print(f'FAIL ud 0x{ud:05X}: the opcode before the operand is ${img[ud-1]:02X}, not {op:02X}')
            fail = 1
    for ud, op, code in PRISTINE_SITES:
        if img[ud - 1] != op or img[ud] != code:
            print(f'FAIL ud 0x{ud:05X}: expected {op:02X} {code:02X}, got {img[ud-1]:02X} {img[ud]:02X}')
            fail = 1
            continue
        if PF.page_cell(img, code) != PF.page_cell(pristine, code):
            print(f'FAIL ud 0x{ud:05X}: cell ${code:02X} no longer matches pristine bar pixels')
            fail = 1
    if not fail:
        print(f'gate OK: {len(SITES)} repointed orb/bar code(s) + {len(PRISTINE_SITES)} in-place bar cell(s) match pristine pixels')
    return fail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--gate', action='store_true')
    a = ap.parse_args()
    img = ML.deframe(DISC)
    pristine = ML._pristine()
    if a.check:
        return cmd_check(img, pristine)
    if a.write:
        return cmd_write(img, pristine)
    if a.gate:
        return cmd_gate(img, pristine)
    ap.print_help()
    return 2


if __name__ == '__main__':
    sys.exit(main())
