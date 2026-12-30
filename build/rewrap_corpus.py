"""REWRAP-1 — word-boundary reflow of the drawn text: <=192 px per line, <=5 lines per box.

Why this exists: the engine has no word wrap (B1). A `0x0D` is a drawn line and a `0x1E` opens a
new box, so the fit must *plan* the break points. The fitter already re-wraps at 192 px, but it
paginates at 4 lines and never merges an orphan last line (B6: 798 rows whose last line holds
<=2 cells, burning a whole 27-cell slot on one short word). Both waste the box's five usable
line slots (slot 6 is the 邪帝ギール mask band — see `build/tr/b2_band_diagnosis.md`).

What it does, in this order, per record:
  1. split into boxes at `{1E}` and into lines at `\\n`;
  2. collapse runs of spaces (the prose dbl_space rule) and strip each line;
  3. re-wrap every line at word boundaries to <=192 px — words are only MOVED, never cut;
  4. merge an orphan last line: onto the previous line when it fits, else pull the previous
     line's last word down so the last line holds more than two cells;
  5. pack the box's lines into pages of at most 5 (a page break is `\\n{1E}`; the newline after
     a page token is swallowed by `enc_body`, so a break costs exactly one byte).

The word multiset is preserved by construction (split on whitespace, rejoin with single spaces);
`--verify` proves it per row before anything is written. Page breaks are the only added tokens.

Used two ways:
  * `python build/rewrap_corpus.py --work build/tr/en_all_rec.tsv --write` — the build's stage 0f,
    so the prose gate and the fitter both see the repaired layout;
  * `import rewrap_corpus as W; W.reflow(text)` inside `dte_fit.py`, so a snapshot fit and a work
    fit produce identical output (idempotent).

A cell here is one 8-px tile column: 27 cells = 216 px, and the 192-px wrap is the stricter bound.
"""
import argparse
import math
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))

import reinsert as R          # noqa: E402

SEP = '\\n'        # the two-character break marker the TSVs use
PAGE = '{1E}'
WRAP = R.WRAP      # 192 px
MAX_LINES = 5      # per box; slot 6 is band-aliased
TABLE = ROOT / 'build/dte_table_rec.bin'   # the shipped 96-code table the fitter uses
_TAB = R.advance_table()


def cells(s):
    s = re.sub(r'@\[\d+\]', 'X', s)
    s = re.sub(r'\{[gG]?1[ABCDEF]\}', 'X', s)
    return len(s)


# NAME-WIDTH (s56): @M/@Q/@D/@S draw a party name of up to 6 letters (romaji_name_patch: the 6-letter
# field). They were priced as the two literal glyphs '@'+'M' (16 px), so every line holding a name could
# run 20-30 px past the wrap edge once "the maintainer" (38 px) was substituted - the maintainer's s56 report, "line break
# issues especially after names". Priced at the widest 6-letter name the font can draw (6 x 'M').
NAME_PX = 6 * 8

# SLOT-WIDTH-1 (s59): `@[10]`..`@[17]` substitute a 15-letter slot (`$353E + 16n`, table `$7658`) that holds
# an enemy, item, spell or party name in most rows ("@[11] appeared!", "got @[11]") and a number in a few
# ("@[12] damage", "@[10] gold."). They were priced at 9 px, so a line holding an enemy name ran up to
# ~80 px past the edge and the engine carried the rest of the word onto a new line ("took 10 dama/ge",
# the maintainer's state4, tr/s59_lv3/state4_frame.png). A slot followed by a unit word is priced as a 5-digit
# number; every other slot at the widest name any table can put there (measured from the tables below).
_UNIT = re.compile(r"[\s>]*(?:\[[0-9A-Fa-f]{2}\])*\s*(gold|g|points?|pts|damage|times?|hp|mp|exp|ex|years?|"
                   r"days?|steps?|coins?|pieces?|levels?|lv|more|%)\b|\)", re.I)   # `(@[12])` = a count


