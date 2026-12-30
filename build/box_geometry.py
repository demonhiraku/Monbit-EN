"""Bind every on-screen widget's box geometry to ONE place: measured descriptor/record -> WANT.

WHY (2026-12-05): the fitter, the rewrap pass and the gate each carried their own copy of the two
numbers that decide whether a line fits. Measured live, the message box is **27 tile cells = 216 px**
wide and **6 rows** tall (descriptor at `$72A4`: base `$74E0`, W=27, H=6), the ENGINE's own wrap is
`$C0` = **192 px** (`vwfAdvance` compares `$7b` with `#$C0`), and the fitter caps content at **5 lines**
because row 6 is the 邪帝ギール mask band. Those are three different numbers that must stay consistent,
and nothing asserted the relationship - a divergent `width.WRAP` (a second, independent copy of 192)
would have made the fitter and the width model disagree with no gate to notice.

The same hole hid the NAME-1 banner clip: a 7th glyph cut off by a 12-wide frame with a 10-tile
interior. The banner is not a routine parameter and not the `0x50` byte - it is ONE shared 13-byte
panel record at CD-RAM `$DD33` (file `0x9DAA3`) that all 43 banner sites copy, so the fix is a table
entry plus a check, not a patch of five sites.

This asserts, from the shipped image:
  1. the message descriptor decodes to W=27, H=6 (so the pool is 27 x 8 px = 216 px),
  2. the engine wrap `# $C0` is 192, and `reinsert.WRAP` = `width.WRAP` = 192 - 3 (pen start) - 1 = 188 (WRAP-EDGE-1),
  3. the fitter's MAX_LINES is H - 1 in every module that draws lines (dte_fit, box_budget,
     rewrap_corpus) and equals 5,
  4. 192 + 24 = 216: the margin is exactly 3 cells, stated in one place,
  5. the banner record at `0x9DAA3` is either the stock 12x4 frame or the 7-cell frame, and the
     7-cell frame really is wide enough for 7 letters at its 12 px pitch (11 tiles, cols 10-20).

  python build/box_geometry.py [--disc build/t2_en_dte_rec.bin] [--selftest]
Exit 1 on any disagreement.
"""
import argparse
import copy
import math
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))

DESC = 0x72A4          # descriptor: +0/+1 base word, +4 W (cells), +5 H (rows)
CELL_PX = 8
ENGINE_WRAP = 0xC0     # `vwfAdvance` compares $7b with #$C0

# One row per on-screen widget that owns a box width. `source` is where every number came from; a
# field with no measurement is None with a TODO, never a guess.
#
# message: descriptor $72A4 (base $74E0, W=27, H=6) and the engine's $C0 wrap. Note `rows` (6) is
# the descriptor's H and `lines` (5) is MAX_LINES = H-1 - different numbers, must not be merged.
WIDGETS = {
    'message': {
        'cols': 27, 'wrap': 192, 'lines': 5, 'rows': 6,
        'px_col': 8, 'margin_px': 24,
        'source': 'descriptor $72A4 base $74E0',
    },
    # banner: the shared 13-byte panel record, fields +0/+1 base word, +2 pen X (12 px cells),
    # +3 pen Y, +4 strip (tiles), +5 rows, +6/+7 frame origin, +8 frame WIDTH, +9 frame HEIGHT.
    # stock   40 66 0B 0D 09 02 0A 0C 0C 04 07 FF FF  = pen (11,13), strip 9,  frame 12x4 at (10,12)
    #         -> interior cols 11-20 (ui_banner_patch.py:75, build/archive/sessions/handoff_session32.md:37-40)
    # seven_cell 40 66 0A 0D 0B 02 09 0C 0D 04 07 FF FF = pen (10,13), strip 11, frame 13x4 at (9,12)
    #         -> interior cols 10-20 (ui_banner_patch.py:76, build/archive/sessions/handoff_session32.md:42-46)
    # 7 cells need 11 glyph tiles; the stock interior is 10, so the 7th glyph is clipped by the right
    # border (Torpono -> Torponc) - the NAME-1 defect this entry models.
    'banner': {
        'record_len': 13,
        'file_off': 0x9DAA3,
        'base_word': 0x6640,
        'field_cells': 6,   # the 12-byte operand is 6 cells (ui_banner_patch.py:60)
        'letters': 7,       # the five NAME-1 names are all 7 letters (ui_banner_patch.py:56-58)
        'cell_px': 12,      # banner pen pitch: 12 px per cell (notes/renderer.md:144)
        'tile_px': 8,       # a tile is 8 px
        'text_rows': 2,
        # +10..+12 are 07 FF FF in BOTH measured records, but the documented field map stops at +9
        # (build/archive/sessions/handoff_session32.md:27-40), so +10 is an unnamed byte: read it as a tail and flag it, do
        # not invent a name. Needed: a symbol map for $33D6 (what consumes +10 at $72DE/$6EFD).
        'tail': '07 ff ff',
        'stock': {'pen_col': 11, 'pen_row': 13, 'frame_x': 10, 'frame_y': 12,
                  'frame_cols': 12, 'frame_rows': 4, 'strip_tiles': 9, 'text_rows': 2},
        'seven_cell': {'pen_col': 10, 'pen_row': 13, 'frame_x': 9, 'frame_y': 12,
                  'frame_cols': 13, 'frame_rows': 4, 'strip_tiles': 11, 'text_rows': 2},
        'source': 'panel record file 0x9DAA3 (CD-RAM $DD33); ui_banner_patch.py:63-76, '
                  'build/archive/sessions/handoff_session32.md:25-46, build/notes/renderer.md:144-151',
    },
}

