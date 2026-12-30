"""Build/refresh the Phase 4 fit-policy tracker from build/tr/rewrite_fit.tsv.

Every overflow unit in the fit report needs an explicit disposition BEFORE Phase 4 can proceed:

    reword     marked reword target for the Phase 4 translation-lane loop (the default for a new
               overflow row; short = light reword, exhausted = deep rewrite with relocation as the
               fallback only if an honest reword still cannot carry the content)
    relocated  only after a real relocation row exists in build/tr/rewrite/reloc.tsv (proof is
               checked by fit_policy_gate.py; RELOC-HARDEN-1 must close before any row ships)

fit_policy_gate.py fails if any overflow lacks a policy row with a valid status or if the policy's
measurement snapshot is stale (final_en/rewrite_fit.tsv changed without a triage refresh).

Triage preserves `status`, `reason` and `evidence` for a unit that is still overflowing, drops rows
for units that now fit, and adds new overflows as `reword`.

    python build/rewrite_triage.py                 # refresh build/tr/rewrite/fit_policy.tsv
    python build/rewrite_triage.py --check         # exit 1 if the policy is out of sync
    python build/rewrite_triage.py --fit F --policy P
"""
from __future__ import annotations
import argparse
import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import rewrite_fit as F  # noqa: E402

DEFAULT_FIT = ROOT / 'build' / 'tr' / 'rewrite_fit.tsv'
DEFAULT_POLICY = ROOT / 'build' / 'tr' / 'rewrite' / 'fit_policy.tsv'
COLS = ['unit_id', 'class', 'budget_kind', 'category', 'src', 'enc_bytes', 'overflow_bytes',
        'overflow_pct', 'status', 'reloc_eligible', 'reason', 'evidence']
VALID = ('reword', 'relocated')


def rd(path):
    with open(path, encoding='utf-8', newline='') as fh:
        return list(csv.DictReader(fh, delimiter='\t', quoting=csv.QUOTE_NONE))


def snap(row):
    """Measurement snapshot the gate compares against the current fit report."""
    return {k: str(row.get(k, '')) for k in
            ('unit_id', 'class', 'budget_kind', 'category', 'src', 'enc_bytes', 'overflow_bytes')}


def pct(row):
    try:
        src = int(row.get('src') or 0)
        over = int(row.get('overflow_bytes') or 0)
    except ValueError:
        return ''
    return f'{100.0 * over / src:.1f}' if src else ''


def relocated_units():
    """Units whose every record offset lies inside a slot that reloc.tsv replaces."""
    import reloc_text as T
    import reloc_select as RS
    slots = [(r['src_offset'], r['src_offset'] + r['slot_bytes']) for r in T.load_manifest(T.DEFAULT_MANIFEST)]
    covered = set()
    copies = {}
    for x in RS.rd(RS.RW / 'instances.tsv'):
        if x['pristine_offset'].strip() and x['role'] in ('record', 'legacy-corpus'):
            copies.setdefault(x['unit_id'], set()).add(int(x['pristine_offset'], 16))
    for uid, offs in copies.items():
        if all(any(a <= o < b for a, b in slots) for o in offs):
            covered.add(uid)
    return covered


def make_rows(fit_rows, old):
    moved = relocated_units()
    keep = {r['unit_id']: r for r in old}
    out = []
    for r in fit_rows:
        if r.get('fit') != 'no':
            continue
        uid = r['unit_id']
        cat = r.get('category') or F.category(r)
        base = {
            'unit_id': uid, 'class': r.get('class', ''), 'budget_kind': r.get('budget_kind', ''),
            'category': cat, 'src': r.get('src', ''), 'enc_bytes': r.get('enc_bytes', ''),
            'overflow_bytes': r.get('overflow_bytes', ''), 'overflow_pct': pct(r),
            'status': 'reword', 'reloc_eligible': r.get('reloc_eligible', ''),
            'reason': '', 'evidence': '',
        }
        prev = keep.get(uid)
        if prev and prev.get('status') in VALID:
            base['status'] = prev['status']
            base['reason'] = prev.get('reason', '')
            base['evidence'] = prev.get('evidence', '')
        if uid in moved:
            base.update(status='relocated', reason='full wording kept (reloc_select.py)', evidence='reloc.tsv')
        elif base['status'] == 'relocated':
            base.update(status='reword', reason='', evidence='')
        out.append(base)
    out.sort(key=lambda z: (-int(z['overflow_bytes'] or 0), z['unit_id']))
    return out


