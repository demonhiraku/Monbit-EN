"""Fix drafts whose SHAPE disagrees with the image's row kind.

The kind derives from the image (`pristine[off] == 0x1E` -> a marked record), but a marker-less draft
carries two things a marked record must not have:

  * a leading page token `\\n{1E}\\n` (the marker-less work list splits pages that way; a marked record
    already supplies its own `0x1E`), and
  * the `[1B]` terminator (in a `0x1E` record the `0x00` ends it; a literal `0x1B` is a forbidden byte
    and `dte_fit` rejects the row as `bodies holding a control/markup byte`).

Measured 2026-11-29: 72 rows in the 805-draft set, all with the same shape, blocked the build at the
fit step with "72 bodies holding a control/markup byte".

  python build/tr/fix_kind_drafts.py --draft build/tr/draft_markerless_rec.tsv            # dry run
  python build/tr/fix_kind_drafts.py --draft build/tr/draft_markerless_rec.tsv --write
"""
import argparse
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
BS = chr(92)

LEAD = re.compile(r'^(' + re.escape(BS) + r'n)?\{1E\}(' + re.escape(BS) + r'n)?')
TERM = re.compile(r'\[1B\]|\{1B\}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--draft', default='build/tr/draft_markerless_rec.tsv')
    ap.add_argument('--write', action='store_true')
    a = ap.parse_args()

    img = (ROOT / PRISTINE).read_bytes()
    p = ROOT / a.draft
    lines = p.read_text(encoding='utf-8').replace(chr(13), '').splitlines()
    out, fixed = [lines[0]], []
    for ln in lines[1:]:
        f = ln.split('\t')
        if len(f) < 3:
            out.append(ln)
            continue
        off, en = int(f[0], 16), f[2]
        new = LEAD.sub('', en)                       # a leading page token is always an artifact
        if img[off] == 0x1E:                         # marked: 0x1B is forbidden, 0x00 ends it
            new = TERM.sub('', new)
        if new != en:
            f[2] = new
            fixed.append((f[0], en, new))
        out.append('\t'.join(f))

    print(f'{len(fixed)} marked rows re-shaped (leading {{1E}} stripped, [1B] dropped)')
    for off, old, new in fixed[:6]:
        print(f'  {off}\n     was {old[:64]!r}\n     now {new[:64]!r}')
    if a.write:
        p.write_text('\n'.join(out) + '\n', encoding='utf-8', newline='\n')
        try:
            shown = p.relative_to(ROOT)
        except ValueError:          # a scratch copy outside the repo: print it, don't crash AFTER writing
            shown = p
        print(f'wrote {shown}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
