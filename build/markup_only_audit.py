"""Gate hole: an English body made only of markup is not a translation, and no gate sees it.

Measured 2026-12-02: 230 claim rows carry an English body with fewer than three letters while their
Japanese has real kana — `@[11][1B]\n@[12]` (x146, the stat-change lines whose words were dropped),
`@[10]` (x19, item names whose description is gone), `{1A}\n{1A}` (x28, empty). Every gate passes them:

  * `empty_guard` / "no row encodes to an EMPTY body" - the body is not empty, it is markup;
  * `coverage` / `untranslated_scan` - there are no Japanese bytes left, so the row reads "rewritten";
    0 of the 230 are named in `build/tr/markerless_ledger.tsv` (checked, not assumed);
  * the write invariant - each write is a legal slot.

So "not Japanese" was being read as "translated". This tool is the missing question: does the English
still say something? A body with < 3 letters, on a row whose Japanese carries >= 4 kana, is a row that
lost its words.

  python build/markup_only_audit.py                     # report -> build/tr/markup_only.tsv
  python build/markup_only_audit.py --min-letters 1     # stricter (any letter-free row)
  python build/markup_only_audit.py --fail-on-any       # exit 2 when any row is found (gate use)

Read-only: reads the pristine track, the fitted table and the merged work set; writes only the TSV.
"""
import argparse
import collections
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import rec_work as W      # noqa: E402  (the project's tolerant cp932 decode)

PRISTINE = 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
HEX = HERE / 'tr' / 'dte_out_rec.tsv'
WORK = HERE / 'tr' / 'en_all_rec.tsv'
KANA = '[\u3041-\u309f\u30a1-\u30fa]'


def letters(text):
    """Alphabetic content of an English body, with the markup removed first."""
    t = re.sub(r'\[[0-9A-Fa-f ]{2,}\]', '', text)     # raw hex escapes `[1B]`
    t = re.sub(r'\{[0-9A-F]{2}\}', '', t)             # markup tokens `{1A}` `{1E}`
    t = re.sub(r'@\[\d+\]', '', t)                    # runtime slots `@[10]`
    t = re.sub(r'@[MQDS]', '', t)                     # name calls
    return len(re.findall(r'[A-Za-z]', t))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pristine', default=PRISTINE)
    ap.add_argument('--hex', default=str(HEX))
    ap.add_argument('--work', default=str(WORK))
    ap.add_argument('--out', default=str(HERE / 'tr' / 'markup_only.tsv'))
    ap.add_argument('--min-letters', type=int, default=3)
    ap.add_argument('--min-kana', type=int, default=4)
    ap.add_argument('--fail-on-any', action='store_true')
    a = ap.parse_args()

    pris = pathlib.Path(a.pristine).read_bytes()
    en = {}
    for line in pathlib.Path(a.work).read_text(encoding='utf-8').splitlines()[1:]:
        f = line.split('\t')
        if len(f) >= 3:
            en[int(f[0], 0)] = f[2]
    rows = []
    for line in pathlib.Path(a.hex).read_text(encoding='utf-8').splitlines()[1:]:
        f = line.split('\t')
        if len(f) < 2:
            continue
        off, n = int(f[0], 0), int(f[1])
        body = en.get(off)
        if not body:
            continue
        bs = off + (1 if pris[off] == 0x1E else 0)
        jp = W.tolerant_decode(pris[bs:bs + n]) or ''
        nk = len(re.findall(KANA, jp))
        L = letters(body)
        if L < a.min_letters and nk >= a.min_kana:
            rows.append((off, n, L, nk, body, jp))

    p = pathlib.Path(a.out)
    with open(p, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('offset\tsrc_bytes\tletters\tjp_kana\tbody\tja\n')
        for off, n, L, nk, body, jp in rows:
            fh.write(f'0x{off:06X}\t{n}\t{L}\t{nk}\t{body.replace(chr(9), " ")}\t'
                     f'{jp.replace(chr(9), " ")}\n')

    print(f'{len(rows)} row(s) whose English carries fewer than {a.min_letters} letters -> {p}')
    if rows:
        shapes = collections.Counter(b for *_x, b, _j in rows)
        print(f'  {len(shapes)} distinct body shape(s); the most common:')
        for b, c in shapes.most_common(5):
            print(f'    x{c:<4d} {b[:46]!r}')
        print(f'  {len({j for *_x, j in rows})} distinct Japanese string(s), '
              f'{sum(n for _o, n, *_r in rows):,} slot bytes')
    return 2 if (a.fail_on_any and rows) else 0


if __name__ == '__main__':
    sys.exit(main())
