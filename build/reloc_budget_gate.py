#!/usr/bin/env python3
"""Gate: relocated text fits inside card-RAM banks $6A-$7F without overlap (RELOC-HARDEN-2).

Reads `build/tr/rewrite/reloc.tsv` and verifies:
  - every target_bank is in $6A..$7F (22 banks, 180,224 B total),
  - every payload fits inside its single bank (target_offset + len(data) <= 8,192),
  - no two distinct payloads overlap (including a 1-byte zero terminator gap),
    while identical shared payloads at the same (target_bank, target_offset) are deduplicated,
  - per-bank unique bytes <= 8,192 and total unique bytes <= 180,224,
  - optional `--ratchet build/gate_baselines.json` enforces `reloc_budget_bytes`.

Usage:
  python build/reloc_budget_gate.py [--manifest PATH] [--ratchet build/gate_baselines.json]
"""
from __future__ import annotations

import argparse
import csv
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = ROOT / 'build/tr/rewrite/reloc.tsv'
BANK0 = 0x6A
BANK_MAX = 0x7E            # bank $7F reserved for ITEM-NAMES-NARROW-1 (s86d)
BANK_SIZE = 0x2000
TOTAL_BANKS = BANK_MAX - BANK0 + 1
TOTAL_BUDGET = TOTAL_BANKS * BANK_SIZE


def load_rows(path: pathlib.Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline='', encoding='utf-8') as fh:
        reader = csv.DictReader(fh, delimiter='\t')
        rows = []
        for lineno, r in enumerate(reader, 2):
            if not any((v or '').strip() for k, v in r.items() if k is not None):
                continue
            rows.append({
                'line': lineno,
                'src_offset': int(r['src_offset'], 0),
                'slot_bytes': int(r['slot_bytes'], 0),
                'target_bank': int(r['target_bank'], 0),
                'target_offset': int(r['target_offset'], 0),
                'data': bytes.fromhex(r['data_hex'].replace(' ', '')),
            })
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--manifest', default=str(DEFAULT_MANIFEST))
    ap.add_argument('--ratchet', default=None, help='path to build/gate_baselines.json')
    a = ap.parse_args()

    rows = load_rows(pathlib.Path(a.manifest))
    fails: list[str] = []
    shared: dict[tuple[int, int], bytes] = {}
    bank_spans: dict[int, list[tuple[int, int, int]]] = {}
    bank_bytes: dict[int, int] = {}

    for row in rows:
        ln = row['line']
        b = row['target_bank']
        off = row['target_offset']
        data = row['data']
        n = len(data)
        if not (BANK0 <= b <= BANK_MAX):
            fails.append(f'line {ln}: bank ${b:02X} outside ${BANK0:02X}-${BANK_MAX:02X}')
            continue
        if off < 0 or off >= BANK_SIZE:
            fails.append(f'line {ln}: offset ${off:04X} outside $0000-$1FFF')
            continue
        if off + n > BANK_SIZE:
            fails.append(f'line {ln}: payload {n} B crosses end of bank ${b:02X} at ${off:04X}')
            continue
        key = (b, off)
        if key in shared:
            if shared[key] != data:
                fails.append(f'line {ln}: conflicting payload at ${b:02X}:${off:04X}')
            continue
        shared[key] = data
        spans = bank_spans.setdefault(b, [])
        for a0, a1, other_ln in spans:
            if off < a1 + 1 and a0 < off + n + 1:
                fails.append(f'line {ln}: overlaps line {other_ln} in bank ${b:02X} '
                             f'(${off:04X}..${off+n:04X} vs ${a0:04X}..${a1:04X})')
        spans.append((off, off + n, ln))
        bank_bytes[b] = bank_bytes.get(b, 0) + n

    for b, used in sorted(bank_bytes.items()):
        if used > BANK_SIZE:
            fails.append(f'bank ${b:02X}: {used} B exceeds {BANK_SIZE} B')

    total_used = sum(bank_bytes.values())
    if total_used > TOTAL_BUDGET:
        fails.append(f'total {total_used} B exceeds budget {TOTAL_BUDGET} B')

    used_banks = len(bank_bytes)
    remaining = TOTAL_BUDGET - total_used

    ratchet_note = ''
    if a.ratchet:
        base_path = pathlib.Path(a.ratchet)
        base = json.loads(base_path.read_text(encoding='utf-8'))
        cap = base.get('reloc_budget_bytes')
        if cap is None:
            fails.append(f'baseline key reloc_budget_bytes missing in {base_path}')
        elif total_used > cap:
            fails.append(f'total {total_used} B > baseline reloc_budget_bytes {cap} B')
        else:
            ratchet_note = f', baseline {cap} B'

    for f in fails:
        print(f'reloc_budget: FAIL {f}')
    if fails:
        return 1
    print(f'reloc_budget: PASS ({len(rows)} rows, {len(shared)} unique payloads, '
          f'{used_banks}/{TOTAL_BANKS} banks, {total_used}/{TOTAL_BUDGET} B used, '
          f'{remaining} B free{ratchet_note})')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
