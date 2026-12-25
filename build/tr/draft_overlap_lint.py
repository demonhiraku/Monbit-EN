"""The orphan draft must be a GAP-FILLER, not a silent override.

`build/tr/draft_manual_zzzzz_orphans.tsv` overrides any draft that sorts BEFORE it alphabetically, so
for any row it shares with an earlier draft, the orphan text WINS. Drafts sorting AFTER it (e.g. s56/s58
reviews or `final_en`) override the orphan draft instead and are excluded from this check.

Policy enforced here:
  * every shared row is REPORTED with both texts, so the override is reviewable;
  * the current set is frozen as a BASELINE. A NEW shared row fails the check; a row that disappears
    is reported so the baseline can ratchet down. Nothing is auto-deleted - a human decides whether
    the orphan text or the other draft is better, and fixes one of them.

    python build/tr/draft_overlap_lint.py                 # check against the baseline
    python build/tr/draft_overlap_lint.py --report        # write the full TSV, then check
    python build/tr/draft_overlap_lint.py --write-baseline # freeze the current set (review first!)

Exit 0 = no new overrides, 1 = new override(s), 2 = baseline missing.
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
TR = ROOT / 'build' / 'tr'
ORPHAN = TR / 'draft_manual_zzzzz_orphans.tsv'
# NOT `draft*.tsv`: `corpus_snapshot.chain_inputs()` globs that pattern as TEXT inputs, so a file with
# a draft prefix silently becomes part of the corpus and makes the snapshot look stale (caught by
# `snapshot-fresh` within a minute of creating them - 2026-12-05).
REPORT = TR / 'orphan_overlap.tsv'
BASE = TR / 'orphan_overlap_baseline.tsv'


def read(path):
    """offset -> text. Tolerant of the header and of the trailing columns drafts carry."""
    out = {}
    for i, line in enumerate(path.read_text(encoding='utf-8', errors='replace').splitlines()):
        if not line.strip() or (i == 0 and line.lower().startswith('offset')):
            continue
        f = line.split('\t')
        if len(f) < 3:
            continue
        out[f[0].strip().lower()] = f[2]
    return out


def survey():
    orphan = read(ORPHAN)
    others = {}
    for p in sorted(TR.glob('draft*.tsv')):
        if p.name >= ORPHAN.name:
            continue
        for off, txt in read(p).items():
            if off in orphan:
                others.setdefault(off, (p.name, txt))
    same = {o: v for o, v in others.items() if v[1].strip() == orphan[o].strip()}
    diff = {o: v for o, v in others.items() if v[1].strip() != orphan[o].strip()}
    return orphan, same, diff


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--report', action='store_true')
    ap.add_argument('--write-baseline', action='store_true')
    a = ap.parse_args()

    orphan, same, diff = survey()
    print(f'orphan draft rows: {len(orphan)}')
    print(f'  shared with another draft, IDENTICAL text: {len(same)}   (harmless)')
    print(f'  shared with another draft, DIFFERENT text: {len(diff)}   (the orphan text wins)')

    if a.report or a.write_baseline:
        with REPORT.open('w', encoding='utf-8', newline='\n') as fh:
            fh.write('offset\tshipped(orphan)\toverridden_draft\toverridden_text\n')
            for off in sorted(diff):
                name, txt = diff[off]
                fh.write(f'{off}\t{orphan[off]}\t{name}\t{txt}\n')
        print(f'-> {REPORT.relative_to(ROOT)}')

    keys = sorted(diff)
    if a.write_baseline:
        with BASE.open('w', encoding='utf-8', newline='\n') as fh:
            fh.write('# Rows where draft_manual_zzzzz_orphans.tsv overrides another draft. RATCHET:\n')
            fh.write('# review a row, then delete its line. Never add a line to silence a new override.\n')
            for k in keys:
                fh.write(k + '\n')
        print(f'-> {BASE.relative_to(ROOT)} ({len(keys)} rows frozen)')
        return 0

    if not BASE.exists():
        print(f'FAIL: no baseline ({BASE.relative_to(ROOT)}) - run --report, review, then --write-baseline')
        return 2

    base = {l.strip().lower() for l in BASE.read_text(encoding='utf-8').splitlines()
            if l.strip() and not l.startswith('#')}
    new = [k for k in keys if k not in base]
    gone = sorted(base - set(keys))
    if gone:
        print(f'  {len(gone)} baseline row(s) no longer overridden - ratchet down (remove from the baseline)')
    if new:
        print(f'FAIL: {len(new)} NEW override(s) - the orphan draft is shadowing another draft:')
        for k in new[:10]:
            print(f'   {k}  orphan="{orphan[k][:60]}"  overrides {diff[k][0]}="{diff[k][1][:60]}"')
        return 1
    print(f'PASS: no new overrides (baseline {len(base)} rows, {len(gone)} ready to ratchet down)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
