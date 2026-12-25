"""Refuse to fit English that is a PLACEHOLDER rather than a translation.

Why this exists
---------------
Six rows of the shipped corpus still read `(no machine draft - translate from the Japanese)` (audit
2026-12-01, §3: `0x4FE78D`, `0x4FEA64`, `0x4FEAB9`, `0x4FED6E`, `0x4FEDE9`, `0x51D14D`). A placeholder
is 52 bytes of valid English, so it fits, it decodes, and it draws in game - `empty_guard.py` only
catches a body that encodes to NOTHING. Nothing else in the pipeline looks for it.

This is a TSV-level preflight (step 0, next to `empty_guard` / `markerless_guard`), so the fit never
spends a round on a row that was never translated. It reads the `en` column and nothing else, and it
fails closed: a read error or a row that is not `offset<TAB>src_bytes<TAB>en` is a STOP, not a skip.

Matching is deliberately conservative - a placeholder must be the WHOLE cell, or a whole bracketed /
slash-delimited segment of it, after strip + whitespace collapse + lowercase. `I'll do it tomorrow`
must NOT fire; `(no machine draft)` and `TODO` must.

Run it on the merged work TSV, before the fit:

    python build/placeholder_scan.py --work build/tr/en_all_rec.tsv    # exits 1 on any hit
"""
import argparse
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).parent.parent

# Whole-cell / whole-segment placeholders, lowercase. Keep this list short: every entry is a string a
# translator may legitimately never write, and a false STOP costs more than a missed oddity.
PATTERNS = ('no machine draft', 'machine draft', 'todo', 'fixme', 'tbd', '???')

SEG_SPLIT = re.compile(r'[()\[\]{}<>/|]')      # bracketed / slash-delimited segments
DASH_SPLIT = re.compile(r'\s+[-\u2013\u2014]\s+')   # " - " clause inside one (the shipped form is
                                                    # `(no machine draft - translate from the Japanese)`)


def norm(cell):
    return re.sub(r'\s+', ' ', cell.strip()).lower()


def _segments(s):
    """Candidate pieces of one normalised cell: the cell itself, each bracketed/slash-delimited
    segment, and each dash-separated clause of those. A piece must EQUAL the pattern - this is never
    a substring test, so `I'll do it tomorrow` cannot fire."""
    out = [s]
    for seg in SEG_SPLIT.split(s):
        seg = seg.strip()
        if not seg:
            continue
        out.append(seg)
        out.extend(p.strip() for p in DASH_SPLIT.split(seg) if p.strip())
    return out


def placeholder_in(cell):
    """The pattern this cell is (whole cell, whole segment, or whole clause), or None."""
    cands = _segments(norm(cell))
    for pat in PATTERNS:
        if pat in cands:
            return pat
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', default='build/tr/en_all_rec.tsv',
                    help='merged work TSV: offset<TAB>src_bytes<TAB>en')
    a = ap.parse_args()

    p = ROOT / a.work
    try:
        lines = p.read_text(encoding='utf-8').replace('\r', '').splitlines()
    except OSError as e:
        print(f'STOP: cannot read {a.work}: {e}')
        return 1

    hits, malformed = [], []
    for ln, line in enumerate(lines):
        if not line.strip():
            continue
        f = line.split('\t')
        if ln == 0 and f[0].lower().lstrip('\ufeff').startswith('offset'):
            continue
        if len(f) < 3 or not f[0].strip():
            malformed.append(ln + 1)
            continue
        pat = placeholder_in(f[2])
        if pat:
            try:
                tag = f'0x{int(f[0], 0):06X}'
            except ValueError:
                tag = f[0].strip()
            hits.append((tag, pat, f[2]))

    if malformed:
        print(f'STOP: {len(malformed)} malformed row(s) (not offset<TAB>src_bytes<TAB>en) in {a.work}; '
              f'line(s) {malformed[:10]}')
        return 1

    if hits:
        for tag, pat, en in hits:
            print(f'{tag}  {pat}  {en.strip()[:50]}')
        print(f'STOP: {len(hits)} untranslated placeholder row(s) - translate them before the fit')
        return 1

    print(f'PASS  no placeholder text in {a.work}  []')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
