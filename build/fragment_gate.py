"""Fragment/pair gate: a string that runs past its sector WALL continues at the next sector's user
start, and the two halves are written by DIFFERENT rows. Half a translation is worse than none - the
box draws Japanese into English, or English into Japanese - and no byte gate catches it because each
half is "translated" or "not translated" on its own.

WHAT THIS GATE DOES (rewritten 2026-12-01: the pair set is DERIVED, never read from a hand table)
  * derives the WALL-CUT set from the PRISTINE image and `build/tr/fragment_map.tsv`: a row whose
    recorded span ends exactly on the sector's EDC field (`offset + len == sector*2352 + 2064`) runs
    past the user area and continues at the next sector's user start (`wall + 304`);
  * measures each continuation's length from the image (up to its `0x00`), never from a TSV;
  * classifies BOTH halves by DECODING the built image with the card table
    (`dte_compress.expand(bytes, build/dte_table_rec.bin)`) and by judging the English we own with
    `dte_compress.encode_body_min`. `encode_body` (greedy) disagrees with `encode_body_min` on 13,558
    of 17,197 rows, so predicting our own bytes with it is not a check - decode, then compare;
  * verdicts (unchanged vocabulary):
      paired              both halves are OUR English (a continuation blanked to 0x20 counts: the
                          draft's `tail_en` is empty on purpose)
      fragment-only       the fragment is English, the continuation is still JP     FAIL (mixed line)
      pair-only           the continuation is English, the fragment is still JP     FAIL (mixed line)
      untouched           both halves are JP: PASS only with a recorded disposition in
                          `build/tr/outside_prose_baseline.tsv`, else FAIL (untranslated)
    plus one bucket the old gate could not see (it only compared "differs from JP"):
      half-mismatch       the half IS English but does not decode to the English we own  FAIL
  * writes `build/tr/fragment_pairs.tsv` as an OUTPUT (it used to be an INPUT): both halves' JP text,
    the decoded image text, the judge's byte need, the owner of each half and the verdict;
  * exits 1 on any FAIL, so the assemble script can gate on it.

The recorded `offset` of 15 of the 22 fragments sits on the PREVIOUS string's `0x00` terminator (3
more on a `1A 00` marker pair), so the real text starts at `offset+1` / `offset+2`. That anchor byte
is skipped here and reported, never translated. See
`build/tr/fragment_pointer_assessment_2026-12-01.md`.

Usage
  python build/fragment_gate.py                       # gate the body image
  python build/fragment_gate.py --bin build/t2_en_disc.bin
  python build/fragment_gate.py --report-only         # print, exit 0
"""
import argparse
import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import dte_compress as D
import dte_fit as F  # noqa: E402
import rec_work as W      # noqa: E402
import rewrap_corpus as RW  # noqa: E402  (the shared 27-cell / 192-px measure)

PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
SECTOR = 2352
HEADER = 16
USER = 2048
EDC = HEADER + USER                    # 2064: first byte of the sector's EDC = the wall
TO_NEXT_USER = SECTOR - EDC + HEADER   # 304: from the wall to the next sector's user area
# a `{1E}` costs 1 B at a line start and 2 B mid-line - always ask dte_fit.break_cost(),
# never a constant: the writer inserts the 0x0D separator itself (see enc_body).


