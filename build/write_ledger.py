#!/usr/bin/env python3
"""write_ledger - every byte of Track 2 we patch away from the pristine disc, attributed to its writer.

WHY
    `write_invariant.py` proves each claim fits inside a pristine record body, and the pool census stops
    two writers picking the same page cell. Neither one can tell you, after a build, WHO changed a given
    byte - so a writer that lands on top of an earlier fix is invisible until a screen shows it (s55: the
    place names painted the status-panel compass and the HUD gibbered).

    This tool brackets the disc-stage writers in `disc_only_assemble.sh` and records the exact byte range
    each one changed, so the answer is a table lookup:

        python build/write_ledger.py --reset      # after disc_only_install.py: baseline + corpus diff
        python build/write_ledger.py --step NAME  # after each writer: append that writer's delta
        python build/write_ledger.py --step edcre # after edcre: the sector tails
        python build/write_ledger.py --finish     # write build/tr/write_ledger.tsv + the report
        python build/write_ledger.py --gate       # audit the current disc against the ledger

WHAT COUNTS AS A CHANGE
    User data only (byte 16..2064 of each 2352-byte sector), compared with the pristine JP Track 2 track in
    the same framing. edcre recomputes each touched sector's 280-byte EDC/ECC tail; those bytes are the
    `edcre` owner and are recorded as such rather than as noise.

THE AUDIT (`--gate`) FAILS WHEN
    * the built disc's changed-byte set differs from the ledger's (stale ledger: rebuild or re-measure),
    * two rows from DIFFERENT owners overlap - that is one writer landing inside another's fix,
    * a row names an owner that is not a step the assemble script runs (a renamed writer, a hand edit),
    * a changed byte is in no row (a writer that was never bracketed).
    Overlaps inside one owner are merged and do not fail.

USAGE
    python build/write_ledger.py --reset
    python build/write_ledger.py --step menu_labels_patch
    python build/write_ledger.py --finish
    python build/write_ledger.py --gate [--bin build/t2_en_disc.bin]
    python build/write_ledger.py --summary          # print per-owner totals from the tsv
"""
import argparse
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SECTOR, HEADER, DATA = 2352, 16, 2048
BASELINE = 'corpus (disc_only + install)'      # the text the installer writes; fixes layer on top of it
DISC = ROOT / 'build' / 't2_en_disc.bin'
PRISTINE = ROOT / 'Games' / 'Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
STATE = ROOT / 'build' / '_writelog'
TSV = ROOT / 'build' / 'tr' / 'write_ledger.tsv'
REPORT = ROOT / 'build' / 'reports' / 'write_ledger.md'


# ---------------------------------------------------------------- images

def ud_image(raw):
    """The 2048-byte user data of every sector, concatenated: one byte per ud offset."""
    if len(raw) % SECTOR:
        raise SystemExit(f'not a 2352-framed image ({len(raw)} B is not a multiple of {SECTOR})')
    return b''.join(raw[o + HEADER:o + HEADER + DATA] for o in range(0, len(raw), SECTOR))


def pristine_ud():
    """The pristine track as ud. The JP track file is already de-framed (2048 B sectors)."""
    raw = PRISTINE.read_bytes()
    if len(raw) % DATA == 0 and len(raw) % SECTOR != 0:
        return raw
    return ud_image(raw)


def changed_ranges(a, b, gap=8):
    """[(start, end)] of offsets where a != b, coalesced across gaps of `gap` bytes or less.

    The built disc is 4 sectors LONGER than the pristine Track 2 file (the installer appends its records
    at LBA 25309-25312), so a longer `b` is not an error: the extra tail is reported as one range.
    """
    tail = None
    if len(a) != len(b):
        if len(b) > len(a):
            tail = (len(a), len(b))
            b = b[:len(a)]
        else:
            raise SystemExit(f'built image is SHORTER than the pristine track: {len(b)} < {len(a)}')
    out = []
    step = 8192
    for base in range(0, len(a), step):
        if a[base:base + step] == b[base:base + step]:
            continue
        for i in range(base, min(base + step, len(a))):
            if a[i] != b[i]:
                if out and i <= out[-1][1] + gap:
                    out[-1][1] = i + 1
                else:
                    out.append([i, i + 1])
    if tail:
        out.append([tail[0], tail[1]])
    return [(s, e) for s, e in out]


