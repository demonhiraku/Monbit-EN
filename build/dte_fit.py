"""Fit natural English to the *compressed* slot budget (DTE), with the box's paging as part of the
text model.

Two measured facts decide the model (`translation_notes.md` §Budgets, `renderer_notes.md` §2):

  * the box **shows 3 lines and scrolls 2 per `A`**, so one body may hold 4-6 display lines with no
    page break at all;
  * a nested **`0x1E` starts a new box** of the same message — the mechanism the Japanese uses on 450
    rows, whose pages are 3-4 lines.

English that needs more than ~6 lines MUST carry `0x1E`, or that content cannot be shown; treating 6
lines as the whole budget is what truncated 177 messages. So the unit of fitting is the **page**:

  * each page: <= 6 display lines, <= 192 px per line, no empty line;
  * each message: `len(compress(body)) <= src_bytes`, body = pages joined by `0x1E`.

There is a circular dependency: the dictionary is global and built from the corpus, so fitting a page
changes the pair frequencies and therefore the compressed size of *other* rows. This tool iterates to
a fixpoint:

  1. build the 88-code dictionary from the current text
  2. repair only the pages that violate a gate (re-wrap first, then `tr_shorten.apply_rules` with the
     page's *compressed* size as its measure)
  3. repeat until nothing violates (or the text stops changing)

A page's byte budget is exact: `0x1E` is never part of a dictionary pair, so codes cannot cross a page
break and `sum(compress(page_i)) + (pages - 1) == compress(whole body)`.

`src_bytes` is always derived from the image (`reinsert.slot_end`), never from a TSV column.

Usage:
  python build/dte_fit.py --work build/tr/en_all.tsv --bin build/t2_vwf.bin \
      --out-fit build/tr/en_all.cfit.tsv --out-dict build/dte_table.bin \
      --out-hex build/tr/dte_out.tsv [--draft build/tr/en_all.tsv] [--verify]
"""
import argparse
import bisect
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import reinsert as R          # noqa: E402
import dte_compress as D      # noqa: E402
import linear_view as L       # noqa: E402  (slot lengths are LINEAR: a message can cross a wall)
import tr_shorten as S        # noqa: E402
import tr_damage as G          # noqa: E402
import rewrap_corpus as W     # noqa: E402  (shared width model + layout repair)

SEP = chr(0x5C) + 'n'          # the two-character break marker these TSVs use
PAGE = '{1E}'                  # page break: a byte in the body, a token in the TSV
PAGE_SEP = SEP + PAGE + SEP
PAGE_COST = 2                  # LEGACY, worst case only - do NOT price a page with this. The
                               # real charge is `break_cost()`: 1 B at a line start, 2 B mid-line.
                               # Three components used to disagree (1 here and in fragment_gate, 3 in
                               # dte_row_budget); charging 1 is what silently ate the final ! on 5 rows.
MAX_LINES = 5                  # per box: slot 6 (0x7D5..0x7EF) is the 邪帝ギール mask band
PAGE_LINES = 5                 # CAPACITY, not pagination - see FILL. (was 4: pacing only)
FILL = 3                       # where the JP PAUSES: 1190 of its 1203 non-final pages are 3 lines
PAGE_SEP = SEP + PAGE + SEP    # canonical join: the break sits at a line start, so it costs 1 B

_LEAD_INDENT = re.compile(r'^(?:\{1A\})+', re.IGNORECASE)
_STRUCT_TOK = re.compile(r'\{1A\}|\{1B\}|\{0D\}|\[1B\]|\[00\]', re.IGNORECASE)


def drawn_line(line):
    """Does this text line put a ROW on screen? The writer's rules, imported as behaviour.

    `reinsert.strip_line_leads` deletes a line-head `{1A}` run before the body is written (the JP
    printer's ideographic-space indent), and `enc_body` drops `{1A}`/`{1B}`/`{0D}` markup outright, so
    a line holding nothing but those tokens draws NO row - 0x5B33FA read `[2,3]` on the disc while its
    text said `[3,3]`, and the first version of the fill trusted the text.

    `[1B]` is the string-end BYTE, written literally: it costs nothing to look at and draws nothing by
    itself, so a line of only `[1B]` is not a row (42 records end that way) - but a line that keeps
    text after it IS a row (`[1B]But I cannot enter.`, 0xAA5822), which is why the token is REMOVED
    rather than used to truncate the line. Truncating was the first guess here and it made three
    records read one row short of the bytes.

    Same failure shape as `dte_gate` re-deriving `enc_body`: a rule stated instead of measured
    disagrees with the writer.
    """
    return bool(_STRUCT_TOK.sub('', line).strip())


