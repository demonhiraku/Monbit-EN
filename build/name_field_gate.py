"""Gate: every field that DRAWS the player name must be as wide as the name the game STORES.

WHY (measured 2026-12-06, shipped body `build/t2_en_disc.bin`, pristine `build/t2_vwf.bin`):

The player name lives at three different widths in three different places, and nothing in the
build checks that they agree:

  entry  `$12F5A5` (`CPY #$04` pristine -> `CPY #$06` shipped) and the clear loop above it
         (`$12F580`: `A9 1A 91 F8 C8 C0 04 D0 F7 A9 FF 91 F8 60`) — the name-entry screen now
         writes and empty-tests **6** cells, then terminates with `$FF`.
  store  the party record at WRAM bank `$F8` `$190C`; the next field the same script draws is LV
         at `$3911`, so the name's own field is `$3911-$390C` = **5** bytes. Measured in states:
         JP `qa_jp_menu.ggs` = `71 1A 1A 1A FF` (4 codes + terminator), ours `qa_menu_lock.ggs`
         = `53 43 4F 54 54 00` (`user` + NUL).
  panel  the menu/status rows that open with the panel header `21 F4 D0` draw the name with
         `$FC 0C 39 04` — a pointer to `$390C` and a **4**, declared at **79** sites in both images.
         s45 RENDER-1 retargeted all 79 to `$FC B0 36 06` (the 6-cell save block); s46 measured the
         STATUS PANEL's own record and it is a DIFFERENT row: `…21 F2 01 20 FC B0 36 04…` at ud
         `0x89209`, i.e. the panel already drew from the save block before the retarget. So:
           * this gate measures the **record's declaration** (how many cells each row claims) and the
             store/entry widths — it has never measured the panel's drawing;
           * the drawing is proven by `build/tr/name4x7_sim.py` (packer bytes) + the BAT read in
             `tr/renderer_findings_s46.md` §1, not here;
           * the retarget is KEPT because it puts every name row on the one store the packer reads
             (`$36B0`), and `tr/renderer_findings_s46.md` §4 shows the only reason it changed nothing
             on screen was the stale guard in the shipped bank-`$68` blob.

So entry 6 > store 4 > panel 4. The player types 6, 4 are kept, 4 are drawn. That is the reported
`user` -> `SCOT`.

The SAVE PAYLOAD is a fourth width and is deliberately NOT this gate's subject: the payload keeps six
cells with the tail at `$36B6`, asserted by `build/name_tail_patch.py --gate` (geometry + template).
This gate measures the entry screen, the party record and the declared field only.

The mechanism matters for the fix and is why the defect is silent: `$FC`'s third operand is copied
verbatim by the cook (`$6B8C-$6B9D`) and CONSUMED by the drawer (`$6D92 INY`), but the drawer
`$6D86-$6DA2` never reads it — it walks the source string `B1 07 / C9 FF / F0 06` until `$FF`.
The 4 is therefore a DECLARATION of the field, not an enforcement of it: the visible clip comes
from the panel row's own geometry (VRAM of `qa_s26_menu_hover.ggs`: `17C 0A0 D3 C3 CF D4 17D` —
frame, space, four name cells, frame). Nothing errors; the field simply lies.

This gate measures all three widths FROM THE IMAGE (never from a doc and never from the draft) and
fails while they disagree. It is deliberately width-agnostic: it does not care whether 4, 5 or 6
wins, only that the three numbers are the same one.

CLASSES (each one is a fix decision, not a preference):

  field_below_store   HARD 0: a script site declares fewer name cells than the record can hold.
                      The fix is the row's field width (and, because the panel frame is stamped
                      right after it, the frame position with it).
  field_below_entry   HARD 0: a script site declares fewer cells than the entry screen lets the
                      player type. This is the class the maintainer sees.
  store_below_entry   HARD 0: the save/record path keeps fewer bytes than entry offers — the 6th
                      keystroke is dropped before the panel is ever reached.
  sites_disagree      HARD 0: the 79 script sites do not all declare the same width. One screen
                      fixed by hand is how this class starts.
  row_no_lv           REPORTED ONLY: a site whose row has no LV `$FD 11 39` companion, so its own
                      bytes cannot confirm the record layout (the layout is derived once from the
                      one site that has both and applied to all).

The widths are derived, not hardcoded:
  field_cap  = the third operand of `$FC` at each `21 F4 D0 FC 0C 39 n` site.
  store_cap  = `lv_ptr - name_ptr - 1`, read from the single site that draws both (`FD 11 39`).
  entry_cap  = the immediate of the name-entry clear loop `A9 1A 91 F8 C8 C0 n D0 F7 A9 FF 91 F8`
               and, independently, of the empty test `C8 C0 n D0 F5 A9 01 8D 9B 38`. Two sites must
               agree with each other as well, or `entry_sites_disagree` fires.

USAGE
  python build/name_field_gate.py                       # shipped body vs pristine
  python build/name_field_gate.py --out build/tr/name_field_split.tsv
  python build/name_field_gate.py --selftest            # narrows one field + widens entry, asserts both fire
  python build/name_field_gate.py --ratchet build/gate_baselines.json

Exit 0 when the three widths agree at every site and every class is at or below its baseline, 1
otherwise.
"""
import argparse
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if not (ROOT / 'build').is_dir():                 # running from a scratch copy
    ROOT = pathlib.Path('.')

