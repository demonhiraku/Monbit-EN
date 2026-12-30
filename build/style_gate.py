"""style_gate (rewrite Phase 2): style rules from rewrite_plan.md Phase 2, rule 6, plus the
name-board style sanity check.

Checks (target = rewrite final_en per unit_id; until that exists, the legacy English in units.tsv,
so the gate runs today and ratchets legacy damage):
  honorific-suffix   -san -chan -sama -dono -kun -senpai -sempai left in an English row
  honorific-title    Mr./Mrs./Ms. in an English row
  raw-japanese       kana or kanji in an English row (untranslated leak)
Board checks (always hard, no ratchet):
  board-ascii        every canon en/short_en is printable ASCII
  board-honorific    no canon name contains a banned honorific form
Allowlist: build/tr/rewrite/style_allowlist.tsv (unit_id, rule, reason, approved) — a row is
skipped only when approved == yes (the maintainer's explicit approval, recorded per unit_id). An allowed
honorific must also stay: a listed row whose rewrite lost it is `honorific-missing`.

Self-test: poison a row with "Gheel-sama" and with a kanji; assert both are caught.
  python build/style_gate.py [--selftest] [--work final_en.tsv] [--ratchet build/gate_baselines.json]
"""
import argparse
import collections
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'build')]
import rewrite_canon as RC   # noqa: E402

KEY = 'style_gate'
ALLOW = ROOT / 'build/tr/rewrite/style_allowlist.tsv'
RULES = [
    ('honorific-suffix', re.compile(r'-(san|chan|sama|dono|kun|senpai|sempai)\b', re.I)),
    ('honorific-title', re.compile(r'\b(Mr|Mrs|Ms)\.\s')),
    ('raw-japanese', re.compile(r'[\u3040-\u30ff\u4e00-\u9fff]')),
]


def load_allowlist():
    ok = set()
    if ALLOW.exists():
        for ln in ALLOW.read_text(encoding='utf-8').replace('\r', '').splitlines()[1:]:
            f = ln.split('\t')
            if len(f) >= 4 and f[3].strip().lower() in ('yes', 'approved'):
                ok.add((f[0], f[1]))
    return ok


def audit(board, units, allow):
    out = []
    for r in board:
        for col in ('en', 'short_en'):
            v = r[col]
            if v and not all(0x20 <= ord(c) < 0x7F for c in v):
                out.append({'type': 'board-ascii', 'entity_id': r['entity_id'], 'unit_id': '',
                            'detail': f'{col} is not printable ASCII: {v!r}'})
            if v and any(rx.search(v) for _, rx in RULES[:2]):
                out.append({'type': 'board-honorific', 'entity_id': r['entity_id'], 'unit_id': '',
                            'detail': f'{col} carries an honorific: {v!r}'})
    for u in units:
        en = u['en']
        if (u['unit_id'], RULES[0][0]) in allow and not RULES[0][1].search(en):
            out.append({'type': 'honorific-missing', 'entity_id': '', 'unit_id': u['unit_id'], 'detail': f'approved honorific gone: {en[:70]!r}'})
        for rule, rx in RULES:
            if (u['unit_id'], rule) in allow:
                continue
            m = rx.search(en)
            if m:
                out.append({'type': rule, 'entity_id': '', 'unit_id': u['unit_id'],
                            'detail': f'{m.group(0)!r} in: {en[:70]!r}'})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', default=None)
    ap.add_argument('--ratchet', default=None)
    ap.add_argument('--out', default='build/tr/rewrite/style_findings.tsv')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--quiet', action='store_true')
    a = ap.parse_args()
    board = RC.load_board()
    units0 = RC.load_units()
    allow = load_allowlist()
    if a.selftest:
        bad = [dict(units0[0], en='Gheel-sama and a dragon がいた'), dict(units0[1], en='Mr. Smith')]
        f = audit(board, bad, set())
        got = {x['type'] for x in f if x['unit_id'] in (units0[0]['unit_id'], units0[1]['unit_id'])}
        need = {'honorific-suffix', 'raw-japanese', 'honorific-title'}
        if not need <= got:
            print(f'style_gate: SELFTEST FAILED (caught {sorted(got)})')
            return 1
        k = (units0[0]['unit_id'], 'honorific-suffix')
        kept, lost = (audit(board, [dict(units0[0], en=t)], {k}) for t in ('Gheel-sama!', 'Lord Gheel!'))
        if any(x['unit_id'] for x in kept) or 'honorific-missing' not in {x['type'] for x in lost}:
            print('style_gate: SELFTEST FAILED (allowed honorific)')
            return 1
        print('style_gate: selftest OK (suffix, title, kana, allowed honorific kept / lost)')
        return 0
    label, units = RC.load_work(a.work, units0)
    f = audit(board, units, allow)
    counts = collections.Counter(x['type'] for x in f)
    with open(ROOT / a.out, 'w', encoding='utf-8', newline='\n') as o:
        o.write('type\tentity_id\tunit_id\tdetail\n')
        for x in f:
            o.write('\t'.join(x.values()) + '\n')
    total = len(f)
    if not a.quiet:
        print(f'style_gate [{label}]: '
              + ', '.join(f'{k} {counts[k]}' for k in [*(k for k, _ in RULES), 'honorific-missing']) + f' -> {a.out}')
    hard = counts.get('board-ascii', 0) + counts.get('board-honorific', 0)
    if hard:
        print(f'  FAIL: {hard} board style finding(s) — no ratchet covers the board')
        return 1
    if not a.ratchet:
        return 1 if total and a.work is None else 0
    base = json.loads(pathlib.Path(a.ratchet).read_text(encoding='utf-8'))
    if KEY not in base:
        print(f'  FAIL ratchet has no `{KEY}` baseline (add it: {total})')
        return 1
    if total > base[KEY]:
        print(f'  FAIL: {total} > baseline {base[KEY]}')
        return 1
    if total < base[KEY] and not a.quiet:
        print(f'  RATCHET: {total} <= baseline {base[KEY]} (lower baseline to {total})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
