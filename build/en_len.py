"""Measure the SHIPPED encoded size of an English draft.

Why this exists: a rewrite that "looks short enough" is not the same as one that fits. The game stores
text DTE-compressed with the shipped 96-code dictionary, so a draft's real cost is
`len(encode_body_min(enc_body(text)))` - and that is what dte_fit uses to decide a row is over budget.

    python build/en_len.py "Great Priest sword{1A}"          # -> one number, bytes
    python build/en_len.py --tsv FILE                          # per-row: offset, budget, size, verdict
    python build/en_len.py --tsv FILE --col en --budget-col src_bytes

Use `--tsv` to check a whole draft file before handing it to an expander. Exit 1 if any row is over.
"""
from __future__ import annotations

import argparse
import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import dte_compress as D          # noqa: E402
import dte_fit as F               # noqa: E402

TABLE = ROOT / 'build/tr/dte_dict_rec96.bin'
_comp = None


def size(text: str) -> int:
    """Encoded byte length of `text` under the shipped table (line-start-safe encoder)."""
    global _comp
    if _comp is None:
        _comp = F.encoder(TABLE.read_bytes())
    return len(_comp(D.enc_body(text)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('text', nargs='?', help='one draft string to measure')
    ap.add_argument('--tsv', help='measure every row of a draft TSV')
    ap.add_argument('--col', default='en')
    ap.add_argument('--budget-col', default=None, help='column holding the byte budget (default: src_bytes then target)')
    ap.add_argument('--show', type=int, default=20, help='how many over-budget rows to print')
    a = ap.parse_args()

    if a.text is not None:
        print(size(a.text))
        return 0

    if not a.tsv:
        ap.error('give a text argument or --tsv')

    rows = list(csv.DictReader(open(a.tsv, encoding='utf-8'), delimiter='\t'))
    if not rows:
        print('no rows')
        return 0
    bcol = a.budget_col or ('src_bytes' if 'src_bytes' in rows[0] else 'target')
    over, ok = [], 0
    for r in rows:
        budget = int(r.get(bcol) or 0)
        n = size(r.get(a.col) or '')
        if budget and n > budget:
            over.append((r.get('offset', '?'), n, budget, (r.get(a.col) or '')[:52]))
        else:
            ok += 1
    print(f'{len(rows)} rows | within budget {ok} | OVER {len(over)}  (budget col: {bcol})')
    for off, n, b, txt in over[:a.show]:
        print(f'  {off:>10} {n:>4} B vs {b:>4}  (+{n-b})  {txt!r}')
    return 1 if over else 0


if __name__ == '__main__':
    sys.exit(main())
