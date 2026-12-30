"""Connect the rewritten script (tr/rewrite/final_en.tsv) to the disc's text chain.

The chain ships what `build/tr/draft*.tsv` says (rec_assemble.sh step 0). This tool turns final_en.tsv into ONE
such draft, named so that it wins over every older one, plus the relocation manifest for the lines that do not
fit their slot. Both outputs are GENERATED: edit final_en.tsv, then run --write.

  tr/draft_manual_zzzzzzzzzzzzzzzzzzzzzzzzzz_final_en.tsv   offset, src_bytes, en (one row per copy on the disc)
  tr/rewrite/reloc.tsv                                      whole messages moved to card-RAM banks $6A+

Which spots: every registry instance (tr/rewrite/instances.tsv) that is message text. Item, spell and enemy
tables, voice subtitles and tile labels have their own writers. A `page` instance is inside its record's row.
A spot whose start lies inside another row's slot is written by that row (HOSTED); START_FIX and HOSTED hold the
few whose registered start is not the start of the slot. Nothing outside a slot is ever written: the slot comes
from the pristine image (reinsert.slot_spec), and a spot in tr/nontext_records.tsv is refused.

A message moves when any part of it does not fit in place; its rows then keep the older English in the body,
which the stub overwrites. A line that neither fits nor can move is an error, never a trim.

  python build/final_en_draft.py            # report
  python build/final_en_draft.py --write    # write both files
  python build/final_en_draft.py --gate     # FAIL if either file is not what final_en.tsv gives now
"""
from __future__ import annotations
import argparse
import bisect
import csv
import functools
import pathlib
import re
import sys
from collections import Counter, defaultdict

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'build'), str(ROOT / 'build/tr'), str(ROOT / 'build/tr/s61_desc')]
import ascii_lane_gate as AL  # noqa: E402
import battle_box             # noqa: E402
import desc_names             # noqa: E402
import dte_compress as D      # noqa: E402
import dte_fit as F           # noqa: E402
import label_ascii_apply as LA  # noqa: E402
import linear_view as L       # noqa: E402
import page_fill_gate as PF    # noqa: E402
import page_fit as P          # noqa: E402
import ragged_scan as G       # noqa: E402
import reinsert as R          # noqa: E402
import reloc_select as RS     # noqa: E402
import reloc_text as T        # noqa: E402
import rewrap_corpus as W     # noqa: E402
import rewrite_fit as FIT     # noqa: E402

TR, RW = ROOT / 'build/tr', ROOT / 'build/tr/rewrite'
SPLIT = RW / 'split_lines.tsv'          # a sentence cut in two by a sector edge: each half written for the other
NAME = 'draft_manual_zzzzzzzzzzzzzzzzzzzzzzzzzz_final_en.tsv'
DRAFT = TR / NAME
SRC = ROOT / 'build/t2_vwf.bin'
SEP, PAGE = W.SEP, W.PAGE
TITLED = {int(o, 16) for o in desc_names.FULL}       # item descriptions: the full name alone on line 1 (the maintainer)
OWN_WRITER = {'item-name', 'spell-name', 'enemy-name', 'voice-subtitle'}

# registered start -> (real start, text to put in front): the two spell descriptions the old scan never had;
# their 22 siblings start on the `81 71` bracket, which we write as `<`.
# The voice cast was registered (and shipped) 8 B early: script operands E0 B0 73 B3 5F B6 66 B9 read as kana.
START_FIX = {0x131A45: (0x131A43, '<'), 0x131F9A: (0x131F98, '<'), 0xC00823: (0xC0082B, ''),
             # the script's own pointer ($B28E, next in a run of them) starts this line 4 B later (vm_operand gate)
             0x8D84EA: (0x8D84EE, '')}
# registered start -> the row that writes it: the credits' names after their indent, and a sentence inside a
# longer slot. `None` = the host's own text already carries it.
HOSTED = {0xC00D3E: 0xC00D3B, 0xC00E67: 0xC00E5D, 0xC00E91: 0xC00E87, 0xC00EBB: 0xC00EB1, 0x47747E: None,
          # registered 1-20 B early on script operands (E0 B0 nn nn read as kana); the right starts are rows of their own
          0x12D11D: None, 0x135942: None, 0x1375F5: None, 0x2A208B: None}