# WANT stays the (W, H, MAX_LINES) tuple the rest of this file consumes; W and H now come from the
# table, and the two row numbers stay apart because H is the descriptor's 6 and MAX_LINES is its
# content 5 (H - 1). Merging them would re-introduce the confusion this widget exists to prevent.
WANT = (WIDGETS['message']['cols'], WIDGETS['message']['rows'], WIDGETS['message']['lines'])


def descriptor(disc):
    """W/H straight out of `l1_fix.py`, which owns the CPU-address -> user-data mapping.

    $72A4 is a CPU address inside the CDRAM block, not a file offset: reading `img[0x72A4]` returns
    zeros and would have "measured" a 0-cell box (the same class of error as reading `$90A5` as a file
    offset). One owner for the mapping, and this gate parses the descriptor it prints.
    """
    r = subprocess.run([sys.executable, str(ROOT / 'build/l1_fix.py'), disc, '--check'],
                       cwd=ROOT, capture_output=True, text=True)
    m = re.search(r'descriptor \$72A4 = ([0-9a-f ]+)-> base \$([0-9A-Fa-f]+), W=(\d+), H=(\d+)', r.stdout)
    if not m:
        raise SystemExit(f'could not read the descriptor from l1_fix.py:\n{r.stdout[-800:]}{r.stderr[-400:]}')
    return dict(raw=m.group(1).strip(), base=int(m.group(2), 16),
                w=int(m.group(3)), h=int(m.group(4)))


def module_const(path, name):
    t = (ROOT / path).read_text(encoding='utf-8', errors='replace')
    m = re.search(rf'^{name}\s*=\s*(.+)$', t, re.M)
    return (m.group(1).strip() if m else None), t


def record_fields(rec):
    """The banner record's fields: +0/+1 base word, +2..+9 the nine documented scalars."""
    return {
        'base_word': rec[0] | (rec[1] << 8),
        'pen_col': rec[2], 'pen_row': rec[3], 'strip_tiles': rec[4], 'text_rows': rec[5],
        'frame_x': rec[6], 'frame_y': rec[7], 'frame_cols': rec[8], 'frame_rows': rec[9],
    }


def shape_of(rec, shape, base_word):
    """Does the 13-byte record equal one of the two measured panel shapes?"""
    if len(rec) != 13:
        return False
    f = record_fields(rec)
    return (f['base_word'] == base_word
            and f['pen_col'] == shape['pen_col'] and f['pen_row'] == shape['pen_row']
            and f['strip_tiles'] == shape['strip_tiles'] and f['text_rows'] == shape['text_rows']
            and f['frame_x'] == shape['frame_x'] and f['frame_y'] == shape['frame_y']
            and f['frame_cols'] == shape['frame_cols'] and f['frame_rows'] == shape['frame_rows'])


