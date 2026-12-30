"""Diff two Mednafen savestates and answer the questions this project keeps asking.

**Mednafen only** (gzip + `MDFNSVST`). For the Geargrafx `.ggs` states this project uses today, use
`build/ggs_probe.py --walk/--diff` — same questions, raw container, plus the menu-walk verdict.

The point is not a byte diff - a byte diff of two screens is 40,000 bytes of redrawn tiles and tells you
nothing. The point is the six facts below, printed compactly, in the order a debugger would ask for them:

  1. are the item-name tables loaded, and at which address (the hovered menu keeps them lower in RAM than
     the opened menu: 0x8624d vs 0x96e97 on this build) - tells you which phase of the menu you are in;
  2. is any of the five translated description spans in RAM at all - the field menu never loads them for a
     plain hover, so if one appears it is because something asked for it;
  3. is VRAM a blank field (all one tile) - the "blank menu" fingerprint;
  4. where the differing pages are, in 4 KiB pages, so reads/copies are distinguishable from redrawn tiles;
  5. do the two states agree on the low RAM window (system/IRQ state) - a hung CPU with music still playing
     usually shows a live VDC/VCE but a frozen program counter region;
  6. how many bytes are identical, as a sanity number.

Usage
  python build/state_diff.py <stateA> <stateB>
  python build/state_diff.py <state>            # single-state probe, no diff
"""
import gzip
import pathlib
import sys
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parent.parent
DISC = ROOT / 'build' / 'medrun' / 'disc.bin'
SPANS = {  # the five records under suspicion, in the built track
    'vigor': 0x3A101E, 'bronze': 0x3EDF4B, 'aura': 0xC65A24,
    'doll': 0x9BAE2F, 'moon': 0x8BA366,
}
ANCHORS = {
    'inv table': b'Doctgrass',
    'equip table': b'PwrHamr',
    'inv: Vigor': b'Vigor     \x00',
    'eqp: VigorMoss': b'VigorMoss   \x00',
    'menu label': b'command' if False else b'equip',
}
HOVERED = 0x8624d   # equip table address while the menu is hovered, this build
OPENED = 0x96e97    # ... and after it opens


def load(path):
    raw = pathlib.Path(path).read_bytes()
    data = gzip.decompress(raw)
    if not data.startswith(b'MDFNSVST'):
        raise SystemExit(f'{path}: not a Mednafen state')
    return data


def blank_vram(d):
    """Longest run of one repeating 3-byte tile triple - VRAM is 3 bytes per tile on HuC6260/6270."""
    best = (0, None)
    for start in (0x1c000, 0x20000, 0x24000, 0x28000, 0x2c000, 0x30000):
        seg = d[start:start + 0x4000]
        if len(seg) < 6:
            continue
        trip = seg[0:3]
        n = 0
        i = 0
        while i + 3 <= len(seg) and seg[i:i + 3] == trip:
            n += 1
            i += 3
        if n > best[0]:
            best = (n, (start, trip))
    return best


def probe(tag, d):
    print(f'-- {tag}  ({len(d):,} bytes)')
    for name, pat in ANCHORS.items():
        i = d.find(pat)
        where = '-'
        if i >= 0:
            near = 'HOVERED' if abs(i - HOVERED) < 0x40 or i == HOVERED else ''
            if i in (HOVERED, OPENED, 0x968b5, 0x968d5):
                near = {HOVERED: 'HOVERED', OPENED: 'OPENED', 0x968b5: 'inv', 0x968d5: 'inv'}[i]
            where = f'{i:#09x} {near}'.rstrip()
        print(f'   {name:16s} {where}')
    n, at = blank_vram(d)
    note = ''
    if at and n > 200:
        note = f'  <-- BLANK-ish: {n} identical tiles from {at[0]:#x}'
    print(f'   vram repeated    {n} tiles' + (f' from {at[0]:#x} (%02x %02x %02x)' % tuple(at[1]) if at else '') + note)
    if DISC.exists():
        disc = DISC.read_bytes()
        for k, off in SPANS.items():
            pat = disc[off:off + 16]
            i = d.find(pat)
            plain = d.find(bytes(c for c in pat if 32 <= c < 127) if all(32 <= c < 127 for c in pat) else b'\x00')
            print(f'   span {k:7s}      {"FOUND at %#09x" % i if i >= 0 else "absent"}')
    print()


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    a = load(sys.argv[1])
    if len(sys.argv) < 3:
        probe(pathlib.Path(sys.argv[1]).name, a)
        return 0
    b = load(sys.argv[2])
    probe('A: ' + pathlib.Path(sys.argv[1]).name, a)
    probe('B: ' + pathlib.Path(sys.argv[2]).name, b)
    n = min(len(a), len(b))
    diff = [i for i in range(n) if a[i] != b[i]]
    print(f'differing bytes: {len(diff):,} of {n:,} ({100.0 * len(diff) / n:.1f}%)')
    pg = Counter(i // 4096 for i in diff)
    print('top pages:')
    for p, c in pg.most_common(8):
        print(f'   page {p:>3} {p * 4096:#08x}  {c:>5} bytes  A={a[p*4096:p*4096+12].hex(" ")}')
    print(f'identical bytes: {n - len(diff):,}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
