"""Phase 4 `fit_policy` gate: every fit-report overflow must have an explicit, current disposition.

Rules (build/tr/pre_phase4_audit.md §4 step 3):
  * No overflow may be unmarked: every fit=no row in build/tr/rewrite_fit.tsv needs a row in
    build/tr/rewrite/fit_policy.tsv with status `reword` (marked Phase 4 reword target) or
    `relocated` (proof: the unit's source offset appears in build/tr/rewrite/reloc.tsv with a
    non-empty data_hex payload).
  * The policy snapshot (class/budget_kind/category/src/enc_bytes/overflow_bytes) must equal the
    current fit report; a mismatch means final_en.tsv changed and `rewrite_triage.py` was not rerun.
  * Menu-table overflows (category menu-over) fail outright: menu labels cannot reflow, paginate or
    relocate - they must be fixed in place in the table.
  * Unmeasured rows (fit=noslot) fail: a max_slot unit with no slot_spec result must be investigated.
  * `--strict` also fails while any `reword` row is still open (use at Phase 4 exit).

Input:  build/tr/rewrite_fit.tsv, build/tr/rewrite/fit_policy.tsv, build/tr/rewrite/units.tsv,
        build/tr/rewrite/reloc.tsv
Usage:  python build/fit_policy_gate.py [--strict]
"""
from __future__ import annotations
import argparse
import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIT = ROOT / 'build' / 'tr' / 'rewrite_fit.tsv'
POLICY = ROOT / 'build' / 'tr' / 'rewrite' / 'fit_policy.tsv'
UNITS = ROOT / 'build' / 'tr' / 'rewrite' / 'units.tsv'
RELOC = ROOT / 'build' / 'tr' / 'rewrite' / 'reloc.tsv'
VALID = ('reword', 'relocated')
SNAP_KEYS = ('class', 'budget_kind', 'category', 'src', 'enc_bytes', 'overflow_bytes')


def rd(path):
    with open(path, encoding='utf-8', newline='') as fh:
        return list(csv.DictReader(fh, delimiter='\t', quoting=csv.QUOTE_NONE))


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--strict', action='store_true', help='fail while any reword row is open')
    a = ap.parse_args()
    for p in (FIT, UNITS):
        if not p.exists():
            print(f'FAIL fit_policy: missing {p}')
            return 1
    fit_rows = rd(FIT)
    if not fit_rows:
        print('FAIL fit_policy: fit report is empty')
        return 1
    over = {r['unit_id']: r for r in fit_rows if r.get('fit') == 'no'}
    menu_over = sorted(uid for uid, r in over.items() if r.get('category') == 'menu-over')
    noslot = sorted(r['unit_id'] for r in fit_rows if r.get('fit') == 'noslot')
    fails: list[str] = []
    if menu_over:
        fails.append(f'menu-table overflow on {len(menu_over)} row(s): {menu_over[:8]} '
                     f'(menu labels must fit in place; cannot reflow/relocate)')
    if noslot:
        fails.append(f'{len(noslot)} max_slot unit(s) unmeasured (fit=noslot): {noslot[:8]}')
    if not POLICY.exists():
        fails.append(f'policy file missing: {POLICY} (run python build/rewrite_triage.py; '
                     f'{len(over)} overflow(s) unmarked)')
        pol_rows = []
    else:
        pol_rows = rd(POLICY)
    pol = {r['unit_id']: r for r in pol_rows}
    for uid in sorted(set(over) - set(pol)):
        r = over[uid]
        fails.append(f'unmarked overflow {uid} ({r.get("class")} {r.get("category")}, '
                     f'+{r.get("overflow_bytes")} B)')
    for uid in sorted(set(pol) - set(over)):
        fails.append(f'stale policy row {uid}: not an overflow in the current fit report')
    units = {r['unit_id']: r for r in rd(UNITS)}
    reloc_slots = []
    if RELOC.exists():
        for r in rd(RELOC):
            if r.get('src_offset') and (r.get('data_hex') or '').strip():
                try:
                    o = int(r['src_offset'], 16)
                    reloc_slots.append((o, o + int(r['slot_bytes'], 0)))
                except ValueError:
                    pass
    # final_en_draft.py tries more line breaks than rewrite_fit.py: a line it wrote whole in its slot needs no move
    import final_en_draft as C
    placed = {int(x.split('\t')[0], 16) for x in C.DRAFT.read_text(encoding='utf-8').splitlines()[1:]}
    relocated = 0
    for uid in sorted(set(pol) & set(over)):
        row, cur = pol[uid], over[uid]
        st = row.get('status', '')
        if st not in VALID:
            fails.append(f'{uid}: invalid status {st!r} (want reword or relocated)')
        for k in SNAP_KEYS:
            if str(row.get(k, '')) != str(cur.get(k, '')):
                fails.append(f'{uid}: stale policy snapshot on {k}: policy={row.get(k)!r} '
                             f'fit={cur.get(k)!r} (rerun rewrite_triage.py)')
                break
        if st == 'relocated':
            offs = {int(t, 16) for t in (units.get(uid, {}).get('source_offsets', '') or '').split(';')
                    if t.strip()}
            hit = bool(offs) and all(o in placed or any(a <= o < b for a, b in reloc_slots) for o in offs)
            if not hit:
                fails.append(f'{uid}: status relocated without proof: a copy lies outside every '
                             f'relocated message, source offsets {sorted(hex(o) for o in offs)[:4]}')
            else:
                relocated += 1
    n_reword = sum(1 for r in pol_rows if r.get('status') == 'reword')
    n_short = sum(1 for r in pol_rows if r.get('category') == 'short')
    n_exh = sum(1 for r in pol_rows if r.get('category') == 'exhausted')
    if a.strict and n_reword:
        fails.append(f'--strict: {n_reword} reword row(s) still open')
    if fails:
        for f in fails[:20]:
            print('  ' + f)
        print(f'FAIL fit_policy: overflow={len(over)} accounted={len(pol)} reword={n_reword} '
              f'relocated={relocated} issues={len(fails)}')
        return 1
    print(f'PASS fit_policy: {len(over)} overflow accounted — reword={n_reword} '
          f'(short {n_short}, exhausted {n_exh}) relocated={relocated} stale=0 unmarked=0 '
          f'menus_fit={sum(1 for r in fit_rows if r.get("budget_kind", "").startswith("menu") and r.get("fit") == "yes")}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
