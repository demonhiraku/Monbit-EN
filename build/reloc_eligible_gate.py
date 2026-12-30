#!/usr/bin/env python3
"""Gate: independent eligibility verification of every relocated record (RELOC-HARDEN-2 / F5).

Derives all expectations directly from the PRISTINE Track-2 image and the stub specification,
WITHOUT calling `reloc_text.build()`, and verifies the BUILT disc (`build/t2_en_disc.bin`):
  1. Source record in pristine Track 2:
     - slot_bytes >= 5,
     - pristine[src_offset] == 0x1E (message opener),
     - pristine[src_offset - 1] != 0x0D (not an inner page),
     - no 0x00 inside pristine[src_offset : src_offset + slot_bytes],
     - pristine[src_offset + slot_bytes] == 0x00 (whole message terminator),
     - does not overlap build/protected.py ranges or build/tr/nontext_records.tsv offsets.
  2. Built disc stub at src_offset:
     - equals [0x1E, 0x02, target_bank - 5, cpu_lo, cpu_hi] + [0x20] * (slot_bytes - 5),
     - no 0x00 anywhere in the stub slot,
     - cpu = 0xA000 + target_offset is inside $A000-$BFFF, and target_offset & 0xFF != 0,
     - byte immediately after the slot matches pristine (still 0x00).
  3. Relocated payload on built disc at LBA 25200:
     - pristine Track-2 sectors LBA 25200 .. 25200 + bank_count*4 - 1 are MODE1 and 100% zero,
     - built disc carries the exact manifest bytes at (target_bank - 0x6A)*0x2000 + target_offset,
     - the byte immediately following the payload (or last byte if bank-full) is 0x00.

Usage:
  python build/reloc_eligible_gate.py [--disc PATH] [--manifest PATH]
"""
from __future__ import annotations

import argparse
import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import protected  # noqa: E402

PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
DEFAULT_DISC = ROOT / 'build/t2_en_disc.bin'
DEFAULT_MANIFEST = ROOT / 'build/tr/rewrite/reloc.tsv'
NONTEXT_TSV = ROOT / 'build/tr/nontext_records.tsv'

SECTOR = 2352
HEADER = 16
DATA = 2048
TRACK_LBA0 = 230
RELOC_LBA = 25200
BANK0 = 0x6A
BANK_MAX = 0x7E            # bank $7F reserved for ITEM-NAMES-NARROW-1 (s86d)
BANK_SIZE = 0x2000
CPU_WIN = 0xA000
STUB_LEN = 5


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