def set_limit(off):
    """Every layout helper reads its own WRAP: give them this row's box width."""
    battle = off in battle_box.rows()
    W.WRAP = R.WRAP = FIT.WRAP = battle_box.PX if battle else FIELD_PX
    if battle:
        W.SLOT_NAME_PX = W._WORST                              # never the 9 px price of slot_width_fallback's 'kept' rows


FIELD_PX = W.WRAP


def rd(p):
    with open(p, encoding='utf-8', newline='') as fh:
        return list(csv.DictReader(fh, delimiter='\t', quoting=csv.QUOTE_NONE))


def ends_sentence(s):
    return s.rstrip('"\')').endswith(('.', '!', '?'))


def shape(data, off, slot):
    """(most lines a page may draw, must every page but the last be full) - from the original's own pages.

    The box shows 3 lines and is not cleared at a page pause, so the original fills a page before pausing
    (page_lines and page_fill gates). A message whose original is one long page (narration) keeps the old 5-line limit."""
    jl = [len(PF.lines_of(p)) for p in PF.pages_of(L.linear(data, off, slot))]
    return (3 if max(jl) <= 3 or len(jl) > 1 else W.MAX_LINES), len(jl) > 1


# an item's name over its text (weapons in shops and chests): two to four capitalised words and no full stop
HEADING = re.compile(r"[A-Z][\w'-]*(?: (?:of |the )?[A-Z][\w'-]*){1,3}\\n(?=(?:A|An|The|Equip|Equipped|Equipping|When|Medicinal|Used|Attack)\b)")


@functools.lru_cache(maxsize=None)
def titles():
    names = {u['unit_id'] for u in rd(RW / 'units.tsv') if u['class'] == 'item-name'}
    return {v[1] for v in desc_names.FULL.values()} | {r['en'] for r in rd(RW / 'final_en.tsv') if r['unit_id'] in names}


def threes(en, tail):
    """The words cut into full 3-line pages, breaking at sentence and clause ends where that costs little."""
    words = en.replace(PAGE, ' ').replace(SEP, ' ').split()
    n = len(words)

    @functools.lru_cache(maxsize=None)
    def fits(i, j):
        return W.width(' '.join(words[i:j])) + (tail if j == n else 0) <= W.WRAP

    @functools.lru_cache(maxsize=None)
    def best(i, used):
        if i == n:
            return 0, ()
        out = None
        for j in range(i + 1, n + 1):
            if not fits(i, j):
                if j > i + 1:
                    break
                continue
            line = ' '.join(words[i:j])
            if j == n:
                cand = (6 if used == 0 and i else 0), ((line,),)
            else:
                end = P.brk_cost(words[j - 1])                  # 0 sentence, 2 clause, 6 inside one
                if end and fits(i, j + 1):
                    end += 40                                   # a line cut short although the next word fits
                c, pg = best(j, (used + 1) % 3)
                if used == 2:
                    cand = c + 4 + end * 2, ((line,),) + pg
                else:
                    cand = c + 4 + end / 2, ((line,) + pg[0],) + pg[1:]
            if out is None or cand[0] < out[0]:
                out = cand
        return out or (10 ** 9, ((' '.join(words[i:]),),))
    return PAGE.join(SEP.join(p) for p in best(0, 0)[1])