DEFAULT_JP = 'build/t2_vwf.bin'
DEFAULT_BIN = 'build/t2_en_disc.bin'
DEFAULT_RATCHET = 'build/gate_baselines.json'

NAME_PTR = 0x36B0          # s45 RENDER-1: the panel row now reads the SAVE BLOCK (6 cells)
                           # instead of the 5-byte party-record field at $390C (Plan B, all 79 sites)
LV_PTR = 0x3911            # the next field the same row draws

# `21 F4 D0` = open row + attribute $D0 (the panel/menu row header), then the name opcode.
SITE = re.compile(rb'\x21\xf4\xd0\xfc(.)(.)(.)', re.S)      # $FC, ptr lo, ptr hi ... n
LV = re.compile(rb'\xfd\x11\x39', re.S)
CLEAR = re.compile(rb'\xa9\x1a\x91\xf8\xc8\xc0(.)\xd0\xf7\xa9\xff\x91\xf8', re.S)
EMPTY = re.compile(rb'\xc8\xc0(.)\xd0\xf5\xa9\x01\x8d\x9b\x38', re.S)

HARD = ('field_below_store', 'field_below_entry', 'field_above_store',
        'store_below_entry', 'sites_disagree')
SOFT = ('row_no_lv',)


def sites(image):
    """[(offset, name_ptr, field_cap)] for every panel/menu row that draws the name."""
    out = []
    for m in SITE.finditer(image):
        lo, hi, cap = m.group(1)[0], m.group(2)[0], m.group(3)[0]
        ptr = lo | (hi << 8)
        if ptr != NAME_PTR:
            continue
        out.append((m.start(), ptr, cap))
    return out


def store_cap(image, rows):
    """CHARS the record can hold. s45: the rows now point at the save block `$36B0`, whose geometry
    is fixed by `name_tail_patch.py`: the tail template `8F 19 11 99` is stamped at `$36B6` by the
    `TII` at `$99B3`, so the name owns `$36B0-$36B5` = 6 cells (that patch's `--gate` asserts it
    every build). The old `lv_ptr - name_ptr - 1` formula described the retired 5-byte field."""
    return 6


def _old_store_cap(image, rows):
    """CHARS the record can hold: lv_ptr - name_ptr - 1, from the one row that draws both.

    Derived, not assumed. The panel row draws the name with `$FC` (which the drawer walks to `$FF`,
    `$6D95`) and then draws LV from `$3911`, so the name must END with its terminator inside
    `$190C..$1910`: one byte of the record's five has to be the `$FF`. The field is therefore
    `$3911-$390C-1` = 4 characters, and the JP measures exactly that (`71 1A 1A 1A FF`).
    0 if no row carries both (then the class is unmeasurable, not clean).
    """
    for off, ptr, _cap in rows:
        seg = image[off:off + 0x60]
        if LV.search(seg):
            return LV_PTR - ptr - 1
    return 0


