"""Global fit measurement for the Phase 3 fresh corpus (Phase 4, step 2) - READ-ONLY.

Joins build/tr/rewrite/final_en.tsv to build/tr/rewrite/units.tsv + instances.tsv and measures
every unit against the shipped display models.  display_constraints tokens as of the s76 registry
fix: max_slot=N (image byte slot), max_cells=N (menu budget), jp_lines=N (JP original drawn-line
count metadata, NOT a display cap).

  * prose / record / UI rows (display_constraints has max_slot=N):
      src_bytes   reinsert.slot_spec(build/t2_vwf.bin, off, next corpus offset)  [image authority,
                  same rule as dte_fit.py / phase05_overflow.py; rewrite_registry.py now derives
                  max_slot with this same rule, so the two agree]
      layout      words wrapped at rewrap_corpus.WRAP (188 px), existing {1E} page tokens kept,
                  rewrap_corpus.reflow_best (word-preserving break shifts only, code owns all
                  breaks), rewrap_corpus.set_row(off) name-slot pricing
      enc_bytes   rewrap_corpus.encoded_len(fit_text, build/dte_table_rec.bin)  (shipped 96-code
                  table, safe encoder encode_body_min)
      px          widest drawn line + preserved end-run tail (dte_fit.tail_px), against 188 px
      lines/pages drawn lines per page (max 5 per box, dte_fit.MAX_LINES); jp_lines=N is recorded
                  as line_limit/lines_over_limit only (shipped legacy EN exceeds it in 1,021/2,505
                  rows; the box paginates at 5 lines/page).
  * menu-table rows (display_constraints has max_cells):
      item-name    max_cells = JP entry's BYTE length (item_names_patch --byte: 1 byte per char,
                   space padded; variants like 蓮舟の種 are 2 B shorter and are their own unit).
      spell-name   max_cells = spell_names.MAXLEN (6), the maintainer's 6-cell menu cap.
      enemy-name   max_cells = 13 (enemy_names_patch.FIELD=14 includes the NUL); the 2 enemy rows
                   that also own a UI-table copy (max_slot=8;max_cells=13) must satisfy BOTH.
  * voice-subtitle (empty display_constraints): skipped, no text budget.

Calibration (must pass before the report is trusted): the same slot_spec + encoded_len model is
run over the shipped fitted work build/tr/en_all_rec.cfit.tsv for all 17,415 corpus rows; every row
must be <= its image slot.  (build/tr/corpus.tsv raw differs on 77 rows by 1 B only because it still
carries the trailing [1B] terminator tokens the fitter strips - not a slot miss.)

reloc_eligible: True when every copy of a scene-dialogue unit sits in a whole message that can be replaced
by a stub (reloc_select.message_map). It is NOT derived from the disc offset: scene text is loaded into
bank $85 at varying addresses, and the old offset rule was wrong for most records it was checked on
(build/tr/audit_s76_s79.md).

Emits build/tr/rewrite_fit.tsv.  Writes nothing else; never touches corpus/ledger/image/disc.
"""
import argparse
import bisect
import csv
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / 'build'
sys.path.insert(0, str(BUILD))

import reinsert as R                      # noqa: E402
import rewrap_corpus as W                 # noqa: E402
import dte_fit as F                       # noqa: E402
import linear_view as L                   # noqa: E402
import item_names_patch as INP            # noqa: E402
import spell_names as SPN                 # noqa: E402
import enemy_names_patch as ENP           # noqa: E402

TR = BUILD / 'tr'
UNITS = TR / 'rewrite' / 'units.tsv'
INSTANCES = TR / 'rewrite' / 'instances.tsv'
FINAL = TR / 'rewrite' / 'final_en.tsv'
CORPUS = TR / 'corpus.tsv'
CFIT = TR / 'en_all_rec.cfit.tsv'
SRC_IMAGE = BUILD / 't2_vwf.bin'
TABLE = BUILD / 'dte_table_rec.bin'
OUT = TR / 'rewrite_fit.tsv'

