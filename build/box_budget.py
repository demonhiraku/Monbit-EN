"""GATE-1 — the box budget, as a blocking gate over a fitted corpus TSV.

What the engine actually gives a message box (`build/font_vwf_notes.md:180`, `b2_band_diagnosis.md`):

  * six line slots of 27 VRAM cells each (`0x74E, 0x769, 0x784, 0x79F, 0x7BA, 0x7D5`, stride 27);
  * a cell is an 8-px tile column, so 27 cells = 216 px of line width, and the project's 188-px
    text budget is stricter than the pool (helper_adv wraps when the pen after a glyph is >= $C0 = 192,
    and every line starts at pen 3, so a line has 192 - 3 - 1 = 188 px: s56 WRAP-EDGE-1);
  * slot 6 (`0x7D5..0x7EF`) is aliased by the 邪帝ギール cutscene's mask band, so a box may draw
    at most **5** lines;
  * a `0x0D` is a drawn line and a `0x1E` starts a new box; the engine ALSO auto-wraps a line that runs
    past 188 px, and the row's own CR then adds a blank line (the s56 "huge gap" - WRAP-EDGE-1).

So one record is measured per BOX (`0x1E` / `{1E}` splits), and each box fails if it draws more
than 5 lines, if any drawn line is >188 px, or if a line spans >27 tile cells. The character count
(`cells()` = one per character/token) is reported too: session 22 measured the budget with it
(558 records over 5 lines, 1,685 segments over 27 characters on `en_all_rec.tsv`) and that figure
is kept as the calibration baseline (`--baseline`) and as an informational WARN, but it is not a
hard FAIL: 27 narrow characters fit the 216-px pool comfortably, and forcing character-27 wrap
cost ~1.9 KB of extra breaks and pushed 915 rows past their fixed `src_bytes` slot — i.e. it would
buy a gate by deleting words. Meaning wins over a proxy metric.

Usage
  python build/box_budget.py                      # gate build/tr/dte_out_rec.tsv (blocking)
  python build/box_budget.py --table X.tsv        # gate any text/hex corpus TSV
  python build/box_budget.py --total              # cumulative-slot model: fail when a record's TOTAL
                                                  #   drawn lines exceed 5 (writes tr/box_overflow.tsv)
  python build/box_budget.py --baseline           # reproduce session-22: 558 / 1,685
  python build/box_budget.py --quiet              # exit code only (for the assemblers)

Emits build/tr/box_budget.tsv (one row per record) and build/tr/box_budget.worklist.tsv
(the FAIL/WARN detail). Exit: 0 pass, 1 budget FAIL, 2 baseline mismatch.
"""
import argparse
import math
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))

import dte_compress as D          # noqa: E402
import reinsert as R              # noqa: E402
import rewrap_corpus as W         # noqa: E402  (the shared width/cell model)

TABLE = ROOT / 'build/dte_table_rec.bin'
OUT = ROOT / 'build/tr/box_budget.tsv'
WORKLIST = ROOT / 'build/tr/box_budget.worklist.tsv'
TOTAL_OUT = ROOT / 'build/tr/box_overflow.tsv'                 # L1: cumulative-slot overruns
BASELINE_TABLE = ROOT / 'build/tr/en_all_rec.pre_rewrap.tsv'   # calibration corpus (pre-REWRAP-1)

MAX_LINES = 5          # drawn lines per box (slot 6 is the band)
MAX_TILES = 27         # cells per line
WRAP_PX = R.WRAP       # 188 px (reinsert.WRAP, s56) — stricter than 27 x 8 px

cells = W.cells
px_of = W.px_of
tiles = W.tiles


# ------------------------------------------------------------------------------------------- text
# cells / px_of / tiles live in rewrap_corpus (one width model for fitter, reflow and gate).


