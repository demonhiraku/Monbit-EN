"""Width in pixels for ASCII text in the VWF font, and a budget check for a message.

The renderer wraps at 192 px (`vwfAdvance` compares `$7b` with #$C0); the box interior is
27 tiles = 216 px, so 192 is the usable line width with a small right margin. A message may
use two lines per box and pages on `A` after that.

Usage:
    python build/width.py "SOME TEXT"                     # one line
    python build/width.py --limit 192 --check "LINE ONE|LINE TWO"
    python build/width.py --tsv build/dialogue_full.tsv   # corpus projection
"""
import argparse
import pathlib
import sys

WIDTHS = pathlib.Path('build/vwf/fontwidth.bin')
WRAP = 188             # = reinsert.WRAP (192 engine wrap - pen 3 - 1); box_geometry pins the two together


def width(s):
    t = WIDTHS.read_bytes()
    return sum(t[ord(c) - 0x20] for c in s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('text', nargs='?', default='')
    ap.add_argument('--limit', type=int, default=WRAP)
    ap.add_argument('--check', default='')
    ap.add_argument('--tsv', default='')
    a = ap.parse_args()

    if a.text:
        print(f'{width(a.text):3d} px  "{a.text}"')

    if a.check:
        for line in a.check.split('|'):
            w = width(line)
            print(f'{"OK " if w <= a.limit else "OVER"} {w:3d}/{a.limit} px  '
                  f'{len(line):2d} chars  "{line}"')

    if a.tsv:
        # Mean advance over the whole table is 7.24 px (build/vwf/report.txt), so a 192 px
        # line holds ~26 characters of ordinary English. Bucket the corpus by source length
        # with that figure -- a per-message check must still use `--check` on the real text.
        rows = pathlib.Path(a.tsv).read_text(encoding='utf-8', errors='replace').splitlines()[1:]
        total = len(rows)
        one = two = more = 0
        for r in rows:
            f = r.split('\t')
            if len(f) < 2 or not f[1].strip():
                continue
            n = int(f[1])
            if n <= int(a.limit / 7.24):
                one += 1
            elif n <= 2 * (int(a.limit / 7.24)):
                two += 1
            else:
                more += 1
        print(f'\ncorpus {total} messages; at ~7.2 px/char (mean advance) a {a.limit} px line holds ~'
              f'{int(a.limit / 7.24)} chars:')
        print(f'  source <= {int(a.limit / 7.24)} B  -> one line   : {one}')
        print(f'  source <= {2 * (int(a.limit / 7.24))} B -> two lines  : {two}')
        print(f'  longer            -> needs paging: {more}')
        print('  (use the per-message width on the English text, not this estimate, when drafting)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
