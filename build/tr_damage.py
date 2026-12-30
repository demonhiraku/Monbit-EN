"""Which fitted rows did the byte fitter damage?

tr_shorten.py guarantees the numbers (bytes, px, line count) and records *which rule* fired, but a row
that fits can still read as a fragment ("that ? Come again when"). This grades the fitted text against
the model draft so the worst rows can be re-done instead of shipped:

  shrunk      kept < 60 % of the draft's words      (content was cut away)
  fragment    ends on a word that cannot end a sentence, or has no verb-ish content and is 1-2 words
  stub        <= 2 words while the Japanese has >= 10 kana/kanji
  lost-line   the draft had N lines, the fit has <= N-2

Usage:
  python build/tr_damage.py --draft build/tr/en_all.tsv --fit build/tr/en_all.fit.tsv \
      --corpus build/dialogue_msg.tsv [--top 30] [--out build/tr/damage.tsv]
Exit 0 always (it is a report); --out writes `offset<TAB>kind<TAB>score<TAB>ja<TAB>draft<TAB>fit`.
"""
import argparse
import pathlib
import re
import sys

STOP_END = set('''a an the and or but of to for with from in on at by as is are was were be been
if then than that this these those my your his her their our its not no so very just'''.split())


def words(s):
    return [w for w in re.split(r'[^A-Za-z0-9@\']+', s.replace('\\n', ' ')) if w]


def kana_count(s):
    return sum(1 for ch in s if '\u3040' <= ch <= '\u30ff' or '\u4e00' <= ch <= '\u9fff')


def grade(draft, fit, ja):
    d, f = words(draft), words(fit)
    kinds, score = [], 0.0
    if not d:
        return ['empty-draft'], 0.0
    keep = len(f) / len(d)
    if keep < 0.6:
        kinds.append('shrunk')
        score = max(score, (0.6 - keep) * 100)
    if f:
        last = f[-1].lower().strip(".,!?'\"")
        if last in STOP_END or (len(f) <= 2 and kana_count(ja) >= 8):
            kinds.append('fragment')
            score = max(score, 50)
        if len(' '.join(f)) < 8 and kana_count(ja) >= 10:
            kinds.append('stub')
            score = max(score, 60)
    dl, fl = draft.count('\\n') + 1, fit.count('\\n') + 1
    if fl <= dl - 2:
        kinds.append('lost-line')
        score = max(score, 30)
    return kinds, round(score, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--draft', required=True)
    ap.add_argument('--fit', required=True)
    ap.add_argument('--corpus', default='build/dialogue_msg.tsv')
    ap.add_argument('--top', type=int, default=30)
    ap.add_argument('--out', default=None)
    a = ap.parse_args()

    ja = {}
    for i, ln in enumerate(pathlib.Path(a.corpus).read_text(encoding='utf-8').splitlines()):
        if i == 0 or not ln.strip():
            continue
        f = ln.split('\t')
        ja[f[0].upper()] = f[3] if len(f) > 3 else ''

    def load(p):
        out = {}
        for ln in pathlib.Path(p).read_text(encoding='utf-8').splitlines()[1:]:
            f = ln.split('\t')
            if len(f) >= 3:
                out[f[0].upper()] = f[2]
        return out

    draft, fit = load(a.draft), load(a.fit)
    bad = []
    for off, d in draft.items():
        g = grade(d, fit.get(off, ''), ja.get(off, ''))
        if g[0]:
            bad.append((g[1], off, g[0], ja.get(off, ''), d, fit.get(off, '')))
    bad.sort(reverse=True)

    kinds = {}
    for _, _, k, *_ in bad:
        for x in k:
            kinds[x] = kinds.get(x, 0) + 1
    print(f'{len(fit)} fitted rows; {len(bad)} graded problem '
          f'({", ".join(f"{k} {v}" for k, v in sorted(kinds.items(), key=lambda kv: -kv[1]))})')
    for score, off, k, j, d, f in bad[:a.top]:
        print(f'  {score:5.1f} {off} [{"/".join(k)}]')
        print(f'        ja: {j[:64]}')
        print(f'      draft: {d[:64]}')
        print(f'        fit: {f[:64]}')
    if a.out:
        with open(a.out, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write('offset\tkind\tscore\tja\tdraft\tfit\n')
            for score, off, k, j, d, f in bad:
                fh.write(f'{off}\t{"/".join(k)}\t{score}\t{j}\t{d}\t{f}\n')
        print(f'-> {a.out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())


# --- word-level loss, independent of the grading heuristics above ---------------------------------
# `grade()` catches the rows that lose MOST of their text (a <60 % word count, a fragment ending, two
# lost lines). Measured session 11: the fitter's rule cascade drops a single article or pronoun from a
# further ~2,800 rows that grade() never flags ("Please use the power of the Monbit tribe." ->
# "Please use power of Monbit tribe."), so the damage count was an undercount by ~9x. This is the honest
# metric: which WORDS disappeared, after the fitter's own tidy normalisation (repeated letters, ellipsis
# runs) so that "Ooooo" -> "Oo" and ".." -> "..." do not read as loss.
import collections as _collections
import re as _re

_NL = chr(92) + 'n'
_STRUCT = _re.compile(r'\{1[ABE]\}|\[1[ABE]\]|\[0D\]|\{0D\}')   # markup between words separates them


def word_tokens(text):
    s = text.replace(_NL, ' ')
    s = _STRUCT.sub(' ', s)          # a dropped glyph token is a SEPARATOR: "gold.[1B]Now" is two words
    toks = []
    for t in _re.findall(r"[A-Za-z0-9][A-Za-z0-9'.@-]*", s):
        t = _re.sub(r'(.)\1{2,}', r'\1\1', t)     # Ooooo -> Oo (tr_shorten.tidy's rule)
        t = _re.sub(r'\.{2,}', '...', t)          # .. / ....... -> ...
        toks.append(t)
    return _collections.Counter(toks)


def lost_words(draft, fit):
    """Words present in `draft` and missing from `fit` (multiset difference)."""
    a, b = word_tokens(draft), word_tokens(fit)
    return [t for t in a if a[t] > b.get(t, 0)]