def _widest_name():
    import csv
    best = NAME_PX
    srcs = ((ROOT / 'build/tr/enemy_names.tsv', 1), (ROOT / 'build/tr/spell_names.tsv', 2))
    for path, col in srcs:
        try:
            for ln in path.read_text(encoding='utf-8').splitlines():
                f = ln.split('\t')
                if ln.startswith('#') or len(f) <= col or f[0] in ('jp', 'id'):
                    continue
                best = max(best, sum(_TAB[max(0, min(95, ord(c) - 0x20))] for c in f[col].strip()))
        except FileNotFoundError:
            pass
    try:
        import item_names_patch as I
        for v in I.NAMES.values():
            v = v if isinstance(v, str) else v[0]
            best = max(best, sum(_TAB[max(0, min(95, ord(c) - 0x20))] for c in v.strip()))
    except Exception:
        pass
    return best


SLOT_NAME_PX = _widest_name()
SLOT_NUM_PX = 5 * _TAB[ord('0') - 0x20]


# the other way round: "HP became @[11].", "Speed is now @[11]." (level-up messages, s84)
_NUMBER_VERB = re.compile(r'(?:became|is now) $')


def slot_px(rest, before=''):
    """Width of one `@[1x]` slot, given the text around it on the line."""
    return SLOT_NUM_PX if _UNIT.match(rest) or _NUMBER_VERB.search(before) else SLOT_NAME_PX


