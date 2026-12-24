"""Wrap prose into the message box, keeping the structure a writer asked for, and check that it fits.

A writer (human or model) writes PROSE. Only two marks in it are layout:
  `\\n`    (backslash-n) a FORCED line break: keep an item/spell name on its own first line, a list, a pause
  `{1E}`   a FORCED page break: a scene beat, or a JP page that should stay its own page
Every other run of spaces is reflowed: greedily to <= 188 px per line (6-letter names in slots), then cut into
pages of <= 3 lines. When a page must be cut, the cut prefers a line that ends a sentence.

  python build/tr/review_wrap.py --lane NN        # fix lane: draft_NN.tsv -> out_NN.tsv, FAILs listed
  python build/tr/review_wrap.py --text BUDGET "Iron bow.\\nAtk+[13][16] vs near and far foes when worn."
      -> the wrapped text, then the review_fit verdict (bytes / width / lines / slots)

Written s58c after the lane wrapper (outside the repo) merged 146 of 159 item headers into their description
and dropped 82 page breaks: layout is code, and the code must not throw away what the text means.
"""
import argparse
import re
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import review_fit as F          # noqa: E402

PAGE = '\\n{1E}\\n'              # the house form: break, page, then the new page's text
SENT_END = re.compile(r'''[.!?~]["')\]]*(\[1B\])?$|\.\.\.$''')


def _lines(segment):
    """Greedy wrap of one forced-line segment into drawn lines <= LIMIT_PX."""
    out, cur = [], ''
    for w in segment.split():
        cand = f'{cur} {w}' if cur else w
        if not cur or F.W.width(F.drawn(cand)) <= F.LIMIT_PX:
            cur = cand
        else:
            out.append(cur)
            cur = w
    if cur:
        out.append(cur)
    return out


def _pages(lines):
    """Cut lines into pages of <= BOX_LINES, preferring a cut after a sentence end."""
    pages = []
    while len(lines) > F.BOX_LINES:
        k = F.BOX_LINES
        for j in range(F.BOX_LINES, 1, -1):         # take 3, else 2 if line 2 ends a sentence and 3 does not
            if SENT_END.search(lines[j - 1].strip()):
                k = j
                break
        pages.append(lines[:k])
        lines = lines[k:]
    if lines:
        pages.append(lines)
    return pages


FUNC_END = re.compile(r"\b(the|a|an|of|to|is|are|was|and|or|but|in|on|at|for|with|from|by|my|your|his|her|"
                      r"their|our|its|that|this)\s*$", re.I)     # = corpus_qa T7 (dangling_end)


def _page_words(text):
    """Page one segment by WORDS: take up to 3 lines (a sentence end at line 2 wins over line 3), then back off
    up to 3 trailing words while the page would end on a function word ("locked him in the" / "underground")."""
    words, pages = text.split(), []
    while words:
        lines = _lines(' '.join(words))
        if len(lines) <= F.BOX_LINES:
            pages.append(lines)
            break
        k = F.BOX_LINES
        for j in range(F.BOX_LINES, 1, -1):
            if SENT_END.search(lines[j - 1].strip()):
                k = j
                break
        pw = ' '.join(lines[:k]).split()
        n = len(pw)
        while len(pw) > 1 and n - len(pw) < 3 and FUNC_END.search(' '.join(pw)) and not SENT_END.search(pw[-1]):
            pw.pop()
        pages.append(_lines(' '.join(pw)))
        words = words[len(pw):]
    return pages


PAGE_SPLIT = re.compile(r'\s*(?:\\n)?\s*\{1E\}\s*(?:\\n)?\s*')


def fix_page_ends(text):
    """Repair an already-wrapped text: where a page (not the last) ends on a function word, re-page that page
    together with the next one by words. Other page breaks stay where they are."""
    lead = '{1E}' if text.startswith('{1E}') else ''
    pages = PAGE_SPLIT.split(text[len(lead):])
    if any('\\n' in p and '{' in p for p in pages):
        return text
    i = 0
    while i < len(pages) - 1:
        flat = re.sub(r'\s*\\n\s*', ' ', pages[i]).strip()
        if FUNC_END.search(flat) and not SENT_END.search(flat):
            both = flat + ' ' + re.sub(r'\s*\\n\s*', ' ', pages[i + 1]).strip()
            new = ['\\n'.join(pg) for pg in _page_words(both)]
            pages[i:i + 2] = new
        i += 1
    return lead + PAGE.join(pages)


