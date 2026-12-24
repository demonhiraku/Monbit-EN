#!/usr/bin/env python3
"""Gate: relocated rows are pump-only dialogue records and subs_msg redirects (RELOC-HARDEN-2).

Static checks on `build/tr/rewrite/reloc.tsv` against the built disc and project registries:
  1. Every relocated `src_offset` exists in `build/tr/rewrite/instances.tsv` with
     class in (`dialogue`, `record`) and vm_opcode == `0x1E` (no menu/battle/UI inline tables).
  2. No relocated slot overlaps any UI/composer/name patch table range (`build/tr/menu_labels.tsv`,
     `build/tr/place_names.tsv`, or the resident menu/UI page `0x89000..0x89800`,
     `0x8DC00..0x8E200`, `0x93000..0x93800`, `0x9F0C0..0x9F340`).
  3. Built disc contains the shipped bank-$68 `subs_msg` hook anchor (stub magic `1E 02` handling
     in `build/bank68_install.bin` matches the disc's installed bank-$68 blob) so every stub
     reaches the real redirect path.

Usage:
  python build/reloc_pump_only_gate.py [--disc PATH] [--manifest PATH] [--runtime]
  (--runtime also invokes build/reloc_test.py when the libretro core is available.)
"""
from __future__ import annotations

import argparse
import csv
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_DISC = ROOT / 'build/t2_en_disc.bin'
DEFAULT_MANIFEST = ROOT / 'build/tr/rewrite/reloc.tsv'
INSTANCES_TSV = ROOT / 'build/tr/rewrite/instances.tsv'
MENU_LABELS_TSV = ROOT / 'build/tr/menu_labels.tsv'
PLACE_NAMES_TSV = ROOT / 'build/tr/place_names.tsv'
BANK68_BIN = ROOT / 'build/bank68_install.bin'

SECTOR = 2352
HEADER = 16
DATA = 2048
TRACK_LBA0 = 230

# Non-pump UI / composer / resident-page ranges (user-data offsets converted cautiously,
# plus raw file ranges covered by menu_labels.tsv / place_names.tsv converted to raw offsets).
NON_PUMP_UD_RANGES = [
    (0x89000, 0x89800, 'field/stats composer block'),
    (0x8DC00, 0x8E200, 'UI composer block'),
    (0x93000, 0x93800, 'resident 8x8 tile page'),
    (0x9F0C0, 0x9F340, 'Fly/Teleport 24-town block'),
]


def read_ud(img: bytes, lba: int, nbytes: int) -> bytes:
    out = bytearray()
    cur, rem = lba, nbytes
    while rem > 0:
        off = (TRACK_LBA0 + cur) * SECTOR + HEADER
        take = min(DATA, rem)
        out.extend(img[off:off + take])
        rem -= take
        cur += 1
    return bytes(out)


def ud_to_raw(ud_off: int) -> int:
    sec = ud_off // DATA
    in_sec = ud_off % DATA
    return (TRACK_LBA0 + sec) * SECTOR + HEADER + in_sec