# DIGIT-PX-1 (s62): a digit byte 0x10..0x19 is NOT a 12 px SJIS cell. The engine's drawer (`$746B`)
# builds SJIS `$82 $4F+code` for it and `disc_glyph.asm .fw_digit` maps that onto ASCII '0'..'9', whose
# advance is the same spleen width the ASCII path uses (`_TAB[0x10+code]` = 8 px, '1' = 7). Measured on
# the DESC-NAME-1 render: '2' and '5' in "25 HP." and '2','6','4' in "264 G" each advance 8 px
# (`build/tr/s62_digit_px/measure_digit.txt`). Pricing them at 12 px made rows with numbers wrap early.
def raw_px(raw):
    """Drawn width in px of a raw `[NN]` byte run (text form of `enc_body`'s passthrough)."""
    if raw and all(0x10 <= b <= 0x19 for b in raw):
        return sum(_TAB[b] for b in raw)
    return 12 * ((len(raw) + 1) // 2)


def px_of(s):
    """Drawn width in px, the one model the fitter, the reflow and the gate all use.

    Text form: `{1A}`/`{1B}` are markup the encoder DROPS (0 px); `[hex]` is a raw glyph
    (12 px per 2 bytes, as reinsert.line_width charges it); `@[NN]` is one substituted runtime
    glyph (<=9 px); ASCII costs its advance-table width.
    Body form (from `box_budget.canonical_from_hex`): `{g1A}`..`{g1F}` are DRAWN 1-cell
    punctuation glyphs (3 px, measured) — a body's preserved end run really does cost width.
    """
    out = 0
    i = 0
    while i < len(s):
        if s[i] == '@' and i + 1 < len(s) and s[i + 1] in 'MQDS':
            out += NAME_PX              # a party name the player types: priced at its widest
            i += 2
            continue
        if s.startswith('@[', i):
            j = s.find(']', i + 2)
            if j > i:
                h = s[i + 2:j].lower()
                if len(h) == 8 and h.startswith('819782'):
                    out += NAME_PX          # body form of @M/@Q/@D/@S (box_budget.canonical_from_hex)
                else:
                    out += slot_px(s[j + 1:], s[max(0, i - 8):i])
                i = j + 1
                continue
        if s[i] == '{':
            j = s.find('}', i)
            if j > i:
                tok = s[i + 1:j].upper()
                if tok.startswith('G1') and tok[1:] in ('1A', '1B', '1C', '1D', '1E', '1F'):
                    out += 3
                    i = j + 1
                    continue
                if tok in ('1A', '1B'):
                    i = j + 1          # dropped by enc_body: zero width
                    continue
                if tok == '1E':
                    i = j + 1          # page break: the box boundary
                    continue
                if tok in ('1C', '1D', '1F'):
                    out += 3
                    i = j + 1
                    continue
        if s[i] == '[':
            j = s.find(']', i)
            if j > i:
                h = s[i + 1:j].replace(' ', '')
                try:
                    raw = bytes.fromhex(h)
                except ValueError:
                    raw = b''
                if raw and len(h) % 2 == 0:
                    out += raw_px(raw)
                    i = j + 1
                    continue
        out += _TAB[max(0, min(95, ord(s[i]) - 0x20))]
        i += 1
    return out


def tiles(px):
    return int(math.ceil(px / 8.0))


def width(s):
    return px_of(s)


def wrap_words(text):
    """Greedy word wrap at WRAP (188 px since s56). A single word longer than a line is cut only as a last resort."""
    out, cur = [], ''
    for w in text.split():
        cand = w if not cur else cur + ' ' + w
        if width(cand) <= WRAP:
            cur = cand
            continue
        if cur:
            out.append(cur)
            cur = ''
        while width(w) > WRAP:
            k = len(w)
            while k > 1 and width(w[:k]) > WRAP:
                k -= 1
            out.append(w[:k])
            w = w[k:]
        cur = w
    if cur:
        out.append(cur)
    return [l for l in out if l.strip()]


def carry_forward(lines, last_limit=None):
    """Fix over-wide lines inside ONE box by carrying their last words into the next line.

    WRAP-EDGE-1 (s56): splitting an over-wide line on its own left orphans ("Only Great Priest can /
    raise, / guide as friend..."). Instead the overflow word moves to the start of the following line
    of the same box, which may then overflow in turn and pass its own last word on - a cascade that
    ends at the box's last line, which is word-wrapped into extra lines only if it still overflows.
    A pure-markup line is structural and never receives a word. Words are only moved, never cut.

    `last_limit` (END-MARK, s56) is the budget of the box's LAST line when it is the message's last
    line: the writer appends the pristine end run there (1-2 glyphs, 3 px each), so it gets
    WRAP - tail px. Its overflow word moves down onto a new last line.
    """
    lines = list(lines)
    last = WRAP if last_limit is None else last_limit
    opened = False
    i = 0
    while i < len(lines):
        lim = last if i == len(lines) - 1 else WRAP
        if width(lines[i]) <= lim:
            i += 1
            continue
        head, sep, w = lines[i].rstrip().rpartition(' ')
        if sep and head.strip() and i + 1 < len(lines) and _wordy(lines[i + 1]):
            lines[i] = head
            lines[i + 1] = w + ' ' + lines[i + 1].lstrip()
            continue                     # re-test line i (it may hold two overflow words)
        if sep and head.strip() and width(lines[i]) <= WRAP:
            lines[i] = head              # only the end run overflows: open a new last line
            lines.append(w)
            opened = True
            continue
        lines[i:i + 1] = wrap_words(lines[i])
        i += 1
    if opened and len(lines) > 1:
        # balance the two lines the end run split ("Will the light never / return?" ->
        # "Will the light / never return?"): pull words down while the gap shrinks and both fit
        while True:
            head, sep, w = lines[-2].rstrip().rpartition(' ')
            if not sep or not head.strip():
                break
            cand = w + ' ' + lines[-1]
            if width(cand) > last or abs(width(head) - width(cand)) >= abs(width(lines[-2]) - width(lines[-1])):
                break
            lines[-2], lines[-1] = head, cand
    return lines


def _wordy(line):
    """Does the line hold a real word? A pure-markup line ({1A}, [1B], ...) is structural."""
    bare = re.sub(r'\{[^}]*\}|\[[^\]]*\]', ' ', line)
    return bool(re.search(r'[A-Za-z0-9]', bare))


def merge_orphan(lines, last_limit=None):
    """No last line may hold <=2 cells: merge it up, else pull the previous line's last word down.
    The merged/new last line must fit `last_limit` (WRAP minus the end run, END-MARK s56)."""
    last = WRAP if last_limit is None else last_limit
    guard = 0
    while (len(lines) > 1 and _wordy(lines[-1].strip()) and cells(lines[-1].strip()) <= 2
           and guard < 8):
        guard += 1
        cand = lines[-2].rstrip() + ' ' + lines[-1].strip()
        if width(cand) <= last:
            lines[-2] = cand
            lines.pop()
            continue
        prev = lines[-2].rsplit(' ', 1)
        if len(prev) < 2:
            break
        cand = prev[1] + ' ' + lines[-1].strip()
        if width(cand) > last:
            break
        lines[-2] = prev[0]
        lines[-1] = cand
        if cells(lines[-1].strip()) > 2:
            break
    return lines


def _collapse(text):
    """Collapse runs of spaces, strip lines, drop blank lines — but keep ONE leading break.

    A leading `\\n` is structural: it is what makes a continuation record start a new drawn line
    instead of appending to the previous record's last line. Interior blank lines burn a slot and
    are dropped. A doubled escape (`\\\\n`) is a broken break marker that would draw a backslash and
    an `n`; it is normalised to the marker it was meant to be.
    """
    text = text.replace('\\\\n', '\\n')
    text = re.sub(r'[ ]{2,}', ' ', text)
    parts = text.split(SEP)
    lead = 1 if parts and not parts[0].strip() else 0
    body = [p.strip() for p in parts if p.strip()]
    return SEP.join([''] * lead + body)


def gate_ok(text, tail=0):
    """Does this layout already satisfy the box budget (and carry no orphan last line)?
    `tail` = px of the end run the writer appends to the message's last line (END-MARK, s56)."""
    boxes = [b for b in text.replace(PAGE, '\x1e').split('\x1e')]
    for box in boxes:
        lines = [l for l in box.split(SEP) if l.strip()]
        if len(lines) > MAX_LINES:
            return False
        if any(width(l) > WRAP for l in lines):
            return False
    drawn = [l for b in boxes for l in b.split(SEP) if l.strip()]
    if len(drawn) > 1 and _wordy(drawn[-1].strip()) and cells(drawn[-1].strip()) <= 2:
        return False
    if tail and drawn and width(drawn[-1]) + tail > WRAP:
        return False
    return True


def reflow(text, tail=0):
    """Minimal-edit: keep every break that already works, fix only what the box cannot draw.

    A layout that already satisfies the budget is returned BYTE-IDENTICAL (apart from space
    collapsing): its breaks were chosen by the fitter against the DTE encoder, and moving a
    break can cost an extra byte. Only violations are repaired — a line wider than 192 px is
    split at a word boundary, an orphan last line (<=2 cells) is merged, and a box with more
    than 5 lines is packed into pages of 5.
    """
    text = _collapse(text)
    if gate_ok(text, tail):
        return text
    pages = []
    boxes = text.replace(PAGE, '\x1e').split('\x1e')
    for bi, box in enumerate(boxes):
        last = WRAP - tail if bi == len(boxes) - 1 else WRAP
        lines = carry_forward([seg for seg in box.split(SEP) if seg.strip()], last)
        lines = merge_orphan(lines, last)
        if not lines:
            continue
        # Balanced pages (WRAP-EDGE-1, s56): 6 lines go 3+3, not 5+1 - a 5+1 cut put "raise," alone on a
        # page of its own. Same page count as before, so the {1E} byte cost is unchanged.
        n_pages = -(-len(lines) // MAX_LINES)
        size = -(-len(lines) // n_pages)
        for i in range(0, len(lines), size):
            pages.append(lines[i:i + size])
    # Canonical page join: `\n{1E}\n` — the fitter splits on PAGE_SEP, and `enc_body` swallows the
    # newline after the token, so a break costs 0x0D 0x1E = 2 B mid-line and 0x1E = 1 B at a line
# start - price it with dte_fit.break_cost(), never with a constant.
    return PAGE.join(SEP.join(p) for p in pages)


def words(text):
    """The drawn word multiset: whitespace tokens, line and page tokens excluded."""
    text = text.replace('\\\\n', '\\n')    # same doubled-escape normalisation as _collapse
    return sorted(t for t in text.replace(PAGE, ' ').replace(SEP, ' ').split() if t)


def reflow_row(en, tail=0):
    """Apply `reflow` to a fixpoint (an orphan merge can move the next break once)."""
    new = reflow(en, tail)
    for _ in range(3):
        again = reflow(new, tail)
        if again == new:
            break
        new = again
    if words(new) != words(en):
        raise SystemExit('REWRAP would change the word multiset of a row - refusing to write')
    return new


def encoded_len(text, table):
    import dte_compress as D
    return len(D.encode_body_min(D.enc_body(text), table))


def _shift(lines, i, forward):
    """Move one word across boundary i (forward: line i -> i+1). Return new lines or None."""
    a, b = lines[i], lines[i + 1]
    if forward:
        head, sep, w = a.rpartition(' ')
        if not sep or not head.strip():
            return None
        cand_a, cand_b = head, w + ' ' + b
    else:
        w, sep, tail = b.partition(' ')
        if not sep or not tail.strip():
            return None
        cand_a, cand_b = a + ' ' + w, tail
    if width(cand_a) > WRAP or width(cand_b) > WRAP:
        return None
    out = list(lines)
    out[i], out[i + 1] = cand_a, cand_b
    return out


def _merge(lines, i):
    """Join lines i and i+1 into one (removes a 0x0D = one byte) if it still fits."""
    cand = lines[i].rstrip() + ' ' + lines[i + 1].lstrip()
    if width(cand) > WRAP:
        return None
    out = list(lines)
    out[i:i + 2] = [cand]
    return out


def reflow_best(text, budget=None, table=None, tail=0):
    """Reflow, then choose among word-preserving break shifts the one that costs fewest bytes.

    The DTE encoder is context-sensitive across a line break (a break destroys a possible pair),
    so two layouts with the same words can differ by a byte or two. When a row is over its fixed
    slot, shifting one word across a boundary is the meaning-preserving repair - never cutting
    the text. Returns the smallest layout found; `budget` (src_bytes) is only the stop target.
    """
    new = reflow_row(text, tail)
    if budget is None or table is None or encoded_len(new, table) <= budget:
        return new
    pages = [[l for l in p.split(SEP) if l.strip()] for p in new.replace(PAGE, '\x1e').split('\x1e')]
    cur = encoded_len(new, table)
    for _ in range(6):
        improved = False
        for pi, lines in enumerate(pages):
            for i in range(len(lines) - 1):
                cands = []
                m = _merge(lines, i)
                if m:
                    cands.append(m)
                for fwd in (True, False):
                    s = _shift(lines, i, fwd)
                    if s:
                        cands.append(s)
                for cand in cands:
                    if tail and pi == len(pages) - 1 and width(cand[-1]) + tail > WRAP:
                        continue         # the end run would push the last line past the wrap
                    trial_pages = list(pages)
                    trial_pages[pi] = cand
                    trial = PAGE.join(SEP.join(p) for p in trial_pages)
                    n = encoded_len(trial, table)
                    if n < cur:
                        pages, cur, improved = trial_pages, n, True
        if not improved or cur <= budget:
            break
    return PAGE.join(SEP.join(p) for p in pages)


SRC_IMAGE = ROOT / 'build/t2_vwf.bin'     # the image dte_fit sizes slots from (rec_assemble.sh SRC)


def tail_px_map(offsets):
    """{OFFSET: px} of the pristine END RUN the writer appends to each row's last line (END-MARK, s56).

    `reinsert.tail_glyphs` of the row's pristine body, priced like `dte_fit.tail_px` (3 px a glyph). The
    engine draws those glyphs, so a 186-px last line plus a 3-px mark reaches 189 and auto-wraps. Same
    image and same next-offset rule as the fitter, so both agree on the run. No image -> no reserve.
    """
    if not SRC_IMAGE.exists():
        return {}
    import bisect
    import linear_view as L
    data = SRC_IMAGE.read_bytes()
    keys = {}
    for o in offsets:
        try:
            keys[int(o, 16)] = o.upper()
        except ValueError:
            pass
    order = sorted(keys)
    out = {}
    for off in order:
        k = bisect.bisect_right(order, off)
        real, _t = R.slot_spec(data, off, order[k] if k < len(order) else None)
        if not real:
            continue
        tail = R.tail_glyphs(L.linear(data, R.body_start(data, off), real))
        if tail:
            out[keys[off]] = sum(R.line_width(R.GLYPH_CHARS.get(b, ' '), _TAB) for b in tail)
    return out


# SLOT-WIDTH-1 ladder (s59): a break moved for a wide slot can cost a byte (0x0D never pairs), and a
# 14-byte battle line has none to spare - priced at the widest name, 534 rows lost a word in the fitter.
# Least cutting wins: try the worst-case price, then a typical-name price, then the row as it was, and keep
# the first layout that still encodes inside its slot. Rows that fall back are listed (SLOT_FALLBACK) so a
# wording pass can give them room; on screen they only wrap when the slot holds an unusually long name.
SLOT_LADDER = (None, 64)
SLOT_FALLBACK = ROOT / 'build/tr/slot_width_fallback.tsv'
_fallback_rows = []
_WORST = SLOT_NAME_PX
LEGACY_PX = 9                       # 'kept': the row keeps the layout it was fitted with (pre-s59 price)


def _load_row_px():
    out = {}
    try:
        for ln in SLOT_FALLBACK.read_text(encoding='utf-8').splitlines()[1:]:
            o, w = ln.split('\t')[:2]
            out[int(o, 16)] = LEGACY_PX if w == 'kept' else int(w.split()[0])
    except (FileNotFoundError, ValueError):
        pass
    return out


ROW_PX = _load_row_px()


def set_row(off):
    """Price `@[1x]` name slots for this row (int or hex-string offset): the ladder rung the reflow
    stage chose for it (build/tr/slot_width_fallback.tsv), else the worst case. The fitter and the gates
    call this before measuring a row so they agree with the layout the reflow wrote."""
    global SLOT_NAME_PX
    if isinstance(off, str):
        off = int(off, 16)
    SLOT_NAME_PX = ROW_PX.get(off, _WORST)


def reflow_ladder(old, budget, table, tail, off=''):
    global SLOT_NAME_PX
    keep = _WORST
    try:
        for px in SLOT_LADDER:
            SLOT_NAME_PX = keep if px is None else px
            new = reflow_best(old, budget, table, tail)
            if table is None or encoded_len(new, table) <= budget or encoded_len(old, table) > budget:
                if px is not None:
                    _fallback_rows.append((off, f'{px} px'))
                    ROW_PX[int(off, 16)] = px
                return new
        _fallback_rows.append((off, 'kept'))
        ROW_PX[int(off, 16)] = LEGACY_PX
        return old
    finally:
        SLOT_NAME_PX = keep


def rewrite_work(path, write=False, quiet=False):
    p = pathlib.Path(path)
    raw = p.read_text(encoding='utf-8', errors='replace').splitlines()
    table = TABLE.read_bytes() if TABLE.exists() else None
    tails = tail_px_map([ln.split('\t')[0] for ln in raw[1:] if ln.strip()])
    out, changed, empty = [], 0, 0
    ROW_PX.clear()
    _fallback_rows.clear()
    for i, ln in enumerate(raw):
        f = ln.split('\t')
        if i == 0 or len(f) < 3 or not f[1].isdigit():
            out.append(ln)
            continue
        old = '\t'.join(f[2:])
        new = reflow_ladder(old, int(f[1]), table, tails.get(f[0].upper(), 0), f[0])
        if new != old:
            changed += 1
        if not new.strip():
            empty += 1
        out.append(f'{f[0]}\t{f[1]}\t{new}')
    if write:
        SLOT_FALLBACK.write_text('offset\tladder\n' + ''.join(f'{o}\t{w}\n' for o, w in _fallback_rows),
                                 encoding='utf-8', newline='\n')
    if write and changed:
        tmp = p.with_suffix(p.suffix + '.tmp')
        tmp.write_text('\n'.join(out) + '\n', encoding='utf-8', newline='\n')
        os.replace(tmp, p)
    if not quiet:
        print(f'{p.name}: {len(out) - 1:,} rows, {changed:,} reflowed, {empty} empty'
              + ('  (written)' if write and changed else ''))
    return changed


def repair_joins(work_path, pairs_path, slots_path, write=False, quiet=False):
    """Make every continuation join fit: A's last drawn line + B's first line <= 192 px.

    The engine draws a continuation record's text on the SAME line as the previous record's last
    line (B1: `0x135B00` + `0x135B22` = 269 px, split at `the peo|ple`). If the join is too wide the
    meaning-preserving repair is a line break at the START of the continuation — never a cut inside
    a word. Costs one byte, and only on joins that overflow.
    """
    work = pathlib.Path(work_path)
    table = TABLE.read_bytes() if TABLE.exists() else None
    slots = {}
    for ln in pathlib.Path(slots_path).read_text(encoding='utf-8', errors='replace').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) >= 14:
            slots[f[0].strip().upper()] = f[13]
    pairs = []
    for ln in pathlib.Path(pairs_path).read_text(encoding='utf-8', errors='replace').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) >= 6 and f[5].strip() == 'work-row':
            pairs.append((f[0].strip().upper(), f[3].strip().upper()))
    rows = {}
    order = []
    raw = work.read_text(encoding='utf-8', errors='replace').splitlines()
    for i, ln in enumerate(raw):
        f = ln.split('\t')
        if i == 0 or len(f) < 3 or not f[1].isdigit():
            continue
        rows[f[0].strip().upper()] = [f[0], f[1], '\t'.join(f[2:])]
        order.append(f[0].strip().upper())
    fixed = 0
    for frag_off, pair_off in pairs:
        a = slots.get(frag_off)
        base = int(pair_off, 0)
        r = None
        for k in (0, 1, 2):
            r = rows.get('0X%06X' % (base + k))
            if r:
                break
        if not a or not r:
            continue
        b = r[2]
        if join_px(a, b) <= WRAP:
            continue
        cand = b if b.startswith(SEP) else SEP + b
        ok = (words(cand) == words(b) and gate_ok(cand)
              and (table is None or encoded_len(cand, table) <= int(r[1])))
        if not ok:
            # second choice: move words off B's first line instead of leading off with a break
            lines = [l for l in b.split(SEP)]
            head = lines[0]
            limit = WRAP - width(_last_line(a))
            moved = []
            while head and width(head) > limit:
                parts = head.rsplit(' ', 1)
                if len(parts) < 2:
                    break
                head, w = parts
                moved.insert(0, w)
            cand = SEP.join([head] + moved + lines[1:]) if moved else b
            ok = (moved and words(cand) == words(b) and gate_ok(cand)
                  and (table is None or encoded_len(cand, table) <= int(r[1])))
        if not ok:
            continue
        if cand != b:
            r[2] = cand
            fixed += 1
    if write and fixed:
        out = [raw[0]] if raw else ['offset\tsrc_bytes\ten']
        for k in order:
            r = rows[k]
            out.append(f'{r[0]}\t{r[1]}\t{r[2]}')
        tmp = work.with_suffix(work.suffix + '.tmp')
        tmp.write_text('\n'.join(out) + '\n', encoding='utf-8', newline='\n')
        os.replace(tmp, work)
    if not quiet:
        print(f'{work.name}: {fixed} continuation join(s) repaired'
              + ('  (written)' if write and fixed else ''))
    return fixed


def _last_line(en):
    lines = _lines_any(en)
    return lines[-1] if lines else ''


def _lines_any(en):
    return [l for l in en.replace(PAGE, '\n').replace(SEP, '\n').split('\n') if l.strip()]


def join_px(a, b):
    if b.startswith(SEP) or a.endswith(SEP):      # a break on either side of the cut: B starts a new line
        return 0
    la, lb = _lines_any(a), _lines_any(b)
    if not la or not lb:
        return 0
    return width(la[-1] + lb[0])


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--work', action='append', required=True,
                    help='corpus TSV(s) with offset, src_bytes, en (repeatable)')
    ap.add_argument('--write', action='store_true', help='rewrite in place (atomic)')
    ap.add_argument('--quiet', action='store_true')
    ap.add_argument('--joins', action='store_true', help='also repair continuation joins (fragment pairs)')
    ap.add_argument('--pairs', default='build/tr/fragment_pairs.tsv')
    ap.add_argument('--slots', default='build/tr/outside_class_slots.tsv')
    a = ap.parse_args()
    total = 0
    for w in a.work:
        total += rewrite_work(w, a.write, a.quiet)
        if a.joins:
            repair_joins(w, a.pairs, a.slots, a.write, a.quiet)
    if not a.quiet:
        print(f'{"rewrote" if a.write else "would rewrite"} {total:,} row(s)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
