"""PAGE-FIT-1 (s61): re-wrap rows whose page has more than 3 drawn lines, without changing a word.

WHY: the field box shows 3 lines. A page with 4 makes the engine push the 4th line onto a page of its own (the maintainer's
traveler, 0X2D1640: a lone "right?"; tr/s61_indent/fit_s61.md). 146 shipped rows had such a page, left by hard
breaks from older, narrower wraps ("the Monbit\\ntribe\\nstill lives").

HOW, per over-full page only (every other page is copied byte for byte):
  1. join the page's lines and wrap greedily at 188 px (review_fit's width model: 6-letter names, digits);
  2. if that still needs more than 3 lines, split the page (split_pages): the fewest pages of <= 3 lines, breaking
     after a sentence end (. ! ? ... "), else a clause end (, ; : -), and avoiding a 1-line page;
  3. the row must pass review_fit.check against its byte budget, its original (slots, [1B], numbers) and keep the
     exact word multiset. A row that fails any of it is reported, not written.

  python build/tr/page_fit.py --list                 # rows with a page over 3 lines
  python build/tr/page_fit.py --write OUT.tsv        # refit draft (offset, src_bytes, en) + OUT.fail.tsv
"""
import argparse
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'build/tr'), str(ROOT / 'build')]
import review_fit as R          # noqa: E402
import width as W               # noqa: E402
import rewrap_corpus as RW      # noqa: E402  (the pipeline's own width model: slots at their widest)

SENT_END = re.compile(r'(\.|!|\?|\.\.\.|"|\))(\[1B\]|\{1B\})?$')


def drawn_lines(page):
    return [x for x in (R.drawn(y) for y in R.BREAK.split(page)) if x]


PAGE_SPLIT = re.compile(r'\{1E\}|\[1B\]')
# Menu description windows (the magic list `<@[10]> MP @[11] ...`, item descriptions `@[10] (Name)...`) are not the
# 3-line message box; their geometry is unmeasured, so they are out of scope (s61) rather than guessed.
DESCRIPTION = re.compile(r'^(<?@\[10\]>? ?MP @\[11\]|@\[10\] \()')


_JP = None


def jp_max_lines(off, n):
    """Most drawn lines on one page of the row's own JP (R-12). 29 of the first 146 rows are JP-shaped: the JP
    itself runs 4-6 lines without a {1E} (event narration, battle text) and the box scrolls - stock behaviour,
    so those rows are exempt and keep their pacing."""
    global _JP
    if _JP is None:
        import enemy_names_patch as E
        _JP = bytes(E.deframe(E.JP))
    import rec_work as RWK
    raw = int(off, 16)
    s, r = divmod(raw, 2352)
    u = s * 2048 + r - 16
    t = RWK.tolerant_decode(_JP[u:u + n])
    return max(len([x for x in pg.split('\\n') if re.sub(r'\{1[AB]\}|<[^>]*>', '', x).strip()])
               for pg in t.split('{1E}'))


def over_row(off, n, text):
    """The gate's test: a page over 3 lines in a row whose JP keeps to 3."""
    return over(text) and jp_max_lines(off, n) <= R.BOX_LINES


def over(text):
    """A page = text between {1E} pauses or [1B] record ends (a [1B] ends one message: battle rows carry several)."""
    if DESCRIPTION.match(text):
        return False
    return any(len(drawn_lines(p)) > R.BOX_LINES for p in PAGE_SPLIT.split(text))


def fits(line):
    """The pipeline's test (rewrap_corpus.wrap_words): a line it would not re-break. review_fit prices a slot as a
    6-letter name, but rewrap_corpus prices @[10]/@[11] at their widest (s59 SLOT-WIDTH-1) and re-breaks the line -
    34 refit rows came back with 4 lines when page_fit used review_fit's width (first s61 build)."""
    return RW.width(line) <= RW.WRAP and W.width(R.drawn(line)) <= R.LIMIT_PX


def wrap(words):
    lines, cur = [], []
    for w in words:
        cand = ' '.join(cur + [w])
        if cur and not fits(cand):
            lines.append(' '.join(cur))
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(' '.join(cur))
    return lines


CLAUSE_END = re.compile(r'(,|;|:| -|--)$')


def brk_cost(word):
    w = re.sub(r'(\[1B\]|\{1B\})$', '', word)
    if SENT_END.search(w):
        return 0
    if CLAUSE_END.search(w):
        return 2
    return 6