def wrap(prose):
    prose = prose.strip().replace('\r', '')
    lead = ''
    if prose.startswith('{1E}'):
        lead, prose = '{1E}', prose[4:].lstrip()
    out = []
    for seg in re.split(r'\s*(?:\\n)?\s*\{1E\}\s*(?:\\n)?\s*', prose):
        lines = []
        for forced in seg.split('\\n'):
            lines += _lines(forced) or ([''] if forced.strip() == '' and lines else [])
        if '\\n' in seg:                    # forced lines (a description header): page by lines
            out += ['\\n'.join(p) for p in _pages([x for x in lines if x != ''])]
        else:
            out += ['\\n'.join(p) for p in _page_words(seg)]
    return lead + PAGE.join(out)


def fit(prose, budget, orig=None, jp=None):
    """Return (wrapped, bytes, errors, warnings). With jp, numbers are checked against the JP, not the stock."""
    w = wrap(prose)
    b, e, ws = F.check(w, budget, orig, jp)
    return w, b, e, ws


def lane(nn):
    """Fix-lane mode: fix/draft_NN.tsv (id, decision, prose, note) + fix/in_NN.tsv -> fix/out_NN.tsv.

    decision FIX: wrap the prose, check it (bytes, width, 3 lines, slots vs the stock, numbers vs the JP).
    decision KEEP: ship the stock English unchanged (note says why). Prints every FAIL; exit 1 if any."""
    fix = pathlib.Path(__file__).resolve().parent / 'review_s58' / 'fix'

    def rd(p):
        L = [x for x in p.read_text(encoding='utf-8-sig').splitlines() if x.strip()]
        h = L[0].split('\t')
        return [dict(zip(h, x.split('\t'))) for x in L[1:]]
    src = {r['id']: r for r in rd(fix / f'in_{nn}.tsv')}
    drafts = rd(fix / f'draft_{nn}.tsv')
    out, bad = [], 0
    for d in drafts:
        r = src.get(d['id'])
        if not r:
            print(f"FAIL {d['id']}: not in in_{nn}.tsv")
            bad += 1
            continue
        dec = d.get('decision', '').strip().upper()
        if dec == 'KEEP':
            out.append((d['id'], 'KEEP', '', d.get('note', '')))
            continue
        w, b, e, _ = fit(d.get('prose', ''), int(r['budget']), r['stock_en'], r['jp'])
        if '（' in r['jp'].split('\\n')[0] and ('{1E}' in w or len(w.split('\\n')) > 3):
            e = e + ['description must be ONE page of <= 3 lines']
        if e:
            bad += 1
            print(f"FAIL {d['id']} {b}/{r['budget']} B: " + '; '.join(e) + f'\n     {w}')
        else:
            out.append((d['id'], 'FIX', w, d.get('note', '')))
    (fix / f'out_{nn}.tsv').write_text('id\tdecision\tnew_en\tnote\n' + ''.join('\t'.join(x) + '\n' for x in out),
                                       encoding='utf-8')
    missing = sorted(set(src) - {d['id'] for d in drafts})
    print(f'{len(out)} rows written to out_{nn}.tsv, {bad} FAIL, {len(missing)} not drafted yet'
          + (f' ({" ".join(missing[:15])})' if missing else ''))
    sys.exit(1 if bad or missing else 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--text', nargs=2, metavar=('BUDGET', 'PROSE'))
    ap.add_argument('--orig', help='the shipped English, to check slots and numbers against')
    ap.add_argument('--lane', metavar='NN', help='fix-lane mode for fix/draft_NN.tsv')
    a = ap.parse_args()
    if a.lane:
        lane(a.lane)
    w, b, e, ws = fit(a.text[1], int(a.text[0]), a.orig)
    print(w)
    print(f'{F.verdict(e, ws)}  {b}/{a.text[0]} B  ' + '; '.join(e + ws))
    sys.exit(1 if e else 0)


if __name__ == '__main__':
    main()
