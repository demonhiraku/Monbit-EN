"""Preflight: static TSV checks before any image I/O.

Runs first in rec_assemble.sh and disc_only_assemble.sh. Exits non-zero on failures.

Checks:
  1. SHAPE: every row has offset/src_bytes/en; offsets parse as hex and are unique.
  2. NO EMPTY BODY: a row whose `en` encodes to empty (blank box = softlock shape).
  3. SPAN OVERLAP: rows sorted by offset; any row whose span crosses the next is a failure.
  4. BUDGET: per-row need vs src_bytes; reports worst offenders (informational, NOT a failure).
  5. Merge shadowing: how many draft definitions lose, and which draft files win nothing.

Usage:
  python build/preflight.py --work <work.tsv> --dict <dict.bin> [--quick] [--seed-defects]

--quick: skip budget check (item 4, the only slow check).
--seed-defects: seed defects to prove checks 1-3 fire.
--seed-dup: seed duplicate offset.
--seed-cross: seed span overlap.
--seed-empty: seed empty body.
"""
import argparse
import bisect
import pathlib
import sys

# Load from workspace path
ROOT = pathlib.Path(__file__).parent.parent
WORK_PATH = ROOT / 'build' / 'tr' / 'en_all_rec.tsv'
DICT_PATH = WORK_PATH.parent / 'dte_dict_rec96.bin'
PROVENANCE_PATH = WORK_PATH.parent / 'corpus.provenance.tsv'


def load_tsv(path):
    """Read TSV: offset, src_bytes, en. The raw tokens are kept so SHAPE can validate the *file*
    rather than re-validating the parse it just did."""
    p = pathlib.Path(path)
    lines = p.read_text(encoding='utf-8', errors='replace').replace('\r', '').splitlines()
    if not lines:
        raise ValueError(f'{path} is empty')
    rows = []
    for ln, line in enumerate(lines):
        if not line.strip():
            continue
        f = line.split('\t')
        if ln == 0 and f[0].lower().startswith('offset'):
            continue  # skip header
        if len(f) < 3:
            print(f'STOP: malformed row at line {ln + 1} (expected offset<TAB>src_bytes<TAB>en)')
            return None, None, None
        raw_off, raw_n = f[0].strip(), f[1].strip()
        try:
            off, n = int(raw_off, 0), int(raw_n)
        except ValueError:
            print(f'STOP: malformed row at line {ln + 1}: offset {raw_off!r} / src_bytes {raw_n!r} '
                  f'do not parse as numbers')
            return None, None, None
        rows.append(dict(off=off, n=n, en=f[2], raw_off=raw_off))
    return rows, lines, p


def check_shape(rows):
    """Check 1: every row has offset/src_bytes/en; offsets are valid hex and unique."""
    errors = []
    seen_offs = set()
    for r in rows:
        raw = r.get('raw_off', '')
        body = raw[2:] if raw.lower().startswith('0x') else raw
        if not body or any(c not in '0123456789abcdefABCDEF' for c in body):
            errors.append(f'offset is not hex: {raw!r}')
            continue
        if not r['en'].strip():
            errors.append(f'EMPTY TEXT: 0x{r["off"]:06X} has no `en` at all')
        if not isinstance(r['n'], int) or r['n'] < 0:
            errors.append(f'BAD src_bytes at 0x{r["off"]:06X}: {r["n"]!r}')
        if r['off'] in seen_offs:
            errors.append(f'DUPLICATE OFFSET: 0x{r["off"]:06X}')
        seen_offs.add(r['off'])
    if errors:
        return errors, False
    return [], True


def check_empty_body(rows, dict_bytes):
    """Check 2: no row whose `en` encodes to empty."""
    if dict_bytes is None:
        print('STOP: cannot check empty body without dictionary')
        return ['STOP: missing dictionary'], False
    
    try:
        import reinsert as R
        import dte_compress as D
    except ImportError as e:
        print(f'STOP: cannot import build modules: {e}')
        return [f'STOP: import error: {e}'], False
    
    errors = []
    for r in rows:
        en = D._normalize(r['en'])
        try:
            body = R.enc_body(D._normalize(en))
        except ValueError:
            # non-ASCII slipped through: the gates catch it later
            continue
        if not body:
            errors.append(f'EMPTY BODY: 0x{r["off"]:06X} encodes to nothing (en={r["en"][:50]!r})')
    if errors:
        return errors, False
    return [], True