def check_policy(fit_rows, policy_rows):
    """Returns (errors, stats). Shared semantics with fit_policy_gate.py (gate does its own check)."""
    over = {r['unit_id']: r for r in fit_rows if r.get('fit') == 'no'}
    pol = {r['unit_id']: r for r in policy_rows}
    errors = []
    for uid in sorted(set(over) - set(pol)):
        errors.append(f'unmarked overflow {uid} ({over[uid].get("category","?")}, '
                      f'+{over[uid].get("overflow_bytes","?")} B)')
    for uid in sorted(set(pol) - set(over)):
        errors.append(f'stale policy row {uid}: not an overflow in the fit report')
    for uid in sorted(set(pol) & set(over)):
        row, cur = pol[uid], over[uid]
        if row.get('status') not in VALID:
            errors.append(f'{uid}: invalid status {row.get("status")!r}')
        exp = snap(cur)
        got = {k: row.get(k, '') for k in exp}
        if got != exp:
            diff = [k for k in exp if got[k] != exp[k]]
            errors.append(f'{uid}: stale snapshot on {",".join(diff)} (rerun rewrite_triage.py)')
    stats = {
        'overflow': len(over), 'policy': len(pol),
        'reword': sum(1 for r in policy_rows if r.get('status') == 'reword'),
        'relocated': sum(1 for r in policy_rows if r.get('status') == 'relocated'),
        'short': sum(1 for r in policy_rows if r.get('category') == 'short'),
        'exhausted': sum(1 for r in policy_rows if r.get('category') == 'exhausted'),
    }
    return errors, stats


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--fit', default=str(DEFAULT_FIT))
    ap.add_argument('--policy', default=str(DEFAULT_POLICY))
    ap.add_argument('--check', action='store_true', help='do not write; exit 1 if out of sync')
    a = ap.parse_args()
    fit_p, pol_p = pathlib.Path(a.fit), pathlib.Path(a.policy)
    if not fit_p.exists():
        print(f'rewrite_triage: fit report missing: {fit_p}')
        return 1
    fit_rows = rd(fit_p)
    old = rd(pol_p) if pol_p.exists() else []
    if a.check:
        errors, st = check_policy(fit_rows, old)
        for e in errors[:15]:
            print('  ' + e)
        print(f'{"FAIL" if errors else "PASS"} rewrite_triage --check: overflow={st["overflow"]} '
              f'policy={st["policy"]} reword={st["reword"]} relocated={st["relocated"]} '
              f'errors={len(errors)}')
        return 0 if not errors else 1
    rows = make_rows(fit_rows, old)
    pol_p.parent.mkdir(parents=True, exist_ok=True)
    with open(pol_p, 'w', encoding='utf-8', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, delimiter='\t', quoting=csv.QUOTE_NONE,
                           lineterminator='\n', extrasaction='ignore')
        w.writeheader()
        for r in rows:
            w.writerow({k: str(r.get(k, '')).replace('\t', ' ').replace('\n', ' ') for k in COLS})
    old_ids = {r['unit_id'] for r in old}
    new_ids = {r['unit_id'] for r in rows}
    errors, st = check_policy(fit_rows, rows)
    nreloc = sum(1 for r in rows if r['reloc_eligible'] == 'True')
    print(f'wrote {pol_p} ({len(rows)} rows): reword={st["reword"]} relocated={st["relocated"]} '
          f'short={st["short"]} exhausted={st["exhausted"]} '
          f'new={len(new_ids - old_ids)} resolved={len(old_ids - new_ids)} '
          f'reloc_eligible={nreloc}')
    if errors:
        for e in errors[:10]:
            print('  policy error: ' + e)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