# ---------------------------------------------------------------- geometry / decode
def wall(off):
    return (off // SECTOR) * SECTOR + EDC


def linear(data, off, n):
    """The loader's view of `n` bytes from `off`: user areas concatenated, EDC/ECC skipped."""
    out = bytearray()
    p = off
    while len(out) < n:
        sec = p // SECTOR
        u0 = sec * SECTOR + HEADER
        u1 = u0 + USER
        if p < u0:
            p = u0
        if p >= u1:
            p = (sec + 1) * SECTOR + HEADER
            continue
        take = min(u1 - p, n - len(out))
        out += data[p:p + take]
        p += take
    return bytes(out)


def as_text(exp):
    """An expand()ed body as one readable cell: 0x0D -> `\\n`, control bytes -> {XX}."""
    out = []
    for b in exp:
        if b == 0x0D:
            out.append('\\n')
        elif 0x20 <= b <= 0x7E:
            out.append(chr(b))
        else:
            out.append(f'{{{b:02X}}}')
    return ''.join(out)


def is_text(exp):
    """Does an expand()ed body look like this engine's text?

    ASCII plus the engine's own bytes: 0x0D newline, 0x1E box break, 0x1A/0x1B markup, and 0x10-0x1F
    single-byte glyphs (0x10-0x19 = the digits the JP stores as `·NN·`, 0x15/0x16 = +15/+16). SJIS
    kanji/kana bytes (0x80-0x9F leads, 0xA0+) are NOT text, which is what makes this a JP test.
    """
    return all(0x20 <= b <= 0x7E or 0x0A <= b <= 0x1F for b in exp)


def judge_need(en, table):
    """The build's own byte judge: `encode_body_min` per page + PAGE_COST per extra page.

    Returns (need, per_page) or (None, []) when there is no text to judge.
    """
    if not en:
        return None, []
    pages = en.split('{1E}')
    sizes = []
    for p in pages:
        enc = D.encode_body_min(D.enc_body(p), table)
        if enc is None:
            return None, []
        sizes.append(len(enc))
    return sum(sizes) + F.break_cost(en), sizes


def same_text(a, b):
    """Compare two expand()ed bodies: ignore slot padding, a dropped tail break, and the pristine
    end-run glyphs (0x1A..0x1F) that `reinsert.compose()` appends AFTER the English. The end run is
    verified separately by engine_syntax.py (END PUNCT); this gate proves the TEXT was inserted."""
    def trim(x):
        while x and (x[-1] in (0x20, 0x0D, 0x00) or 0x1A <= x[-1] <= 0x1F):
            x = x[:-1]
        return x
    return trim(a) == trim(b)

# ---------------------------------------------------------------- width (GATE-1 measure)
# B1 exists because this gate had no width code: `0x135B00` (22 chars) + `0x135B22` (25 chars)
# are drawn as ONE line of ~269 px, so the drawer splits mid-word. The same 27-cell / 192-px
# measure as build/box_budget.py is applied here to each half and to the JOIN.
def _lines(en):
    return [l for l in en.replace('{1E}', '\n').replace('\\n', '\n').split('\n') if l.strip()]


def widest_px(en):
    return max((RW.px_of(l) for l in _lines(en)), default=0)


def join_px(frag_en, cont_en):
    """Width of the line the engine draws at a continuation: fragment's last line + pair's first."""
    nl = chr(92) + 'n'
    if cont_en.startswith(nl) or frag_en.endswith(nl):   # a break on either side of the cut: nothing joins
        return 0
    a = _lines(frag_en)
    b = _lines(cont_en)
    if not a or not b:
        return 0
    return RW.px_of(a[-1] + b[0])


# ---------------------------------------------------------------- tables
def read_frag_map(path):
    """[(offset, frag_bytes)] from fragment_map.tsv - the outside-class prose census."""
    out = []
    p = pathlib.Path(path)
    if not p.exists():
        return out
    for r in csv.DictReader(open(p, encoding='utf-8'), delimiter='\t'):
        try:
            out.append((int(r['fragment_offset'], 16), int(r['frag_bytes'])))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def read_en_table(path):
    """{offset: en} from a slot/draft TSV (both carry `offset` and `en`)."""
    out = {}
    p = pathlib.Path(path)
    if not p.exists():
        return out
    for r in csv.DictReader(open(p, encoding='utf-8'), delimiter='\t'):
        try:
            out[int(r['offset'], 16)] = r.get('en') or ''
        except (KeyError, TypeError, ValueError):
            continue
    return out


def read_work(path):
    """{offset: (src_bytes, en)} from the assembled work set - the rows that own a span."""
    out = {}
    p = pathlib.Path(path)
    if not p.exists():
        return out
    for r in csv.DictReader(open(p, encoding='utf-8'), delimiter='\t'):
        try:
            out[int(r['offset'], 16)] = (int(r['src_bytes']), r.get('en') or '')
        except (KeyError, TypeError, ValueError):
            continue
    return out


def dispositions(path):
    out = {}
    p = pathlib.Path(path)
    if not p.exists():
        return out
    for r in csv.DictReader(open(p, encoding='utf-8'), delimiter='\t'):
        try:
            out[int(r['offset'], 16)] = (r.get('disposition') or '', r.get('note') or '')
        except (KeyError, TypeError, ValueError):
            continue
    return out


def waivers(path):
    """offset<TAB>reason rows: the recorded decision that a continuation belongs to another writer."""
    out = {}
    p = pathlib.Path(path)
    if not p.exists():
        return out
    for ln in p.read_text(encoding='utf-8').splitlines():
        if not ln.strip() or ln.startswith('#'):
            continue
        f = ln.split('\t')
        try:
            out[int(f[0], 16)] = f[1].strip() if len(f) > 1 else 'recorded'
        except ValueError:
            continue
    return out


# ---------------------------------------------------------------- derivation
def derive_pairs(frag_rows, pris):
    """Every fragment whose recorded span ends ON the sector wall, with its continuation measured.

    The rule is the image's, not a table's: `offset + len == wall` means the string cannot end
    inside the sector, so whatever lives at the next sector's user start is the rest of the
    sentence. `offset` may sit on the PREVIOUS string's terminator (`0x00`) or on a `1A 00` marker
    pair - both are separators, not text - so the text start skips them.
    """
    out = []
    for off, n in frag_rows:
        w = wall(off)
        if off + n != w or off >= len(pris):
            continue
        if pris[off] == 0x00:
            head, anchor = 1, '00 separator (previous string terminator)'
        elif pris[off] == 0x1A and off + 1 < len(pris) and pris[off + 1] == 0x00:
            head, anchor = 2, '1A 00 marker pair'
        elif pris[off] in (0x1A, 0x1B):
            head, anchor = 1, f'{pris[off]:02X} markup'
        else:
            head, anchor = 0, f'clean (starts on {pris[off]:02X})'
        start = off + head
        if start >= w:
            continue
        cont = w + TO_NEXT_USER
        raw = linear(pris, cont, USER)
        z = raw.find(b'\x00')
        clen = z if z >= 0 else len(raw)
        out.append(dict(off=off, wall=w, head=head, anchor=anchor, text_start=start,
                        slot=w - start, cont=cont, cont_len=clen))
    return out


def classify_half(built, pris, off, n, table):
    """What is in the image at `off` for `n` bytes: English, JP, or blanked to 0x20."""
    got = built[off:off + n]
    exp = D.expand(got, table)
    d = dict(bytes=got, expanded=exp, text=as_text(exp),
             same_as_jp=got == pris[off:off + n], looks_text=is_text(exp),
             matches_en=None, owner='', en='')
    d['blanked'] = n > 0 and all(b in (0x20, 0x00) for b in got)
    if d['blanked']:
        d['state'] = 'blanked'
    elif d['same_as_jp'] or not d['looks_text']:
        d['state'] = 'japanese'
    else:
        d['state'] = 'english'
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin', default='build/t2_en_dte_rec.bin', help='built BODY image')
    ap.add_argument('--src', default=str(PRISTINE), help='pristine JP track (same geometry)')
    ap.add_argument('--frag-map', default='build/tr/fragment_map.tsv',
                    help='outside-class fragment census (offset, frag_bytes): the pair set is DERIVED from it')
    ap.add_argument('--slots', default='build/tr/outside_class_slots.tsv',
                    help='measured outside-class slots; their `en` column owns a fragment half')
    ap.add_argument('--draft', default='build/tr/outside_class_draft.tsv',
                    help='the outside-class DRAFT: a wall-cut offset missing here is one nobody writes')
    ap.add_argument('--work', default='build/tr/en_all_rec.cfit.tsv',
                    help='assembled work set (offset, src_bytes, en): owns the continuation halves')
    ap.add_argument('--markerless', default='build/tr/draft_markerless_rec.tsv',
                    help='marker-less draft (offset, src_bytes, en): the other writer of a continuation')
    ap.add_argument('--baseline', default='build/tr/outside_prose_baseline.tsv')
    ap.add_argument('--allow', default='build/tr/outside_refusals_allow.tsv',
                    help='recorded waivers (offset<TAB>reason): reported, never a verdict change')
    ap.add_argument('--table', default='build/dte_table_rec.bin', help='shipped DTE table (96 codes)')
    ap.add_argument('--out', default='build/tr/fragment_pairs.tsv', help='pair table (OUTPUT, regenerated)')
    ap.add_argument('--report-only', action='store_true')
    a = ap.parse_args()

    pris = (ROOT / a.src).read_bytes()
    built = (ROOT / a.bin).read_bytes()
    table = (ROOT / a.table).read_bytes()
    if len(built) < len(pris):
        raise SystemExit(f'STOP: {a.bin} is {len(built):,} B, shorter than the pristine track '
                         f'({len(pris):,} B) - the offsets would not line up')

    frag_rows = read_frag_map(ROOT / a.frag_map)
    if not frag_rows:
        raise SystemExit(f'STOP: {a.frag_map} has no rows - the fragment census is missing')
    frag_en = read_en_table(ROOT / a.slots)
    draft_en = read_en_table(ROOT / a.draft)
    work = read_work(ROOT / a.work)
    markerless = read_work(ROOT / a.markerless)
    disp = dispositions(ROOT / a.baseline)
    waiver = waivers(ROOT / a.allow)

    pairs = derive_pairs(frag_rows, pris)
    if not pairs:
        raise SystemExit('STOP: no fragment ends on a sector wall - wrong offsets or wrong image')

    rows, fails = [], []
    for p in pairs:
        off = p['off']
        en = frag_en.get(off) or draft_en.get(off) or ''
        need, page_sizes = judge_need(en, table)

        fh = classify_half(built, pris, p['text_start'], p['slot'], table)
        fh['en'] = en
        if en:
            want = D.expand(D.encode_body_min(D.enc_body(en), table), table)
            fh['matches_en'] = same_text(fh['expanded'], want)
        else:
            fh['matches_en'] = None
        if fh['state'] == 'english':
            fstate = 'own' if fh['matches_en'] else ('unknown' if fh['matches_en'] is None
                                                    else 'mismatch')
        else:
            fstate = fh['state']

        ch = classify_half(built, pris, p['cont'], p['cont_len'], table)
        # WHO owns the continuation? The work set owns most of them; a marker-less draft row can
        # start one or two bytes later (its `1A` markup lead is not part of its body), and the
        # outside-class slot table is where a fragment half's own English lives.
        owner, owner_kind, k = None, '', 0
        c_en = ''
        cand = [0]
        if p['cont_len'] and built[p['cont']] in (0x1A, 0x1B):
            cand = [0, 1, 2]        # the row's body starts after its own markup lead
        for k in cand:
            off_k = p['cont'] + k
            for table_kind, src in (('work-row', work), ('markerless-row', markerless)):
                hit = src.get(off_k)
                if hit and hit[0] <= p['cont_len'] - k:
                    owner, owner_kind = hit, table_kind
                    break
            if owner:
                break
        if owner:
            c_n, c_en = owner
            own_off = p['cont'] + k
            c_need, _ = judge_need(c_en, table)
            ch['owner'] = f'{owner_kind} 0x{own_off:06X}+{c_n}'
            ch['en'] = c_en
            piece = built[own_off:own_off + c_n]
            ch['matches_en'] = same_text(D.expand(piece, table),
                                          D.expand(D.encode_body_min(D.enc_body(c_en), table), table))
            cstate = 'own' if ch['matches_en'] else 'mismatch'
        else:
            c_need = None
            ch['owner'] = f'waived: {waiver[off][:40]}' if off in waiver else ''
            cstate = ch['state']
        if ch['state'] == 'blanked':       # the draft deliberately laid 0x20 over JP residue
            cstate = 'blanked'

        if fstate in ('own', 'unknown') and cstate in ('own', 'unknown', 'blanked'):
            verdict = 'paired'
        elif fstate in ('own', 'unknown'):
            verdict = 'fragment-only'
        elif cstate in ('own', 'unknown'):
            verdict = 'pair-only'
        elif 'mismatch' in (fstate, cstate):
            verdict = 'half-mismatch'
        else:
            verdict = 'untouched-accepted' if disp.get(off, ('', ''))[0] else 'untouched'

        # why a Japanese fragment half is not written: the outside class has no row for it, and the
        # anchor column says which byte the recorded offset actually points at
        reason = ''
        if fstate == 'japanese':
            if off in draft_en:
                reason = 'a draft row exists but the half is still JP in the image'
            else:
                reason = ('no row in outside_class_draft.tsv -> outside_class_apply has no English '
                          'for this offset, so nothing in the build writes this half')
                if p['anchor'].startswith(('00', '1A')):
                    reason += (f' (the recorded offset is a {p["anchor"]}; text starts at '
                               f'0x{p["text_start"]:06X})')

        RW.set_row(off)      # SLOT-WIDTH-1: judge the row at the rung the reflow chose (rewrap_corpus)
        rows.append(dict(p, en=en, need=need, page_sizes=page_sizes, frag=fh, fstate=fstate,
                         cont_half=ch, cstate=cstate, c_need=c_need, verdict=verdict,
                         disposition=disp.get(off, ('', ''))[0], waiver=waiver.get(off, ''),
                         reason=reason,
                         wide=dict(fragment=widest_px(en) if en else 0,
                                   pair=widest_px(c_en) if (owner and c_en) else 0,
                                   join=join_px(en, c_en) if (en and owner and c_en) else 0)))
        if verdict in ('fragment-only', 'pair-only', 'untouched', 'half-mismatch'):
            fails.append(rows[-1])

    wide_fails = [x for x in rows if any(v > RW.WRAP for v in x['wide'].values())]

    live = sum(1 for x in rows if x['cont_half']['state'] != 'blanked')

    with open(ROOT / a.out, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('offset\tslot\tslot_len\tpair_offset\tpair_len\tpair_owner\tfragment_written\t'
                 'pair_written\tverdict\tdisposition\tfragment_need\tpair_need\t'
                 'image_fragment\timage_pair\tjp_fragment\tjp_pair\treason\n')
        for x in rows:
            f = x['frag']
            c = x['cont_half']
            fh.write('\t'.join([
                f'0x{x["off"]:06X}', f'0x{x["text_start"]:06X}', str(x['slot']),
                f'0x{x["cont"]:06X}', str(x['cont_len']), c['owner'].split(' ')[0] or 'free',
                'yes' if x['fstate'] in ('own', 'unknown') else 'no',
                'yes' if x['cstate'] in ('own', 'unknown', 'blanked') else 'no',
                x['verdict'], x['disposition'],
                '' if x['need'] is None else str(x['need']),
                '' if x['c_need'] is None else str(x['c_need']),
                f['text'], c['text'],
                W.tolerant_decode(pris[x['text_start']:x['wall']]) or '',
                W.tolerant_decode(pris[x['cont']:x['cont'] + x['cont_len']]) or '',
                x['reason']]) + '\n')

    # ---- per-half table: offset, slot, judge_need, half verdict, decoded image text -------------
    print(f'fragment gate: {len(rows)} wall-cut slot(s) derived from the image '
          f'({len(frag_rows)} fragment rows) | {live} with a live continuation, '
          f'{len(rows) - live} blanked')
    print(f'  {"half":<9} {"offset":<9} {"slot":<17} {"need":>4}  {"verdict":<10} image (expand)')
    print('  (need = encode_body_min bytes + PAGE_COST per extra page; "-" = no English draft owns '
          'that half, full text in the pair table)')
    for x in rows:
        nde = '-' if x['need'] is None else str(x['need'])
        ncf = '-' if x['c_need'] is None else str(x['c_need'])
        print(f'  {"fragment":<9} 0x{x["off"]:06X} 0x{x["text_start"]:06X}+{x["slot"]:<3d} '
              f'{nde:>4s}  {x["fstate"]:<10s} {x["frag"]["text"][:50]!r}')
        print(f'  {"pair":<9} 0x{x["cont"]:06X} 0x{x["cont"]:06X}+{x["cont_len"]:<3d} '
              f'{ncf:>4s}  {x["cstate"]:<10s} {x["cont_half"]["text"][:50]!r}'
              + (f'  [{x["cont_half"]["owner"]}]' if x['cont_half']['owner'] else '  [no owner]'))

    hist = {}
    for x in rows:
        hist[x['verdict']] = hist.get(x['verdict'], 0) + 1
    for off, why in sorted(waiver.items()):
        row = next((x for x in rows if x['off'] == off), None)
        state = row['verdict'] if row else 'not a wall-cut pair'
        print(f'  waiver 0x{off:06X} -> {state}: {why[:90]}')
    print(f'  -> pair table regenerated: {a.out}')
    print(f'fragment gate summary: {len(rows)} wall-cut slots | {live} live pairs | '
          + ' | '.join(f'{k} {v}' for k, v in sorted(hist.items(), key=lambda kv: -kv[1]))
          + (f' | width-over {len(wide_fails)}' if wide_fails else '')
          + f' | {"FAIL" if (fails or wide_fails) else "PASS"}')

    if wide_fails:
        print(f'FAIL: {len(wide_fails)} pair(s) draw past 192 px / 27 cells (the drawer wraps mid-word):')
        for x in wide_fails:
            w = x['wide']
            print(f'  0x{x["off"]:06X} fragment {w["fragment"]} px  pair {w["pair"]} px  '
                  f'JOIN {w["join"]} px  (frag + pair)')
            print(f'      fragment {x["en"][:70]!r}')
            print(f'      pair     {x["cont_half"]["en"][:70]!r}')
        return 0 if a.report_only else 1
    if fails:
        print('FAIL: a fragment and its pair must be written TOGETHER (half a line reads mixed):')
        for x in fails:
            print(f'  0x{x["off"]:06X} slot 0x{x["text_start"]:06X}+{x["slot"]} '
                  f'pair 0x{x["cont"]:06X}+{x["cont_len"]}  {x["verdict"]}')
            print(f'      image fragment {x["frag"]["text"][:60]!r}  ({x["frag"]["bytes"][:16].hex(" ")})')
            print(f'      image pair     {x["cont_half"]["text"][:60]!r}  '
                  f'({x["cont_half"]["bytes"][:16].hex(" ")})  owner {x["cont_half"]["owner"] or "-"}')
            print(f'      judge_need fragment {"-" if x["need"] is None else x["need"]}'
                  f' / pair {"-" if x["c_need"] is None else x["c_need"]}  slot {x["slot"]}')
            if x['reason']:
                print(f'      why unwritten: {x["reason"]}')
            if x['waiver']:
                print(f'      waiver: {x["waiver"][:110]}')
        return 0 if a.report_only else 1
    print('PASS: every fragment half and its continuation are our own English, and every drawn '
          'line is <=192 px (27 cells)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
