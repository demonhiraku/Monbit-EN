"""Apply the SAFE mechanical text fixes (the ones no rewrite can improve on).

Only three classes are fixed here, because everything else either needs a translator (shredded or
truncated text) or is a false positive:

  lead-newline  a body that starts with a line break -> a blank first line in the box
  edge-space    a line that starts/ends with a space (before a `{1E}` this shifts the next box)
  dbl-space     two spaces inside a line

Each candidate is re-measured with the fitter's own rule before it is written, so a fix can never push a
row over its slot.

Usage:
  python build/tr/hygiene_fix.py [--write]
  writes build/tr/draft_manual_zzz_hygiene.tsv
"""
import argparse
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
import fit_repair as FR          # noqa: E402
import dte_compress as D         # noqa: E402
import reinsert as R             # noqa: E402

NL = chr(92) + 'n'


def fix(text):
    lines = text.split(NL)
    out = []
    for line in lines:
        line = re.sub('  +', ' ', line).strip() if line.strip() else line
        out.append(line)
    while out and not out[0].strip():
        out.pop(0)
    while out and not out[-1].strip():
        out.pop()
    return NL.join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', default='build/tr/en_all_rec.tsv')
    ap.add_argument('--out', default='build/tr/draft_manual_zzz_hygiene.tsv')
    ap.add_argument('--write', action='store_true')
    a = ap.parse_args()

    tab = R.advance_table()
    table = (ROOT / 'build/tr/dte_dict_rec.bin').read_bytes()

    rows, changed = [], 0
    for ln in (ROOT / a.work).read_text(encoding='utf-8').replace(chr(13), '').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) < 3:
            continue
        off, slot, text = f[0].upper(), int(f[1]), f[2]
        new = fix(text)
        if new == text:
            continue
        changed += 1
        o, bad_page, _n = FR.measure(D._normalize(new), slot, tab, table)
        if o > 0 or bad_page:
            continue
        rows.append((off, slot, new))

    print(f'{changed} rows had a safe mechanical defect; {len(rows)} rewritten and still fitting')
    if a.write and rows:
        with open(ROOT / a.out, 'w', encoding='utf-8', newline=chr(10)) as f:
            f.write('offset\tsrc_bytes\ten' + chr(10))
            for off, slot, text in rows:
                f.write(f'{off}\t{slot}\t{text}' + chr(10))
        print(f'-> {a.out}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