WRAP = R.WRAP                              # 188 px text budget
SEP = F.SEP                                # '\\n' two-char marker in TSVs
PAGE = F.PAGE                              # '{1E}'
MAX_LINES = F.MAX_LINES                    # 5 drawn lines per box
SECTOR = 2352
BLOCK = 32 * SECTOR                        # one scene bank on the disc (raw bytes)

COLS = ['unit_id', 'class', 'budget_kind', 'src', 'fit', 'overflow_bytes', 'overflow_px',
        'overflow_lines', 'reloc_eligible', 'constraint', 'copies', 'slots', 'slot_min',
        'slot_max', 'enc_bytes', 'px_max', 'tail_px', 'lines', 'line_limit', 'lines_over_limit',
        'pages', 'max_lines_page', 'cells', 'cell_budget', 'reloc_note', 'notes', 'category']

# category (Phase 4 triage rule, documented in pre_phase4_audit.md §4 step 3):
#   fit        budget_ok (menus: len <= max_cells; slots: enc <= image slot)
#   short      slot overflow <= max(8 B, 15% of src) - light reword target
#   exhausted  slot overflow >  max(8 B, 15% of src) - deep rewrite target; relocation is the
#              fallback only AFTER an honest reword still cannot carry the content
#   menu-over  a menu-table label over max_cells (should be 0; menu rows cannot relocate/reflow)
#   none / noslot / skip  unmeasured (voice-subtitle skipped; noslot = no slot_spec result)
SHORT_ABS = 8
SHORT_FRAC = 0.15


def category(row):
    fit = row.get('fit', '')
    if fit == 'yes':
        return 'fit'
    if fit == 'skip':
        return 'none'
    if fit == 'noslot':
        return 'noslot'
    if not str(row.get('budget_kind', '')).startswith('slot'):
        return 'menu-over'
    over = int(row.get('overflow_bytes') or 0)
    src = int(row.get('src') or 0)
    return 'short' if over <= max(SHORT_ABS, SHORT_FRAC * src) else 'exhausted'


def rd(p):
    with open(p, encoding='utf-8', newline='') as fh:
        return list(csv.DictReader(fh, delimiter='\t', quoting=csv.QUOTE_NONE))


def clean(s):
    return str(s).replace('\t', ' ').replace('\n', ' ').replace('\r', ' ').replace('"', "'").strip()


