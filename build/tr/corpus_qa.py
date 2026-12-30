"""Corpus QA sweep: every row, JP vs the English that ships, three kinds of defect.

  LAYOUT   what the box does with it   - a page of 4+ lines scrolls the first line away (the field box
                                         shows 3; JP pages are 1-3 lines in 98% of the script), a line
                                         over 188 px, an orphan line ("the"), a blank first line
  INDENT   how the text is set         - a name slot glued to the next word (`@[11]has`), doubled or
                                         stray spaces, no space after punctuation, joined words
                                         (`needsto`), markup left in prose
  TRANS    whether it says the thing   - text cut off by the slot (`ice tent appea`), a JP question
                                         rendered as a statement, content loss (English far shorter
                                         than the JP), Japanese / romaji leaks, garble, MT tells
                                         (`Please definitely`, a page that ends on `is`/`the`)

Every rule is a heuristic: a hit is a CANDIDATE for a human/LLM read, not a verdict. The report ranks
rows by how many rules fire, so the worst rows come first.

  python build/tr/corpus_qa.py              -> build/tr/corpus_qa.tsv + summary
  python build/tr/corpus_qa.py --rule L1    -> print that rule's hits
"""
import argparse
import collections
import pathlib
import pickle
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'build'))
sys.path.insert(0, str(ROOT / 'build/tr'))
import width as W                       # noqa: E402

OUT = ROOT / 'build/tr/corpus_qa.tsv'
CACHE = ROOT / 'build/scratch/corpus_qa_rows.pkl'
FIT = ROOT / 'build/tr/en_all_rec.cfit.tsv'
LIMIT_PX, BOX_LINES = 188, 3
NAME = 'usery'                         # a 6-letter name stands in for @M / @[10] when measuring width

RULES = {
    'L1': ('LAYOUT', 'page_scrolls', 'page has more than 3 drawn lines (JP page has <= 3)'),
    'L2': ('LAYOUT', 'line_over_px', f'drawn line wider than {LIMIT_PX} px (name = 6 letters)'),
    'L3': ('LAYOUT', 'orphan_line', 'a 1-word line inside a sentence'),
    'L4': ('LAYOUT', 'blank_line', 'empty line at the top or inside a page'),
    'I1': ('INDENT', 'slot_glued', 'name/number slot runs into the next word'),
    'I2': ('INDENT', 'spacing', 'leading/trailing/double space on a line'),
    'I3': ('INDENT', 'punct_glued', 'no space after . , ! ? before a letter'),
    'I4': ('INDENT', 'word_join', 'two words joined (from prose_lint)'),
    'I5': ('INDENT', 'markup_in_prose', 'raw [NN] / backslash / brace left in the text'),
    'T1': ('TRANS', 'truncated', 'text stops mid-word or mid-sentence (slot ran out)'),
    'T2': ('TRANS', 'question_lost', 'JP asks a question, the English does not'),
    'T3': ('TRANS', 'content_loss', 'English much shorter than the JP it replaces'),
    'T4': ('TRANS', 'jp_leak', 'kana/kanji or romaji honorifics in the English'),
    'T5': ('TRANS', 'garble', 'repeated fragments / the same word twice'),
    'T6': ('TRANS', 'mt_tell', 'machine-literal phrasing'),
    'T7': ('TRANS', 'dangling_end', 'page or row ends on a function word'),
    'T8': ('TRANS', 'dropped_word', 'a later rewrite deleted words (from prose_lint)'),
}

FUNC_END = re.compile(r"\b(the|a|an|of|to|is|are|was|and|or|but|in|on|at|for|with|from|by|my|your|his|her|their|our|its|that|this)\s*$", re.I)
MT = [r'\bPlease definitely\b', r'\bIt is that\b', r'\bdo your best\b', r'^Was it\b', r'\bis\\nWas\b',
      r'\bthing called\b', r'\bthe thing is\b', r'\bIt seems that\b', r'\bI wonder if it is\b',
      r'\bsuch a thing\b', r'\bas expected\b', r'\bby all means\b', r'\bhonorable\b']
ROMAJI = re.compile(r'\b(onii|onee|chan|san|sama|kun|senpai|desu|nani|baka|sugoi|hai|iie)\b', re.I)
KANA = re.compile(r'[぀-ヿ一-鿿]')


