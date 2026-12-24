"""Fix name drift row by row: replace a drifting English spelling with the established one.

`fact_check.py` reports which row lacks an established name. This applies the MINIMAL fix - swap the
drifting token for the established spelling in that row's English - and refuses any swap that would push
the row over its slot (measured with the fitter's own rule: `encode_body_min` + 3 bytes per page break).

Usage:
  python build/tr/name_fix.py [--write]
Reads  build/tr/fact_check.tsv  +  build/tr/en_all_rec.tsv
Writes build/tr/draft_manual_zzz_namefix.tsv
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

# Confirmed drift pairs (established spelling <- what the rows say). A pair is only listed here after
# the JP katakana was checked: ベラン is Belan, エロー is Ero, オースランド is Ausland, ブラガール is
# Buragirl, ォリアランド is Orialand, ターラ is Tarla, ユーアランド is Yourland.
# s57 (Claude): SUPERSEDED for place/person names - tr/name_normalize.NAMES is canon (first entry). ブラガール and
# ォリアランド were misreads of ブラキール / カリアランド (table.py, KANA-DECODE-1), and ターラ's canon is Tara (the HUD
# banner). The three pairs below were turned round to match NAMES so a rerun cannot reintroduce them.
PAIRS = [
    ('Beran', 'Belan'), ('Elow', 'Ero'), ('Othland', 'Ausland'), ('Buragirl', 'Brakeel'),
    ('Orialand', 'Karialand'), ('Youaland', 'Yourland'), ('Tarla', 'Tara'),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', default='build/tr/fact_check.tsv')
    ap.add_argument('--work', default='build/tr/en_all_rec.tsv')
    ap.add_argument('--out', default='build/tr/draft_manual_zzz_namefix.tsv')
    ap.add_argument('--write', action='store_true')
    a = ap.parse_args()

    tab = R.advance_table()
    table = (ROOT / 'build/tr/dte_dict_rec.bin').read_bytes()

    en = {}
    for ln in (ROOT / a.work).read_text(encoding='utf-8').replace(chr(13), '').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) >= 3:
            en[f[0].upper()] = (int(f[1]), f[2])

    flagged = []
    for ln in (ROOT / a.check).read_text(encoding='utf-8').replace(chr(13), '').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) >= 2:
            flagged.append((f[0].upper(), f[1]))

    out, skipped = [], []
    for off, miss in flagged:
        if off not in en:
            continue
        slot, text = en[off]
        old = text
        for bad, good in PAIRS:
            # whole-token match only: "Tara" must not fire inside "Taraka"
            text = re.sub(rf'\b{re.escape(bad)}\b', good, text)
        if text == old:
            skipped.append((off, miss, 'no pair matched'))
            continue
        o, bad_page, _n = FR.measure(D._normalize(text), slot, tab, table)
        if o > 0 or bad_page:
            skipped.append((off, miss, f'does not fit (over {o}, page {bad_page})'))
            continue
        out.append((off, slot, text))

    print(f'{len(flagged)} rows flagged; {len(out)} fixable by name swap, {len(skipped)} not')
    for off, miss, why in skipped[:10]:
        print(f'  skip {off} [{miss}] {why}')
    if a.write and out:
        with open(ROOT / a.out, 'w', encoding='utf-8', newline='\n') as f:
            f.write('offset\tsrc_bytes\ten\n')
            for off, slot, text in out:
                f.write(f'{off}\t{slot}\t{text}\n')
        print(f'-> {a.out} ({len(out)} rows)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