# ---------------------------------------------------------------------------------------- loading
def canonical_from_hex(h):
    """Decode a DTE body and render it with the same token grammar the drafts use."""
    table = TABLE.read_bytes()
    body = D.expand(bytes.fromhex(h), table)
    out = []
    i = 0
    while i < len(body):
        b = body[i]
        if b == 0x0D:
            out.append('\n'); i += 1
        elif b == 0x1E:
            out.append('{1E}'); i += 1
        elif b == 0x81 and i + 1 < len(body) and body[i + 1] == 0x97:
            n = 4 if (i + 2 < len(body) and body[i + 2] == 0x82) else 3
            out.append('@[%s]' % body[i:i + n].hex())
            i += n
        elif 0x1A <= b <= 0x1F:
            out.append('{g%02X}' % b); i += 1
        elif 0x20 <= b <= 0x7E:
            out.append(chr(b)); i += 1
        elif b == 0x09:
            out.append(' '); i += 1
        else:
            # A raw byte is the `[NN]` passthrough, NOT a marker. Rendering it `@[NN]` made the
            # marker-range gate flag its own output: 0x18/0x19 are the digit glyphs ８/９ ($746B
            # branches 0x10..0x19 to `f9=$82, f8=$3F+code`) and 0x93 is a Shift-JIS kanji lead, so
            # a 2-hex `@[..]` is never a marker here (a real marker is 81 97 NN, rendered above).
            out.append('[%02X]' % b); i += 1
    return ''.join(out)


def load(path):
    rows = []
    for ln in pathlib.Path(path).read_text(encoding='utf-8', errors='replace').splitlines():
        f = ln.split('\t')
        if len(f) < 3 or not f[1].isdigit():
            continue
        en = f[2].strip()
        if re.fullmatch(r'\[[0-9a-fA-F\s]+\]', en):
            en = canonical_from_hex(en[1:-1].strip())
        rows.append((f[0].strip(), int(f[1]), en))
    return rows


def boxes_of(text):
    """Split a record into boxes (0x1E / {1E}); each box into drawn lines (0x0D / \\n).

    Leading/trailing empty lines are layout residue around a page break, not drawn lines; empty
    lines *inside* a box do draw a blank slot, so they stay.
    """
    out = []
    for box in text.replace('{1E}', '\x1e').split('\x1e'):
        lines = box.replace('\\n', '\n').split('\n')
        while lines and not lines[-1].strip():
            lines.pop()
        while lines and not lines[0].strip():
            lines.pop(0)
        out.append(lines)
    return out


# ------------------------------------------------------------------------------------- measurement
def measure(text):
    """(boxes, max_lines, fail_reasons, widest) for one record under the hard box rule."""
    boxes = boxes_of(text)
    reasons = []
    max_lines = 0
    widest = (0, 0, 0)          # chars, tiles, px
    for bi, lines in enumerate(boxes):
        drawn = len(lines)
        max_lines = max(max_lines, drawn)
        if drawn > MAX_LINES:
            reasons.append(f'box{bi + 1}:{drawn}L')
        for li, L in enumerate(lines):
            px = px_of(L)
            tl = tiles(px)
            c = cells(L)
            widest = (max(widest[0], c), max(widest[1], tl), max(widest[2], px))
            if px > WRAP_PX:
                reasons.append(f'box{bi + 1}line{li + 1}:{px}px')
            if tl > MAX_TILES:
                reasons.append(f'box{bi + 1}line{li + 1}:{tl}cells')
    return len(boxes), max_lines, reasons, widest


def orphan(text):
    """Last drawn line of the record holds <=2 cells (B6 — a whole line spent on a short word)."""
    lines = [l for b in boxes_of(text) for l in b if l.strip()]
    return bool(lines) and len(lines) > 1 and cells(lines[-1].strip()) <= 2


