#!/usr/bin/env python3
"""Harvest the indirect dispatches in an emulator trace into a static xref map (site -> targets).

WHY
    Monbit's UI runs on a byte script whose opcodes are dispatched through WRAM pointers, not calls:
    `$87AC` copies a 16-bit pointer out of the screen record into `$05/$06`-style staging, and
    `$8888 JMP ($2005)` lands on the target. A static search cannot see that - `jsr $A255` occurs
    **0 times in the whole image** - so the call graph of the name-entry screen (and of every other
    scripted screen) is invisible to every text-side gate we own. The map has to come from execution.

    The Geargrafx MCP trace already answers it, without any emulator-side scripting: each trace line
    is `@cycle +delta bank:addr ... mnemonic operands`, and for an indirect `JMP (...)`/`JSR (...)`
    the **next instruction's `bank:addr` is the resolved target**. So one pass over a trace file turns
    "who jumps where at run time" into a table.

PRIOR ART
    `build/vendor/_ref/` has the pieces but not this join: Mesen Lua libs register range callbacks
    (`L.on_exec/on_read/on_write` + `L.pc()`/`L.mpr()` in `benkei-gaiden-pce-en/tools/lua/pce_lib.lua`
    and `translate-retro-game/.../lua/mesen_lib.lua`) to log *what ran*; `Alshark-PCECD-En/tools/alshark/
    redis.py` builds xrefs *statically* (JSR/JMP byte scan); `Etripator` disassembles per bank and
    section. None of them records which runtime target an indirect dispatch actually took. This tool
    is that join, and it needs no emulator script because our trace is already resolved.

USAGE
    # 1. record one (MCP): set_trace_log enabled, filters ["cpu.instructions"], output disk,
    #    output_path build/scratch, disk_size 1GB   -> 2. drive the screen -> 3. enabled:false
    python build/trace_xref.py build/scratch/<trace>.txt
    python build/trace_xref.py TRACE --site 8888            # one dispatch site, all targets
    python build/trace_xref.py TRACE --target A255          # every site that reached this address
    python build/trace_xref.py --selftest

CANNOT SEE
    Direct `JSR $xxxx`/`JMP $xxxx` (they are not dispatches - grep the bytes for those), targets taken
    between trace flushes, and *why* a pointer held what it held. It maps behaviour, not intent.
"""
import argparse
import collections
import re
import sys

LINE = re.compile(r'^(?:@\d+\s+\+\d+\s+|\d+\s+)([0-9A-Fa-f]{2}):([0-9A-Fa-f]{4})\s+(.*)$')
MNEM = re.compile(r'S:[0-9A-Fa-f]{2}\s+[A-Za-z]{8}\s+([A-Za-z0-9]{3,4})\s+(.*?)\s{2,}')


def parse(path):
    """Yield (bank, addr, mnemonic, operand, next_bank, next_addr) for indirect dispatches."""
    pend = None                      # a dispatch waiting for its resolved successor
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        for raw in f:
            m = LINE.match(raw.rstrip('\n'))
            if not m:                # [MPR] / [VDC] event lines and headers
                continue
            bank, addr, rest = m.group(1).upper(), m.group(2).upper(), m.group(3)
            if pend and (bank, addr) != pend[:2]:
                yield pend + (bank, addr)
                pend = None
            mm = MNEM.search(rest)
            if not mm:
                continue
            mn, ops = mm.group(1).upper(), mm.group(2).strip()
            if mn in ('JMP', 'JSR') and ops.startswith('('):
                if pend:             # two dispatches back to back: the first resolved to here
                    yield pend + (bank, addr)
                pend = (bank, addr, mn, ops)
    if pend:
        yield pend + (None, None)


def build(path):
    sites = collections.defaultdict(collections.Counter)
    unresolved = 0
    total = 0
    for b, a, mn, ops, nb, na in parse(path):
        total += 1
        site = '%s:%s %s %s' % (b, a, mn, ops)
        if nb is None:
            unresolved += 1
            sites[site]['<unresolved>'] += 0
            continue
        sites[site]['%s:%s' % (nb, na)] += 1
    return sites, total, unresolved


def report(sites, total, unresolved, top, site=None, target=None):
    if site or target:
        rows = []
        for k, c in sites.items():
            if site and site.upper() not in k.upper():
                continue
            if target:
                hit = {t: n for t, n in c.items() if t.endswith(':' + target.upper())}
                if not hit:
                    continue
                rows.append((k, hit))
            else:
                rows.append((k, c))
        for k, c in sorted(rows):
            print(k)
            for t, n in c.most_common():
                print('    -> %-12s x%d' % (t, n))
        print(f'\n{len(rows)} site(s) matching')
        return
    print(f'indirect dispatches: {total}  ({unresolved} unresolved at end of trace)')
    print(f'distinct dispatch sites: {len(sites)}\n')
    print('%-38s %-8s %s' % ('site', 'targets', 'top target'))
    for k, c in sorted(sites.items(), key=lambda kv: -sum(kv[1].values()))[:top]:
        t, n = c.most_common(1)[0]
        print('%-38s %-8d %s x%d' % (k, len(c), t, n))


