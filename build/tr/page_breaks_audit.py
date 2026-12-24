"""Why a row lost a page break, and what to insert - one implementation, called by jp_en_audit.

WHY: `jp_en_audit` counts `page_breaks` as `jp.count('{1E}') > en.count('{1E}')` after stripping the
record's LEADING `{1E}` (that one is the record marker, not a break). The count is faithful but it does
not say what to do: a row can lose a break because the English never carried page 2 (wording work), or
because the English HAS both pages' text and only the token is missing (this tool's job), or because the
Japanese "page" is not a page at all (a phantom page holding nothing but `{1A}\\n`, or a sound-effect
line). Only the middle class may be repaired mechanically: insert `\\n{1E}\\n` at the JP boundary.

CAUSES
  A  content_missing   the English does not carry every JP page -> a reader/wording pass, never a break
  B  break_missing     the English carries the pages and needs the token -> insert at the JP boundary
  D  repacked          the English fills fewer 3-line boxes than the JP (s83: full_boxes) -> nothing to insert
  C  jp_page_odd       a JP "page" has no words to draw (SFX/markup only), so there is no boundary to hit

THE RULES ARE MEASURED, NOT GUESSED
  A fires when the English is BOTH short and unterminated (a truncated tail), or falls under the audit's
  own `short_for_jp` threshold (0.45). Ratio alone is not a judgement: measured on the 260 rows, English
  legitimately runs 0.63-0.7 of the JP length on terse lines, so a terse-but-complete row stays B.
  C fires only when a JP page has < 8 non-markup characters (nothing to render).
  Everything else is B, because the alternative - calling a row "content missing" when the words are
  there - silently drops a screen, which is the defect this card exists to fix.

HAND DECISIONS ARE DATA, NOT CODE
  Rows the rules get wrong are named in `build/tr/page_breaks_cause.tsv`:
      offset  cause  evidence  [en_fix]
  Evidence is required: a rule change without a measured row is how a rule drifts. `en_fix` is the
  English the row SHOULD hold (used when the JP page exists but the English dropped its words - e.g. a
  sound-effect page). The break is then derived from that text, and the word check runs against it, so a
  fix can add the missing words but can never delete one.

USAGE
  python build/tr/page_breaks_audit.py                      # counts by cause + the split TSV
  python build/tr/page_breaks_audit.py --out build/tr/page_breaks_split.tsv
  python build/tr/page_breaks_audit.py --apply-file build/tr/page_breaks_apply.tsv
  python build/tr/page_breaks_audit.py --verify-file f.tsv  # prove every proposed row before applying
  python build/tr/page_breaks_audit.py --ratchet build/gate_baselines.json
  python build/tr/page_breaks_audit.py --self-test
"""
import argparse
import collections
import json
import pathlib
import re
import sys

ROOT = pathlib.Path('C:/AIProject')
TR = ROOT / 'build/tr'
CORPUS = TR / 'corpus.tsv'
JA = ROOT / 'build/dialogue_msg.tsv'
JA2 = TR / 'recheck_ja.tsv'
PRIST = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
CAUSES = TR / 'page_breaks_cause.tsv'
sys.path.insert(0, str(ROOT / 'build'))     # decode.py lives there
import linear_view as L                     # noqa: E402  (a body is a LINEAR slice: it may cross a wall)

MARKUP = re.compile(r'\{1[ABE]\}|\\\\n|\\n')
TOK = '{1E}'
SEP = '\\n'          # the two-character break marker the TSVs use
PAGE_SEP = SEP + TOK + SEP   # canonical page join (dte_fit.PAGE_SEP)
TERM = '.!?…"\')-*'          # a finished English sentence/page ends on one of these
SHORT_PAGE = 8              # non-markup chars under which a JP "page" draws nothing
SHORT_RATIO = 0.45          # jp_en_audit's own short_for_jp threshold
TRUNC_RATIO = 0.75          # an unterminated tail is a truncation only when the row is also short


def load_tsv(p):
    out = {}
    p = pathlib.Path(p)
    if not p.exists():
        return out
    for i, ln in enumerate(p.read_text(encoding='utf-8', errors='replace').splitlines()):
        if i == 0 or not ln.strip():
            continue
        f = ln.split('\t')
        if len(f) >= 2:
            out[f[0].strip().upper()] = f[1:]
    return out


