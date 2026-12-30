"""Build ONE consolidated draft from the orphaned files - filling only rows that are not already good.

Rule: a row is taken from an orphaned draft ONLY if the build's current source for that offset is
  * missing, empty, or a known-bad placeholder* ('@ @', 'continue.', marker-only).
Text that is already real English is never overwritten by an orphan file of uncertain provenance.

Output: build/tr/draft_manual_zzzzz_orphans.tsv  (offset, src_bytes, en)
"""
import csv
import pathlib
import re
import sys

sys.path.insert(0, 'build')
import en_len as L
import reinsert as R

TR = pathlib.Path('build/tr')
CORPUS = pathlib.Path('build/dialogue_msg_rec.tsv')
TAB = R.advance_table()
NL = '\\n'
MARK = re.compile(r'\{[0-9A-Fa-f]{2}\}')

SOURCES = ['draft_manual_zzzz_wordloss.tsv', 'draft_manual_zzzz_wordloss2.tsv',
           'draft_manual_zzz_markerfix2.tsv', 'm9_draft.tsv', 'm9_redo_fixed.tsv']

# `src_bytes` comes from the IMAGE, never from a draft column (build/README "Rules that live here").
# An orphan row whose own file left the column empty used to be copied through as an empty string,
# and `tr_merge_all` then wrote `src_bytes = None` into the work set, which killed `dte_fit` at step 1
# (`invalid literal for int() with base 10: 'None'`) - the whole build would not start. Measure it.
SRC = pathlib.Path('build/t2_vwf.bin')
_DATA = SRC.read_bytes() if SRC.exists() else b''


def src_bytes_for(off_hex: str, given) -> str:
    """The row's slot length: the draft's own value if it has one, else the image's."""
    if given not in (None, ''):
        return str(given)
    if not _DATA:
        return ''
    n, _term = R.slot_spec(_DATA, int(off_hex, 16))
    return str(n) if n else ''


def good_en(en: str) -> bool:
    """Is this already real English worth keeping?"""
    if not en:
        return False
    t = re.sub(r'(\{[0-9A-Fa-f]{2}\}|\[[0-9A-Fa-f]{2}\]|@\[[0-9A-Fa-f]{2}\]|@[A-Z])', '', en.replace(NL, ' '))
    if not re.search(r'[A-Za-z]{2,}', t):
        return False                     # marker-only / 'continue.' style
    return True


def valid(en: str, budget: int) -> bool:
    if any(ord(c) > 127 for c in en):
        return False
    if budget and L.size(en) > budget:
        return False
    for line in en.split(NL):
        if MARK.sub('', line).strip() and R.line_width(line, TAB) > R.WRAP:
            return False
    return True


corpus = {}
for r in csv.DictReader(open(CORPUS, encoding='utf-8'), delimiter='\t'):
    corpus[(r.get('offset') or '').lower()] = r.get('en') or ''
# The marker-less and UI rows are NOT in the corpus - they live in their own consumed drafts. The
# effective current text for an offset is the LAST consumed file that names it (that is how rec_assemble
# applies them), so fold every consumed draft in, in build order.
for name in ('draft_markerless_rec.tsv', 'draft_ui_rec.tsv', 'draft_markerless_runs_rec.tsv',
             'draft_manual_zz_elder.tsv', 'draft_manual_zz_battle.tsv', 'draft_manual_zz_fitfix.tsv',
             'draft_manual_zz_fitfix_hand.tsv', 'draft_manual_zzz_auditfix.tsv',
             'draft_manual_zzz_auditfix2.tsv', 'draft_manual_zzz_markerfix.tsv',
             'draft_manual_zzz_namefix.tsv', 'draft_manual_zzz_namefix2.tsv',
             'draft_manual_zzzz_hygiene.tsv'):
    p = TR / name
    if not p.exists():
        continue
    for r in csv.DictReader(open(p, encoding='utf-8'), delimiter='\t'):
        corpus[(r.get('offset') or '').lower()] = r.get('en') or ''
print(f'effective current sources loaded: {len(corpus):,} offsets')

taken, skipped_good, skipped_bad, seen = [], 0, 0, set()
for name in SOURCES:
    p = TR / name
    if not p.exists():
        continue
    for r in csv.DictReader(open(p, encoding='utf-8'), delimiter='\t'):
        off = (r.get('offset') or '').lower()
        en = (r.get('en') or '').strip()
        if not off or not en or off in seen:
            continue
        if good_en(corpus.get(off, '')):
            skipped_good += 1
            continue
        budget = src_bytes_for(off, r.get('src_bytes'))
        if not valid(en, int(budget or 0)):
            skipped_bad += 1
            continue
        taken.append((off, budget, en))
        seen.add(off)

out = TR / 'draft_manual_zzzzz_orphans.tsv'
with open(out, 'w', encoding='utf-8', newline='') as f:
    w = csv.writer(f, delimiter='\t', lineterminator='\n')
    w.writerow(['offset', 'src_bytes', 'en'])
    for row in taken:
        w.writerow(row)

print(f'orphan rows taken: {len(taken)}')
print(f'  skipped - already good English: {skipped_good}')
print(f'  skipped - failed gates        : {skipped_bad}')
print(f'-> {out}')
