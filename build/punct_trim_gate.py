#!/usr/bin/env python3
"""punct_trim_gate.py - ratchet: the fitter may not silently trim punctuation from more rows than it does now.

WHY (s56, Hermes's audit of WRAP-EDGE-1)
    dte_fit shrinks a row that is over its byte slot. When it is 1 B over it trims a dot from "..." (or
    drops a "," / "!") instead of a word, and the damage report counts lost WORDS only - so the loss is
    invisible. WRAP-EDGE-1's re-flow made 5 more rows do it ("I-is that so.."), and nothing failed.

WHAT IT CHECKS
    Every row of build/tr/en_all_rec.tsv (what we asked for) against build/tr/en_all_rec.cfit.tsv (what the
    fitter shipped): a row FAILS this measure if the fit has fewer "..." runs, or fewer . ! ? , marks.
    The count may not exceed CEILING. Lower CEILING when a row is fixed (re-lay it with
    build/tr/wrap_edge_fit.py, which measures exactly as dte_fit does); never raise it.

Known at CEILING (s56): 0X3C7791, 0X95A3B8, 0XB1BAEE - no 188-px layout fits their slot with every dot;
all three shipped the same trim before WRAP-EDGE-1.

Usage:  python build/punct_trim_gate.py [--list] [--selftest]
"""
import pathlib
import re
import sys

B = pathlib.Path(__file__).resolve().parent
WORK = B / 'tr/en_all_rec.tsv'
FIT = B / 'tr/en_all_rec.cfit.tsv'
CEILING = 0          # s59 2026-12-14 (the user OK'd): 3 -> 0, the last rows were re-laid (draft_manual_zzzzzzzzzzzzzzzz_trim_s59.tsv)
MARKS = re.compile(r'[.!?,]')


def load(p):
    out = {}
    for ln in pathlib.Path(p).read_text(encoding='utf-8').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) >= 3:
            out[f[0].upper()] = f[2]
    return out


def trimmed(work, fit):
    return sorted(k for k, e in work.items() if k in fit and
                  (e.count('...') > fit[k].count('...') or len(MARKS.findall(e)) > len(MARKS.findall(fit[k]))))


def main():
    work, fit = load(WORK), load(FIT)
    bad = trimmed(work, fit)
    if '--selftest' in sys.argv[1:]:
        k = next(k for k, e in work.items() if '...' in e and k in fit and k not in bad)
        poisoned = dict(fit)
        poisoned[k] = fit[k].replace('...', '..', 1)
        if k not in trimmed(work, poisoned):
            print(f'FAIL selftest: a "..." -> ".." trim on {k} was not detected')
            return 1
    if '--list' in sys.argv[1:]:
        for k in bad:
            print(f'{k}\t{work[k][:70]!r}\t->\t{fit[k][:70]!r}')
    if len(bad) > CEILING:
        print(f'FAIL (ratchet): {len(bad)} rows lose punctuation in the fit > ceiling {CEILING}: '
              + ', '.join(bad[:12]))
        return 1
    print(f'PASS punct_trim: {len(bad)} <= {CEILING} rows lose punctuation in the fit'
          + (' - lower CEILING' if len(bad) < CEILING else ''))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