def gate(rows, quiet=False):
    out, work = [], []
    fails = warns = 0
    for off, n, text in rows:
        try:
            W.set_row(off)      # SLOT-WIDTH-1: the rung rewrap chose for this row
        except ValueError:
            pass
        nb, ml, reasons, (wc, wt, wp) = measure(text)
        is_fail = bool(reasons)
        is_warn = (not is_fail) and orphan(text)
        fails += is_fail
        warns += is_warn
        cls = 'FAIL' if is_fail else ('WARN' if is_warn else 'OK')
        out.append((off, n, nb, ml, wc, wt, wp, cls, ';'.join(reasons) or ('orphan' if is_warn else '')))
        if is_fail or is_warn:
            for bi, lines in enumerate(boxes_of(text)):
                for li, L in enumerate(lines):
                    px = px_of(L)
                    if px > WRAP_PX or tiles(px) > MAX_TILES or len(lines) > MAX_LINES \
                            or (is_warn and li == len(lines) - 1 and cells(L.strip()) <= 2 and L.strip()):
                        work.append((off, bi + 1, li + 1, cells(L), tiles(px), px,
                                     'FAIL' if is_fail else 'WARN', L[:60]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open('w', encoding='utf-8', newline='\n') as fh:
        fh.write('offset\tsrc_bytes\tboxes\tmax_drawn_lines\twidest_cells\twidest_tiles\t'
                 'widest_px\tclass\treasons\n')
        for r in out:
            fh.write('\t'.join(str(x) for x in r) + '\n')
    with WORKLIST.open('w', encoding='utf-8', newline='\n') as fh:
        fh.write('offset\tbox\tline\tcells\ttiles\tpx\tclass\ttext\n')
        for r in work:
            fh.write('\t'.join(str(x) for x in r) + '\n')
    if not quiet:
        print(f'records checked: {len(rows)}')
        print(f'  FAIL (over budget)   {fails:5}')
        print(f'  WARN (orphan line)   {warns:5}')
        print(f'  tables -> {OUT.relative_to(ROOT)}, worklist {len(work)} row(s) -> '
              f'{WORKLIST.relative_to(ROOT)}')
    return fails


def total_lines(text):
    """Cumulative-slot model (L1): the writer's slot pointer may not reset at `0x1E`.

    Sums the drawn lines of every box in one record and returns `(total, max_box)`. Under this
    model a record whose pages each fit 5 lines can still reach slot 6 (the 邪帝ギール mask band),
    which is exactly the failure the per-page gate cannot see.
    """
    boxes = boxes_of(text)
    counts = [len(b) for b in boxes]
    return sum(counts), (max(counts) if counts else 0)


def gate_total(rows, quiet=False):
    """L1 gate: charge a record that draws more than MAX_LINES in ONE box, not across boxes.

    MEASURED 2026-12-06, and this reverses the original wording: the JAPANESE disc has 474 records
    whose total drawn lines exceed 5 (up to 24 lines over 7 pages) and the retail game draws every one
    of them correctly - so the writer's slot pointer DOES reset at 0x1E. What cannot be drawn is a
    single box over 5 lines (slot 6 is the 邪帝ギール mask band). Charging per record therefore flagged
    the JP's own population, and PAGE-1 "fixed" 8 rows by joining lines to satisfy a class that was
    never damage. The hard number here is now the box; the record total is printed as information.
    """
    over, wide = [], 0
    for off, n, text in rows:
        total, max_box = total_lines(text)
        if max_box > MAX_LINES:
            over.append((off, n, total, max_box, text))
        if total > MAX_LINES:
            wide += 1
    TOTAL_OUT.parent.mkdir(parents=True, exist_ok=True)
    with TOTAL_OUT.open('w', encoding='utf-8', newline='\n') as fh:
        fh.write('offset\tsize\ttotal_lines\tmax_box\ttext\n')
        for off, n, total, max_box, text in over:
            fh.write(f'{off}\t{n}\t{total}\t{max_box}\t{text}\n')
    if not quiet:
        print(f'records checked: {len(rows)}  (box model: longest BOX per record; slot 6 = band)')
        print(f'  a box over {MAX_LINES} lines            {len(over):5}')
        print(f'  records over {MAX_LINES} total lines (info, the JP has 474)  {wide:5}')
        print(f'  table -> {TOTAL_OUT.relative_to(ROOT)}')
    return len(over)


def baseline(rows):
    """The session-22 calibration, verbatim: 27-character hard ceil per record, empties counted."""
    over = seg = 0
    maxlines = 0
    for _off, _n, text in rows:
        drawn = 0
        for L in text.replace('\\n', '\n').split('\n'):
            c = cells(L)
            drawn += max(1, -(-c // 27))
            if c > 27:
                seg += 1
        maxlines = max(maxlines, drawn)
        if drawn > 5:
            over += 1
    print(f'baseline (session-22 measure, character cells, record scope):')
    print(f'  records over 5 drawn lines: {over}   (expected 558)')
    print(f'  max drawn lines:            {maxlines}   (expected 34)')
    print(f'  segments over 27 cells:     {seg}   (expected 1685)')
    ok = (over == 558 and maxlines == 34 and seg == 1685)
    print('  BASELINE REPRODUCED' if ok else '  BASELINE MISMATCH - the model moved, do not build')
    return ok


def main():
    global OUT, WORKLIST, TOTAL_OUT
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--table', default=str(OUT.parent / 'dte_out_rec.tsv'),
                    help='corpus TSV: text (\\n, {1E}) or DTE hex in [..]')
    ap.add_argument('--baseline', action='store_true',
                    help='reproduce the session-22 calibration on build/tr/en_all_rec.tsv')
    ap.add_argument('--total', action='store_true',
                    help='L1 cumulative-slot model: fail when a record\'s TOTAL drawn lines exceed 5 '
                         '(writes build/tr/box_overflow.tsv)')
    ap.add_argument('--out', default=None, metavar='DIR',
                    help='directory for the emitted tables (default build/tr). The self-test points '
                         'this at a scratch dir so a verification run never rewrites evidence')
    ap.add_argument('--quiet', action='store_true')
    ap.add_argument('--ratchet', default=None,
                    help='gate_baselines.json: FAIL when the cumulative count grows')
    a = ap.parse_args()

    if a.out:
        d = pathlib.Path(a.out)
        d = d if d.is_absolute() else ROOT / d
        OUT, WORKLIST, TOTAL_OUT = (d / 'box_budget.tsv', d / 'box_budget.worklist.tsv',
                                    d / 'box_overflow.tsv')

    if a.baseline:
        return 0 if baseline(load(BASELINE_TABLE)) else 2
    rows = load(a.table)
    if not rows:
        print(f'STOP: no rows in {a.table}')
        return 2
    if a.total:
        over = gate_total(rows, a.quiet)
        if a.ratchet:
            import json as _j
            base = _j.loads(pathlib.Path(a.ratchet).read_text(encoding='utf-8'))
            allow = base.get('l1_overflow')
            if allow is None:
                print(f'FAIL (ratchet): no l1_overflow baseline in {a.ratchet}')
                return 1
            if over > allow:
                print(f'FAIL (ratchet): {over} > baseline {allow} record(s) reach slot 6')
                return 1
            print(f'PASS (ratchet): {over} <= baseline {allow} record(s) reach slot 6'
                  + (' - lower the baseline' if over < allow else ''))
            return 0
        if not a.quiet:
            print('PASS: no box draws more than 5 lines.' if not over
                  else f'FAIL: {over} record(s) draw a box longer than 5 lines (slot 6 is the band)')
        return 0 if not over else 1
    fails = gate(rows, a.quiet)
    if not a.quiet:
        print('PASS: every box is within 5 lines and 188 px (27 cells).' if not fails
              else f'FAIL: {fails} record(s) over the box budget - see the worklist.')
    return 0 if not fails else 1


if __name__ == '__main__':
    sys.exit(main())