def split_pages(words):
    """Joint line + page layout of one over-full page's words (dynamic programming over word index and the
    lines already used on the current page). Cost, in priority order: pages (100 each), a 1-line page (20),
    a page that ends mid-clause (6) / after a clause (2), then line ends: mid-clause 3, clause 1, sentence 0, plus
    raggedness ((188 - w) / 188)^2 * 8 for a line that is not the last (half that for a page's last line).
    Every line <= 188 px, every page <= 3 lines; words never change."""
    n = len(words)
    fits_line, fits = globals()['fits'], {}

    def ok(i, j):
        if (i, j) not in fits:
            fits[(i, j)] = fits_line(' '.join(words[i:j])) or j == i + 1
        return fits[(i, j)]

    import functools

    @functools.lru_cache(maxsize=None)
    def best(i, used):
        """(cost, pages) for words[i:], the current page already holding `used` lines (0-2)."""
        if i == n:
            return (0, ())
        out = None
        for j in range(i + 1, n + 1):
            if not ok(i, j):
                break
            line = ' '.join(words[i:j])
            rag = ((RW.WRAP - min(RW.WRAP, RW.width(line))) / RW.WRAP) ** 2 * 8   # a short line that is not the last
            if j == n:
                cand = (0, ((line,),))
            else:
                bc = brk_cost(words[j - 1])
                cand = None
                if used + 1 < R.BOX_LINES:                        # same page, next line
                    c, pg = best(j, used + 1)
                    cand = (c + {0: 0, 2: 1, 6: 3}[bc] + rag, ((line,) + pg[0],) + pg[1:])
                c, pg = best(j, 0)                                # end the page here
                pc = 100 + {0: 0, 2: 2, 6: 6}[bc] + (20 if used == 0 else 0) + rag / 2
                alt = (c + pc, ((line,),) + pg)
                if cand is None or alt[0] < cand[0]:
                    cand = alt
            if out is None or cand[0] < out[0]:
                out = cand
        return out

    return [list(p) for p in best(0, 0)[1]]


def relayout(piece, sep):
    lead = re.match(r'^(?:\\n|\||\s)*', piece).group()
    tail = re.search(r'(?:\\n|\||\s)*$', piece).group()
    body = piece[len(lead):len(piece) - len(tail)]
    pages = split_pages(R.BREAK.sub(' ', body).split())
    return lead + sep.join('\\n'.join(p) for p in pages) + tail


def refit(text):
    """Re-lay only the over-full pieces: a piece is the text of one record ([1B]-terminated) inside one {1E} page."""
    sep = '\\n{1E}\\n' if '\\n{1E}\\n' in text else '{1E}'
    out = []
    for pg in text.split('{1E}'):
        parts = re.split(r'(\[1B\])', pg)
        parts = [relayout(x, sep) if x != '[1B]' and len(drawn_lines(x)) > R.BOX_LINES else x for x in parts]
        out.append(''.join(parts))
    return '{1E}'.join(out)


def words_of(t):
    return sorted(R.BREAK.sub(' ', t.replace('{1E}', ' ')).split())


def rows():
    for line in (ROOT / 'build/tr/en_all_rec.tsv').read_text(encoding='utf-8').splitlines():
        f = line.split('\t')
        if len(f) >= 3 and f[0].upper().startswith('0X') and over_row(f[0], int(f[1]), f[2]):
            yield f[0].upper(), int(f[1]), f[2]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--write')
    a = ap.parse_args()
    todo = list(rows())
    if a.list or not a.write:
        for off, n, t in todo:
            print(off, n, t[:120])
        print(f'{len(todo)} row(s) with a page over {R.BOX_LINES} lines')
        return 1 if todo else 0
    good, bad = [], []
    for off, n, t in todo:
        new = refit(t)
        b, errs, _ = R.check(new, n, orig=t)
        if words_of(new) != words_of(t):
            errs.append('word multiset changed')
        if over(new):
            errs.append('still over 3 lines')
        (bad if errs else good).append((off, n, new, b, '; '.join(errs), t))
    out = pathlib.Path(a.write)
    out.write_text('offset\tsrc_bytes\ten\n' + ''.join(f'{o}\t{n}\t{e}\n' for o, n, e, *_ in good),
                   encoding='utf-8', newline='\n')
    out.with_suffix('.fail.tsv').write_text(
        'offset\tsrc_bytes\tbytes\terrors\tnew\told\n'
        + ''.join(f'{o}\t{n}\t{b}\t{err}\t{e}\t{t}\n' for o, n, e, b, err, t in bad), encoding='utf-8', newline='\n')
    print(f'{len(todo)} rows: {len(good)} refit -> {out}, {len(bad)} need a hand fit -> {out.with_suffix(".fail.tsv")}')


if __name__ == '__main__':
    sys.exit(main())
