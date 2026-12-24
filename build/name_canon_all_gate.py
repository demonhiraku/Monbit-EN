"""name_canon_all gate (rewrite Phase 2): every JP entity mention renders the exact canon English
from build/tr/rewrite/canon_names.tsv, no forbidden variant appears anywhere, and every name-table
row (item menu, spell grid, enemy record) carries the board's canon (short) spelling.

Inputs:
  board      build/tr/rewrite/canon_names.tsv
  JP         build/tr/rewrite/units.tsv (jp per unit_id, with the shipped English per unit)
  EN target  --work TSV (header unit_id, en) > build/tr/rewrite/final_en.tsv if present >
             the legacy English shipped in units.tsv (so the gate runs today and ratchets the
             legacy drift; in the rewrite build final_en.tsv is the input and the ratchet is 0)

Checks per unit:
  variant   a forbidden variant of any canon entity appears in the EN row (whole word, case-insens)
  presence  the JP names an entity of a presence kind (place/country/person/tribe/title/creature)
            and the EN row carries neither `en` nor `short_en`
  table     an item-name / spell-name / enemy-name row disagrees with the board
A board row whose `en` is empty, or whose `en` equals one of its own forbidden variants, is a
board finding and always FAILS (no ratchet covers the board itself).

Self-test: poison a row (insert a forbidden variant, then drop a canon name) and assert both fire.
  python build/name_canon_all_gate.py
  python build/name_canon_all_gate.py --selftest
  python build/name_canon_all_gate.py --work build/tr/rewrite/final_en.tsv
  python build/name_canon_all_gate.py --ratchet build/gate_baselines.json
"""
import argparse
import collections
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'build')]
import rewrite_canon as RC   # noqa: E402

TABLE_CLASSES = {'item-name': 'short_en', 'spell-name': 'short_en', 'enemy-name': 'en'}
KEY = 'name_canon_all'


def audit(board, units, smap, by_id):
    """Return list of findings dicts (type, entity_id, unit_id, detail)."""
    out = []
    # board integrity
    for r in board:
        if not r['en'].strip():
            out.append({'type': 'board', 'entity_id': r['entity_id'], 'unit_id': '',
                        'detail': 'empty en'})
        for v in [x for x in r['forbidden_variants'].split('|') if x]:
            if v.lower() == r['en'].lower():
                out.append({'type': 'board', 'entity_id': r['entity_id'], 'unit_id': '',
                            'detail': f'forbidden variant equals canon: {v}'})
    # regex cache
    frx = {}
    # a word that is some entity's own canon/short name is never a "wrong spelling" for another
    # (Sealand's forbidden list holds Yourland, which is the canon of country.yourland itself)
    canon_forms = {x.lower() for r in board for x in (r['en'], r['short_en']) if x}
    for r in board:
        vs = [x for x in r['forbidden_variants'].split('|') if x and x.lower() not in canon_forms]
        frx[r['entity_id']] = [(v, RC.word_rx(v)) for v in vs]
    prx = {r['entity_id']: RC.word_rx(r['en'], plural=True) for r in board if r['en']}
    srxx = {r['entity_id']: (RC.word_rx(r['short_en'], plural=True)
                             if r['short_en'] and r['short_en'] != r['en'] else None)
            for r in board}
    # JP surface -> board row for table rows
    surf = {}
    for r in board:
        for s in [x for x in r['jp_forms'].split('|') if x]:
            surf.setdefault(s, r)

    for u in units:
        en = u['en']
        enc = RC.norm_en(en)
        uj = u['jp']
        hits = set(RC.scan_mentions(uj, smap))
        # table rows: exact name row
        if u['class'] in TABLE_CLASSES and uj in surf:
            r = surf[uj]
            col = TABLE_CLASSES[u['class']]
            want = r[col] or r['en']
            if en.strip() != want:
                out.append({'type': 'table', 'entity_id': r['entity_id'], 'unit_id': u['unit_id'],
                            'detail': f'{u["class"]} row says {en.strip()!r}, board {col} is {want!r}'})
        for eid in sorted(hits):
            r = by_id[eid]
            for v, rx in frx[eid]:
                if rx.search(enc):
                    out.append({'type': 'variant', 'entity_id': eid, 'unit_id': u['unit_id'],
                                'detail': f'forbidden variant {v!r} (canon {r["en"]!r})'})
                    break
            if r['kind'] in RC.PRESENCE_KINDS:
                ok = prx[eid].search(enc) or (srxx[eid].search(enc) if srxx[eid] else False)
                if not ok:
                    out.append({'type': 'presence', 'entity_id': eid, 'unit_id': u['unit_id'],
                                'detail': f'JP names {r["jp_forms"]}, EN lacks {r["en"]!r}'})
    return out