def item_budgets():
    """{jp name: min byte length over every item-table copy/spelling} from the pristine image."""
    raw = SRC_IMAGE.read_bytes()
    lin = b''.join(raw[s * INP.SECTOR + INP.HEADER:s * INP.SECTOR + INP.HEADER + INP.DATA]
                   for s in range(len(raw) // INP.SECTOR))
    out = {}
    for _name, jp_first, count in INP.REGIONS:
        for base in INP.find_copies(lin, jp_first):
            ents, _ = INP.walk(lin, base, count)
            for _off, jp in ents:
                if not jp:
                    continue
                try:
                    key = jp.decode('shift_jis')
                except UnicodeDecodeError:
                    continue
                out[key] = min(out.get(key, 10 ** 6), len(jp))
    return out


def layout(en):
    """Greedy word wrap at WRAP inside each {1E} page (the fitter refines breaks)."""
    pages = []
    for p in en.split(PAGE):
        lines = []
        cur = ''
        for w in p.split():
            cand = w if not cur else cur + ' ' + w
            if cur and W.width(cand) > WRAP:
                lines.append(cur)
                cur = w
            else:
                cur = cand
        if cur:
            lines.append(cur)
        pages.append(SEP.join(lines))
    return PAGE.join(pages)


def measure_slot(en, real, table, tpx, off):
    """Layout + fit one slot. Returns dict with the measurement."""
    W.set_row(off)
    text = layout(en)
    fit_text = W.reflow_best(text, real, table, tpx)
    ok_words = W.words(fit_text) == W.words(en)
    enc = W.encoded_len(fit_text, table)
    draw = 0
    px_max = 0
    pages = fit_text.split(PAGE)
    max_page = 0
    for pi, page in enumerate(pages):
        lines = [l for l in page.split(SEP) if l.strip()]
        drawn = [l for l in lines if F.drawn_line(l)]
        draw += len(drawn)
        max_page = max(max_page, len(drawn))
        for li, l in enumerate(lines):
            w = W.width(l)
            if pi == len(pages) - 1 and li == len(lines) - 1:
                w += tpx
            px_max = max(px_max, w)
    return {
        'enc': enc, 'real': real, 'gap': enc - real, 'ok_words': ok_words,
        'px_max': px_max, 'overflow_px': max(0, px_max - WRAP),
        'lines': draw, 'pages': len(pages), 'max_lines_page': max_page,
        'overflow_lines': max(0, max_page - MAX_LINES),
    }


def calibrate(order, data, table):
    """Run the model on the shipped fitted work; every row must fit its image slot."""
    cfit = {int(x['offset'], 16): x['en'] for x in rd(CFIT)}
    bad = []
    for o in order:
        k = bisect.bisect_right(order, o)
        real, _t = R.slot_spec(data, o, order[k] if k < len(order) else None)
        if not real:
            bad.append((hex(o), 'noslot', None))
            continue
        if o not in cfit:
            bad.append((hex(o), 'no-cfit-row', real))
            continue
        enc = W.encoded_len(cfit[o], table)
        if enc > real:
            bad.append((hex(o), real, enc))
    raw = {int(x['offset'], 16): x['en'] for x in rd(CORPUS)}
    raw_over = 0
    for o in order:
        k = bisect.bisect_right(order, o)
        real, _t = R.slot_spec(data, o, order[k] if k < len(order) else None)
        if real and o in raw and W.encoded_len(raw[o], table) > real:
            raw_over += 1
    return len(order), bad, raw_over


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--out', default=str(OUT), help='output TSV (default build/tr/rewrite_fit.tsv)')
    ap.add_argument('--no-calibrate', action='store_true', help='skip the legacy calibration check')
    a = ap.parse_args()

    units = rd(UNITS)
    final = {r['unit_id']: r['en'] for r in rd(FINAL)}
    missing = [u['unit_id'] for u in units if u['unit_id'] not in final]
    if missing:
        sys.exit(f'FATAL: final_en.tsv missing {len(missing)} unit(s), e.g. {missing[:3]}')

    corpus = rd(CORPUS)
    corpus_offsets = {int(x['offset'], 16) for x in corpus}
    order = sorted(corpus_offsets)
    data = SRC_IMAGE.read_bytes()
    table = TABLE.read_bytes()
    tab = R.advance_table()

    # ---- calibration first (the measurement is only trustworthy if the shipped rows still fit)
    if not a.no_calibrate:
        n, bad, raw_over = calibrate(order, data, table)
        if bad:
            for b in bad[:20]:
                print('CALIBRATION FAIL', b, file=sys.stderr)
            sys.exit(f'FATAL: legacy calibration failed on {len(bad)}/{n} shipped rows '
                     f'(see above)')
        print(f'calibration: {n}/{n} shipped fitted rows <= image slot '
              f'(en_all_rec.cfit.tsv; raw corpus.tsv would read {raw_over} rows 1 B over from '
              f'trailing [1B] tokens)')

    spec_cache = {}

    def slot_info(o):
        if o not in spec_cache:
            k = bisect.bisect_right(order, o)
            real, _t = R.slot_spec(data, o, order[k] if k < len(order) else None)
            if real:
                tail = R.tail_glyphs(L.linear(data, R.body_start(data, o), real))
                tpx = F.tail_px(tail, tab)
            else:
                tpx = 0
            spec_cache[o] = (real, tpx)
        return spec_cache[o]

    # ---- instances: corpus slots per unit + record offsets per unit
    slots = defaultdict(set)
    rec_offs = defaultdict(set)
    for x in rd(INSTANCES):
        po = x['pristine_offset'].strip()
        if not po:
            continue
        o = int(po, 16)
        uid = x['unit_id']
        if x['role'] in ('record', 'legacy-corpus'):
            rec_offs[uid].add(o)
        if x['role'] != 'page' and o in corpus_offsets:
            slots[uid].add(o)

    import reloc_select as RS            # here, not at the top: it imports this module
    _m, home, why_not, _u = RS.message_map(RS.PRISTINE.read_bytes(), {u['unit_id']: u for u in units}, final, rec_offs)

    item_b = item_budgets()
    enemy_cell = ENP.FIELD - 1                   # 13 (assert len(f) < FIELD)
    spell_cell = SPN.MAXLEN                      # 6

    rows = []
    stat = Counter()
    slot_mismatch = []
    for u in units:
        uid = u['unit_id']
        cls = u['class']
        en = final[uid]
        cons = u['display_constraints']
        notes = []
        m_slot = re.search(r'max_slot=(\d+)', cons)
        m_cells = re.search(r'max_cells=(\d+)', cons)
        m_lines = re.search(r'jp_lines=(\d+)', cons)
        line_limit = m_lines.group(1) if m_lines else ''
        row: dict = {c: '' for c in COLS}
        row.update(unit_id=uid, **{'class': cls}, constraint=cons, copies=u['copies'],
                   line_limit=line_limit)

        # relocation eligibility: the shape of the whole message every copy sits in (reloc_select.py)
        offs_r = rec_offs.get(uid, ())
        why = 'not scene dialogue' if cls not in RS.CLASSES else 'no record offset' if not offs_r else \
            next((why_not.get(o) or 'overlap' for o in offs_r if home.get(o) is None), '')
        reloc = str(not why)
        row['reloc_note'] = why or 'whole message, read through bank $85'
        row['reloc_eligible'] = reloc

        if cons == '' and cls == 'voice-subtitle':
            row.update(budget_kind='none', fit='skip', overflow_bytes=0, overflow_px=0,
                       overflow_lines=0)
            rows.append(row)
            stat[('none', 'skip')] += 1
            continue

        # ---- menu-table rows (cells)
        if cls in ('item-name', 'spell-name') or (cls == 'enemy-name' and not m_slot):
            row['cells'] = len(en)
            if cls == 'item-name':
                budgets = []
                for jp in u['jp_text'].split('|'):
                    if jp in item_b:
                        budgets.append(item_b[jp])
                    elif jp:
                        budgets.append(len(jp.encode('shift_jis')))
                        notes.append(f'{jp}: no table copy found, used SJIS bytes')
                real = min(budgets) if budgets else 0
                budget = int(m_cells.group(1)) if m_cells else real
                if real and budget != real:
                    notes.append(f'registry max_cells={budget} != table JP bytes={real}')
                row.update(budget_kind='menu-item', src=budget, cell_budget=budget)
            elif cls == 'spell-name':
                budget = int(m_cells.group(1)) if m_cells else spell_cell
                row.update(budget_kind='menu-spell', src=budget, cell_budget=budget)
            else:
                budget = int(m_cells.group(1)) if m_cells else enemy_cell
                row.update(budget_kind='menu-enemy', src=budget, cell_budget=budget)
            row['px_max'] = row['tail_px'] = 0
            row['overflow_px'] = row['overflow_lines'] = 0
            over = max(0, len(en) - budget)
            row['overflow_bytes'] = over
            row['fit'] = 'yes' if over == 0 and len(en) > 0 else 'no'
            stat[(row['budget_kind'], row['fit'])] += 1
            if notes:
                row['notes'] = '; '.join(notes)
            rows.append(row)
            continue

        # ---- prose / record / UI rows (byte slots; the 2 enemy rows also get the cell check)
        row['budget_kind'] = 'slot+menu' if cls == 'enemy-name' else 'slot'
        offs = sorted(slots.get(uid, ()))
        from_source = False
        if not offs:
            offs = [int(t, 16) for t in u['source_offsets'].split(';') if t.strip()]
            from_source = True
            notes.append('no corpus slot; measured from source_offsets')
        meas = []
        for o in offs:
            real, tpx = slot_info(o)
            if not real:
                continue
            m = measure_slot(en, real, table, tpx, o)
            m['off'] = o
            m['tpx'] = tpx
            meas.append(m)
        if not meas:
            row.update(fit='noslot', notes='; '.join(notes + ['no slot_spec result']))
            stat[('slot', 'noslot')] += 1
            rows.append(row)
            continue
        # binding slot = largest (enc - real); worst px/lines across all slots
        bind = max(meas, key=lambda z: (z['gap'], -z['real']))
        all_ok = all(z['gap'] <= 0 and z['overflow_px'] == 0 and z['ok_words'] for z in meas)
        if not all(z['ok_words'] for z in meas):
            notes.append('WORD PRESERVATION FAILED')
        row.update(src=bind['real'], enc_bytes=bind['enc'],
                   overflow_bytes=max(0, bind['gap']),
                   overflow_px=max(z['overflow_px'] for z in meas),
                   overflow_lines=max(z['overflow_lines'] for z in meas),
                   px_max=bind['px_max'], tail_px=bind['tpx'], lines=bind['lines'],
                   pages=bind['pages'], max_lines_page=bind['max_lines_page'], slots=len(meas),
                   slot_min=min(z['real'] for z in meas), slot_max=max(z['real'] for z in meas))
        row['lines_over_limit'] = max(0, bind['lines'] - int(line_limit)) if line_limit else ''
        if m_slot and int(m_slot.group(1)) != max(z['real'] for z in meas):
            stat['slot_mismatch'] += 1
            if len(slot_mismatch) < 12:
                slot_mismatch.append((uid, m_slot.group(1), max(z['real'] for z in meas)))
        cell_ok = True
        if cls == 'enemy-name':
            row['cells'] = len(en)
            row['cell_budget'] = enemy_cell
            cell_ok = len(en) <= enemy_cell
        row['fit'] = 'yes' if all_ok and cell_ok else 'no'
        stat[(row['budget_kind'], row['fit'])] += 1
        if from_source:
            notes.append('SOURCE-OFFSET ONLY')
        if notes:
            row['notes'] = '; '.join(notes)
        rows.append(row)

    # ---- write
    out = Path(a.out)
    with open(out, 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh, delimiter='\t', quoting=csv.QUOTE_NONE, lineterminator='\n')
        w.writerow(COLS)
        for r in rows:
            r['category'] = category(r)
            w.writerow([clean(r.get(c, '')) for c in COLS])

    # ---- summary
    print(f'wrote {out} ({len(rows)} rows)')
    fits = Counter((r['budget_kind'], r['fit']) for r in rows)
    for k in sorted(fits, key=lambda z: (z[0], z[1])):
        print(f'  {k[0]:10s} {k[1]:5s} {fits[k]}')
    if slot_mismatch:
        print(f'max_slot (registry) != image slot_spec on {stat["slot_mismatch"]} unit(s); '
              f'image is authority, e.g. {slot_mismatch[:5]}')
    over = [r for r in rows if r['fit'] == 'no']
    if over:
        ob = sorted((int(r['overflow_bytes']) for r in over), reverse=True)
        print(f'overflow units: {len(over)}; bytes over median {ob[len(ob)//2]} max {ob[0]}; '
              f'reloc_eligible among them {sum(1 for r in over if r["reloc_eligible"] == "True")}')
        top = sorted(over, key=lambda r: -int(r['overflow_bytes']))[:10]
        for r in top:
            print(f'  {r["unit_id"]} {r["class"]:18s} src={r["src"]:>4} enc={r["enc_bytes"]:>4} '
                  f'+{r["overflow_bytes"]:>3} px={r["overflow_px"]} lines={r["lines"]} '
                  f'reloc={r["reloc_eligible"]}')
        nonreloc = [r for r in over if r['reloc_eligible'] != 'True']
        print(f'overflows NOT reloc-eligible (must reword / the maintainer): {len(nonreloc)}')
        byc = Counter(r['class'] for r in nonreloc)
        print('  by class:', dict(byc.most_common()))
        cat = Counter(category(r) for r in over)
        print(f'overflow triage: short {cat["short"]} (reword target) / exhausted {cat["exhausted"]} '
              f'(deep rewrite, reloc fallback) / menu-over {cat["menu-over"]}; rule short <= '
              f'max({SHORT_ABS} B, {SHORT_FRAC:.0%} of src)')
    li = [r for r in rows if r['lines_over_limit'] != '' and int(r['lines_over_limit']) > 0]
    print(f'rows exceeding JP jp_lines=N: {len(li)} (informational: shipped legacy EN exceeds it '
          f'too; the box holds 5 lines/page and the fitter paginates)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