def fill_pages(text, fill=FILL):
    """Re-cut a MULTI-PAGE record into pages of `fill` drawn lines, last page takes the rest.

    The engine does not reset the pen on `0x1E`; it stops drawing and waits, so a pause is only a
    page turn when the box is FULL. Measured on the JP image: 662 of its 675 multi-page records
    pause after 3 drawn lines (1190 of 1203 non-final pages), while the box holds 5 — capacity is
    not pagination, and conflating them is why this was invisible for months. 563 of our 675 paused
    somewhere else, so the `0x1E` landed mid-box and the engine printed it as a blank cell.

    This moves PAGE BREAKS ONLY. Words never cross a line, so a canon place name cannot be split
    (the `name_canon` ratchet the rewrap route broke), no line changes width (`box_budget` cannot
    move) and the word multiset is identical by construction. A record whose lines fit in ONE page
    loses its `{1E}`: with nothing to pause on, the box shows all of it.

    A one-page record is returned untouched - the JP does not page it either, and inventing a break
    would add a pause nobody asked for.
    """
    pages = text.split(PAGE)
    if len(pages) < 2:
        return text
    lead = text.startswith(SEP)          # a continuation record opens on a new drawn line
    lines = [l for p in pages for l in p.split(SEP) if drawn_line(l)]
    if not lines:
        return text
    groups = []
    while lines:
        g, lines = lines[:fill], lines[fill:]
        if lines:
            _carry_dangling(g, lines)
        groups.append(SEP.join(g))
    return (SEP if lead else '') + PAGE_SEP.join(groups)


_FUNC_END = re.compile(r"\b(the|a|an|of|to|is|are|was|and|or|but|in|on|at|for|with|from|by|my|your|his|her|"
                       r"their|our|its|that|this)\s*$", re.I)       # = corpus_qa T7 (dangling_end)
_SENT_END = re.compile(r'''[.!?~…]["')\]]*(\[1B\])?\s*$''')


def _carry_dangling(page, rest):
    """s58c: a page that ends on a function word ("locked him in the" | "underground cell") pauses mid-phrase.
    Move up to 3 trailing function words to the start of the next page, then re-flow the following lines so
    none exceeds the wrap width. Words only MOVE between lines (never cut), so the multiset is unchanged.
    Measured on the s58c build: 148 multi-page records paused on the/to/and/a/of/is/..."""
    last = page[-1]
    if not _FUNC_END.search(last) or _SENT_END.search(last):
        return
    words, moved = last.split(' '), []
    while words and len(moved) < 3 and _FUNC_END.search(' '.join(words)):
        moved.insert(0, words.pop())
    if not moved or (words and _FUNC_END.search(' '.join(words))):
        return                                   # could not clear it within 3 words: leave the page alone
    if words:
        page[-1] = ' '.join(words)
    elif len(page) > 1 and ' ' in page[-2]:      # the line was ONLY function words ("but"): it moves whole,
        head, tail = page[-2].rsplit(' ', 1)     # and the line above gives up its last word so the page still
        if _FUNC_END.search(tail) or _FUNC_END.search(head) and not _SENT_END.search(head):
            return                               # draws 3 lines (page_fill gate: the box pauses only when full)
        page[-2], page[-1] = head, tail
    else:
        return
    rest[0] = ' '.join(moved) + ' ' + rest[0]
    k = 0
    while k < len(rest):
        while W.width(rest[k]) > R.WRAP and ' ' in rest[k]:
            head, tail = rest[k].rsplit(' ', 1)
            rest[k] = head
            if k + 1 < len(rest):
                rest[k + 1] = tail + ' ' + rest[k + 1]
            else:
                rest.append(tail)
        k += 1