def md5(path):
    h = hashlib.md5()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b''):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- state

def state_path(name):
    return STATE / name


def load_delta():
    p = state_path('delta.json')
    if not p.exists():
        raise SystemExit('no ledger run in progress - start with --reset in the assemble script')
    return json.loads(p.read_text(encoding='utf-8'))


def save_delta(d):
    state_path('delta.json').write_text(json.dumps(d, indent=1), encoding='utf-8')


def rows_from_delta(delta):
    """Flatten the accumulated per-step ranges into rows: (owner, start, end)."""
    rows = []
    for owner, ranges in delta['steps'].items():
        for s, e in ranges:
            rows.append((owner, s, e))
    return rows


# ---------------------------------------------------------------- commands

def cmd_reset(args):
    STATE.mkdir(parents=True, exist_ok=True)
    raw = DISC.read_bytes()
    ud = ud_image(raw)
    base = changed_ranges(pristine_ud(), ud)
    state_path('step.bin').write_bytes(ud)
    save_delta({'md5_start': md5(DISC), 'steps': {'corpus (disc_only + install)': [list(r) for r in base]}})
    n = sum(e - s for s, e in base)
    print(f'write_ledger: baseline {len(base)} range(s), {n} byte(s) differ from the JP track '
          f'(owner: corpus)')


def cmd_step(args):
    d = load_delta()
    raw = DISC.read_bytes()
    ud = ud_image(raw)
    prev = state_path('step.bin').read_bytes()
    rng = changed_ranges(prev, ud)
    state_path('step.bin').write_bytes(ud)
    if rng:
        cur = d['steps'].setdefault(args.step, [])
        cur.extend([list(r) for r in rng])
        d['steps'][args.step] = [list(r) for r in _merge(cur)]
    n = sum(e - s for s, e in rng)
    print(f'write_ledger: {args.step:<24} {len(rng):>3} range(s) {n:>7} byte(s)')
    save_delta(d)


def _merge(ranges, gap=0):
    """Union of ranges (list of [s,e]); touching/overlapping ranges join."""
    if not ranges:
        return []
    rs = sorted((int(s), int(e)) for s, e in ranges)
    out = [list(rs[0])]
    for s, e in rs[1:]:
        if s <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


def _intersect(a, b):
    """Ranges common to both sorted, disjoint range lists (two-pointer)."""
    out = []
    i = j = 0
    while i < len(a) and j < len(b):
        s = max(a[i][0], b[j][0])
        e = min(a[i][1], b[j][1])
        if s < e:
            out.append((s, e))
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return out


