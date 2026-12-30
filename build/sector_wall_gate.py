#!/usr/bin/env python3
"""sector_wall_gate — a message that crosses a sector wall must SHIP translated, both halves.

Why this exists (SCAN-S1, `build/tr/jp_scanner_audit_s42.md` §S1):
    The loader hands the game a sector's USER data contiguously, so a message can run past a
    sector's last user byte and continue at the next sector's first user byte (proof: the elder BG
    map crosses ud `0xB57800` and every row matches the live BAT). Every reader and writer now
    counts in that LINEAR view (`build/linear_view.py`), but nothing CHECKS the consequence: a body
    whose slot crosses a wall has a continuation the 0x1E walk never enumerated on its own, so a
    dropped/never-made corpus row leaves the tail drawing Japanese while every gate stays green -
    `untranslated_scan` skips the residue test for a COVERED record, and the tail is not covered.

    Measured 2026-12-07 on the s44+ disc: 5,901 pristine records, **104 crossing** a wall (69 end
    at their own 0x00, 35 at a page break) and exactly **1** ending exactly ON a wall
    (`0x538B23`, next linear byte 0x00 = a real end). All 104 ship non-pristine bytes today; the
    s42 audit's "25 tails / 229 B" was the pre-s44 state and is gone. This gate makes that state a
    ratchet instead of a memory.

What it charges (two shapes, both measured against the PRISTINE track):
    1. CROSSING  — the slot reaches past the wall and the shipped linear span is byte-identical to
       pristine: the whole record, tail included, still draws Japanese.
    2. WALL-CUT  — the slot ends exactly ON a wall and the next linear byte is neither 0x00 nor
       0x1E: the message was truncated by the frame, not by its own terminator, so its tail is
       unclaimed. (A wall cut whose next byte IS 0x00 is legitimate - that is `0x538B23`.)

Floors exist so a broken/wrong walk cannot pass by finding nothing (the project's recurring false
green: "a gate that reads a source table measures the source, not the product").

Usage
    python build/sector_wall_gate.py                     # report + verdict (disc image)
    python build/sector_wall_gate.py --ratchet build/gate_baselines.json
    python build/sector_wall_gate.py --bin build/t2_en_dte_rec.bin   # body stage
    python build/sector_wall_gate.py --selftest          # the pristine image must fail
Exit: 0 clean (or at/below the ratchet) · 1 charged · 2 usage/IO.
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import linear_view as L      # noqa: E402
import reinsert as R         # noqa: E402
import strict_scan as S      # noqa: E402

PRIST = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
DEFAULT_BIN = ROOT / 'build/t2_en_disc.bin'
KEY = 'sector_wall_unchanged'
MIN_RECORDS = 5000           # measured 5,901
MIN_CROSSING = 100           # measured 104


def analyse(shipped, pristine):
    """[(kind, offset, n, detail)] for every record the shipped image leaves Japanese."""
    rows = S.scan_records(pristine)
    offs = [r['offset'] for r in rows]
    crossing = 0
    charged = []
    for i, off in enumerate(offs):
        nxt = offs[i + 1] if i + 1 < len(offs) else None
        n, term = R.slot_spec(pristine, off, next_off=nxt)
        if not n:
            continue
        bs = L.user_off(off + 1)
        crosses = (L.wall(bs) - bs) < n
        if crosses:
            crossing += 1
        if crosses and L.linear(pristine, bs, n) == L.linear(shipped, bs, n):
            charged.append(('crossing', off, n, rows[i]['text']))
            continue
        raw_end = L.raw_end(bs, n)
        if raw_end % L.SECTOR == L.WALL:
            after = L.linear(pristine, raw_end, 1)
            if after not in (b'\x00', b'\x1e'):
                charged.append(('wall-cut', off, n, rows[i]['text']))
    return len(rows), crossing, charged


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin', default=str(DEFAULT_BIN), help='shipped image (disc or body)')
    ap.add_argument('--pristine', default=str(PRIST))
    ap.add_argument('--ratchet', default=None, help='gate_baselines.json: fail when the count grows')
    ap.add_argument('--top', type=int, default=10)
    ap.add_argument('--selftest', action='store_true', help='the pristine image must charge every row')
    args = ap.parse_args()

    try:
        shipped = pathlib.Path(args.bin).read_bytes()
        pristine = pathlib.Path(args.pristine).read_bytes()
    except OSError as e:
        print(f'FAIL (io): {e}')
        return 2
    if len(shipped) < 1000 or len(pristine) < 1000:
        print('FAIL (io): image too small - wrong file?')
        return 2

    total, crossing, charged = analyse(shipped, pristine)

    if args.selftest:
        # Poison: the pristine image IS the failure case. Every crossing record must be charged.
        p_total, p_cross, p_charged = analyse(pristine, pristine)
        n_cross = sum(1 for k, *_ in p_charged if k == 'crossing')
        ok = (p_cross == crossing and n_cross == crossing and crossing >= MIN_CROSSING)
        print(f'selftest: pristine-as-shipped charged {len(p_charged)} '
              f'({n_cross} crossing of {p_cross}); shipped charged {len(charged)}')
        if not ok:
            print('selftest FAIL: a reverted image did not charge every crossing record')
            return 1
        if len(charged) != 0:
            print('selftest FAIL: the real shipped image already has charges')
            return 1
        print('selftest PASS (reverted image -> every crossing charged; shipped -> 0)')
        return 0

    for kind, off, n, text in charged[:args.top]:
        print(f'  {kind:8} 0x{off:08X} n={n:<3} {text.replace(chr(10), "|")[:64]}')

    # a walk that finds nothing is a broken walk, not a clean disc
    if total < MIN_RECORDS or crossing < MIN_CROSSING:
        print(f'FAIL (walk): {total} record(s), {crossing} crossing a wall '
              f'(floors {MIN_RECORDS}/{MIN_CROSSING}) - the record walk did not run')
        return 1

    verdict = (f'{len(charged)} <= baseline {{b}} record(s) leave a sector-crossing tail Japanese '
               f'({crossing} crossing record(s) of {total})')
    if args.ratchet:
        path = pathlib.Path(args.ratchet)
        try:
            base = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as e:
            print(f'FAIL (ratchet): {e}')
            return 2
        if KEY not in base:
            print(f'FAIL (ratchet): no {KEY} baseline in {path}')
            return 1
        allow = base[KEY]
        if len(charged) > allow:
            print(f'FAIL (ratchet): {verdict.format(b=allow)}')
            return 1
        print(f'PASS (ratchet): {verdict.format(b=allow)}'
              + (' - lower the baseline' if len(charged) < allow else ''))
        return 0
    if charged:
        print(f'FAIL: {verdict.format(b=0)}')
        return 1
    print(f'PASS: {verdict.format(b=0)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