def load_nontext() -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    if not NONTEXT_TSV.exists():
        return out
    for raw in NONTEXT_TSV.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or line.lower().startswith('offset\t'):
            continue
        parts = line.split('\t')
        if len(parts) < 2:
            continue
        off = protected.parse(parts[0])
        span = int(parts[1], 0)
        out.append((off, off + max(1, span)))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--disc', default=str(DEFAULT_DISC))
    ap.add_argument('--manifest', default=str(DEFAULT_MANIFEST))
    a = ap.parse_args()

    disc_path = pathlib.Path(a.disc)
    man_path = pathlib.Path(a.manifest)
    if not disc_path.exists() or not PRISTINE.exists():
        print(f'reloc_eligible: FAIL missing disc or pristine image')
        return 1
    if not man_path.exists():
        print('reloc_eligible: PASS (no manifest)')
        return 0

    disc = disc_path.read_bytes()
    pris = PRISTINE.read_bytes()
    nontext = load_nontext()

    with man_path.open(newline='', encoding='utf-8') as fh:
        rows = [r for r in csv.DictReader(fh, delimiter='\t')
                if any((v or '').strip() for k, v in r.items() if k is not None)]

    if not rows:
        print('reloc_eligible: PASS (0 rows)')
        return 0

    fails: list[str] = []
    max_bank = BANK0
    checked_payloads: set[tuple[int, int]] = set()
    parsed = []

    for idx, r in enumerate(rows, 2):
        src = int(r['src_offset'], 0)
        slot = int(r['slot_bytes'], 0)
        bank = int(r['target_bank'], 0)
        off = int(r['target_offset'], 0)
        data = bytes.fromhex(r['data_hex'].replace(' ', ''))
        max_bank = max(max_bank, bank)
        parsed.append((idx, src, slot, bank, off, data))

        if slot < STUB_LEN:
            fails.append(f'line {idx} {src:#x}: slot_bytes {slot} < {STUB_LEN}')
            continue
        if not (BANK0 <= bank <= BANK_MAX):
            fails.append(f'line {idx} {src:#x}: bank ${bank:02X} out of range')
            continue
        if not (0 <= off < BANK_SIZE) or off + len(data) > BANK_SIZE:
            fails.append(f'line {idx} {src:#x}: payload out of bank bounds')
            continue
        if (off & 0xFF) == 0:
            fails.append(f'line {idx} {src:#x}: target_offset ${off:04X} has 0x00 low byte')

        # Pristine eligibility checks
        if src <= 0 or src + slot >= len(pris):
            fails.append(f'line {idx} {src:#x}: src out of pristine bounds')
            continue
        if pris[src] != 0x1E:
            fails.append(f'line {idx} {src:#x}: pristine byte is ${pris[src]:02X}, expected $1E')
        if pris[src - 1] == 0x0D:
            fails.append(f'line {idx} {src:#x}: inner page (preceded by $0D)')
        if 0 in pris[src:src + slot]:
            fails.append(f'line {idx} {src:#x}: pristine slot contains $00')
        if pris[src + slot] != 0x00:
            fails.append(f'line {idx} {src:#x}: pristine byte after slot is ${pris[src+slot]:02X}, expected $00')
        if protected.blocked(src, slot):
            fails.append(f'line {idx} {src:#x}: overlaps protected range')
        for nlo, nhi in nontext:
            if src < nhi and src + slot > nlo:
                fails.append(f'line {idx} {src:#x}: overlaps nontext range {nlo:#x}..{nhi:#x}')

        # Independent built-disc stub check
        cpu = CPU_WIN + off
        want = bytes([0x1E, 0x02, bank - 5, cpu & 0xFF, cpu >> 8]) + b'\x20' * (slot - STUB_LEN)
        got = disc[src:src + slot]
        if got != want:
            fails.append(f'line {idx} {src:#x}: built stub mismatch')
        if 0 in got:
            fails.append(f'line {idx} {src:#x}: built stub contains $00')
        if disc[src + slot] != pris[src + slot]:
            fails.append(f'line {idx} {src:#x}: byte after slot changed on built disc')

    # Verify pristine LBA zero block independently
    bank_count = max_bank - BANK0 + 1
    nsec = (bank_count * BANK_SIZE) // DATA
    for i in range(nsec):
        sec_off = (TRACK_LBA0 + RELOC_LBA + i) * SECTOR
        sec = pris[sec_off:sec_off + SECTOR]
        if len(sec) != SECTOR or sec[15] != 1:
            fails.append(f'pristine LBA {RELOC_LBA + i}: not a MODE1 sector')
        elif any(sec[HEADER:HEADER + DATA]):
            fails.append(f'pristine LBA {RELOC_LBA + i}: non-zero byte in pristine free block')

    # Verify built-disc relocated payload bytes + terminator byte
    payload = read_ud(disc, RELOC_LBA, bank_count * BANK_SIZE)
    for idx, src, slot, bank, off, data in parsed:
        key = (bank, off)
        if key in checked_payloads:
            continue
        checked_payloads.add(key)
        pos = (bank - BANK0) * BANK_SIZE + off
        got = payload[pos:pos + len(data)]
        if got != data:
            fails.append(f'line {idx} {src:#x}: built payload mismatch at ${bank:02X}:${off:04X}')
        if pos + len(data) < (bank - BANK0 + 1) * BANK_SIZE:
            term = payload[pos + len(data)]
            if term != 0x00:
                fails.append(f'line {idx} {src:#x}: byte after payload is ${term:02X}, expected $00')
        elif not data or data[-1] != 0x00:
            fails.append(f'line {idx} {src:#x}: bank-full payload lacks $00 terminator')

    for f in fails[:20]:
        print(f'reloc_eligible: FAIL {f}')
    if len(fails) > 20:
        print(f'reloc_eligible: ... and {len(fails) - 20} more failure(s)')
    if fails:
        return 1
    print(f'reloc_eligible: PASS ({len(parsed)} rows, {len(checked_payloads)} payloads, '
          f'{bank_count} banks, pristine LBA {RELOC_LBA}..{RELOC_LBA + nsec - 1} zero)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