def decode_at(off, n, img):
    if not n or off + n > len(img):
        return ''
    import decode as D
    try:
        lin = L.linear(img, off, n)
        return ''.join(c for _x, c, _n in D.Decoder(lin).decode_range(0, len(lin)))
    except Exception:
        return ''


def plain(s):
    """Text as a reader sees it: every markup token is one space."""
    return MARKUP.sub(' ', s)


def jp_pages(jp):
    """The JP's pages, with the record's LEADING {1E} (a start marker, not a break) stripped.

    `len(TOK)`, not 3: the token is four characters in the TSV, and `jp[3:]` left a stray `}` on the
    first page - harmless to a count of `{1E}`, wrong for anything that reads the page.
    """
    return (jp[len(TOK):] if jp.startswith(TOK) else jp).split(TOK)


def full_boxes(en):
    """Every page but the last draws exactly 3 lines and the last at most 3: the English needs fewer boxes than the
    JP, and one more pause would leave a page short (page_fill, HARD). Nothing is missing and nothing may be inserted."""
    n = [len([x for x in p.split(SEP) if x.strip()]) for p in en.split(TOK)]
    return all(x == 3 for x in n[:-1]) and 0 < n[-1] <= 3 and sum(n) >= 3


def counts(jp, en):
    """(n_pb, e_pb, cause) - the ONE definition of the page_breaks fact."""
    pages = jp_pages(jp)
    n_pb, e_pb = len(pages) - 1, en.count(TOK)
    cause = None
    if n_pb > e_pb:
        empty = [i for i, p in enumerate(pages) if not plain(p).strip()]
        ratio = len(plain(en)) / max(len(plain(jp)), 1)
        tail = en.rstrip()
        unterminated = bool(tail) and tail[-1] not in TERM
        if empty and len(empty) >= n_pb - e_pb:
            cause = 'C_jp_page_odd'
        elif ratio < SHORT_RATIO or (unterminated and ratio < TRUNC_RATIO and en.count(SEP) <= n_pb):
            cause = 'A_content_missing'
        elif full_boxes(en):
            cause = 'D_repacked'
        else:
            cause = 'B_break_missing'
    return n_pb, e_pb, cause


def normalize(en):
    """The English with its existing page tokens turned back into LINE breaks.

    An existing `{1E}` may sit inline between two words (`Now I am{1E}serious.`) - dropping the token
    would glue `amserious`, which is a word change. Turning it into a line break keeps both words and
    keeps the drawn text; the new page tokens are then derived from the JP boundaries below.
    """
    t = en.replace(SEP + TOK + SEP, SEP)
    t = t.replace(TOK, SEP)
    while SEP + SEP in t:
        t = t.replace(SEP + SEP, SEP)
    return t


SENT = ('.', '!', '?', '…', '"', "'", ')')     # a word this ends on can close a page


def _units(en):
    """(lines, [(line_no, word)]) with the English's spacing preserved."""
    lines = normalize(en).split(SEP)
    out = []
    for li, line in enumerate(lines):
        for w in line.split(' '):
            out.append((li, w))
    return lines, out


def _cuts_to_pages(en, cuts):
    _lines, units = _units(en)
    pages, start = [], 0
    for cut in list(cuts) + [len(units)]:
        pages.append(units[start:cut])
        start = cut
    out = []
    for page in pages:
        draw, cur_li, cur = [], None, []
        for li, w in page:
            if li != cur_li and cur:
                draw.append(' '.join(cur))
                cur = []
            cur_li = li
            cur.append(w)
        if cur:
            draw.append(' '.join(cur))
        out.append(SEP.join(d for d in draw if d))
    return compact([p for p in out if p])


def _line_count(en, cuts):
    return sum(len(_draw(p)) for p in _cuts_to_pages(en, cuts))


