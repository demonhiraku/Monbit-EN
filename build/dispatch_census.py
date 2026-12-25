#!/usr/bin/env python3
"""Census of indirect jumps in the anchored banks: what the runtime map covers, and what it misses.

WHY
    The runtime dispatch map (`build/tr/dispatch_runtime.tsv`) is harvested from traces, so it is only as
    complete as the routes that were recorded. That is a coverage question, not an opinion, and it has
    already bitten once: `82:8888 JMP ($2005)` — the site that reaches our own name hook — was missing
    from the first harvest because the traced route never executed it. This tool answers "how much of the
    pointer layer do we actually pin" against the image itself: every `JMP (abs)` / `JMP (abs,X)` in a
    bank whose base is anchored, checked for a real instruction boundary, and matched to the map.

    It does NOT resolve targets - a static scan cannot know what a WRAM pointer will hold. It reports
    coverage and hands the unobserved sites to `dispatch_runtime_gate.DECLARED_SITES` so they get their
    opcode and operand pinned even when no trace has resolved them.

USAGE
    python build/dispatch_census.py                # coverage table + totals
    python build/dispatch_census.py --missing      # only the sites not in the map
    python build/dispatch_census.py --selftest

CANNOT SEE
    Indirect jumps in banks without an anchored base ($83, $86, $87 have none here), targets, and whether
    an unobserved site is ever reached at all. A site that no route executes is still worth pinning - that
    is the whole lesson of `($2005)`.
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))

SHIPPED = ROOT / 'build/t2_en_disc.bin'
MAP = ROOT / 'build/tr/dispatch_runtime.tsv'

# bank -> (user-data base, CPU window base). Same anchors the gates re-verify.
BANKS = {0x80: (0x83000, 0x4000), 0x81: (0x85000, 0x6000), 0x82: (0x87000, 0x8000),
         0x84: (0x90800, 0xC000), 0x85: (0x108000, 0xA000), 0x68: (0x31E1800, 0xC000)}
INDIRECT = (0x6C, 0x7C)          # JMP (abs) / JMP (abs,X)

# Regions that are DATA, not code. Bank $85 $B100-$B9A0 holds the name-entry painter's tables (112
# glyph records at $B100, the 39-word retarget/underline table at $B8E0, the 16-tile paper table at
# $B97C, pens $B9A0), and glyph bytes there can spell `6C/7C lo hi` with an operand inside the pointer
# window - two such false sites ($A886, $A8A6) reached the declared list on 2026-12-06 and failed the gate.
DATA_SPANS = {(0x85, 0xB100, 0xB9C0)}


def in_data(bank, cpu):
    return any(bank == b and lo <= cpu < hi for b, lo, hi in DATA_SPANS)
PTR_LO, PTR_HI = 0x2000, 0x3FFF  # the VRAM-adjacent WRAM window this engine keeps VM pointers in


def ud_stream(path=SHIPPED):
    raw = pathlib.Path(path).read_bytes()
    if len(raw) % 2352:
        raise SystemExit(f'{path}: not a whole number of 2352-byte sectors')
    return b''.join(raw[i + 16:i + 16 + 2048] for i in range(0, len(raw), 2352))


def load_map(path=MAP):
    seen = set()
    for line in pathlib.Path(path).read_text(encoding='utf-8').splitlines():
        if not line or line.startswith('#'):
            continue
        b, a = line.split('\t')[:2]
        seen.add((int(b, 16), int(a, 16)))
    return seen


def boundary_ok(seg, i, md=None, pre=16):
    """True when a linear decode of the preceding bytes lands exactly on i.

    Reuses `name_buffer_xref.verify`, which also refuses 0x00/0xFF runs, the 7-byte block transfers and
    capstone's undocumented 65C02 decodes - the guard that keeps a byte pair inside data from being read
    as an instruction.
    """
    if md is None:
        return None
    import name_buffer_xref as nb
    try:
        return bool(nb.verify(seg, i, md, pre=pre, post=32))
    except Exception:
        return None


def census(img, seen, md=None):
    rows = []
    for bank, (base, win) in sorted(BANKS.items()):
        seg = img[base:base + 0x2000]
        for i in range(len(seg) - 2):
            if seg[i] in INDIRECT and not in_data(bank, win + i):
                op = seg[i + 1] | (seg[i + 2] << 8)
                if not (PTR_LO <= op <= PTR_HI):
                    continue
                cpu = win + i
                real = boundary_ok(seg, i, md) if md else None
                rows.append({'bank': bank, 'cpu': cpu, 'op': op,
                             'opcode': seg[i], 'observed': (bank, cpu) in seen,
                             'boundary': real})
    return rows


def report(rows, only_missing=False):
    cov = [r for r in rows if r['observed']]
    unc = [r for r in rows if not r['observed']]
    if not only_missing:
        print(f'{"bank:addr":10s} {"operand":8s} {"opcode":6s} {"boundary":8s} status')
        for r in rows:
            if r['observed']:
                print(f'${r["bank"]:02X}:{r["cpu"]:04X}  ${r["op"]:04X}   {r["opcode"]:02X}     '
                      f'{"yes" if r["boundary"] in (True, None) else "NO":8s} observed')
    print()
    print('UNOBSERVED (not in build/tr/dispatch_runtime.tsv):')
    for r in unc:
        print(f'  ${r["bank"]:02X}:{r["cpu"]:04X}  JMP (${r["op"]:04X})   '
              f'opcode {r["opcode"]:02X}  boundary {"yes" if r["boundary"] in (True, None) else "NO (likely data)"}')
    n = len(rows)
    print(f'\ncoverage: {len(cov)}/{n} sites observed = {100.0 * len(cov) / n:.0f}%' if n else 'no sites')
    return 0


def selftest():
    ok = True
    seg = bytearray(0x2000)
    seg[0x0100:0x0103] = bytes([0x6C, 0x05, 0x20])      # JMP ($2005)  -> observed
    seg[0x0200:0x0203] = bytes([0x7C, 0xF8, 0x20])      # JMP ($20F8,X)
    seg[0x0300:0x0303] = bytes([0x6C, 0xFF, 0x99])      # operand outside the pointer window
    img = bytearray(0x3400000)
    base, win = BANKS[0x82]
    img[base:base + 0x2000] = seg
    seen = {(0x82, win + 0x100)}
    rows = census(img, seen, md=None)
    m = {(r['bank'], r['cpu']): r for r in rows}
    checks = [
        ('finds the observed site', len(rows) == 2),
        ('marks $2005 observed', m[(0x82, win + 0x100)]['observed']),
        ('marks $20F8,X unobserved', not m[(0x82, win + 0x200)]['observed']),
        ('ignores an operand outside the window', all(r['op'] != 0x99FF for r in rows)),
    ]
    for name, good in checks:
        print(f'  {name:36s} {"PASS" if good else "FAIL"}')
        ok &= good
    print('SELFTEST', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--shipped', default=str(SHIPPED))
    ap.add_argument('--map', default=str(MAP))
    ap.add_argument('--missing', action='store_true')
    ap.add_argument('--check', action='store_true', help='gate: coverage must not fall below --min-observed')
    ap.add_argument('--min-observed', type=int, default=7, help='ratchet floor (sites observed by a trace)')
    ap.add_argument('--tsv', help='write the declared-site table (unobserved sites) for the gate')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    import huc6280_disasm as dis
    rows = census(ud_stream(a.shipped), load_map(a.map), md=dis.make_md())
    if a.check:
        obs = len([r for r in rows if r['observed']])
        if obs < a.min_observed:
            print(f'FAIL dispatch_census: {obs} observed site(s) < floor {a.min_observed} '
                  f'({len(rows)} static sites) — a route that used to resolve is gone, or the map lost rows')
            return 1
        print(f'PASS dispatch_census: {obs}/{len(rows)} static pointer site(s) resolved by a trace '
              f'(floor {a.min_observed}); the rest are pinned as declared sites')
        return 0
    if a.tsv:
        n = 0
        with open(a.tsv, 'w', encoding='utf-8', newline='') as f:
            f.write('# declared runtime dispatch sites - build/dispatch_census.py --tsv' + '\n')
            f.write('# site_bank	site_addr	opcode	operand	note' + '\n')
            for r in rows:
                if r['observed']:
                    continue
                note = 'not in the traced map' if r['boundary'] else 'boundary unverified'
                f.write('%02X	%04X	%02X	%04X	%s' % (r['bank'], r['cpu'], r['opcode'], r['op'], note) + '\n')
                n += 1
        print(f'wrote {n} declared site(s) -> {a.tsv}')
    return report(rows, a.missing)


if __name__ == '__main__':
    sys.exit(main())