def lay(en, off, slot, tpx, table, flow, lim=W.MAX_LINES, fill=False):
    """The text laid out for its slot, or None. Words never change; only breaks move. slot None = no size limit."""
    W.set_row(off)
    set_limit(off)
    room = slot if slot is not None else 10 ** 6
    title = off in TITLED or en.startswith(('@[12]' + SEP, '<@[10]> MP')) or en.split(SEP)[0] in titles() \
        or bool(HEADING.match(en))                             # line 1 = a heading
    en = SEP.join(' '.join(x.split()) for x in en.replace(PAGE, SEP + PAGE + SEP).split(SEP) if x.strip())
    en = en.replace(SEP + PAGE + SEP, PAGE).strip()
    pages = [[x for x in p.split(SEP) if x.strip()] for p in en.split(PAGE)]
    pages = [p for p in pages if p]

    def ok(t):
        pp = [p.split(SEP) for p in t.split(PAGE)]
        return all(len(p) <= lim and all(W.width(x) <= W.WRAP for x in p) for p in pp) \
            and W.width(pp[-1][-1]) + tpx <= W.WRAP and not (fill and any(len(p) != 3 for p in pp[:-1]))

    def full(p):
        return W.wrap_words(' '.join(p))

    def sentences(p):
        out, cur = [], []
        for x in p:
            cur.append(x)
            if ends_sentence(x):
                out += full(cur)
                cur = []
        return out + (full(cur) if cur else [])
    flowed, sent = [full(p) for p in pages], [sentences(p) for p in pages]
    sent = [s if len(s) <= 3 else f for s, f in zip(sent, flowed)]
    headed = [[p[0]] + full(p[1:]) if len(p) > 1 else p for p in pages]
    join = lambda pp: PAGE.join(SEP.join(p) for p in pp)      # noqa: E731
    order = [join(x) for x in ([pages, headed] if title else [sent, flowed, pages] if flow else [pages, sent, flowed])]
    if len(pages) > 1 and sum(map(len, pages)) <= 3:
        order.append(SEP.join(x for p in pages for x in p))    # two short pages in one box
    if not title:
        order += [FIT.layout(en), threes(en, tpx)]             # the layout rewrite_fit.py proved; full pages
    best = None
    for tight in (False,) if slot is None else (False, True):  # the byte-saving breaks only when nothing else fits
        for t in order:
            c = W.reflow_best(t, slot, table, tpx) if tight else t
            if W.words(c) != W.words(en):
                raise SystemExit(f'FATAL {off:#x}: layout changed the words')
            bad = any(F.page_bad(p, F.R.advance_table(), tpx if i == c.count(PAGE) else 0)
                      for i, p in enumerate(c.split(PAGE)))
            n = W.encoded_len(c, table)
            if title and len(pages[0]) > 1 and c.split(SEP)[0] != pages[0][0]:
                continue                                       # a heading keeps its own line
            if not title and G.join_ragged(c, tpx) != c:
                continue                                       # a line cut after a word or two: move it instead
            if ok(c) and not (bad and lim == 3) and not (bad and slot is not None) and n <= room:
                return c, n
            if best is None or n < best:
                best = n
    return None, best