def boundaries(jp, en):
    """Cut positions (words on the first page) for every JP page boundary.

    Two rules, in this order: a page must not break mid-sentence, and a break must not COST a drawn
    line (the cumulative slot model charges every line past the fifth, and slot 6 is flush against the
    sprite table). So the candidates are sentence ends and line ends; for each boundary the tool takes
    the candidate that keeps the record's total line count lowest, then the one nearest the JP page's
    share of the text.
    """
    pages = jp_pages(jp)
    lines, units = _units(en)
    n_words = len(units)
    if n_words < 2:
        return []
    total_jp = max(sum(len(plain(p)) for p in pages), 1)
    sent, ends = [], []
    acc = 0
    for li, line in enumerate(lines):
        acc += len(line.split(' '))
        ends.append(acc)
    for i, (_li, w) in enumerate(units[:-1]):
        if w.rstrip().endswith(SENT):
            sent.append(i + 1)
    ends = [c for c in ends[:-1] if 0 < c < n_words]
    out, prev = [], 0
    for k in range(1, len(pages)):
        share = sum(len(plain(p)) for p in pages[:k]) / total_jp
        t = share * n_words
        cands = sorted({c for c in (sent + ends) if prev < c < n_words})
        if not cands:
            break
        near = [c for c in cands if abs(c - t) <= max(4, n_words // 4)] or cands
        best = None
        for c in near:
            cost = (_line_count(en, out + [c]), abs(c - t))
            if best is None or cost < best[0]:
                best = (cost, c)
        out.append(best[1])
        prev = best[1]
    return sorted(set(out))


def _draw(page_text):
    return [l for l in page_text.split(SEP) if l.strip()]


def compact(pages, limit=5):
    """Merge the shortest adjacent line pair until the record draws <= `limit` lines in total.

    A page cut that lands mid-line costs a line, and the cumulative slot model charges every line past
    the fifth (slot 6 is flush against the sprite table). Joining two short lines inside a page buys the
    line back without touching a word; it is the same thing `rewrap_corpus` does to a box over 5 lines.
    """
    import rewrap_corpus as RW
    pages = list(pages)
    while sum(len(_draw(p)) for p in pages) > limit:
        best = None
        for pi, p in enumerate(pages):
            ls = _draw(p)
            for i in range(len(ls) - 1):
                cand = ls[i].rstrip() + ' ' + ls[i + 1].lstrip()
                if RW.width(cand) <= RW.WRAP:
                    key = (len(cand), pi, i)
                    if best is None or key < best[0]:
                        best = (key, pi, i, cand)
        if best is None:
            break
        _key, pi, i, cand = best
        ls = _draw(pages[pi])
        pages[pi] = SEP.join(ls[:i] + [cand] + ls[i + 2:])
    return pages


def rebuild(jp, en):
    """The English re-paged at the JP boundaries. Words are never touched or re-ordered."""
    targets = boundaries(jp, en)
    if not targets:
        return en
    _lines, units = _units(en)
    pages, start = [], 0
    for cut in list(targets) + [len(units)]:
        pages.append(units[start:cut])
        start = cut
    out = []
    for page in pages:
        draw, cur_li, cur = [], None, []
        for li, w in page:
            if li != cur_li and cur:
                draw.append(' '.join(cur))
                cur = []
            cur_li = li
            cur.append(w)
        if cur:
            draw.append(' '.join(cur))
        out.append(SEP.join(d for d in draw if d))
    out = compact([p for p in out if p])
    return PAGE_SEP.join(out)


def words(text):
    """Drawn word multiset: markup is whitespace, so a token change cannot move a word."""
    return sorted(t for t in MARKUP.sub(' ', text).split() if t)


def verify(orig, new):
    """Everything that must hold for a page-break insertion. Returns a list of failures.

    The invariant is not the line layout (a break legitimately adds a line separator): it is the WORDS,
    in order, and every non-markup character. A repair that re-orders or drops a word fails here, and so
    does one that glues two words together.
    """
    bad = []
    if words(orig) != words(new):
        bad.append('word multiset changed')
    skel = lambda s: re.sub(r'\{1[ABE]\}|\\\\n|\\n', '', s)     # noqa: E731
    if skel(orig).replace(' ', '') != skel(new).replace(' ', ''):
        bad.append('a character other than markup/space changed')
    if new.count(TOK) <= orig.count(TOK):
        bad.append('no page break added')
    if any(not p.strip() for p in new.split(TOK)):
        bad.append('an empty page')
    try:
        new.encode('ascii')
    except UnicodeEncodeError:
        bad.append('non-ASCII')
    return bad


def audit(img=None, exceptions=None):
    """Every row the audit flags, with its cause and, for cause B, the repaired text."""
    corpus = load_tsv(CORPUS)
    ja = {k: v[-1] for k, v in load_tsv(JA).items()}
    for k, v in load_tsv(JA2).items():
        ja.setdefault(k, v[-1])
    if img is None:
        img = PRIST.read_bytes()
    exceptions = exceptions if exceptions is not None else load_tsv(CAUSES)
    rows = []
    for off_hex, v in sorted(corpus.items()):
        try:
            off = int(off_hex, 16)
        except ValueError:
            continue
        src = int(v[0]) if v[0].isdigit() else 0
        en = v[1] if len(v) > 1 else ''
        jp = ja.get(off_hex) or decode_at(off, src, img)
        if not jp:
            continue
        n_pb, e_pb, cause = counts(jp, en)
        if cause is None:
            continue
        ex = exceptions.get(off_hex)
        fix = ''
        if ex:
            cause, why = ex[0].strip(), (ex[1].strip() if len(ex) > 1 else '')
            fix = ex[2].strip() if len(ex) > 2 else ''
            if cause not in ('A_content_missing', 'B_break_missing', 'C_jp_page_odd'):
                raise SystemExit(f'{off_hex}: bad cause {cause!r} in {CAUSES.name}')
        else:
            why = rule_reason(jp, en, n_pb, e_pb, cause)
        base = fix or en
        new = rebuild(jp, base) if cause == 'B_break_missing' else ''
        rows.append(dict(off=off_hex, src=src, jp=jp, en=en, base=base, n=n_pb, e=e_pb,
                         cause=cause, why=why, new=new, fix=bool(fix),
                         bad=verify(base, new) if new else []))
    return rows


def rule_reason(jp, en, n_pb, e_pb, cause):
    ratio = len(plain(en)) / max(len(plain(jp)), 1)
    if cause == 'C_jp_page_odd':
        short = [i + 1 for i, p in enumerate(jp_pages(jp)[:-1]) if len(plain(p).strip()) < SHORT_PAGE]
        return f'JP page(s) {short} hold < {SHORT_PAGE} chars - nothing to render'
    if cause == 'A_content_missing':
        tail = en.rstrip()
        why = []
        if ratio < SHORT_RATIO:
            why.append(f'ratio {ratio:.2f} < {SHORT_RATIO} (content loss)')
        if tail and tail[-1] not in TERM:
            why.append('English tail unterminated')
        return '; '.join(why)
    return f'{n_pb - e_pb} break(s) missing, English carries the pages'


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--out', nargs='?', const=str(TR / 'page_breaks_split.tsv'), default=None,
                    help='write the cause split TSV (default build/tr/page_breaks_split.tsv)')
    ap.add_argument('--apply-file', default=None, help='write apply_lane input for cause B')
    ap.add_argument('--verify-file', default=None, help='verify a proposed apply file')
    ap.add_argument('--ratchet', default=None, help='gate_baselines.json: FAIL if cause B grows')
    ap.add_argument('--self-test', action='store_true')
    ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args()

    if a.self_test:
        return self_test()

    rows = audit()
    tally = collections.Counter(r['cause'] for r in rows)
    b_rows = [r for r in rows if r['cause'] == 'B_break_missing']
    bad = [r for r in b_rows if r['bad']]
    print(f'page-break rows: {len(rows)}')
    for c in ('B_break_missing', 'A_content_missing', 'C_jp_page_odd', 'D_repacked'):
        print(f'  {c:18} {tally[c]:4}')
    print(f'  breaks to insert  {sum(r["n"] - r["e"] for r in b_rows):4}'
          f'   (1 byte each; 0x1E, the newline after it is the engine\'s own line start)')
    if bad:
        print(f'  PROPOSALS THAT FAIL VERIFY: {len(bad)}')
        for r in bad[:5]:
            print(f'    {r["off"]}: {r["bad"]}')

    if a.ratchet:
        import json as _j
        base = _j.loads(pathlib.Path(a.ratchet).read_text(encoding='utf-8'))
        allow = base.get('page_breaks_restorable')
        if allow is None:
            print(f'FAIL (ratchet): no page_breaks_restorable baseline in {a.ratchet}')
            return 1
        if len(b_rows) > allow:
            print(f'FAIL (ratchet): {len(b_rows)} restorable > baseline {allow}')
            return 1
        print(f'PASS (ratchet): {len(b_rows)} <= baseline {allow} restorable page break(s)'
              + (' - lower the baseline' if len(b_rows) < allow else ''))
        return 0

    if a.out:
        p = pathlib.Path(a.out)
        with p.open('w', encoding='utf-8', newline='\n') as fh:
            fh.write('offset\tcause\tn\te\tsrc\twhy\tja\ten\n')
            for r in rows:
                fh.write('\t'.join(x.replace('\t', ' ') for x in
                                   (r['off'], r['cause'], str(r['n']), str(r['e']), str(r['src']),
                                    r['why'], r['jp'], r['en'])) + '\n')
        print(f'-> {p}')

    if a.apply_file:
        p = pathlib.Path(a.apply_file)
        with p.open('w', encoding='utf-8', newline='\n') as fh:
            fh.write('offset\torig_en\tnew_en\tnote\n')
            for r in b_rows:
                if r['bad']:
                    continue
                fh.write('\t'.join((r['off'], r['en'], r['new'],
                                    f'{r["n"]}->{r["e"]}, insert {r["n"] - r["e"]}')) + '\n')
        print(f'-> {p}  ({sum(1 for r in b_rows if not r["bad"])} row(s))')

    if a.verify_file:
        return verify_file(a.verify_file, rows)

    for r in rows[:a.limit] if a.limit else []:
        print(f'  {r["off"]} {r["cause"]} {r["n"]}->{r["e"]}  {r["why"]}')
    return 0 if not bad else 1


def verify_file(path, rows=None):
    """Prove a proposed apply file row by row against the corpus."""
    rows = rows if rows is not None else audit()
    cur = {r['off']: r for r in rows}
    corpus = load_tsv(CORPUS)
    n = ok = 0
    for i, ln in enumerate(pathlib.Path(path).read_text(encoding='utf-8').splitlines()):
        if i == 0 or not ln.strip():
            continue
        f = ln.split('\t')
        if len(f) < 3:
            print(f'  FAIL malformed line {i + 1}')
            return 1
        off, orig, new = f[0].strip().upper(), f[1], f[2]
        n += 1
        c = corpus.get(off)
        bad = []
        if c is None or orig != (c[1] if len(c) > 1 else ''):
            bad.append('orig_en != corpus text')
        r = cur.get(off)
        if r is None:
            bad.append('row is not a page-break row')
        else:
            if r['n'] > new.count(TOK):
                bad.append(f'still short: JP {r["n"]} > EN {new.count(TOK)}')
            if r['cause'] != 'B_break_missing':
                bad.append(f'cause is {r["cause"]}, not restorable')
        bad += verify(r['base'] if r else orig, new)
        if bad:
            print(f'  FAIL {off}: ' + '; '.join(bad))
        else:
            ok += 1
    print(f'{ok}/{n} row(s) verified')
    return 0 if ok == n else 1


def self_test():
    """Synthetic pairs. Each expected verdict is a rule, not a preference."""
    cases = [
        # (jp, en, expected cause)
        ('{1E}a{1A}\\n{1E}b{1A}\\n', 'A.\\nB.', 'B_break_missing'),
        ('{1E}a{1A}\\n{1E}b{1A}\\n', 'A. B.', 'B_break_missing'),
        ('{1E}a{1A}\\n{1E}b{1A}\\n', 'A.', 'A_content_missing'),
        ('{1E}あいうえおかきくけこ{1A}\\n{1E}さしすせそたちつてと{1A}\\n', 'Abc', 'A_content_missing'),
        ('{1E}a{1A}\\n{1E}{1A}\\n', 'A.', 'C_jp_page_odd'),
        ('{1E}{1A}\\n{1E}b{1A}\\n', 'B.', 'C_jp_page_odd'),
    ]
    bad = 0
    for jp, en, want in cases:
        n, e, got = counts(jp, en)
        if got != want:
            print(f'FAIL counts({jp!r}, {en!r}) -> {got}, want {want}')
            bad += 1
        if got == 'B_break_missing':
            new = rebuild(jp, en)
            if new.count(TOK) != n:
                print(f'FAIL rebuild({jp!r}, {en!r}) -> {new!r}, want {n} break(s)')
                bad += 1
            v = verify(en, new)
            if v:
                print(f'FAIL verify({en!r} -> {new!r}): {v}')
                bad += 1
    # a word must never move: the canonical repair of the bag-full template
    jp = ('{1E}＠·11·さんは\\n{1A}持ち物がいっぱいだね\\n{1A}\\n'
          '{1E}どれかを売るか\\n{1A}捨ててから\\n{1A}また来てくださいね{1B}')
    en = 'Your bag is full, @[11].\\nSell or toss something,\\nthen come back.'
    new = rebuild(jp, en)
    if new.count(TOK) != 1 or words(new) != words(en):
        print(f'FAIL bag-full template -> {new!r}')
        bad += 1
    print(('PASS' if not bad else f'{bad} FAILURE(S)') + f' - {len(cases) + 1} synthetic case(s)')
    return 0 if not bad else 1


if __name__ == '__main__':
    sys.exit(main())
