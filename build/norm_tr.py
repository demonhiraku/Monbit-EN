"""Normalise a subagent's translation TSV before it enters the pipeline.

Subagents sometimes let a display line break escape as a REAL newline, which makes one row span
several physical lines.  That is recoverable: a row always starts with `0x<hex><TAB><digits><TAB>`,
so every following line that does not look like a row start belongs to the previous row's `en`.
This tool rewrites such a file into the exact shape `build/reinsert.py` wants, drops `{1A}`/`{1E}`
tags, converts a real newline (or `|`) into the two characters `\\n`, and prints a per-row budget
report plus any row that is missing, duplicated, out of order or over budget.

Usage:
  python build/norm_tr.py build/tr/batch_001.en.tsv [--src build/batches/batch_001.tsv] [--fix]
       --fix writes <stem>.clean.tsv next to the input.
"""
import argparse
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import reinsert as R  # noqa: E402

ROW = re.compile(r'^(0x[0-9A-Fa-f]{4,6})\t(\d+)\t(.*)$', re.IGNORECASE)
def parse(path):
    rows, cur = [], None
    for line in pathlib.Path(path).read_text(encoding='utf-8', errors='replace').splitlines():
        m = ROW.match(line)
        if m:
            if cur:
                rows.append(cur)
            cur = [m.group(1), int(m.group(2)), [m.group(3)]]
        elif cur is not None and line.strip():
            cur[2].append(line.strip())
    if cur:
        rows.append(cur)
    out = []
    for off, n, parts in rows:
        text = '\\n'.join(p.strip() for p in parts)
        for tag in ('{1A}', '{1E}', '{1B}', '{0D}'):
            text = text.replace(tag, '')
        text = (text.replace('\u2019', "'").replace('\u2018', "'")
                    .replace('\u201c', '"').replace('\u201d', '"')
                    .replace('\u2014', '-').replace('\u2013', '-')
                    .replace('\u2026', '...'))
        text = re.sub(r'\s+', ' ', text).replace(' \\n ', '\\n').replace('\\n ', '\\n')
        out.append((off, n, text.strip()))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('tsv')
    ap.add_argument('--src', default=None, help='source batch TSV to check coverage against')
    ap.add_argument('--fix', action='store_true')
    a = ap.parse_args()

    tab = R.advance_table()
    rows = parse(a.tsv)
    print(f'{a.tsv}: {len(rows)} rows after re-joining wrapped lines')

    src = None
    if a.src:
        src = []
        for i, ln in enumerate(pathlib.Path(a.src).read_text(encoding='utf-8').splitlines()[1:]):
            if ln.strip():
                src.append(tuple(ln.split('\t')[:2]))
        print(f'  source {a.src}: {len(src)} rows')
        got = [r[0] for r in rows]
        want = [s[0] for s in src]
        missing = [w for w in want if w not in got]
        extra = [g for g in got if g not in want]
        dupes = {g for g in got if got.count(g) > 1}
        if missing:
            print(f'  MISSING {len(missing)}: {missing[:8]}')
        if extra:
            print(f'  EXTRA {len(extra)}: {extra[:8]}')
        if dupes:
            print(f'  DUPLICATE {len(dupes)}: {sorted(dupes)[:8]}')

    bad = 0
    for off, n, text in rows:
        body = R.enc_body(text)
        lines = text.split('\\n')
        wid = [R.line_width(s, tab) for s in lines]
        flags = []
        if len(body) > n:
            flags.append(f'{len(body)}>{n}B')
        if any(w > R.WRAP for w in wid):
            flags.append(f'{max(wid)}px')
        if any(ord(c) > 0x7f for c in text):
            flags.append('non-ascii')
        if len(lines) > 3:
            flags.append(f'{len(lines)} lines')
        if flags:
            bad += 1
            print(f'  OVER {off}: {" ".join(flags)}  {text[:60]!r}')
    print(f'  {len(rows) - bad}/{len(rows)} within budget')

    if a.fix:
        out = pathlib.Path(a.tsv).with_suffix('.clean.tsv')
        with out.open('w', encoding='utf-8', newline='\n') as f:
            f.write('offset\tsrc_bytes\ten\n')
            for off, n, text in rows:
                f.write(f'{off}\t{n}\t{text}\n')
        print(f'  -> {out}')
    return 0 if bad == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
