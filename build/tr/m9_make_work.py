"""Build the marker-less translation work list from the CURRENT ledger (session 9).

Input : build/tr/markerless_enum.tsv   (per-copy ledger, status JP = still Japanese)
Output: build/tr/m9_work.tsv           offset <TAB> target <TAB> copies <TAB> ja   (one row per DISTINCT text)
        build/tr/m9/bNNN.tsv           the same rows chunked for tr_api (default 40 rows per request:
                                       max_tokens 3000 / ~35 tokens a row, so >60 rows truncates)
        build/tr/m9_junk.tsv           allowlisted non-text, with a reason (never deleted silently)

Rules
  * target = the SMALLEST slot among the text's copies: the writer is per copy, so the budget that
    matters is the tightest one. Budgeting against an arbitrary copy is how a row passes here and
    is refused by the fitter later.
  * A marker-less body's `0x1B` terminator is a real byte in the slot; the draft carries `[1B]`
    (markerless_expand converts `{1B}` and appends it), so no slack is subtracted.
  * Only status == JP. `mixed` (some copies EN) is a separate work list and `quarantine` needs a
    measured head, not a translation.
Usage
  python build/tr/m9_make_work.py [--size 40] [--skip-copies 0]
"""
import argparse
import collections
import csv
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent   # build/tr/<this> -> repo root
LEDGER = ROOT / 'build/tr/markerless_enum.tsv'
WORK = ROOT / 'build/tr/m9_work.tsv'
CHUNKS = ROOT / 'build/tr/m9'
JUNK = ROOT / 'build/tr/m9_junk.tsv'

TAG = re.compile(r'\{1[ABE0D]\}')
VAR = re.compile(r'·[0-9A-F]{2}·')
UNK = re.compile(r'<([0-9A-F]{2,4})\?>')


def visible(ja):
    """What a reader would see: tags, variable markers and display breaks removed."""
    t = VAR.sub('', TAG.sub('', ja))
    t = UNK.sub('', t)
    return t.replace('\\n', '').replace('|', '').strip()


def junk_reason(ja):
    v = visible(ja)
    # CJK ideographs and kana ARE letters; '＠' and punctuation are not
    letters = sum(1 for c in v if c.isalnum() or '\u3040' <= c <= '\u30ff' or '\u4e00' <= c <= '\u9fff')
    if letters < 3:
        return f'sub-sentence fragment: {letters} visible chars ({v!r})'
    return None


def review_note(ja):
    """Real prose that carries a glyph our table cannot read: translate it, but read it by hand
    afterwards - the unreadable byte is ONE character, not a broken boundary (measured: `皮の<D3?>チ`
    is 皮のムチ = leather whip, `フ<73?>イル` is ファイル = file)."""
    unknown = UNK.findall(ja)
    return f'{len(unknown)} unreadable glyph(s): ' + ' '.join('$' + u for u in unknown[:4]) if unknown else ''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--size', type=int, default=40, help='rows per request chunk')
    ap.add_argument('--skip-copies', type=int, default=0,
                    help='drop texts with fewer than N copies (0 = keep every distinct text)')
    a = ap.parse_args()

    led = list(csv.DictReader(open(LEDGER, encoding='utf-8'), delimiter='\t'))
    by_text = collections.OrderedDict()
    for r in led:
        if r['status'] != 'JP' or not r['slot_bytes']:
            continue
        d = by_text.setdefault(r['ja'], {'slots': [], 'offs': []})
        d['slots'].append(int(r['slot_bytes']))
        d['offs'].append(int(r['offset'], 16))

    rows, junk, review = [], [], []
    for ja, d in by_text.items():
        copies = len(d['offs'])
        if copies < a.skip_copies:
            continue
        why = junk_reason(ja)
        if why:
            junk.append((f'0x{min(d["offs"]):06X}', copies, ja, why))
            continue
        note = review_note(ja)
        if note:
            review.append((f'0x{min(d["offs"]):06X}', copies, ja, note))
        rows.append({'offset': f'0x{min(d["offs"]):06X}', 'target': min(d['slots']),
                     'copies': copies, 'ja': ja, 'note': note})

    rows.sort(key=lambda r: (-r['copies'], -r['target']))
    WORK.write_text('offset\ttarget\tcopies\tja\n' +
                    ''.join(f"{r['offset']}\t{r['target']}\t{r['copies']}\t{r['ja']}\n" for r in rows),
                    encoding='utf-8', newline='\n')
    JUNK.write_text('offset\tcopies\tja\treason\n' +
                    ''.join(f'{o}\t{c}\t{j}\t{w}\n' for o, c, j, w in junk),
                    encoding='utf-8', newline='\n')
    (ROOT / 'build/tr/m9_review.tsv').write_text('offset\tcopies\tja\tnode\n' +
                    ''.join(f'{o}\t{c}\t{j}\t{n}\n' for o, c, j, n in review),
                    encoding='utf-8', newline='\n')
    CHUNKS.mkdir(exist_ok=True)
    for old in CHUNKS.glob('b*.tsv'):
        old.unlink()
    n = 0
    for i in range(0, len(rows), a.size):
        n += 1
        p = CHUNKS / f'b{i // a.size:03d}.tsv'
        p.write_text('offset\ttarget\tover_by\tja\n' +
                     ''.join(f"{r['offset']}\t{r['target']}\t-\t{r['ja']}\n"
                             for r in rows[i:i + a.size]),
                     encoding='utf-8', newline='\n')
    total_rows = sum(r['copies'] for r in rows)
    print(f'{len(rows)} distinct texts ({total_rows} ledger rows) -> {WORK.relative_to(ROOT)}')
    print(f'{n} chunks of {a.size} -> {CHUNKS.relative_to(ROOT)}/')
    print(f'{len(junk)} allowlisted -> {JUNK.relative_to(ROOT)}')
    for r in rows[:5]:
        print(f"  {r['offset']} slot {r['target']:3d} x{r['copies']:<3d} {r['ja'][:50]!r}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