def selftest():
    import tempfile
    ok = True
    txt = '\n'.join([
        '@000000100 +10  82:8059  A:00 X:00 Y:01 S:FB  nvtbdizc  LDA $9B                  A5 9B ',
        '@000000112 +12  82:854D  A:4F X:03 Y:01 S:F6  nvtbdizc  JMP ($20F8)             6C F8 20 ',
        '@000000112 +0             [MPR]   TAM     Mask:$20  MPR5:$85->$85  Logical:$A000-$BFFF',
        '@000000133 +21  82:8885  A:4F X:03 Y:01 S:F6  nvtbdizc  JSR $87AC               20 AC 87 ',
        '@000000154 +21  82:8888  A:A2 X:03 Y:01 S:F6  nvtbdizc  JMP ($2005)             6C 05 20 ',
        '@000000175 +21  85:A255  A:A2 X:03 Y:01 S:F6  nvtbdizc  CLY                     C2 ',
        '@000000200 +10  82:8059  A:00 X:00 Y:01 S:FB  nvtbdizc  LDA $9B                  A5 9B ',
        '@000000212 +12  82:854D  A:4F X:03 Y:01 S:F6  nvtbdizc  JMP ($20F8)             6C F8 20 ',
        '@000000233 +21  82:8200  A:4F X:03 Y:01 S:F6  nvtbdizc  RTS                     60 ',
        '@000000254 +21  82:8888  A:A2 X:03 Y:01 S:F6  nvtbdizc  JMP ($2005)             6C 05 20 ',
        '@000000275 +21  85:A279  A:A2 X:03 Y:01 S:F6  nvtbdizc  CLY                     C2 ',
        '000300 82:8888  A:A2 X:03 Y:01 S:F6  nvtbdizc  JMP ($2005)             6C 05 20 ',
        '000301 85:A25E  A:A2 X:03 Y:01 S:F6  nvtbdizc  CLY                     C2 ',
    ]) + '\n'
    with tempfile.TemporaryDirectory() as td:
        p = td + '/t.txt'
        open(p, 'w').write(txt)
        sites, total, unres = build(p)
        checks = [
            ('two dispatch sites', len(sites) == 2),
            ('total 5 dispatches', total == 5),
            ('$20F8 has 2 targets', len(sites['82:854D JMP ($20F8)']) == 2),
            ('$2005 -> A255, A279, A25E',
             sites['82:8888 JMP ($2005)']['85:A255'] == 1
             and sites['82:8888 JMP ($2005)']['85:A279'] == 1
             and sites['82:8888 JMP ($2005)']['85:A25E'] == 1),
            ('disk + memory line formats both parsed', unres == 0),
        ]
        for name, good in checks:
            print('  %-26s %s' % (name, 'PASS' if good else 'FAIL'))
            ok &= good
    print('SELFTEST', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


def write_tsv(sites, path):
    """Pin the harvested map: one row per (site, target) pair. The gate reads this file."""
    rows = []
    for k, c in sites.items():
        bank, rest = k.split(':', 1)
        addr, mn, ops = rest.split(' ', 2)
        for t, n in c.items():
            if t.startswith('<'):
                continue
            tb, ta = t.split(':')
            rows.append((bank, addr, mn, ops, tb, ta, n))
    rows.sort(key=lambda r: (r[0], r[1], r[4], r[5]))
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('# harvested runtime dispatch map - build/trace_xref.py --tsv\n')
        f.write('# site_bank\tsite_addr\tmnemonic\toperand\ttarget_bank\ttarget_addr\tcount\n')
        for r in rows:
            f.write('%s\t%s\t%s\t%s\t%s\t%s\t%d\n' % r)
    return len(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('trace', nargs='?')
    ap.add_argument('--site', help='one dispatch site, e.g. 8888')
    ap.add_argument('--target', help='every site that reached this address, e.g. A255')
    ap.add_argument('--top', type=int, default=25)
    ap.add_argument('--tsv', help='write the pinned map (site/target/count) to this path')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.trace:
        ap.print_help()
        return 2
    sites, total, unres = build(a.trace)
    report(sites, total, unres, a.top, a.site, a.target)
    if a.tsv:
        n = write_tsv(sites, a.tsv)
        print(f'\nwrote {n} (site,target) pair(s) -> {a.tsv}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