def load_non_pump_raw_ranges() -> list[tuple[int, int, str]]:
    out: list[tuple[int, int, str]] = []
    for lo, hi, why in NON_PUMP_UD_RANGES:
        out.append((ud_to_raw(lo), ud_to_raw(hi), why))
    for path, label in ((MENU_LABELS_TSV, 'menu_labels'), (PLACE_NAMES_TSV, 'place_names')):
        if not path.exists():
            continue
        with path.open(newline='', encoding='utf-8') as fh:
            for line in fh:
                s = line.strip()
                if not s or s.startswith('#') or s.startswith('key\t') or s.startswith('id\t'):
                    continue
                cols = s.split('\t')
                if len(cols) < 3:
                    continue
                try:
                    ud_off = int(cols[1], 0)
                    cells = int(cols[2], 0)
                except ValueError:
                    continue
                raw = ud_to_raw(ud_off)
                out.append((raw, raw + max(1, cells * 2), f'{label}:{cols[0]}'))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--disc', default=str(DEFAULT_DISC))
    ap.add_argument('--manifest', default=str(DEFAULT_MANIFEST))
    ap.add_argument('--runtime', action='store_true', help='also run build/reloc_test.py')
    a = ap.parse_args()

    man_path = pathlib.Path(a.manifest)
    disc_path = pathlib.Path(a.disc)
    if not man_path.exists():
        print('reloc_pump_only: PASS (no manifest)')
        return 0
    if not disc_path.exists():
        print('reloc_pump_only: FAIL disc missing')
        return 1

    with man_path.open(newline='', encoding='utf-8') as fh:
        rows = [r for r in csv.DictReader(fh, delimiter='\t')
                if any((v or '').strip() for k, v in r.items() if k is not None)]

    inst_by_off: dict[int, tuple[str, str, str, str]] = {}
    with INSTANCES_TSV.open(newline='', encoding='utf-8') as fh:
        for r in csv.DictReader(fh, delimiter='\t'):
            po = (r['pristine_offset'] or '').strip()
            if not po:
                continue
            inst_by_off[int(po, 0)] = (r['class'], r['role'], r['vm_opcode'], r['evidence_path'])

    non_pump = load_non_pump_raw_ranges()
    fails: list[str] = []
    by_evidence: dict[str, int] = {}

    for idx, r in enumerate(rows, 2):
        src = int(r['src_offset'], 0)
        slot = int(r['slot_bytes'], 0)
        info = inst_by_off.get(src)
        if info is None:
            fails.append(f'line {idx} {src:#x}: absent from instances.tsv')
            continue
        cls, role, op, ev = info
        if cls not in ('dialogue', 'record') or op != '0x1E':
            fails.append(f'line {idx} {src:#x}: non-pump class={cls} role={role} opcode={op} ({ev})')
        by_evidence[ev] = by_evidence.get(ev, 0) + 1
        for lo, hi, why in non_pump:
            if src < hi and src + slot > lo:
                fails.append(f'line {idx} {src:#x}: overlaps non-pump range {why}')

    # Check bank-$68 subs_msg redirect blob on the built disc matches build/bank68_install.bin
    disc = disc_path.read_bytes()
    ipl = read_ud(disc, 1, 14)
    blk = int.from_bytes(ipl[:3], 'big')
    inst_blob = read_ud(disc, blk, 8192)
    ref_blob = BANK68_BIN.read_bytes()
    # Mask only the two documented disc-stage writes into bank $68:
    #   $CBF4-$CBFF (0x0BF4..0x0C00): ITEM_LBA/RELOC_LBA/RELOC_BANKS/SUBS_LBA (disc_only_install.py)
    #   $D200-$DA9B (0x1200..0x1A9C): name-entry tables (romaji_name_patch.py)
    # Every other byte — including $CD00 dispatch and $CE00+ subs_msg/chk_redir — must match exactly.
    def _strip(buf: bytes) -> bytes:
        return buf[:0x0BF4] + buf[0x0C00:0x1200] + buf[0x1A9C:]

    if _strip(inst_blob) != _strip(ref_blob):
        diffs = [i for i in range(len(ref_blob))
                 if not (0x0BF4 <= i < 0x0C00 or 0x1200 <= i < 0x1A9C) and inst_blob[i] != ref_blob[i]]
        fails.append(f'installed bank-$68 blob differs from build/bank68_install.bin at {len(diffs)} byte(s), '
                     f'first={diffs[0]:#x}')
    # Verify stub magic sequence CMP #$1E / CMP #$02 exists inside installed blob
    if b'\xC9\x1E' not in inst_blob or b'\xC9\x02' not in inst_blob:
        fails.append('installed bank-$68 blob lacks CMP #$1E / CMP #$02 stub check')

    if a.runtime:
        res = subprocess.run([sys.executable, str(ROOT / 'build/reloc_test.py')],
                             cwd=str(ROOT), capture_output=True, text=True, timeout=180)
        if res.returncode != 0:
            fails.append(f'reloc_test.py failed: {(res.stdout + res.stderr).strip().splitlines()[-1:]}')

    for f in fails[:20]:
        print(f'reloc_pump_only: FAIL {f}')
    if fails:
        return 1
    ev_summary = ', '.join(f'{pathlib.Path(k).name}={v}' for k, v in sorted(by_evidence.items()))
    print(f'reloc_pump_only: PASS ({len(rows)} rows all 0x1E pump-only: {ev_summary}; '
          f'bank-$68 blob matches disc)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