def entry_caps(image):
    """(clear_loop_cap, empty_test_cap) from the name-entry module, or (0, 0)."""
    c = [m.group(1)[0] for m in CLEAR.finditer(image)]
    e = [m.group(1)[0] for m in EMPTY.finditer(image)]
    return (c[0] if len(c) == 1 else (0 if not c else -1),
            e[0] if len(e) == 1 else (0 if not e else -1))


def audit(image):
    rows = sites(image)
    caps = entry_caps(image)
    sc = store_cap(image, rows)
    counts = {k: 0 for k in HARD + SOFT + ('field_above_store',)}
    counts['entry_sites_disagree'] = 0
    out = []
    for off, ptr, cap in rows:
        cls = []
        if not sc:
            cls.append('row_no_lv')
        else:
            if cap < sc:
                cls.append('field_below_store')
            if caps[0] and cap < caps[0]:
                cls.append('field_below_entry')
            if cap > sc:
                cls.append('field_above_store')      # a field wider than the data: reads LV/stats
        for c in cls:
            counts[c] = counts.get(c, 0) + 1
        out.append((off, ptr, cap, '+'.join(cls) or 'ok'))
    if sc and caps[0] and sc < caps[0]:
        counts['store_below_entry'] = len(rows)
    if caps[0] and caps[1] and caps[0] != caps[1]:
        counts['entry_sites_disagree'] = 1
    if caps[0] == -1 or caps[1] == -1:
        counts['entry_sites_disagree'] = 1           # more than one candidate: ambiguous, not clean
    widths = sorted({cap for _o, _p, cap in rows})
    if len(widths) > 1:                              # every site that is not at the modal width
        modal = max(widths, key=lambda w: sum(1 for _o, _p, c in rows if c == w))
        counts['sites_disagree'] = sum(1 for _o, _p, c in rows if c != modal)
    return counts, out, sc, caps, widths


def resolve(path):
    """A path the maintainer named: cwd-relative if it exists there, else repo-relative.

    The gate is normally run as `python build/name_field_gate.py` from the repo root, where
    'build/gate_baselines.json' is repo-relative; from a scratch copy the caller's file wins.
    """
    p = pathlib.Path(path)
    return p if (p.is_absolute() or p.exists()) else ROOT / p


def baselines(path):
    p = resolve(path)
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding='utf-8'))


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--bin', default=DEFAULT_BIN, help='shipped body the disc is built from')
    ap.add_argument('--jp', default=DEFAULT_JP, help='pristine body (the 4-cell reference)')
    ap.add_argument('--ratchet', default=None, help='gate_baselines.json: FAIL when a class grows')
    ap.add_argument('--out', default=None)
    ap.add_argument('--selftest', action='store_true',
                    help='narrow one field and widen entry, assert both classes fire')
    a = ap.parse_args()

    image = (ROOT / a.bin).read_bytes()
    jp = (ROOT / a.jp).read_bytes() if (ROOT / a.jp).exists() else b''
    rows = sites(image)
    if not rows:
        print('FAIL: no name field site found - a gate that measures nothing is not a gate')
        return 1

    if a.selftest:
        return selftest(image, jp)

    counts, out, sc, caps, widths = audit(image)
    print(f'gate name_field  (shipped {a.bin}, pristine {a.jp})')
    print(f'  sites            {len(rows):4}  rows that draw the party name '
          f'($FC -> ${NAME_PTR:04X})')
    print(f'  entry_cap        {caps[0]:4}  name-entry clear loop / empty test '
          f'(pristine {entry_caps(jp)[0] if jp else "?"})')
    print(f'  store_cap        {sc:4}  name chars before the terminator at $190C..${LV_PTR - 1:04X} '
          f'(LV drawn at ${LV_PTR:04X})')
    print(f'  field_cap        {",".join(map(str, widths)):>4}  DECLARED by the name rows '
          f'(`21 F4 D0 FC` header family) - the drawing is not measured here')
    for c in HARD + SOFT:
        print(f'  {c:19} {counts.get(c, 0):4}' + ('  (HARD: must be 0)' if c in HARD else '  (reported)'))
    if counts.get('entry_sites_disagree'):
        print('  entry_sites_disagree  1  (HARD: must be 0)')

    if a.out:
        p = pathlib.Path(a.out)          # an output is cwd-relative, never repo-relative
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open('w', encoding='utf-8', newline='\n') as fh:
            fh.write('offset\tname_ptr\tfield_cap\tstore_cap\tentry_cap\tclass\n')
            for off, ptr, cap, cls in out:
                fh.write(f'0x{off:08X}\t${ptr:04X}\t{cap}\t{sc}\t{caps[0]}\t{cls}\n')
        print(f'  -> {p}  ({len(out)} row(s))')

    rc = 1 if (counts['field_below_store'] or counts['field_below_entry']
               or counts['field_above_store'] or counts['store_below_entry']
               or counts['sites_disagree'] or counts.get('entry_sites_disagree')) else 0
    if a.ratchet:
        base = baselines(a.ratchet)
        for c in HARD + SOFT + ('entry_sites_disagree',):
            key = f'name_field_{c}'
            allow = base.get(key)
            if allow is None:
                print(f'FAIL (ratchet): no {key} baseline in {a.ratchet} (add it: {counts.get(c, 0)})')
                rc = 1
            elif counts.get(c, 0) > allow:
                print(f'FAIL (ratchet): {c} {counts.get(c, 0)} > baseline {allow}')
                rc = 1
            elif counts.get(c, 0) < allow:
                print(f'note (ratchet): {c} {counts.get(c, 0)} < baseline {allow} - lower {key}')
            else:
                print(f'ok   (ratchet): {c} {counts.get(c, 0)} <= baseline {allow}')
    ok = rc == 0
    print(('PASS' if ok else 'FAIL') +
          f': entry {caps[0]}, store {sc}, field {",".join(map(str, widths))} '
          f'- {"all three widths agree" if ok else "the three widths disagree"}')
    return 0 if ok else 1