def check_span_overlap(rows):
    """Check 3: no two rows' spans overlap (a row overwrote the next record)."""
    errors = []
    if not rows:
        return errors, True
    # Sort by offset
    sorted_rows = sorted(rows, key=lambda r: r['off'])
    for i, r in enumerate(sorted_rows):
        # +1: the body is followed by its terminator, and that byte belongs to this record too.
        end_i = r['off'] + r['n'] + 1
        if i + 1 < len(sorted_rows):
            next_off = sorted_rows[i + 1]['off']
            if end_i > next_off:
                errors.append(f'SPAN OVERLAP: 0x{r["off"]:06X} body+terminator ends {end_i:#08X}, '
                              f'past the next record at 0x{next_off:06X}')
    return errors, len(errors) > 0


def check_budget(rows, dict_bytes):
    """Check 4: per-row budget using dte_fit's own compress(enc_body(en))."""
    if dict_bytes is None:
        print('STOP: cannot check budget without dictionary')
        return ['STOP: missing dictionary'], False
    
    try:
        import reinsert as R
        import dte_compress as D
    except ImportError as e:
        print(f'STOP: cannot import build modules: {e}')
        return [f'STOP: import error: {e}'], False
    
    over = []
    not_ascii = 0
    for r in rows:
        en = D._normalize(r['en'])
        pages = en.split('{1E}')
        # need = sum(len(encode_body_min(page))) over en split on {1E}, + 2 bytes per extra page
        need = 0
        try:
            for page in pages:
                need += len(D.encode_body_min(page.encode('ascii'), dict_bytes))
        except (UnicodeEncodeError, ValueError):
            # a non-ASCII page is somebody else's failure (the text gates); do not crash preflight
            not_ascii += 1
            continue
        need += (len(pages) - 1) * 2  # 2 bytes per page break (0x0D 0x1E)
        if need > r['n']:
            over.append((r['off'], r['n'], need, r['en']))
    if not_ascii:
        print(f'INFO 4. BUDGET: {not_ascii} row(s) skipped (non-ASCII; the text gates own that)')
    return over, len(over) > 0


def check_merge_shadowing(rows):
    """Check 5: merge shadowing - which drafts win what, and which win nothing.

    Columns are `offset / source_file / definers / shadowed_by_rank / other_definers`, where
    `other_definers` is the comma-separated list of the drafts that LOST that offset. A draft that
    only ever appears in that column shipped no text at all - that is the thing worth naming.
    """
    p = pathlib.Path(PROVENANCE_PATH)
    if not p.exists():
        return ['provenance file missing; shadowing unknown'], True
    lines = p.read_text(encoding='utf-8', errors='replace').replace('\r', '').splitlines()
    winners, losers, shadowed, rows_seen = {}, set(), 0, 0
    for line in lines[1:]:
        if not line.strip():
            continue
        f = line.split('\t')
        if len(f) < 5:
            continue
        rows_seen += 1
        if f[1]:
            winners[f[1]] = winners.get(f[1], 0) + 1
        for name in f[4].split(','):
            name = name.strip()
            if name:
                losers.add(name)
        try:
            if int(f[3] or 0) > 0:
                shadowed += 1
        except ValueError:
            pass
    lost = sorted(losers - set(winners))
    msg = (f'SHADOWED: {shadowed}/{rows_seen} rows had a losing definition; '
           f'{len(winners)} draft file(s) win, {len(lost)} win nothing'
           + (': ' + ', '.join(lost) if lost else ''))
    # informational only - never a failure
    return [msg], True


def seed_defects(rows, seed_dup=False, seed_cross=False, seed_empty=False, dict_bytes=None):
    """Seed defects to prove checks 1-3 fire."""
    # Seed duplicate offset
    if seed_dup and rows:
        dup = rows[0].copy()
        dup['off'] = rows[0]['off']
        rows.append(dup)
        print('seeded duplicate offset')
    elif seed_dup:
        print('seed-dup requires --seed-defects or a real work set')
    
    # Seed span overlap
    if seed_cross and len(rows) > 1:
        r1 = sorted(rows, key=lambda x: x['off'])[0]
        r2 = sorted(rows, key=lambda x: x['off'])[1]
        overlap_len = r2['off'] - (r1['off'] + r1['n'])
        r1['n'] = r1['n'] + overlap_len + 1
        rows = list(rows)
        for r in rows:
            if r['off'] == r1['off']:
                r['n'] = r1['n']
                break
        print('seeded span overlap')
    elif seed_cross:
        print('seed-cross requires --seed-defects or a real work set')
    
    # Seed empty body
    if seed_empty and dict_bytes is not None:
        r_empty = dict(off=0xFF0000, n=0, en='')
        rows.append(r_empty)
        print('seeded empty body')
    elif seed_empty:
        print('seed-empty requires --seed-defects or a real work set')
    
    return rows