def sector_pairs(data, order, spec):
    """(first, second, first's slot) for every message cut by a sector edge: the second half starts the next
    sector's user data and the first half fills its own sector to the wall. The engine prints them as one."""
    out = []
    outside = outside_rows()
    for i, o in enumerate(order):
        lead = data[o // 2352 * 2352 + 16:o]                   # an indent / line break left between the halves
        if i == 0 or data[o] == 0x1E or len(lead) > 2 or set(lead) - {0x0D, 0x1A}:
            continue
        a, wall = order[i - 1], (o // 2352 - 1) * 2352 + 16 + 2048
        if spec[a] and L.raw_end(R.body_start(data, a), spec[a]) == wall:
            out.append((a, o, spec[a]))
        else:
            out += [(x, o, wall - x - 1) for x in outside if x // 2352 == o // 2352 - 1]
    return out


def outside_rows():
    out = {}
    for line in (TR / 'outside_class_draft.tsv').read_text(encoding='utf-8').splitlines():
        f = line.split('\t')
        if f[0].lower().startswith('0x'):
            out[int(f[0], 16)] = f[2]
    return out


def joined(data, a, b, room, rows, base, table):
    """What is wrong with the two halves as one text box: glued words, a hole, a fourth line, a wide line."""
    one = outside_rows().get(a) or (rows[a][1] if a in rows else base.get(a))
    two = rows[b][1] if b in rows else base.get(b)
    if one is None or two is None:
        return []                                              # reported as too long already
    last, first = one.split(PAGE)[-1], two.split(PAGE)[0]
    lead = data[b // 2352 * 2352 + 16:b]
    first = (SEP if b'\r' in lead else '') + first
    page = last + first
    if not (first.startswith(SEP) or last.endswith(SEP)):
        pad = room - W.encoded_len(one, table) + len(lead)
        if pad < 1 and first[:1].isalnum():
            return [f'glued to the first half: {last.split(SEP)[-1]!r} + {first[:20]!r}']
        if pad > 4:
            return [f'{pad}-space hole before the second half: {last.split(SEP)[-1]!r} + {first[:20]!r}']
        page = last + ' ' * pad + first
    lines = page.split(SEP)
    set_limit(a)
    jp = L.linear(data, R.body_start(data, a), room + 200).lstrip(b'\0').split(b'\0')[0]
    most = max(W.MAX_LINES, *(p.count(b'\r') + 1 for p in jp.split(b'\r\x1e')))       # as many as the JP drew
    bad = [f'{len(lines)} lines on one page: {page!r}'] if len(lines) > most else []
    return bad + [f'joined line too wide ({W.width(x)} px): {x!r}' for x in lines if W.width(x) > W.WRAP]


def build():
    units = {u['unit_id']: u for u in rd(RW / 'units.tsv')}
    final = {r['unit_id']: r['en'] for r in rd(RW / 'final_en.tsv')}
    base = {int(r['offset'], 16): r['en'] for r in rd(TR / 'corpus.tsv') if int(r['offset'], 16) not in START_FIX}
    nontext = {int(x.split('\t')[0], 16) for x in (TR / 'nontext_records.tsv').read_text(encoding='utf-8').splitlines()
               if x.strip() and not x.startswith('#')}
    data, table, tab = SRC.read_bytes(), W.TABLE.read_bytes(), R.advance_table()
    at, copies = {}, defaultdict(set)
    for x in rd(RW / 'instances.tsv'):
        if not x['pristine_offset'] or x['class'] in OWN_WRITER or x['role'] in ('page', 'table-copy', 'battle-record'):
            continue
        o, uid = int(x['pristine_offset'], 16), x['unit_id']
        if x['role'] in ('record', 'legacy-corpus'):
            copies[uid].add(o)
        pre = ''
        if o in HOSTED:
            o = HOSTED[o]
        elif o in START_FIX:
            o, pre = START_FIX[o]
        if o is None:
            continue
        if at.get(o, (uid,))[0] != uid:
            raise SystemExit(f'FATAL {o:#x}: two units')
        at[o] = (uid, pre + final[uid])
    split = {int(r['offset'], 16): r['en'] for r in rd(SPLIT)}
    errors = [f'{o:#x}: listed as not text' for o in at if o in nontext]
    errors += [f'{o:#x}: in {SPLIT.name} but not a spot' for o in split if o not in at]
    for o, t in split.items():
        if o in at:
            at[o] = (at[o][0], t)
    order = sorted(set(at) | set(base))                        # what the chain will see
    spec = {}
    for i, o in enumerate(order):
        n, _t = R.slot_spec(data, o, order[i + 1] if i + 1 < len(order) else None)
        spec[o] = n
        if n and i + 1 < len(order) and o not in HOSTED.values() and L.raw_end(R.body_start(data, o), n) > order[i + 1]:
            errors.append(f'{order[i + 1]:#x}: starts inside the slot of {o:#x}')
    rows, over = {}, {}
    for o, (uid, en) in sorted(at.items()):
        n = spec[o]
        if not n:
            errors.append(f'{o:#x} {uid}: no slot')
            continue
        tpx = F.tail_px(R.tail_glyphs(L.linear(data, R.body_start(data, o), n)), tab)
        if o in split:                                         # written by hand as a pair: taken as it stands
            size = W.encoded_len(en, table)
            set_limit(o)
            bad = size > n or any(W.width(x) > W.WRAP for p in en.split(PAGE) for x in p.split(SEP))
            text = None if bad else en
        else:
            text, size = lay(en, o, n, tpx, table, units[uid]['class'] in RS.CLASSES, *shape(data, o, n))
        if text is None:
            over[o] = (uid, n, size)
            continue
        rows[o] = (n, text)
        # menu and battle labels are drawn byte by byte: plain letters only, no compression (ascii_lane gate)
        if AL.is_label_row(LA.pristine_body(data, o, n), o) and len(R.enc_body(text)) > n:
            errors.append(f'{o:#x} {uid}: label {text!r} is longer than its {n} letters')
    for a, b, room in sector_pairs(data, order, spec):
        errors += [f'{a:#x}+{b:#x}: {m}' for m in joined(data, a, b, room, rows, base, table)]
    # ---- moved messages
    pri = RS.PRISTINE.read_bytes()
    msgs, home, why, _unit_at = RS.message_map(pri, units, final, {u: s for u, s in copies.items()})
    move = {}
    for o, (uid, n, size) in over.items():
        if home.get(o) is None:
            errors.append(f'{o:#x} {uid}: {size} B in a {n} B slot and cannot move ({why.get(o) or "not scene dialogue"})')
        else:
            move[home[o]] = msgs[home[o]]
    packed, bank, cur, reloc = {}, T.BANK0, 1, []
    for o, (n, parts) in sorted(move.items()):
        uids = [at[k][0] for k in parts]
        text, _ = lay(PAGE.join(final[u] for u in uids), o, None, 0, table, True, *shape(data, o, n))
        if text is None:
            errors.append(f'{o:#x} {uids}: no layout for the moved message')
            continue
        blob = b'\x1e' + D.encode_body_min(D.enc_body(text), table)
        if blob not in packed:
            if cur & 0xFF == 0:
                cur += 1
            if cur + len(blob) + 1 > T.BANK_SIZE:
                bank, cur = bank + 1, 1
            packed[blob] = (bank, cur)
            cur += len(blob) + 1
        reloc.append((o, n, *packed[blob], blob, '+'.join(uids) + ' full wording'))
        for k in parts:
            rows.pop(k, None)
    if bank > T.BANK_MAX:
        errors.append('out of card-RAM banks')
    draft = 'offset\tsrc_bytes\ten\n' + ''.join(f'0X{o:06X}\t{n}\t{t}\n' for o, (n, t) in sorted(rows.items()))
    head = [x for x in T.DEFAULT_MANIFEST.read_text(encoding='utf-8').splitlines() if x.startswith(('#', 'src_offset'))]
    man = '\n'.join(head) + '\n' + ''.join(
        f'0x{o:X}\t{n}\t0x{b:X}\t0x{t:04X}\t{d.hex()}\t{note}\n' for o, n, b, t, d, note in reloc)
    info = {'rows': len(rows), 'new': len(set(at) - set(base)), 'moved': len(reloc), 'bytes': sum(len(b) + 1 for b in packed),
            'bank': bank, 'left': Counter('other' for o in base if o not in at)['other'], 'old_moved': len(T.load_manifest(T.DEFAULT_MANIFEST))}
    return draft, man, info, errors


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--gate', action='store_true')
    a = ap.parse_args()
    draft, man, info, errors = build()
    for e in errors[:90]:
        print('  ERROR', e)
    print(f"{info['rows']:,} spots written in place ({info['new']} never written before), {info['moved']} messages moved "
          f"({info['bytes']:,} B, banks $6A-${info['bank']:X}; was {info['old_moved']}), {info['left']} rows outside the "
          f"script keep their text, {len(errors)} error(s)")
    if errors:
        return 1
    if a.write:
        DRAFT.write_text(draft, encoding='utf-8', newline='\n')
        T.DEFAULT_MANIFEST.write_text(man, encoding='utf-8', newline='\n')
        print(f'wrote {DRAFT.name} and {T.DEFAULT_MANIFEST.name}')
    if a.gate:
        bad = [p.name for p, t in ((DRAFT, draft), (T.DEFAULT_MANIFEST, man))
               if not p.exists() or p.read_text(encoding='utf-8') != t]
        print('final_en_draft: ' + ('FAIL - not what final_en.tsv gives: ' + ', '.join(bad) if bad else 'PASS'))
        return 1 if bad else 0
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