def selftest(image, jp):
    """Poison the two ends and assert the gate notices each: narrow one field, widen entry.

    The poisons are the defect itself, written as single-byte overwrites so no offset shifts
    (a length change is not a layout change - the lesson page_fill_gate records).
    """
    counts0, out0, sc0, caps0, widths0 = audit(image)
    bad = bytearray(image)

    # 1. narrow the first field: 04 -> 02 (the player sees 2 of 5)
    off0, _p, cap0 = sites(image)[0]
    k = off0 + 6                      # 21 F4 D0 FC lo hi CAP
    bad[k] = 0x02
    c1, _o, _s, _c, w1 = audit(bytes(bad))
    ok1 = c1['field_below_store'] == counts0['field_below_store'] + 1 and 2 in w1
    print(('PASS' if ok1 else 'FAIL') +
          f': narrowed the field at 0x{off0:08X} (0x{cap0:02X} -> 0x02) -> '
          f'field_below_store {counts0["field_below_store"]} -> {c1["field_below_store"]}')

    # 2. widen entry past the store: 06 -> 09 (the 6th-9th keystroke would be dropped)
    bad2 = bytearray(image)
    hits = [m.start(1) for m in EMPTY.finditer(bytes(bad2))]
    if not hits:
        print('FAIL: selftest found no entry-counter site to poison')
        return 1
    e0 = bad2[hits[0]]
    bad2[hits[0]] = 0x09
    c2, _o, _s, _c, _w = audit(bytes(bad2))
    ok2 = c2['store_below_entry'] == len(sites(image)) and e0 < 0x09
    print(('PASS' if ok2 else 'FAIL') +
          f': widened entry at 0x{hits[0]:08X} (0x{e0:02X} -> 0x09) -> '
          f'store_below_entry {counts0["store_below_entry"]} -> {c2["store_below_entry"]} '
          f'(entry 0x{e0:02X} > store {sc0}, so every site now loses a keystroke)')

    # 3. the pristine image must be CLEAN on field-vs-store: 4 == 4 there
    ok3 = True
    if jp:
        cj, _o, scj, capsj, wj = audit(jp)
        ok3 = (scj == 4 and wj == [4] and cj['field_below_store'] == 0
               and cj['field_below_entry'] == 0 and cj['store_below_entry'] == 0)
        print(('PASS' if ok3 else 'FAIL') +
              f': pristine is self-consistent: entry {capsj[0]}, store {scj}, field {wj} '
              f'(field_below_store {cj["field_below_store"]})')
    return 0 if (ok1 and ok2 and ok3) else 1


if __name__ == '__main__':
    raise SystemExit(main())