def break_seam(prev_page):
    """Bytes the writer spends on the `{1E}` that FOLLOWS this page (1 B at a line start, 2 B mid-line).

    `break_cost(text)` cannot answer this once the text has been split: the split consumed the token.
    A page that ends with a newline puts the break at a line start (1 B); an empty page means the
    previous byte was another break (1 B); otherwise the writer inserts the 0x0D separator (2 B).
    """
    return 1 if (not prev_page or prev_page.endswith(SEP)) else 2

def break_cost(page_text):
    """Bytes `enc_body` spends on the `{1E}` tokens in this page text.

    `0x1E` alone is one byte, but when the break is NOT already at a line start the writer inserts
    the JP separator `0x0D` in front of it (`0D 1E`) - the engine does not reset the pen on 0x1E, so
    a bare break draws the next page's first words past the box edge (0x2332B7 read `gs / and stop
    Gheel's / ambition.`). Charging 1 for those breaks made the fitter believe it had a byte it did
    not, and the writer's extra byte then ate the preserved end punctuation (end-punct bound grew
    853 -> 855). This must mirror `reinsert.enc_body` / `dte_compress.enc_body` exactly.
    """
    c = 0
    for m in re.finditer(re.escape(PAGE), page_text):
        before = page_text[:m.start()]
        # `2` only when the break is mid-line: after a newline OR after another page break the
        # writer spends just the 0x1E (see enc_body - the `{1E}{1E}` case).
        c += 2 if before and not before.endswith(SEP) and not before.endswith(PAGE) else 1
    return c


def tail_px(tail, tab):
    """Width the preserved end run adds to the line it lands on: each code is one glyph, and the
    advance table says what that glyph costs (measured: 3 px each, NOT the 6 the writer's comment used
    to claim - charging 6 flagged 1,859 rows as over-width and sent them into the damage cascade)."""
    return sum(R.line_width(R.GLYPH_CHARS.get(b, ' '), tab) for b in tail)


def paginate(text):
    """Give every page at most PAGE_LINES display lines, keeping page breaks that already exist."""
    out = []
    for page in text.split(PAGE):
        lines = [l for l in page.split(SEP) if l.strip()]
        for i in range(0, max(1, len(lines)), PAGE_LINES):
            out.append(SEP.join(lines[i:i + PAGE_LINES]))
    return PAGE.join(out)


def page_bad(page, tab, tail_px=0):
    """Display gates for one box: line count, empty page, 192 px. Count only real lines — a page
    ends immediately before the `0x1E`, so splitting on the break leaves a phantom empty tail.

    `tail_px` is the width of the END RUN the writer appends to this page's last line (PAR-1: the
    pristine punctuation glyphs, 0x1A = a 2-cell blank). It is charged here so the fitter sees the
    same box the engine will draw — without it, six rows sat at 187-189 px and the preserved cell
    pushed them to 193-195."""
    lines = page.split(SEP)
    while lines and not lines[-1].strip():
        lines.pop()                    # page-boundary residue only; an inner blank line IS drawn
    while lines and not lines[0].strip():
        lines.pop(0)
    if len(lines) > MAX_LINES or not lines:
        return True
    if any(W.width(l) > R.WRAP for l in lines):
        return True
    return bool(tail_px) and W.width(lines[-1]) + tail_px > R.WRAP


def encoder(table):
    """Thin wrapper so the fitter always measures with the canonical *safe* encoder.

    `encode_body_min` is `encode_body` plus the rule that a line never starts with a DTE code (the
    engine's line-start path draws such a byte as the marker glyph instead of expanding it). Measuring
    with it means a row is only shortened when the shortest line-start-safe encoding really does not
    fit - with plain `encode_body` the fitter sized rows to an encoding the game cannot render.
    """
    def comp(body):
        return D.encode_body_min(body, table)
    return comp