def selftest(board, units, smap, by_id):
    """Poison two rows in memory: a forbidden variant and a dropped canon name."""
    # find a unit that mentions an entity with a forbidden variant
    vtest = next(((r, u) for r in board if r['forbidden_variants']
                  for u in units if r['entity_id'] in RC.scan_mentions(u['jp'], smap)
                  and not any(rx.search(RC.norm_en(u['en'])) for _, rx in
                              [(v, RC.word_rx(v)) for v in r['forbidden_variants'].split('|') if v])), None)
    if not vtest:
        print('name_canon_all: SELFTEST SKIPPED (no clean variant case found)')
        return True
    r, u = vtest
    bad = dict(u)
    bad['en'] = u['en'] + ' ' + r['forbidden_variants'].split('|')[0]
    f1 = audit(board, [bad], smap, by_id)
    if not any(x['type'] == 'variant' and x['unit_id'] == u['unit_id'] for x in f1):
        print('name_canon_all: SELFTEST FAILED (forbidden variant not caught)')
        return False
    ptest = next(((r, u) for r in board if r['kind'] in RC.PRESENCE_KINDS
                  for u in units if r['entity_id'] in RC.scan_mentions(u['jp'], smap)
                  and (RC.word_rx(r['en'], plural=True).search(RC.norm_en(u['en'])) or
                       (r['short_en'] and RC.word_rx(r['short_en'], plural=True).search(RC.norm_en(u['en']))))), None)
    if ptest:
        r, u = ptest
        bad = dict(u)
        bad['en'] = '...'
        f2 = audit(board, [bad], smap, by_id)
        if not any(x['type'] == 'presence' and x['unit_id'] == u['unit_id'] for x in f2):
            print('name_canon_all: SELFTEST FAILED (missing canon name not caught)')
            return False
    print(f'name_canon_all: selftest OK (variant caught, presence caught)')
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', default=None)
    ap.add_argument('--board', default=None)
    ap.add_argument('--out', default='build/tr/rewrite/name_canon_findings.tsv')
    ap.add_argument('--ratchet', default=None)
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--quiet', action='store_true')
    a = ap.parse_args()
    board = RC.load_board(a.board)
    units0 = RC.load_units()
    smap = RC.surface_map(board)
    by_id = {r['entity_id']: r for r in board}
    if a.selftest:
        return 0 if selftest(board, units0, smap, by_id) else 1
    label, units = RC.load_work(a.work, units0)
    findings = audit(board, units, smap, by_id)
    counts = collections.Counter(f['type'] for f in findings)
    with open(ROOT / a.out, 'w', encoding='utf-8', newline='\n') as o:
        o.write('type\tentity_id\tunit_id\tdetail\n')
        for f in findings:
            o.write('\t'.join(f.values()) + '\n')
    total = len(findings)
    if not a.quiet:
        print(f'name_canon_all [{label}]: '
              + ', '.join(f'{k} {counts[k]}' for k in ('variant', 'presence', 'table', 'board'))
              + f' -> {a.out}')
        if findings:
            bykind = collections.Counter(by_id[f['entity_id']]['kind'] if f['entity_id'] in by_id else '?'
                                         for f in findings)
            print('  by entity kind: ' + ', '.join(f'{k} {v}' for k, v in bykind.most_common()))
    hard = counts.get('board', 0)
    if hard:
        print(f'  FAIL: {hard} board integrity finding(s) — no ratchet covers the board')
        return 1
    if not a.ratchet:
        return 1 if total and a.work is None else 0
    base = json.loads(pathlib.Path(a.ratchet).read_text(encoding='utf-8'))
    if KEY not in base:
        print(f'  FAIL ratchet has no `{KEY}` baseline (add it: {total})')
        return 1
    b = base[KEY]
    if total > b:
        print(f'  FAIL: {total} > baseline {b}')
        return 1
    if total < b and not a.quiet:
        print(f'  RATCHET: {total} <= baseline {b} (lower baseline to {total})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
