"""Per-page compressed budget for chosen rows, so a hand rewrite can be measured exactly.

Prints, for each row: slot (src_bytes from the image), its pages, and for every page the
compressed size against that page's exact share of the slot. Also reports line width and count.

Usage:
  python build/dte_row_budget.py --tsv build/tr/en_all.cfit.tsv 0X52763B 0X89784F
  python build/dte_row_budget.py --tsv build/tr/en_all.cfit.tsv --text 0X26853E "Outside."
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / 'build'))

import dte_compress as D
import reinsert as R
import dte_fit as F

SEP = R"\n"
PAGE_SEP = "{1E}"
# page breaks are priced by dte_fit.break_cost(text): 1 B at a line start, 2 B mid-line.
# (This file used to charge 3 - "0x0D 0x1E 0x0D" - which no writer ever emits.)


def paginate(text):
    """Same paging rule as dte_fit: {1E} first, then auto-page at MAX_LINES display lines."""
    out = []
    for page in text.split(PAGE_SEP):
        lines = [l for l in page.split(SEP)]
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        while len(lines) > F.MAX_LINES:
            out.append(SEP.join(lines[:F.MAX_LINES]))
            lines = lines[F.MAX_LINES:]
        if lines:
            out.append(SEP.join(lines))
    return PAGE_SEP.join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tsv', default='build/tr/en_all.cfit.tsv')
    ap.add_argument('--table', default='build/dte_table.bin')
    ap.add_argument('--bin', default='build/t2_vwf.bin')
    ap.add_argument('--text', default=None, help='offset then TEXT to measure instead of the TSV')
    ap.add_argument('rows', nargs='+')
    a = ap.parse_args()

    table = pathlib.Path(a.table).read_bytes()
    data = pathlib.Path(a.bin).read_bytes()
    tab = R.advance_table()
    comp = lambda b: len(D.encode_body(b, table))  # noqa: E731

    cur = {}
    for ln in pathlib.Path(a.tsv).read_text(encoding='utf-8').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) >= 3:
            cur[f[0].upper()] = f[2]

    rows = list(a.rows)
    override = None
    if a.text:
        override = (rows[0].upper(), rows[1])
        rows = rows[:1]

    for off in rows:
        n = R.slot_end(data, int(off, 16))
        text = override[1] if override and override[0] == off.upper() else cur.get(off.upper(), '')
        text = paginate(D._normalize(text))
        pages = text.split(PAGE_SEP)
        sizes = [comp(D.enc_body(p)) for p in pages]
        total = sum(sizes) + F.break_cost(text)
        print(f'== {off}  slot {n} B  pages {len(pages)}  used {total} B  '
              f'{"OVER by %d" % (total - n) if total > n else "fits (%d spare)" % (n - total)}')
        for pi, (p, s) in enumerate(zip(pages, sizes)):
            budget = n - ((sum(sizes) - s) + F.break_cost(text))
            lines = p.split(SEP)
            widths = [R.line_width(l, tab) for l in lines]
            flag = 'OVER' if s > budget else 'ok  '
            print(f'   page {pi + 1}: {s:3d}/{budget:3d} B {flag}  lines {len(lines)} '
                  f'width {widths}  | ' + ' / '.join(lines))


if __name__ == '__main__':
    main()
