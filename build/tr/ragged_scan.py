"""Ragged-break scan (s61): field dialogue lines broken mid-clause although the WHOLE next line fits on them.

the maintainer's example: "Feed the\\ndragon\\nlots of Dora fruit." (0X3E54EF). Scope: rows whose JP opens with `{1E}` (the
field message box; battle/system messages have their own windows and keep JP's breaks) and not menu descriptions.
A break is ragged when line A ends without sentence or clause punctuation, width(A + ' ' + B) <= the pipeline's
WRAP for the line B that follows it in the same page/record (rewrap_corpus.width: slots priced at their widest), and
B is not a separate utterance (see joinable()).
"""
import re
import sys
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'build/tr'), str(ROOT / 'build')]
import page_fit as P   # noqa: E402

_JP = None


def jp_text(off, n):
    global _JP
    if _JP is None:
        import enemy_names_patch as E
        _JP = bytes(E.deframe(E.JP))
    import rec_work as RWK
    s, r = divmod(int(off, 16), 2352)
    u = s * 2048 + r - 16
    return RWK.tolerant_decode(_JP[u:u + n])


GLUE = set('the a an of to with and in into for from at by on your my our his her its their this that these those '
           'as than or nor but so is are was were be will can'.split())


def joinable(a, b, limit=None):
    """A ends mid-clause, B fits whole after it, and B is not a new utterance: a capitalised B ("Nunuu / Or the dark
    clone...", the sign "Avalanche / Be careful!") joins only when A ends on a word that cannot end a phrase."""
    if not a or not b or '{1A}' in a or b.startswith('{1A}'):
        return False
    if P.brk_cost(a.split()[-1]) != 6 or P.RW.width(a + ' ' + b) > (P.RW.WRAP if limit is None else limit):
        return False
    first = re.sub(r'^[^A-Za-z@]*', '', b)
    if first[:1].isupper() and a.split()[-1].lower() not in GLUE:
        return False
    return True


def lines_of(piece):
    return [x.strip() for x in P.R.BREAK.split(piece) if x.strip()]


def ragged(text, tail=0):
    """`tail` = px of the end mark the writer appends to the row's last line (rewrap_corpus.tail_px_map): a join
    that makes the LAST line + mark overflow is not available - the build would re-break it."""
    hits = []
    pages = P.PAGE_SPLIT.split(text)
    for pi, pg in enumerate(pages):
        ls = lines_of(pg)
        for i, (a, b) in enumerate(zip(ls, ls[1:])):
            last = pi == len(pages) - 1 and i == len(ls) - 2
            if joinable(a, b, P.RW.WRAP - tail if last else None):
                hits.append((a, b))
    return hits


def field_rows(path=ROOT / 'build/tr/en_all_rec.tsv', with_tail=False):
    lines = pathlib.Path(path).read_text(encoding='utf-8').splitlines()
    tails = P.RW.tail_px_map([ln.split('\t')[0] for ln in lines[1:] if ln.strip()]) if with_tail else {}
    for line in lines:
        f = line.split('\t')
        if len(f) < 3 or not f[0].upper().startswith('0X') or P.DESCRIPTION.match(f[2]):
            continue
        if not jp_text(f[0], int(f[1])).startswith('{1E}'):
            continue
        if with_tail:
            yield f[0].upper(), int(f[1]), f[2], tails.get(f[0].upper(), tails.get(f[0], 0))
        else:
            yield f[0].upper(), int(f[1]), f[2]


if __name__ == '__main__':
    n = 0
    for off, size, t in field_rows():
        h = ragged(t)
        if h:
            n += 1
            print(off, '|', ' // '.join(f'{a} / {b}' for a, b in h)[:200])
    print(n, 'field rows with a ragged break')


def join_ragged(text, tail=0):
    """Join every ragged break (line A + whole line B fits, A ends mid-clause) inside each {1E} page / [1B] record.
    Only a `\\n` between those two lines becomes a space: no word, page or record changes; never adds a line."""
    out = []
    parts = re.split(r'(\{1E\}|\[1B\])', text)
    lastp = max(i for i, x in enumerate(parts) if x.strip() and x not in ('{1E}', '[1B]')) if text.strip() else -1
    for pi, part in enumerate(parts):
        if part in ('{1E}', '[1B]'):
            out.append(part)
            continue
        segs = re.split(r'(\\n|\|)', part)          # text, sep, text, sep, ...
        changed = True
        while changed:
            changed = False
            for k in range(0, len(segs) - 2, 2):
                a, b = segs[k].strip(), segs[k + 2].strip()
                final = pi == lastp and not any(x.strip() for x in segs[k + 3::2])
                if joinable(a, b, P.RW.WRAP - tail if final else None):
                    segs[k:k + 3] = [segs[k].rstrip() + ' ' + segs[k + 2].lstrip()]
                    changed = True
                    break
        out.append(''.join(segs))
    return ''.join(out)