def rows():
    if CACHE.exists() and CACHE.stat().st_mtime > FIT.stat().st_mtime:
        return pickle.loads(CACHE.read_bytes())
    import term_coherence as T
    r = list(T.rows())
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_bytes(pickle.dumps(r))
    return r


def prose_lint():
    hits = collections.defaultdict(set)
    p = ROOT / 'build/tr/prose_lint.tsv'
    if p.exists():
        for line in p.read_text(encoding='utf-8').splitlines()[1:]:
            f = line.split('\t')
            if len(f) > 1:
                hits[int(f[0], 16)].update(f[1].split(','))
    return hits


def clean(s):
    """English as drawn: markup out, slots as a 6-letter name."""
    s = re.sub(r'\{1[AB]\}|\[1B\]', '', s)
    s = re.sub(r'@\[1[0-7]\]|@[A-Z]', NAME, s)
    s = re.sub(r'(?<!@)\[1[0-9]\]', '5', s)          # [10]..[19] are digit glyphs (text_byte_classes.md)
    return s


def pages(s):
    return [p for p in s.split('{1E}')]


def lines(page):
    ls = page.split('\\n')
    while ls and not ls[0].strip():
        ls = ls[1:]
    while ls and not ls[-1].strip():
        ls = ls[:-1]
    return ls


def vocab(all_rows):
    c = collections.Counter()
    for _, _, en in all_rows:
        c.update(w.lower() for w in re.findall(r"[A-Za-z']+", clean(en)))
    return c