def rewrap(text, tab):
    """Re-break over-wide display lines at word boundaries. Pure formatting — no words are lost —
    so a line that is only too wide never costs content. (tr_shorten's cascade would word-trim it.)"""
    out = []
    for line in text.split(SEP):
        cur = ''
        for w in line.split(' '):
            cand = w if not cur else cur + ' ' + w
            if W.width(cand) <= R.WRAP:
                cur = cand
                continue
            if cur:
                out.append(cur)
                cur = ''
            while W.width(w) > R.WRAP:
                k = len(w)
                while k > 1 and W.width(w[:k]) > R.WRAP:
                    k -= 1
                out.append(w[:k])
                w = w[k:]
            cur = w
        if cur:
            out.append(cur)
    return [l for l in out if l.strip()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', required=True, help='offset, src_bytes, en (natural English)')
    ap.add_argument('--bin', required=True, help='Track 2 image: src_bytes is re-derived from it')
    ap.add_argument('--out-fit', required=True, help='fitted natural English TSV')
    ap.add_argument('--out-dict', required=True)
    ap.add_argument('--out-hex', required=True, help='compressed bodies (offset, src_bytes, hex)')
    ap.add_argument('--draft', default=None, help='draft to grade damage against (default --work)')
    ap.add_argument('--codes', type=int, default=96)   # shipped table = 96 codes ($A0-$FF)
    ap.add_argument('--fixed-dict', default=None,
                    help='use this DTE table instead of rebuilding the dictionary (keeps already-'
                         'fitted rows stable when the corpus grows)')
    ap.add_argument('--rounds', type=int, default=25)
    ap.add_argument('--reserve-tail', action='store_true',
                    help='OPT-IN, measured UNSAFE as a blanket rule: reserve the pristine '
                         'end-punctuation run in the slot budget. The corpus is fitted to the byte, so '
                         'this asks 3,120 rows for 1-4 more bytes and the rule cascade answers by cutting '
                         'words (4-15 B each: "impossible to" -> "impossible", "@M-doAll" -> "@M-doAl"). '
                         'Use it to LIST what a tail reservation would cost; do not ship its output.')
    ap.add_argument('--verify', action='store_true')
    ap.add_argument('--strict-damage', action='store_true',
                    help='fail (exit 2) when the fitter changed any row\'s text: a row that needed '
                         'shrinking is a FAILED row - the fix is a shorter English, never a machine '
                         'trim (policy of record, handoff session 10)')
    a = ap.parse_args()

    tab = R.advance_table()
    data = pathlib.Path(a.bin).read_bytes()
    ftab = pathlib.Path(a.fixed_dict).read_bytes() if a.fixed_dict else None

    rows, reserves, tails = [], [], []
    work_rows = D.read_rows(a.work)
    work_offs = sorted(r['off'] for r in work_rows)
    for r in work_rows:
        off, n_tsv, en = r['off'], r['n'], r['en']
        k = bisect.bisect_right(work_offs, off)
        nxt = work_offs[k] if k < len(work_offs) else None
        real, _term = R.slot_spec(data, off, nxt)
        if real is None:
            raise SystemExit(f'0x{off:06X}: no message at this offset in {a.bin} '
                             f'(neither a 0x1E record nor a 0x00-terminated marker-less string)')
        if real != n_tsv:
            print(f'  RECHECK 0x{off:06X}: src_bytes {n_tsv} -> {real} (from image)')
        if D.enc_body(en) != R.enc_body(en):
            raise SystemExit(f'0x{off:06X}: dte_compress.enc_body disagrees with reinsert.enc_body')
        bs = R.body_start(data, off)
        # PAR-1 evidence: the writer needs this many bytes for the pristine end run. Reserved only
        # on request, because the corpus is fitted to the byte and the cascade pays in words.
        tail = R.tail_glyphs(L.linear(data, bs, real)) if a.reserve_tail else b''
        # The pristine end run, measured for EVERY row: the page fill must not spend its bytes
        # (see the fill block). Only `reserves` is opt-in; this list is evidence, not budget.
        tails.append(R.tail_glyphs(L.linear(data, bs, real)))
        # END-MARK (s56): reserve the end run's width on the last line, as rewrap_corpus does, so the
        # fitter's own reflow never undoes it.
        W.set_row(off)        # SLOT-WIDTH-1: price this row's name slots at the rung rewrap chose
        rows.append([off, real, W.reflow_best(en, real, ftab, tail_px(tails[-1], tab))])
        reserves.append((len(tail), tail_px(tail, tab)))

    draft = {r[0]: r[2] for r in rows}
    if a.draft:
        for ln in pathlib.Path(a.draft).read_text(encoding='utf-8').splitlines()[1:]:
            f = ln.split('\t')
            if len(f) >= 3:
                draft[int(f[0], 0)] = D._normalize(f[2])
    ja = {}
    corpus = pathlib.Path('build/dialogue_msg.tsv')
    if corpus.exists():
        for i, ln in enumerate(corpus.read_text(encoding='utf-8').splitlines()):
            if i == 0 or not ln.strip():
                continue
            f = ln.split('\t')
            if len(f) > 3:
                ja[int(f[0], 0)] = f[3]

    def force(i):
        """Last resort: cut characters off the widest line of the worst page until the row passes."""
        guard = 0
        while viol(i) and guard < 600:
            text, n = rows[i][2], rows[i][1]
            pages = text.split(PAGE)
            sizes = page_sizes(text)
            k = max(range(len(pages)), key=lambda j: sizes[j] - (n - (sum(sizes) - sizes[j])))
            lines = [l for l in pages[k].split(SEP) if l.strip()] or ['']
            w = max(range(len(lines)), key=lambda j: W.width(lines[j]))
            lines[w] = lines[w][:-1].rstrip(' .,!?-')
            if not lines[w] and len(lines) > 1:
                lines.pop(w)
            pages[k] = SEP.join(lines)
            rows[i][2] = PAGE.join(pages)
            guard += 1

    fixed = ftab
    warned = []          # one-shot: report a regenerated table that is not the shipped size

    def make_table(bodies):
        """(table, entries). With --fixed-dict the shipped dictionary is used as-is: rebuilding it
        from a bigger corpus reshuffles which 88 pairs win, and 74 already-translated rows lost their
        fit when 70 new rows were added (shrunk 180 -> 250). The dictionary is a shipped asset; a
        change to it should be a decision, not a side effect of adding rows."""
        if fixed is not None:
            return fixed, [(D.CODE_LO + k, fixed[2 * k], fixed[2 * k + 1])
                           for k in range(len(fixed) // 2)]
        entries, _ = D.build_dictionary(bodies, n_codes=a.codes)
        table = D.dict_table(entries)
        if len(table) // 2 != 96 and not warned:
            warned.append(1)
            print(f'  WARNING: regenerated table is {len(table) // 2} codes, not 96 '
                  f'(shipped = 96, $A0-$FF)')
        return table, entries

    for rnd in range(a.rounds):
        bodies = [D.enc_body(r[2]) for r in rows]
        table, entries = make_table(bodies)
        comp = encoder(table)
        comp_len = lambda body: len(comp(body))   # noqa: E731

        def page_sizes(text):
            return [comp_len(D.enc_body(p)) for p in text.split(PAGE)]

        def viol(i):
            W.set_row(rows[i][0])
            text, n = rows[i][2], rows[i][1]
            pages = text.split(PAGE)
            rb, rpx = reserves[i]
            if pages and page_bad(pages[-1], tab, rpx):
                return True
            if any(page_bad(p, tab) for p in pages[:-1]):
                return True
            # The writer encodes the WHOLE body once; summing per-page encodings double-charges
            # the line-start rule at every page seam (measured: a row whose pages sum to 83 and
            # whose body really is 82 got its first word trimmed).
            return comp_len(D.enc_body(text)) + rb > n

        need = [i for i in range(len(rows)) if viol(i)]
        sz = sum(len(comp(b)) for b in bodies)
        print(f'round {rnd}: {len(entries)} codes, {sz} B compressed, '
              f'{len(need)} rows violate a gate (bytes / page lines / 192 px)')
        if not need:
            break
        changed = 0
        for i in need:
            off, n, text = rows[i]
            W.set_row(off)
            pages = text.split(PAGE)
            if any(len([l for l in p.split(SEP) if l.strip()]) > MAX_LINES for p in pages):
                # rewrap can turn one long line into two and push a 5-line page to 6; the repair
                # is a PAGE SPLIT, never a shorter word. W.reflow repacks and preserves words.
                rows[i][2] = W.reflow(text, tail_px(tails[i], tab))
                changed += 1
                continue
            sizes = page_sizes(text)
            seams = [break_seam(pages[j]) for j in range(len(pages) - 1)]
            row_changed = False
            for pi, page in enumerate(pages):
                rb = reserves[i][0] if pi == len(pages) - 1 else 0
                # exact page share: every OTHER page's encoded size plus every seam this page does
                # not own. `break_cost(page)` was always 0 here (the split had eaten the token), so
                # the seam was free and 30 (row,page) pairs fit only because of it.
                own = sum(seams[k] for k in (pi - 1, pi) if 0 <= k < len(seams))
                budget = (n - rb) - ((sum(sizes) - sizes[pi]) + (sum(seams) - own))
                new = page
                if page_bad(new, tab):
                    new = SEP.join(rewrap(new, tab))          # formatting only
                if page_bad(new, tab) or comp_len(D.enc_body(new)) > budget:
                    lines, used, lost = S.apply_rules(new, max(4, budget), tab, measure=comp_len)
                    cand = SEP.join(lines)
                    if cand != new:
                        new = cand
                if new != page:
                    pages[pi] = new
                    row_changed = True
            if row_changed:
                rows[i][2] = PAGE.join(pages)
                changed += 1
        if not changed:
            print('  no rule can shrink further: force-trimming the offending rows')
            for i in need:
                force(i)
            break

    bodies = [D.enc_body(r[2]) for r in rows]
    table, entries = make_table(bodies)
    comp = encoder(table)
    # PAGE FILL (session 34): the fit has converged and is byte-exact, so re-cutting pages is the LAST
    # edit. It must never give the fitter a reason to shrink a row - the word is the unit and a page
    # break is not - so affordability is MEASURED (encode the re-cut body against the slot), not
    # modelled, and a row that cannot pay for the break is left for the page_fill gate's ratchet.
    filled, blocked, glyph = 0, [], []
    for r, rv, tl in zip(rows, reserves, tails):
        cand = fill_pages(r[2])
        if cand == r[2]:
            continue
        old_len = len(comp(D.enc_body(r[2])))
        new_len = len(comp(D.enc_body(cand)))
        if new_len + rv[0] > r[1]:
            blocked.append(r[0])            # the break itself does not fit
            continue
        if tl and old_len + len(tl) <= r[1] and new_len + len(tl) > r[1]:
            glyph.append(r[0])              # the break would EAT the preserved end run
            continue
        r[2] = cand
        filled += 1
    print(f'page fill: {filled} record(s) re-cut to {FILL}-line pages'
          + (f'; over slot: {", ".join(f"0x{o:06X}" for o in blocked[:6])}' if blocked else '')
          + (f'; would cost the pristine end run: {", ".join(f"0x{o:06X}" for o in glyph[:6])}'
             if glyph else ''))
    bodies = [D.enc_body(r[2]) for r in rows]      # fill_pages moves page breaks only
    seqs = [comp(b) for b in bodies]
    over = [(r, len(s)) for r, s, rv in zip(rows, seqs, reserves) if len(s) + rv[0] > r[1]]

    raw = sum(len(b) for b in bodies)
    print(f'\nfinal: {len(rows)} rows, {len(entries)} codes, raw {raw} B -> '
          f'{sum(len(s) for s in seqs)} B ({sum(len(s) for s in seqs) / raw * 100:.1f}%)')
    bad_page = [hex(r[0]) for r in rows
                if W.set_row(r[0]) is None and any(page_bad(p, tab) for p in r[2].split(PAGE))]
    print(f'{len(over)} rows over slot' + ('' if not over else
          ', total overflow ' + str(sum(c - r[1] for r, c in over)) + ' B'))
    print(f'{sum(len(r[2].split(PAGE)) for r in rows)} boxes; '
          f'{len(bad_page)} rows still violate a page gate' + (f' {bad_page[:6]}' if bad_page else ''))

    # insertion-safety checks (Ziria's isCompressible rule, and the encoder the card must mirror)
    bad_entry = [e for e in entries if e[1] not in D.PAIRABLE or e[2] not in D.PAIRABLE]
    # 0x0D is a legitimate literal newline; a code may never cover or straddle any of these, which
    # pair_ok enforces — assert the *result* too, not just the rule.
    FORBID = (0x00, 0x1A, 0x1B)
    # A MARKER-LESS body (no 0x1E on the disc) owns its control bytes: 0x1B is its terminator, so it
    # must survive. Inside a MARKED body the 0x1E record carries the structure and 0x1A/0x1B stay out.
    def _forbid(off):
        return (0x00,) if data[off] != 0x1E else FORBID
    bad_body = [hex(r[0]) for r, b, s in zip(rows, bodies, seqs)
                if any(x in _forbid(r[0]) for x in s) or s.count(0x0D) != b.count(0x0D)
                or s.count(0x1E) != b.count(0x1E)]
    # The card decodes whatever bytes the writer puts in the image, so the invariant that matters is
    # decode(s) == b — NOT byte equality with the greedy encoder. `encode_body_min` deliberately
    # spends a byte to keep a DTE code out of a line start (1919 of 4012 rows), and `encode_body` is
    # the unconstrained form; comparing the two said "3876 disagreements" for a perfectly valid fit
    # and blocked the build. This check is strictly stronger: it proves the bytes decode back.
    drift = [hex(r[0]) for r, b, s in zip(rows, bodies, seqs) if D.expand(s, table) != b]
    print(f'dict entries that are plain ASCII pairs: {len(entries) - len(bad_entry)}/{len(entries)}'
          + (f'  BAD {bad_entry}' if bad_entry else ''))
    print(f'bodies holding a control/markup byte: {len(bad_body)}' + (f'  {bad_body[:6]}' if bad_body else ''))
    print(f'fitted bytes that do not decode back to the English: {len(drift)}' + (f'  {drift[:6]}' if drift else ''))
    if bad_entry or bad_body or drift:
        return 2

    pathlib.Path(a.out_dict).write_bytes(table)
    with open(a.out_fit, 'w', encoding='utf-8', newline='\n') as f:
        f.write('offset\tsrc_bytes\ten\n')
        for off, n, text in rows:
            f.write(f'0x{off:06X}\t{n}\t{text}\n')
    with open(a.out_hex, 'w', encoding='utf-8', newline='\n') as f:
        f.write('offset\tsrc_bytes\ten\n')
        for (off, n, _), s in zip(rows, seqs):
            f.write(f'0x{off:06X}\t{n}\t[{s.hex()}]\n')

    if a.verify:
        bad = sum(1 for b, s in zip(bodies, seqs) if D.expand(s, table) != b)
        print(f'round-trip: {"PASS" if bad == 0 else str(bad) + " FAIL"}')

    kinds = {}
    worst = []
    for off, n, text in rows:
        k, sc = G.grade(draft.get(off, ''), text, ja.get(off, ''))
        for x in k:
            kinds[x] = kinds.get(x, 0) + 1
        if k:
            worst.append((sc, off, k, draft.get(off, ''), text))
    print(f'damage vs draft: {len(worst)} rows flagged ' +
          (', '.join(f'{k} {v}' for k, v in sorted(kinds.items(), key=lambda kv: -kv[1]))
           if kinds else '(none)'))
    worst.sort(reverse=True)
    for sc, off, k, old, new in worst[:8]:
        print(f'  {sc:5.1f} 0x{off:06X} {"/".join(k)}\n        was: {old}\n        now: {new}')

    # A row that needed shrinking is a row that did not fit: the fix is a SHORTER English written by a
    # hand or a lane, never a machine shred ("Hey, you! If you buy ticket...Sometimes I'm not ."). Most
    # flagged rows are cosmetic - a rewrap that re-reads identically - so the report carries every row
    # whose text actually changed, and that list IS the fix queue. Written on every run: a stale list is
    # worse than none.
    #
    # `real` alone is blind, and measurably so (audit 2026-12-01): grade() fired on 0 of the 1,459 rows
    # that lost a word, so the queue and the STRICT-DAMAGE trigger were both empty while the log printed
    # the loss. `wordloss` is the exact metric: a multiset difference of word tokens across the whole
    # row (tr_damage.word_tokens), so a rewrap or re-pagination that moves words between lines never
    # fires. It is computed on every run already - it is the trigger, and it gets its own queue file.
    tried = pathlib.Path(a.out_fit).with_suffix('.damage.tsv')
    def layout_norm(t):
        """Layout-invariant text: break/page markers are whitespace, runs collapse."""
        # A line-head `{1A}` run is LAYOUT: `reinsert.strip_line_leads` deletes it at write time
        # (the JP printer's indent). Counting it as text made STRICT-DAMAGE fail on rows whose
        # only change was a zero-width indent - the fill's 8 short records, one level up.
        t = SEP.join(_LEAD_INDENT.sub('', ln) for ln in t.split(SEP))
        t = t.replace(SEP, ' ').replace(PAGE, ' ')
        return ' '.join(t.split())
    real = [w for w in worst if layout_norm(w[3]) != layout_norm(w[4])]
    wordloss = [(off, G.lost_words(draft.get(off, ''), text))
                for off, n, text in rows if G.lost_words(draft.get(off, ''), text)]
    # `fit_repair.py` reads THIS file and cannot read the `.wordloss` sidecar (measured 2026-12-01:
    # pointed at the sidecar it parsed 0 rows - it wants the score/offset/kinds/was/now shape). A row
    # that lost a word IS a row whose text changed, so it belongs in the same queue; otherwise the gate
    # names rows that no repair tool can see.
    fitted = {off: text for off, _n, text in rows}
    real_offs = {w[1] for w in real}
    queue = list(real) + [
        (40.0, off, ['lost-word'] + [f'-{t}' for t in sorted(set(got))], draft.get(off, ''), fitted[off])
        for off, got in sorted(wordloss) if off not in real_offs]
    queue.sort(key=lambda w: (w[0], w[1]))
    with open(tried, 'w', encoding='utf-8', newline='\n') as f:
        f.write('score\toffset\tkinds\twas\tnow\n')
        for sc, off, k, old, new in queue:
            f.write(f'{sc:.1f}\t0x{off:06X}\t{"/".join(k)}\t{old}\t{new}\n')
    print(f'rows whose text really changed: {len(real)} -> {tried.name}')
    if len(queue) != len(real):
        print(f'  the damage queue carries {len(queue)} rows '
              f'({len(queue) - len(real)} word-loss rows added) so fit_repair.py can see them')
    # The honest number, printed every run: how many rows lost at least one WORD, whether or not the
    # grader above considered it severe. A single dropped "the" is still text loss under the policy.
    wl_path = tried.with_suffix('.wordloss.tsv')
    with open(wl_path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('offset\tlost\n')
        for off, got in sorted(wordloss, key=lambda x: x[0]):
            f.write(f'0x{off:06X}\t{" ".join(sorted(set(got)))}\n')
    print(f'rows that LOST a word (tidy-normalised): {len(wordloss)} of {len(rows)}')
    for off, got in wordloss[:5]:
        print(f'  0x{off:06X} lost: {sorted(set(got))[:8]}')
    if a.strict_damage and (real or wordloss):
        # A row that needed shrinking is a FAILED row. Fail loudly WITH the offsets so the fix is a
        # shorter English (a hand or a lane), never a machine trim.
        print(f'STRICT-DAMAGE: {len(real)} rows were changed by the fitter; first 20: '
              + ', '.join(f'0x{w[1]:06X}' for w in real[:20]))
        print(f'STRICT-DAMAGE: {len(wordloss)} rows LOST at least one word; first 20: '
              + ', '.join(f'0x{off:06X}' for off, _ in wordloss[:20]))
        print(f'  the fix queue is {tried.name} - run build/tr/fit_repair.py on it')
        print(f'  word-loss queue: {wl_path.name}')
        return 2
    return 0 if not over and not bad_page else 1


if __name__ == '__main__':
    raise SystemExit(main())
