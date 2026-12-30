"""name_presence gate (rewrite Phase 2): every JP name mention has its canon English in the row.

The s57 `name_presence_audit` was a review list over the 64 NAMES entries. This is the hard gate
the rewrite plan asks for, over the whole canon board (build/tr/rewrite/canon_names.tsv) and the
same unit registry the translation uses:
  for each unit whose JP names an entity of a presence kind (place, country, person, tribe,
  title, creature) the English row must carry the board's `en` or its approved `short_en`.

Hides nothing: a row that legitimately avoids the name (pronoun, "this land") fails here and is
the review list's job to explain; the rewrite fixes it or the entity is not a presence kind.
Findings go to build/tr/rewrite/name_presence_findings.tsv with JP and EN for triage.

Target English: --work TSV (unit_id, en) > build/tr/rewrite/final_en.tsv if present > the legacy
English shipped in units.tsv (baseline ratchets the legacy misses; final_en is held to the number
the ratchet says, 0 at Phase 3 exit).

  python build/name_presence_gate.py [--work final_en.tsv] [--ratchet build/gate_baselines.json]
"""
import argparse
import collections
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'build')]
import rewrite_canon as RC   # noqa: E402

KEY = 'name_presence'


def audit(board, units, smap):
    by_id = {r['entity_id']: r for r in board}
    prx = {r['entity_id']: RC.word_rx(r['en'], plural=True) for r in board if r['en'] and r['kind'] in RC.PRESENCE_KINDS}
    srxx = {r['entity_id']: (RC.word_rx(r['short_en'], plural=True)
                             if r['short_en'] and r['short_en'] != r['en'] else None)
            for r in board if r['kind'] in RC.PRESENCE_KINDS}
    out = []
    for u in units:
        enc = RC.norm_en(u['en'])
        for eid in sorted(set(RC.scan_mentions(u['jp'], smap))):
            r = by_id[eid]
            if r['kind'] not in RC.PRESENCE_KINDS:
                continue
            ok = prx[eid].search(enc) or (srxx[eid] and srxx[eid].search(enc))
            if not ok:
                out.append({'unit_id': u['unit_id'], 'entity_id': eid, 'kind': r['kind'],
                            'entity': r['en'], 'jp_form': r['jp_forms'],
                            'en': u['en'].replace('\n', ' ')})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', default=None)
    ap.add_argument('--ratchet', default=None)
    ap.add_argument('--out', default='build/tr/rewrite/name_presence_findings.tsv')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--quiet', action='store_true')
    a = ap.parse_args()
    board = RC.load_board()
    smap = RC.surface_map(board)
    units0 = RC.load_units()
    if a.selftest:
        u = next(u for u in units0 if any(u2['unit_id'] == u['unit_id'] for u2 in units0)
                 and 'Alma' in u['en'] and 'アルマ' in u['jp'])
        bad = dict(u, en='Nothing here.')
        f = audit(board, [bad], smap)
        if not f:
            print('name_presence: SELFTEST FAILED (dropped name not caught)')
            return 1
        print('name_presence: selftest OK (dropped canon name caught)')
        return 0
    label, units = RC.load_work(a.work, units0)
    f = audit(board, units, smap)
    with open(ROOT / a.out, 'w', encoding='utf-8', newline='\n') as o:
        o.write('unit_id\tentity_id\tkind\tentity\tjp_form\ten\n')
        for x in f:
            o.write('\t'.join(x.values()) + '\n')
    cnt = collections.Counter(x['entity_id'] for x in f)
    if not a.quiet:
        print(f'name_presence [{label}]: {len(f)} row(s) name a JP entity without its canon English '
              f'({len(cnt)} entities) -> {a.out}')
        if cnt:
            print('  top: ' + ', '.join(f'{k} {v}' for k, v in cnt.most_common(8)))
    if not a.ratchet:
        return 1 if f and a.work is None else 0
    base = json.loads(pathlib.Path(a.ratchet).read_text(encoding='utf-8'))
    if KEY not in base:
        print(f'  FAIL ratchet has no `{KEY}` baseline (add it: {len(f)})')
        return 1
    if len(f) > base[KEY]:
        print(f'  FAIL: {len(f)} > baseline {base[KEY]}')
        return 1
    if len(f) < base[KEY] and not a.quiet:
        print(f'  RATCHET: {len(f)} <= baseline {base[KEY]} (lower baseline to {len(f)})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