def check(o, jp, en, voc, pl):
    hit = []
    jp_pages = [lines(p) for p in jp.split('{1E}')]
    jp_max = max((len([x for x in p if x.replace('{1A}', '').replace('{1B}', '').strip()]) for p in jp_pages), default=0)
    plain = clean(en)
    for pg in pages(en):
        ls = lines(pg)
        drawn = [x for x in ls if x.strip()]
        if len(drawn) > BOX_LINES and jp_max <= BOX_LINES:
            hit.append(('L1', f'{len(drawn)} lines'))
        if any(not x.strip() for x in ls):
            hit.append(('L4', 'blank line'))
        for i, ln in enumerate(ls):
            c = clean(ln)
            if c.strip() and W.width(c.strip()) > LIMIT_PX:
                hit.append(('L2', f'{W.width(c.strip())} px: {c.strip()[:40]}'))
            words = re.findall(r"[A-Za-z']+", c)
            if (len(words) == 1 and 0 < i < len(ls) - 1 and not re.search(r'[.!?…]$', c.strip())
                    and words[0].lower() in {'the', 'a', 'an', 'of', 'to', 'is', 'and', 'in', 'on', 'it'}):
                hit.append(('L3', c.strip()))
            if ln != ln.strip() or '  ' in ln:
                if not ln.startswith('{1A}'):
                    hit.append(('I2', repr(ln[:30])))
    GL = r'(@\[1[0-7]\]|@[A-Z])[A-Za-z]+|(?<!\\)[A-Za-z](\{1A\})?(@\[1[0-7]\]|@[A-Z])'   # slot glued after OR before
    if re.search(GL, en):
        hit.append(('I1', re.search(GL, en).group(0)))
    m = re.search(r"[a-z][.,!?][A-Za-z]", re.sub(r'\.\.\.?', '…', plain))
    if m:
        hit.append(('I3', m.group(0)))
    if 'word_join' in pl or 'glued_tag' in pl:
        hit.append(('I4', ','.join(sorted(pl & {'word_join', 'glued_tag'}))))
    MK = r'(?<!@)\[(?!1[0-9]\])[0-9A-Fa-f]{2}\]|\\\\|\{(?!1[ABE]\})'      # [1x] = digits, not markup
    if re.search(MK, en.replace('[1B]', '')):
        hit.append(('I5', re.search(MK, en.replace('[1B]', '')).group(0)))
    # ---- translation
    body = re.sub(r'\\n', ' ', plain).strip()
    last = re.findall(r"[A-Za-z']+", body)
    if last and not re.search(r'[.!?…"\')]$', body):
        w = last[-1].lower()
        if voc[w] < 2 and any(v.startswith(w) and voc[v] > 3 for v in (w + x for x in 'aeiourstnlhd')):
            hit.append(('T1', f'ends "{last[-1]}"'))
        elif FUNC_END.search(body):
            hit.append(('T7', f'ends "{FUNC_END.search(body).group(1)}"'))
    for pg in pages(plain)[:-1]:
        b = re.sub(r'\\n', ' ', pg).strip()
        if b and FUNC_END.search(b) and not re.search(r'[.!?…]$', b):
            hit.append(('T7', f'page ends "{FUNC_END.search(b).group(1)}"'))
            break
    if '？' in jp and '?' not in en:
        hit.append(('T2', 'JP ？'))
    jp_len = len(re.sub(r'\{..\}|\\n|＠·..·|＠.|·..·|[\s　…・]', '', jp))
    en_len = len(re.sub(r'[^A-Za-z]', '', re.sub(r'@\[..\]|@[A-Z]', '', en)))
    if jp_len >= 14 and en_len < jp_len * 0.9:
        hit.append(('T3', f'JP {jp_len} chars, EN {en_len} letters'))
    preset = re.fullmatch(r'\S{2,3}ちゃん[　 ]*', jp)            # the hero-name preset list ("oka-chan")
    if not preset and (KANA.search(en) or ROMAJI.search(plain)):
        hit.append(('T4', (KANA.search(en) or ROMAJI.search(plain)).group(0)))
    LAUGH = re.compile(r'^(h[aeiou]|f[uo]|z[oz]|gu|bu|ku|mu|yay|no|na|la)+h?$', re.I)
    flat = plain.replace('\\n', ' ')
    g = re.search(r"\b[A-Za-z]*[a-z][A-Z][A-Za-z]*\b", flat)                 # "heeBuh", "ZozoZozo": a word glued to the next
    g2 = re.search(r'\b(\w{2,})\s+\1\b', flat, re.I)                            # "to to"
    if g and NAME not in g.group(0) and not re.fullmatch(r'Mc[A-Z]\w*|[A-Z]{2,}\w*|DefPwr|AtkPwr', g.group(0)):
        hit.append(('T5', g.group(0)[:20]))
    elif g2 and not LAUGH.match(g2.group(1)) and not re.search(re.escape(g2.group(1)) + r'.*' + re.escape(g2.group(1)), jp) \
            and not re.search(r'(.{2,})\1', jp):
        hit.append(('T5', g2.group(0)))
    for pat in MT:
        if re.search(pat, en, re.I | re.M):
            hit.append(('T6', re.search(pat, en, re.I | re.M).group(0)))
            break
    if 'dropped_word' in pl:
        hit.append(('T8', 'dropped_word'))
    return hit


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rule')
    a = ap.parse_args()
    R = rows()
    voc, PL = vocab(R), prose_lint()
    out, per_rule, per_row = [], collections.Counter(), {}
    for o, jp, en in R:
        h = check(o, jp, en, voc, PL.get(o, set()))
        if h:
            per_row[o] = (jp, en, h)
            for r, _ in {x[0]: x for x in h}.values():
                per_rule[r] += 1
    ranked = sorted(per_row.items(), key=lambda kv: -len({r for r, _ in kv[1][2]}))
    lines_out = ['offset\tn_rules\trules\tdetail\tjp\ten']
    for o, (jp, en, h) in ranked:
        rs = sorted({r for r, _ in h})
        det = ' | '.join(f'{r}:{d}' for r, d in h)[:200]
        lines_out.append(f'{o:#x}\t{len(rs)}\t{",".join(rs)}\t{det}\t{jp[:120]}\t{en[:160]}')
    OUT.write_text('\n'.join(lines_out) + '\n', encoding='utf-8')
    if a.rule:
        for o, (jp, en, h) in ranked:
            for r, d in h:
                if r == a.rule:
                    print(f'{o:#x}  {d}\n   JP {jp[:90]}\n   EN {en[:110]}')
        return
    print(f'{len(R)} rows; {len(per_row)} with at least one hit')
    for k, (cat, name, desc) in RULES.items():
        print(f'  {k} {cat:6} {name:16} {per_rule[k]:6}  {desc}')
    print(f'  rows by number of rules: {dict(sorted(collections.Counter(len({r for r,_ in v[2]}) for v in per_row.values()).items()))}')
    print(f'-> {OUT.relative_to(ROOT)}')


if __name__ == '__main__':
    main()
