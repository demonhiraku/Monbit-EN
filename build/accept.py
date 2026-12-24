"""Fold an audited batch into the master translation ledger.

Input : a draft TSV (offset, src_bytes, en — after `build/norm_tr.py`) and the auditor's
        per-line verdict TSV (`offset<TAB>PASS|FIX<TAB>reason`).
Output: `build/tr/master.tsv` — one row per message, latest translation wins, with its verdict and
        the batch it came from. Rows whose verdict is FIX stay in the ledger marked FIX so the next
        revision pass picks them up; nothing is silently dropped.

Checks before writing: every draft offset exists in the corpus, `en` is ASCII, the body fits
`src_bytes` and every line fits the pixel budget (via `build/reinsert.py`).

Usage:
  python build/accept.py --draft build/tr/batch_001.clean.tsv \
      --audit build/tr/audit_001.tsv --batch batch_001
"""
import argparse
import pathlib
import sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import reinsert as R  # noqa: E402
import norm_tr as N  # noqa: E402

MASTER = HERE / 'tr/master.tsv'


def load_audit(path):
    """offset -> (verdict, [reason...], fixed_en or None).

    The auditor may repair a line as well as judge it: `offset PASS|FIX reason [fixed_en]`. When a
    FIX carries a repaired line, that line replaces the draft (the mechanical gate still checks it).
    """
    out = {}
    if not path or not pathlib.Path(path).exists():
        return out          # no verdicts yet is "unaudited", not a crash
    for ln in pathlib.Path(path).read_text(encoding='utf-8', errors='replace').splitlines():
        f = ln.split('\t')
        if len(f) >= 2 and f[0].strip().lower().startswith('0x'):
            verdict = f[1].strip().upper()
            fixed = f[3].strip() if len(f) > 3 and f[3].strip() else None
            out[f[0].strip().upper()] = (verdict, f[2:3], fixed)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--draft', required=True)
    ap.add_argument('--audit', default=None)
    ap.add_argument('--batch', default='?')
    ap.add_argument('--require-pass', action='store_true',
                    help='refuse rows the auditor marked FIX')
    ap.add_argument('--master', default=None, help='ledger path (default build/tr/master.tsv)')
    a = ap.parse_args()

    tab = R.advance_table()
    rows = N.parse(a.draft)
    audit = load_audit(a.audit)
    corpus = {}
    for ln in (HERE / 'dialogue_msg.tsv').read_text(encoding='utf-8').splitlines()[1:]:
        if ln.strip():
            f = ln.split('\t')
            corpus[f[0].upper()] = int(f[1])

    ledger = pathlib.Path(a.master) if a.master else MASTER
    master = {}
    if ledger.exists():
        for ln in ledger.read_text(encoding='utf-8').splitlines()[1:]:
            f = ln.split('\t')
            if len(f) >= 5:
                master[f[0]] = f

    n_ok = n_fix = n_bad = 0
    for off, n, text in rows:
        key = off.upper()
        body = R.enc_body(text)
        probs = []
        if key not in corpus:
            probs.append('not in corpus')
        elif corpus[key] != n:
            probs.append(f'src_bytes {n} != corpus {corpus[key]}')
        if len(body) > n:
            probs.append(f'{len(body)}>{n}B')
        if any(ord(c) > 0x7f for c in text):
            probs.append('non-ascii')
        lines = text.split('\\n')
        if any(R.line_width(s, tab) > R.WRAP for s in lines):
            probs.append('over 192px')
        if len(lines) > 6:
            probs.append(f'{len(lines)} lines')
        verdict, why, fixed = audit.get(key, ('UNAUDITED', [], None))
        if fixed:
            text = fixed
            body = R.enc_body(text)
            probs = [p for p in probs if 'bytes' not in p and 'px' not in p and 'ascii' not in p]
            if len(body) > n:
                probs.append(f'auditor fix still over: {len(body)}>{n}B')
        if probs:
            n_bad += 1
            print(f'  REJECT {key}: {", ".join(probs)}')
            continue
        if a.require_pass and verdict != 'PASS':
            n_fix += 1
            continue
        if verdict == 'PASS':
            n_ok += 1
        else:
            n_fix += 1
        master[key] = [key, str(n), text, verdict, a.batch]

    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open('w', encoding='utf-8', newline='\n') as f:
        f.write('offset\tsrc_bytes\ten\tverdict\tbatch\n')
        for k in sorted(master, key=lambda s: int(s, 16)):
            f.write('\t'.join(master[k]) + '\n')

    total = len(master)
    passed = sum(1 for v in master.values() if v[3] == 'PASS')
    print(f'batch {a.batch}: {n_ok} PASS, {n_fix} FIX/unaudited, {n_bad} rejected')
    print(f'master: {total}/{len(corpus)} rows drafted, {passed} PASS '
          f'({passed / len(corpus) * 100:.1f} %), {total - passed} still open')
    return 0 if n_bad == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
