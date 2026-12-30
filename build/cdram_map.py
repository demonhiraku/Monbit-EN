"""Build a pointer map of the PC Engine CD RAM image dumped out of the debugger.

WHERE THE DUMP COMES FROM (2026-12-02, worth knowing before hunting again):
    The Mednafen debugger has NO "CD RAM" address space. Its list cycles through
    CPU Logical / CPU Physical / RAM / VCE Palette RAM / VDC VRAM / VDC SAT / ADPCM RAM /
    Arcade Card RAM / BRAM / PSG Ch 0..5 and then wraps. CD RAM is reachable only through
    **CPU Physical**, at physical 0x100000-0x13FFFF (256 KB, 32 banks of 8 KB starting at
    bank 0x80).

    Address translation, verified against the on-screen disassembly at $7CF2 with MPR3=0x81:
        CDRAM offset = (bank - 0x80) * 0x2000 + (logical - 0x6000)
    Bank 0x80 sits at 0x0000-0x1FFF, 0x81 at 0x2000-0x3FFF, and so on, which is why
    logical $7CF2 lives at CDRAM 0x3CF2.

WHAT A "POINTER" IS HERE
    HuC6280 code addresses CD RAM through a bank window at logical 0x4000-0x7FFF (MPR2/MPR3).
    A 16-bit value in that range is therefore a candidate pointer, and the *page* it belongs to
    is implied by the bank register in force at the time - which a static dump cannot see. So
    each hit is reported with:
        location    where the pointer word lives (CDRAM offset)
        value       the 16-bit value
        page_off    value - 0x4000, i.e. the offset inside the page it addresses
        target      the same page_off in *each* plausible bank, scored by what sits there
    Two-byte values in 0x0000-0x3FFF are reported separately as "same-page offsets", the other
    idiom this engine uses (index into a table whose base is already in a register).

USAGE
    python build/cdram_map.py DUMP.bin                     summary + top tables
    python build/cdram_map.py DUMP.bin --tsv OUT.tsv       every hit, for grepping
    python build/cdram_map.py DUMP.bin --who 0x3CF2        what points at a page containing an offset
"""
import argparse
import pathlib
import sys
from collections import defaultdict

PAGE = 0x2000
BANKS = 32            # 0x80..0x9F -> 256 KB


def load(path):
    d = pathlib.Path(path).read_bytes()
    if len(d) not in (0x40000, 0x40000 + 2048):
        print(f'warning: {len(d)} bytes, expected 262144 - is this the 0x100000 dump?', file=sys.stderr)
    return d[:0x40000]


def classify(blk, off):
    """Cheap description of what sits at an offset, so a map row says something useful."""
    seg = blk[off:off + 32]
    if not seg:
        return 'eof'
    if seg.count(0xFF) == len(seg):
        return 'unused(FF)'
    if seg.count(0x00) == len(seg):
        return 'zero'
    printable = sum(1 for b in seg if 32 <= b < 127 or 0xA0 <= b < 0xE0)
    if printable >= 0.75 * len(seg):
        return 'text-ish'
    # crude code detector: opcodes this engine uses heavily
    codey = {0xA9, 0xAD, 0x8D, 0x85, 0xA5, 0x20, 0x60, 0xF0, 0xD0, 0xBD, 0x9D, 0x18, 0x69, 0xE8, 0xC8, 0x88, 0x4C, 0x80}
    if sum(1 for b in seg[:16] if b in codey) >= 6:
        return 'code-ish'
    return 'data'


def scan(blk):
    win, page = [], []
    for loc in range(0, len(blk) - 1, 2):
        v = blk[loc] | (blk[loc + 1] << 8)
        if v == 0 or v == 0xFFFF:
            continue
        if 0x4000 <= v <= 0x7FFF:
            win.append((loc, v, v - 0x4000))
        elif 0x2000 <= v <= 0x3FFF:
            page.append((loc, v, v - 0x2000))
    return win, page


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('dump')
    ap.add_argument('--tsv')
    ap.add_argument('--who', help='page offset in hex to explain, e.g. 0x1CF2')
    ap.add_argument('--top', type=int, default=15)
    a = ap.parse_args()
    blk = load(a.dump)
    win, page = scan(blk)
    print(f'{a.dump}: {len(blk):,} bytes')
    print(f'  window pointers (0x4000-0x7FFF): {len(win):,}')
    print(f'  same-page offsets (0x2000-0x3FFF): {len(page):,}')

    # cluster by target page offset: a run of consecutive words pointing into one page is a table
    bytarget = defaultdict(list)
    for loc, v, t in win:
        bytarget[t].append(loc)
    dense = sorted(((len(v), t, v) for t, v in bytarget.items()), reverse=True)[:a.top]
    print(f'\ntargets with the most references ({len(bytarget)} distinct targets):')
    for n, t, locs in dense:
        contig = max((b - a2 for a2, b in zip(sorted(locs), sorted(locs)[1:])), default=0)
        print(f'  page+{t:#06x}  {n:4d} refs  widest gap {contig:4d}  at {[hex(x) for x in sorted(locs)[:6]]}')

    # runs: consecutive locations pointing at consecutive targets = a classic pointer table
    runs, cur = [], []
    for loc, v, t in win:
        if cur and loc == cur[-1][0] + 2 and t == cur[-1][2] + 1:
            cur.append((loc, v, t))
        elif cur and loc == cur[-1][0] + 2 and t == cur[-1][2] + 2:
            cur.append((loc, v, t))
        else:
            if len(cur) >= 8:
                runs.append(cur)
            cur = [(loc, v, t)]
    if len(cur) >= 8:
        runs.append(cur)
    runs.sort(key=len, reverse=True)
    print(f'\npointer tables (>=8 consecutive words into ascending targets): {len(runs)}')
    for r in runs[:a.top]:
        loc0, v0, t0 = r[0]
        print(f'  at CDRAM {loc0:#06x}  {len(r):4d} entries  first target page+{t0:#06x}  '
              f'stride {r[1][0]-r[0][0]:#x}/{(r[1][2]-r[0][2]):#x}  content {classify(blk, t0)}')

    if a.who:
        want = int(a.who, 0)
        print(f'\nwho references page offset {want:#06x}:')
        hits = [(loc, v) for loc, v, t in win if t == want]
        if not hits:
            print('  nothing in this page range (the reference may be bank-relative, 0x2000-0x3FFF)')
        for loc, v in hits[:40]:
            print(f'  CDRAM {loc:#06x} -> {v:#06x}')
        for loc, v, t in page:
            if t == want:
                print(f'  CDRAM {loc:#06x} -> {v:#06x} (same-page style)')

    if a.tsv:
        with open(a.tsv, 'w', encoding='utf-8') as f:
            f.write('loc\tloc_hex\tvalue\tvalue_hex\tkind\tpage_off\ttarget_content\n')
            for loc, v, t in win:
                f.write(f'{loc}\t{loc:#06x}\t{v}\t{v:#06x}\twindow\t{t:#06x}\t')
                f.write(','.join(f'{(t + b * PAGE + 0x4000):#07x}' for b in range(0, 4)) + '\n')
            for loc, v, t in page:
                f.write(f'{loc}\t{loc:#06x}\t{v}\t{v:#06x}\tpage\t{t:#06x}\t\n')
        print(f'\nwrote {a.tsv}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