def main():
    ap = argparse.ArgumentParser(description='Preflight: static TSV checks')
    ap.add_argument('--work', default=str(WORK_PATH), help='work TSV')
    ap.add_argument('--dict', default=str(DICT_PATH), help='dictionary bytes')
    ap.add_argument('--quick', action='store_true', help='skip budget check (item 4)')
    ap.add_argument('--seed-defects', action='store_true', help='seed defects to prove checks fire')
    ap.add_argument('--seed-dup', action='store_true', help='seed duplicate offset')
    ap.add_argument('--seed-cross', action='store_true', help='seed span overlap')
    ap.add_argument('--seed-empty', action='store_true', help='seed empty body')
    args = ap.parse_args()
    
    work_path = pathlib.Path(args.work)
    dict_path = pathlib.Path(args.dict)
    
    # Load dictionary
    dict_bytes = None
    if dict_path.exists():
        dict_bytes = dict_path.read_bytes()
        print(f'loaded dictionary: {len(dict_bytes)} bytes')
    else:
        print(f'WARNING: dictionary not found at {dict_path}')
    
    # Load work TSV
    rows, lines, path = load_tsv(work_path)
    if rows is None:
        sys.exit(1)
    print(f'read {len(rows)} rows from {path.name}')
    
    # Seed defects if requested
    if args.seed_defects:
        rows = seed_defects(rows, args.seed_dup, args.seed_cross, args.seed_empty, dict_bytes)
        print('seeded defects')
    
    # Run checks
    all_errors = []
    check_results = []
    
    # Check 1: SHAPE
    errors, ok = check_shape(rows)
    check_results.append(('SHAPE', errors, ok))
    if errors:
        all_errors.extend(errors)
        print(f'FAIL 1. SHAPE: {len(errors)} error(s)')
    else:
        print('PASS 1. SHAPE: all offsets valid and unique')
    
    # Check 2: NO EMPTY BODY
    errors, ok = check_empty_body(rows, dict_bytes)
    check_results.append(('NO_EMPTY_BODY', errors, ok))
    if errors:
        all_errors.extend(errors)
        print(f'FAIL 2. NO EMPTY BODY: {len(errors)} row(s)')
    else:
        print('PASS 2. NO EMPTY BODY')
    
    # Check 3: SPAN OVERLAP
    errors, ok = check_span_overlap(rows)
    check_results.append(('SPAN_OVERLAP', errors, ok))
    if errors:
        all_errors.extend(errors)
        print(f'FAIL 3. SPAN OVERLAP: {len(errors)} overlap(s)')
    else:
        print('PASS 3. SPAN OVERLAP')
    
    # Check 4: BUDGET (skip if --quick)
    if not args.quick:
        errors, ok = check_budget(rows, dict_bytes)
        check_results.append(('BUDGET', errors, ok))
        if errors:
            # Budget is informational only - rows can fit if the fitter can make it work
            print(f'WARN 4. BUDGET: {len(errors)} row(s) would need more than src_bytes')
        else:
            print('PASS 4. BUDGET')
    else:
        print('SKIP 4. BUDGET (--quick)')
    
    # Check 5: MERGE SHADOWING (informational only)
    errors, ok = check_merge_shadowing(rows)
    check_results.append(('MERGE_SHADOWING', errors, ok))
    if errors and ok:
        # Check 5 is informational only - informational errors don't cause failure
        print(f'INFO 5. MERGE SHADOWING: {errors[0]}')
    elif errors:
        all_errors.extend(errors)
        print(f'FAIL 5. MERGE SHADOWING: {len(errors)}')
    else:
        print('PASS 5. MERGE SHADOWING')
    
    # Summary
    if all_errors:
        print(f'\nSUMMARY: {len(all_errors)} preflight error(s) - build would abort')
        for e in all_errors[:10]:
            print(f'  {e}')
        if len(all_errors) > 10:
            print(f'  ... and {len(all_errors) - 10} more')
        sys.exit(1)
    else:
        print(f'\nSUMMARY: preflight PASS')
        sys.exit(0)


if __name__ == '__main__':
    raise SystemExit(main())
