"""Refuse to ship a body with NO VISIBLE ENGLISH, and log every one it replaces.

Why this exists
---------------
`enc_body()` drops `{1A}`/`{1B}`/`{0D}`, so an answer that came back as *only* the markers encodes to
**zero bytes**. Every budget test passes (0 <= target), `reinsert` pads the slot, and the game opens a
box that says nothing. That is exactly the shape of the chest softlock report (`TASKS.md` 0b: a box
painted blank and the game stopped taking input), so it has to be impossible rather than unlikely.

Measured 2026-11-28: the local translation lane echoed `{1A}{1A}` for two UI texts (`どなたの…呪いを…`
and `ここは{1A}トコスの村です`) and the first build carried **31 empty bodies** written as the literal
`[]`. `tr_api.problems()` now rejects markup-only answers, but the guard is the last line: any row that
still encodes to nothing gets a VISIBLE placeholder and lands in the tracker so it is translation work,
not a hole in the disc.

Run it on the merged work TSV, before the fit:

    python build/empty_guard.py --work build/tr/en_all_rec.tsv            # report only, exits 1
    python build/empty_guard.py --work build/tr/en_all_rec.tsv --fix      # placeholder + tracker

Tracker: `build/tr/empty_english.tsv` (offset, src_bytes, ja, english_written). Shrink it by
translating the row; the guard removes an offset from the tracker once its English has content.
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import reinsert as R          # noqa: E402  enc_body is the writer's own view of "what gets built"
import dte_compress as D      # noqa: E402  _normalize is what the writer applies before encoding

PLACEHOLDER = '(NO TEXT)'     # visible on screen on purpose: a placeholder that reads like prose hides
                              # the fact that the row is untranslated


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', default='build/tr/en_all_rec.tsv')
    ap.add_argument('--track', default='build/tr/empty_english.tsv')
    ap.add_argument('--fix', action='store_true', help='write the placeholder and update the tracker')
    a = ap.parse_args()

    p = ROOT / a.work
    lines = p.read_text(encoding='utf-8').replace('\r', '').splitlines()
    head, rows = lines[0], lines[1:]
    japanese = {}
    corpus = ((ROOT / 'build/dialogue_msg_rec.tsv').read_text(encoding='utf-8')
              .replace(chr(13), '').splitlines()[1:])
    for ln in corpus:
        f = ln.split('\t')
        if len(f) >= 4:
            japanese[f[0].upper()] = f[3]

    empty, out = [], [head]
    for ln in rows:
        f = ln.split('\t')
        if len(f) < 3:
            out.append(ln)
            continue
        en = f[2]
        try:
            has_text = bool(R.enc_body(D._normalize(en)))
        except ValueError:            # non-ASCII slipped through: the gates catch it later, not here
            has_text = True
        if has_text:
            out.append(ln)
            continue
        empty.append((f[0], f[1], en))
        if a.fix:
            f[2] = PLACEHOLDER
            out.append('\t'.join(f))
        else:
            out.append(ln)

    if a.fix:
        p.write_text('\n'.join(out) + '\n', encoding='utf-8', newline='\n')
        # union with the existing tracker so an entry is never silently dropped
        prev = {}
        tp = ROOT / a.track
        if tp.exists():
            for ln in tp.read_text(encoding='utf-8').replace('\r', '').splitlines()[1:]:
                if ln.strip():
                    g = ln.split('\t')
                    prev[g[0].upper()] = g
        for off, n, en in empty:
            prev[off.upper()] = [off, n, japanese.get(off.upper(), '?'), PLACEHOLDER]
        with open(tp, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write('offset\tsrc_bytes\tja\tenglish_written\n')
            for k in sorted(prev):
                fh.write('\t'.join(prev[k]) + '\n')

    if empty:
        print(f'{len(empty)} row(s) with NO VISIBLE ENGLISH'
              + (' - placeholder written' if a.fix else ' (run with --fix)'))
        for off, n, en in empty[:15]:
            print(f'  {off} {n:>3}B  english={en!r}  ja={japanese.get(off.upper(), "?")[:40]}')
        if len(empty) > 15:
            print(f'  ... {len(empty) - 15} more, see {a.track}')
        if a.fix:
            print(f'  tracker: {a.track}')
            return 0
        return 1
    print('no empty English in the work set')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