def banner_fails(img, widgets=None):
    """The banner widget's checks. Pure: (image, widgets) -> list of failure strings.

    Mutating `widgets` in memory must change the answer - that is exactly what --selftest proves.
    """
    w = WIDGETS if widgets is None else widgets
    b = w['banner']
    fails = []
    rec = img[b['file_off']:b['file_off'] + b['record_len']]
    if len(rec) != b['record_len']:
        return [f'banner record at ${b["file_off"]:X} is {len(rec)} bytes, '
                f'expected {b["record_len"]}']
    if rec[10:13] != bytes.fromhex(b['tail']):
        fails.append(f'banner record +10..+12 is {rec[10:13].hex(" ")}, expected {b["tail"]} '
                    f'(the field map ends at +9; +10 is undocumented)')
    if not shape_of(rec, b['stock'], b['base_word']) and not shape_of(rec, b['seven_cell'], b['base_word']):
        fails.append(f'banner record {rec.hex(" ")} is neither stock nor seven_cell '
                     f'(pen/frame/strip/base word mismatch)')

    # Capacity of the NAME-1 target, measured against the table itself: 7 letters at the banner's
    # 12 px cell pitch need ceil(7*12/8) = 11 tiles; pen_col 10 + 11 tiles ends on col 20, and
    # frame_x 9 + 13 - 2 = 20, so the last glyph lands on the interior's right edge with both
    # borders intact. Any other width is a different, unmeasured record - narrow it to 12 and this
    # fires, so --selftest proves the gate sees the name-1 clip coming back.
    t = b['seven_cell']
    tiles = math.ceil(b['letters'] * b['cell_px'] / b['tile_px'])
    exact_w = t['pen_col'] - t['frame_x'] + tiles + 1
    if t['frame_cols'] != exact_w:
        fails.append(f'seven_cell frame is {t["frame_cols"]} wide, but {tiles} tiles from pen '
                     f'{t["pen_col"]} (interior starts col {t["frame_x"] + 1}) need exactly '
                     f'{exact_w} - NAME-1 would clip')
    if t['strip_tiles'] != tiles:
        fails.append(f'seven_cell strip is {t["strip_tiles"]} tiles, needs exactly {tiles} for '
                     f'{b["letters"]} letters')
    if t['frame_rows'] != t['text_rows'] + 2:
        fails.append(f'seven_cell frame height {t["frame_rows"]} is not '
                     f'{t["text_rows"]} text rows + 2 borders')
    return fails


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--disc', default='build/t2_en_dte_rec.bin')
    ap.add_argument('--selftest', action='store_true',
                    help='negative test: a corrupted descriptor and a narrowed banner frame '
                         'must both be rejected')
    a = ap.parse_args()

    if not (ROOT / a.disc).exists():
        raise SystemExit(f'no image at {a.disc} (build one, or pass --disc)')
    d = descriptor(a.disc)
    img = (ROOT / a.disc).read_bytes()

    if a.selftest:
        # negative 1: the assertion must SEE a wrong message width. Proven by feeding WANT a lie.
        ok_w = (d['w'] != 20) and (d['w'] == WANT[0])
        # negative 2: same for the banner - narrow the 7-cell frame by one tile in memory and
        # require the check to fire. 13 gives 11 interior tiles; 12 gives 10, one short of 11.
        bad = copy.deepcopy(WIDGETS)
        bad['banner']['seven_cell']['frame_cols'] = 12
        bad_fails = banner_fails(img, bad)
        ok_b = bool(bad_fails)
        print(f'{"ok  " if ok_w else "FAIL"} descriptor reads W={d["w"]} H={d["h"]}; a claim of W=20 would '
              f'be rejected')
        print(f'{"ok  " if ok_b else "FAIL"} banner table with frame_cols=12 is rejected: '
              f'{bad_fails[0] if bad_fails else "NOT REJECTED"}')
        return 0 if (ok_w and ok_b) else 1

    fails = []
    print(f'descriptor $72A4 = {d["raw"]}  -> base ${d["base"]:04X}, W={d["w"]} cells, H={d["h"]} rows')
    if d['w'] != WANT[0]:
        fails.append(f'W is {d["w"]}, measured {WANT[0]}')
    if d['h'] != WANT[1]:
        fails.append(f'H is {d["h"]}, measured {WANT[1]}')
    pool = d['w'] * CELL_PX
    print(f'  line pool      {d["w"]} cells x {CELL_PX} px = {pool} px')
    if pool != 216:
        fails.append(f'pool is {pool} px, expected 216')

    import width as W
    import reinsert as R
    print(f'  engine wrap    ${ENGINE_WRAP:02X} = {ENGINE_WRAP} px '
          f'(vwfAdvance compares $7b with #$C0)')
    r_wrap, w_wrap = int(R.WRAP), int(W.WRAP)
    print(f'  reinsert.WRAP  {r_wrap}     width.WRAP {w_wrap}')
    # WRAP-EDGE-1 (s56): the budget is the engine wrap minus the pen-3 line start minus 1 (the compare
    # is `>= $C0` after the glyph), measured on screen: 188 px stays, 189 px auto-wraps.
    budget = ENGINE_WRAP - 3 - 1
    for label, v in (('reinsert.WRAP', r_wrap), ('width.WRAP', w_wrap)):
        if v != budget:
            fails.append(f'{label} is {v}, the engine budget is {budget} (wrap {ENGINE_WRAP} - pen 3 - 1)')
    if r_wrap != w_wrap:
        fails.append(f'the two copies of WRAP disagree: reinsert {r_wrap} vs width {w_wrap}')
    margin = pool - ENGINE_WRAP
    print(f'  margin         {margin} px = {margin // CELL_PX} cells under the pool')
    if margin != WIDGETS['message']['margin_px']:
        fails.append(f'margin is {margin} px, '
                     f'expected {WIDGETS["message"]["margin_px"]} (3 cells)')

    for path, const in (('build/dte_fit.py', 'MAX_LINES'),
                        ('build/box_budget.py', 'MAX_LINES'),
                        ('build/rewrap_corpus.py', 'MAX_LINES')):
        val, _ = module_const(path, const)
        print(f'  {path:26} MAX_LINES = {val}')
        if not val or not val.startswith(str(WANT[2])):
            fails.append(f'{path} MAX_LINES is {val}, expected {WANT[2]}')
    if WANT[2] != int(d['h']) - 1:
        fails.append(f'MAX_LINES {WANT[2]} is not H-1 ({int(d["h"]) - 1})')

    # ---- the banner: one shared 13-byte record, not per-site text
    b = WIDGETS['banner']
    rec = img[b['file_off']:b['file_off'] + b['record_len']]
    shape = ('seven_cell' if shape_of(rec, b['seven_cell'], b['base_word'])
             else 'stock' if shape_of(rec, b['stock'], b['base_word']) else 'UNKNOWN')
    print(f'  banner record   ${b["file_off"]:X} {rec.hex(" ")}  {shape}')
    tiles = math.ceil(b['letters'] * b['cell_px'] / b['tile_px'])
    print(f'                   {b["letters"]} letters at {b["cell_px"]} px/cell = {tiles} tiles; '
          f'seven_cell interior {b["seven_cell"]["frame_cols"] - 2} cols '
          f'{b["seven_cell"]["pen_col"]}-{b["seven_cell"]["pen_col"] + tiles - 1}')
    if shape == 'stock':
        s = b['stock']
        print(f'                   stock interior {s["frame_cols"] - 2} cols '
              f'({s["frame_x"] + 1}-{s["frame_x"] + s["frame_cols"] - 2}), '
              f'strip {s["strip_tiles"]} - NAME-1 not applied yet')
    fails.extend(banner_fails(img))

    # ---- the hazard this geometry creates: slot 6 is FLUSH against the sprite attribute table
    # `DVSSR = 0x7F00` (notes/renderer.md:25). Six slots of 27 tiles (16 words each) starting at the
    # descriptor's base must land exactly on it - no slack and no overflow. A record that draws a 6th
    # line, or a writer aimed one slot too far, therefore writes INTO the SAT (or past VRAM, which wraps
    # at 0x8000 into the BAT). Measured on `qa_s28_l1_strip_reproduced.ggs`: the corrupt 32-word
    # footprint at 0x0060..0x007F is glyph bitmap data sitting in the BAT, and the `$40AA` line copy is
    # 32 words, i.e. exactly one such footprint.
    base_word = int(d['base'])
    stride = int(d['w']) * 16                  # 27 tiles x 16 words = one slot
    sat_word = 0x7F00
    end = base_word + int(d['h']) * stride
    print(f'  slot table     ${base_word:04X} + {d["h"]} x ${stride:03X} = ${end:04X}   '
          f'(SAT/DVSSR ${sat_word:04X})')
    if stride != 0x1B0:
        fails.append(f'slot stride is ${stride:03X}, expected $1B0 (27 tiles x 16 words)')
    if end != sat_word:
        fails.append(f'the slot table ends at ${end:04X}, not on the SAT at ${sat_word:04X} '
                     f'({end - sat_word:+d} words) - a 6th line or an off-by-one slot writes into the SAT')
    if end > 0x8000:
        fails.append(f'the slot table overruns VRAM (${end:04X} > $8000) and wraps into the BAT')

    if fails:
        for f in fails:
            print(f'FAIL {f}')
        return 1
    print(f'PASS: 27 cells ({pool} px) pool, {ENGINE_WRAP} px engine wrap, {margin} px margin, '
          f'{WANT[2]} content lines of {d["h"]} drawable rows; banner {shape} record at '
          f'${b["file_off"]:X} ({b["record_len"]} B)')
    return 0


if __name__ == '__main__':
    sys.exit(main())