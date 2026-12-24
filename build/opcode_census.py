"""Opcode census — which HuC6280 opcodes does the shipped helper code actually use, and which of
them does `build/cpu_sim.py` implement?

WHY (2026-12-06): `cpu_sim` is a deliberately SUBSET interpreter (95 of 256 opcodes). "Subset" is only
honest if the coverage is measured against the code we intend to execute, never guessed. This censuses
the shipped helper blobs — the assembled `build/helpers/*.bin` that `patches_gate` proves are the bytes
in the disc — plus the 57-byte DTE decoder from `build/dte_patch.py`, and reports every opcode each
routine needs that the simulator cannot run yet.

METHOD, and its one trap: a LINEAR SWEEP of a whole bank ($C000-$DFFF) is worthless — it decodes the
96-code DTE table at $DE00 as `php/rts/tii`, and it starts mid-routine wherever a routine has no
alignment. The first version of this census reported 45 "missing" opcodes on the bank, most of them
table bytes. So the sweep runs per FILE, from offset 0, and a run of `00` bytes is treated as padding
(the linker's fill), not as `brk` instructions. Each blob's first `.org` is recorded so the addresses in
the report are real CPU addresses.

Usage
  python build/opcode_census.py               # table, then the union of missing opcodes
  python build/opcode_census.py --missing     # just the opcodes to add to cpu_sim.OPS
  python build/opcode_census.py --routine advstride   # one routine

Exit 0 always (this is a report, not a gate) — but `--strict` exits 1 when a routine we DO simulate
(see SIMULATED) needs an opcode the simulator lacks.
"""
import argparse
import pathlib
import sys
from collections import OrderedDict

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))

import huc6280_disasm as HD          # noqa: E402
import cpu_sim                       # noqa: E402

# label, file, first .org, simulated today?
ROUTINES = [
    ('decoder',    None,                       0xC710, True),   # dte_patch.decoder(), 57 B
    ('advstride',  None,                       0xC960, False),  # patches_gate.EXPECT_ADV, 38 B
    ('advance',    'build/helpers/helper_adv.bin',   0xC7B0, False),
    ('shift',      'build/helpers/helper_shift.bin', 0xC750, False),
    ('glyph',      'build/helpers/disc_glyph.bin',   0xC800, False),
    ('dispatch',   'build/helpers/dispatch.bin',     0xCD00, False),
    ('install',    'build/helpers/install.bin',      0xCA00, False),
    ('tramp',      'build/helpers/tramp.bin',        0x7915, False),
    ('labels',     'build/helpers/romaji_labels_v2.bin', 0xA500, False),
    ('name',       'build/helpers/namecopy.bin',     0xDF40, False),
]
SIMULATED = {label for label, _f, _a, sim in ROUTINES if sim}


def decoder_bytes():
    import dte_patch
    return dte_patch.decoder()


def advstride_bytes():
    import patches_gate
    return patches_gate.EXPECT_ADV


SPECIAL = {'decoder': decoder_bytes, 'advstride': advstride_bytes}


def sweep(blob, base):
    """Linear sweep from offset 0; zero runs are linker padding, not instructions."""
    md = HD.make_md()
    ops = OrderedDict()
    i, n = 0, len(blob)
    while i < n:
        if blob[i] == 0x00:
            j = i
            while j < n and blob[j] == 0x00:
                j += 1
            i = j
            continue
        op = blob[i]
        ops.setdefault(op, base + i)
        try:
            text, ln = HD.decode_one(md, blob, i, base + i)
        except Exception:                                        # noqa: BLE001
            ln = 1
        i += max(1, ln)
    return ops


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--missing', action='store_true')
    ap.add_argument('--routine')
    ap.add_argument('--strict', action='store_true')
    a = ap.parse_args()

    rows = []
    union = OrderedDict()
    for label, rel, base, sim in ROUTINES:
        if a.routine and label != a.routine:
            continue
        blob = SPECIAL[label]() if label in SPECIAL else (ROOT / rel).read_bytes()
        ops = sweep(blob, base)
        missing = [(op, addr) for op, addr in ops.items() if op not in cpu_sim.OPS]
        rows.append((label, blob, base, ops, missing, sim))
        for op, addr in missing:
            union.setdefault(op, (addr, label))

    if a.missing:
        if not union:
            print('every opcode in the censused routines is implemented')
        for op, (addr, label) in union.items():
            print(f'${op:02X}   first at ${addr:04X}  ({label})')
        return 1 if (a.strict and any(s for *_x, s in rows) and union and
                     any(label in SIMULATED for label, *_ in rows
                         for op, _a in union.items() if union[op][1] == label)) else 0

    print(f'{"routine":10s} {"size":>5s} {"ops":>4s} {"impl":>5s} {"miss":>4s}  simulated')
    for label, blob, base, ops, missing, sim in rows:
        impl = len(ops) - len(missing)
        print(f'{label:10s} {len(blob):5d} {len(ops):4d} {impl:5d} {len(missing):4d}  '
              f'{"yes" if sim else ""}')
    print()
    print(f'cpu_sim.OPS implements {len(cpu_sim.OPS)} of 256 opcodes; '
          f'{len(union)} distinct opcode(s) used by these routines are missing')
    for op, (addr, label) in union.items():
        print(f'  ${op:02X}  first at ${addr:04X}  ({label})')

    bad = [label for label, _b, _ba, _o, m, _s in rows if m and label in SIMULATED]
    if bad:
        print()
        print(f'STRICT: these SIMULATED routines need opcodes the simulator lacks: {", ".join(bad)}')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