def cmd_finish(args):
    d = load_delta()
    # Clip every owner's recorded ranges to the bytes that are ACTUALLY still changed in this image, so
    # the ledger never claims a byte a later writer put back to its pristine value.
    actual = _merge(changed_ranges(pristine_ud(), ud_image(DISC.read_bytes()), gap=0))
    rows = []
    for owner, ranges in d['steps'].items():
        for s, e in _intersect(_merge(ranges), actual):
            rows.append((owner, s, e))
    rows.sort(key=lambda r: (r[1], r[0]))
    TSV.parent.mkdir(parents=True, exist_ok=True)
    with open(TSV, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('# owner\tud_start\tud_end\tbytes\tnote\n')
        fh.write(f'# built {md5(DISC)}  at  {ROOT}/\n')
        for owner, s, e in rows:
            fh.write(f'{owner}\t0x{s:06X}\t0x{e:06X}\t{e - s}\t\n')
    write_report(rows, md5(DISC))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    # keep the on-disk state so --summary and --gate agree with the tsv
    save_delta({**d, 'md5_final': md5(DISC)})
    print(f'write_ledger: wrote {TSV.relative_to(ROOT)} and {REPORT.relative_to(ROOT)} '
          f'({len(rows)} row(s))')


def write_report(rows, built_md5):
    by_owner = {}
    for owner, s, e in rows:
        o = by_owner.setdefault(owner, {'rows': 0, 'bytes': 0, 'lo': s, 'hi': e})
        o['rows'] += 1
        o['bytes'] += e - s
        o['lo'] = min(o['lo'], s)
        o['hi'] = max(o['hi'], e)
    lines = ['# Write ledger - every byte changed away from the pristine JP Track 2', '',
             f'built `{built_md5}`  |  {len(rows)} range(s), '
             f'{sum(e - s for _, s, e in rows)} byte(s), {len(by_owner)} owner(s)', '',
             '| owner | ranges | bytes | span (ud) |', '|---|---:|---:|---|']
    for owner in sorted(by_owner, key=lambda k: -by_owner[k]['bytes']):
        o = by_owner[owner]
        lines.append(f"| {owner} | {o['rows']} | {o['bytes']} | "
                     f"`0x{o['lo']:06X}`-`0x{o['hi']:06X}` |")
    lines += ['', 'Regenerate: `python build/write_ledger.py --finish` (the build does it). '
                  'Audit: `python build/write_ledger.py --gate`.', '']
    REPORT.write_text('\n'.join(lines), encoding='utf-8')


def cmd_summary(args):
    if not TSV.exists():
        raise SystemExit(f'{TSV.relative_to(ROOT)} is missing - run a build or --finish')
    rows = read_tsv()
    by_owner = {}
    for owner, s, e in rows:
        o = by_owner.setdefault(owner, [0, 0])
        o[0] += 1
        o[1] += e - s
    print(f'{len(rows)} rows, {sum(e - s for _, s, e in rows)} bytes, {len(by_owner)} owners')
    for owner, (n, b) in sorted(by_owner.items(), key=lambda kv: -kv[1][1]):
        print(f'  {owner:<28} {n:>3} range(s) {b:>8} byte(s)')


def read_tsv(path=None):
    path = path or TSV
    rows = []
    for ln in path.read_text(encoding='utf-8').splitlines():
        if not ln or ln.startswith('#'):
            continue
        f = ln.split('\t')
        if len(f) < 4 or f[0] == 'owner':
            continue
        rows.append((f[0], int(f[1], 16), int(f[2], 16)))
    return rows


def assemble_steps():
    """The step names the assemble script brackets, read from the script itself."""
    sh = (ROOT / 'build' / 'disc_only_assemble.sh').read_text(encoding='utf-8', errors='replace')
    names = set()
    for ln in sh.splitlines():
        ln = ln.strip()
        if 'write_ledger.py --step' in ln:
            names.add(ln.split('--step', 1)[1].split()[0])
    return names


def cmd_gate(args):
    binp = pathlib.Path(args.bin) if args.bin else DISC
    if not TSV.exists():
        print('write_ledger: FAIL - build/tr/write_ledger.tsv is missing (run a build)')
        return 1
    rows = read_tsv()
    fails = []
    built = md5(binp)
    stamped = None
    for ln in TSV.read_text(encoding='utf-8').splitlines():
        if ln.startswith('# built '):
            stamped = ln.split()[2]
    if stamped and stamped != built:
        fails.append(f'ledger was measured on {stamped}, the disc is {built} - stale, re-run the build')

    # 1. exact coverage: the ledger's union must equal the disc's changed set
    ud = ud_image(binp.read_bytes())
    # gap=0: coverage is byte-exact. Coalescing gaps here would report unchanged bytes as uncovered
    # (s55: two adjacent writers, name4x7 at 0x8935B-0x8935E and status_labels at 0x89361, looked like
    # an 82-byte hole purely because the diff merged across the 3-byte seam between them).
    actual = changed_ranges(pristine_ud(), ud, gap=0)
    claimed = _merge([(s, e) for _, s, e in rows])
    act_n = sum(e - s for s, e in actual)
    cla_n = sum(e - s for s, e in claimed)
    uncovered = _subtract(actual, claimed)
    phantom = _subtract(claimed, actual)
    if uncovered:
        n = sum(e - s for s, e in uncovered)
        fails.append(f'{n} byte(s) changed that no ledger row covers (first '
                     f'0x{uncovered[0][0]:06X}) - a writer ran outside the ledger')
    if phantom:
        n = sum(e - s for s, e in phantom)
        fails.append(f'{n} byte(s) are in the ledger but pristine on the disc (first '
                     f'0x{phantom[0][0]:06X}) - the ledger no longer describes this build')

    # 2. cross-owner overlap: one writer landing inside another's fix. `corpus` is the BASELINE (the text
    # the installer writes from the corpus), so a fix written over corpus text is the normal layering and
    # is counted, not failed - fix-on-fix is what corrupts a screen.
    owners = {}
    for owner, s, e in rows:
        owners.setdefault(owner, []).append((s, e))
    flat = sorted(((s, e, o) for o, rs in owners.items() for s, e in rs))
    layered = 0
    for i in range(len(flat) - 1):
        s1, e1, o1 = flat[i]
        s2, e2, o2 = flat[i + 1]
        if s2 < e1 and o1 != o2:
            n = min(e1, e2) - max(s1, s2)
            if BASELINE in (o1, o2):
                layered += n
                continue
            fails.append(f'OVERLAP: {o1} and {o2} both write 0x{max(s1, s2):06X}'
                         f'-0x{min(e1, e2):06X} - the later one is on top of the earlier fix')

    # 3. every owner must be a step the build actually runs
    known = assemble_steps() | {'corpus (disc_only + install)', 'edcre'}
    unknown = sorted(o for o in owners if o not in known)
    if unknown:
        fails.append('ledger names owner(s) the build does not run: ' + ', '.join(unknown))

    if fails:
        print(f'write_ledger: FAIL ({len(fails)} problem(s))')
        for f in fails:
            print('  ' + f)
        return 1
    print(f'write_ledger: PASS - {len(rows)} ranges, {len(owners)} owners, {cla_n} bytes changed '
          f'({act_n} measured, 0 unexplained, 0 fix-on-fix overlaps; {layered} byte(s) layered on the '
          f'corpus baseline)')
    return 0


def _subtract(a, b):
    """Ranges in a not covered by b (both sorted, disjoint within themselves)."""
    out = []
    # GATE-SPEED (s72): `j` skips the prefix of b whose entries end at or before the current a-range's
    # start. Those entries could only hit `continue` below, and because a is sorted by start (checked;
    # unsorted input falls back to j = 0, the old scan) they do so for every later a-range too, so the
    # output is identical. The old loop rescanned b from 0 for each of ~51k ranges (44 s of a 45 s gate).
    a_sorted = all(a[i][0] <= a[i + 1][0] for i in range(len(a) - 1))
    j, nb = 0, len(b)
    for s, e in a:
        cur = s
        if a_sorted:
            while j < nb and b[j][1] <= s:
                j += 1
        for k in range(j, nb):
            bs, be = b[k]
            if be <= cur:
                continue
            if bs >= e:
                break
            if bs > cur:
                out.append((cur, min(bs, e)))
            cur = max(cur, be)
            if cur >= e:
                break
        if cur < e:
            out.append((cur, e))
    return [(s, e) for s, e in out if e > s]


def main():
    ap = argparse.ArgumentParser(description='per-writer write ledger for the Track 2 image')
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--reset', action='store_true', help='after install: baseline the corpus diff')
    g.add_argument('--step', metavar='NAME', help='after a writer: record what it changed')
    g.add_argument('--finish', action='store_true', help='write the tsv + report')
    g.add_argument('--gate', action='store_true', help='audit the disc against the ledger')
    g.add_argument('--summary', action='store_true', help='per-owner totals from the tsv')
    ap.add_argument('--bin', help='image to audit (default build/t2_en_disc.bin)')
    args = ap.parse_args()
    if args.reset:
        return cmd_reset(args)
    if args.step:
        return cmd_step(args)
    if args.finish:
        return cmd_finish(args)
    if args.summary:
        return cmd_summary(args)
    return cmd_gate(args)


if __name__ == '__main__':
    sys.exit(main() or 0)
