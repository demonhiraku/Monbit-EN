#!/usr/bin/env python3
"""Prove the $354E battle-direction trampoline (bank $68 $C680, index 1) + all 11 s86g items.

1. Emulator runtime proof (pceharness.py):
   Runs a BaseRAM test program through the real page-1 bootstrap + dispatcher ($7919 -> $CD00
   index 1 -> $C680 `bdir`) with shipped `build/bank68_install.bin` and a real battle-overlay
   `$C5B5..$C65B` block copied from `build/t2_en_disc.bin` into bank $84:
     - $397A = 0 (前)  -> $354E receives "the front\\0", X and MPR5/MPR6 preserved
     - $397A = 1 (後)  -> $354E receives "the back\\0",  X and MPR5/MPR6 preserved
     - $397A = 2 (横)  -> $354E receives "the side\\0",  X and MPR5/MPR6 preserved
     - $397A = 3       -> $354E receives "Toby  \\0" from caller's bank $84 $C5E4
     - $397A = 14      -> $354E receives "Attack\\0" from caller's bank $84 $C63D

2. Built-disc byte verification across all 11 s86g items on `build/t2_en_disc.bin`:
   - 0x6307B8 HUD banner #44 (`Utopia`), 0x1343DF (`Trip Cape`), 0xDD601A..0xDD604B (5 racers),
     77 battle `$354E` hooks, 0xC008F1 Voice Cast Card #4 across sector wall, and all 6 B0/0x1E
     dialogue/system lines with preceding VM pointer headers intact.

Usage:
  python build/bdir_test.py
"""
from __future__ import annotations

import pathlib
import struct
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import dte_compress as D         # noqa: E402
import linear_view as LV         # noqa: E402
import runtime_names_patch as RN # noqa: E402
import ui_banner_patch as UB     # noqa: E402

PROG = 0x3000
SAVE_SLOTS = 0x3A00   # 5 x 16 B snapshots of $354E after calls 0, 1, 2, 3, 14
OUT = 0x3A90
BOOT = 0x7919
WORK = 0x2000
BANK = 0x2000


def var_region(blob: bytes, name: str) -> tuple[int, int]:
    pos = 0
    while pos < len(blob) - 6:
        ln = blob[pos]
        nm = blob[pos + 1:pos + 1 + ln]
        if 1 <= ln <= 64 and all(32 <= c < 127 for c in nm):
            sz = struct.unpack('<I', blob[pos + 1 + ln:pos + 5 + ln])[0]
            if sz and pos + 5 + ln + sz <= len(blob):
                if nm.decode() == name:
                    return pos + 5 + ln, sz
                pos += 5 + ln + sz
                continue
        pos += 1
    raise SystemExit(f'no {name} var')


class Emit:
    def __init__(self, base: int) -> None:
        self.b = bytearray()
        self.base = base

    def add(self, *bs: int) -> None:
        self.b += bytes(bs)

    def align(self, nibble: int) -> None:
        while (self.base + len(self.b)) & 0x0F != nibble:
            self.b.append(0xEA)

    def abs(self, op: int, addr: int) -> None:
        self.add(op, addr & 0xFF, addr >> 8)


def program() -> bytes:
    e = Emit(PROG)
    e.add(0xA2, 0xFF, 0x9A)               # ldx #$ff / txs
    e.add(0x78)                           # sei
    e.add(0xA9, 0x84, 0x53, 0x40)         # MPR6 = $84 (battle overlay bank)
    e.add(0xA9, 0x83, 0x53, 0x20)         # MPR5 = $83 (sentinel MPR5)

    test_indices = [0, 1, 2, 3, 14]
    for slot_i, idx in enumerate(test_indices):
        e.add(0xA9, idx)
        e.abs(0x8D, 0x397A)               # sta $397A
        e.add(0xA2, 0x50 + slot_i)        # ldx #$50+slot_i (must survive call via $DAB0)
        # align site low nibble to $F -> return PC-1 = site+2 has low nibble ($F+2)&$F = 1 -> index 1 (`bdir`)
        e.align(0xF)
        e.add(0x20, BOOT & 0xFF, BOOT >> 8)
        # Record X, MPR5, MPR6
        e.abs(0x8E, OUT + slot_i * 3 + 0) # stx OUT+...
        e.add(0x43, 0x20)                 # tma #$20 (MPR5)
        e.abs(0x8D, OUT + slot_i * 3 + 1)
        e.add(0x43, 0x40)                 # tma #$40 (MPR6)
        e.abs(0x8D, OUT + slot_i * 3 + 2)
        # Copy 16 B from $354E to SAVE_SLOTS + 16*slot_i using TII (73 src dst len)
        dst = SAVE_SLOTS + 16 * slot_i
        e.add(0x73, 0x4E, 0x35, dst & 0xFF, dst >> 8, 0x10, 0x00)

    e.add(0xA9, 0xAA)
    e.abs(0x8D, OUT + 15)
    spin = PROG + len(e.b)
    e.abs(0x4C, spin)
    return bytes(e.b)


def decode_disc_str(disc: bytes, off: int, slot: int, table: bytes, is_1e: bool = False) -> str:
    raw = LV.linear(disc, off + (1 if is_1e else 0), slot)
    if 0 in raw:
        raw = raw[:raw.index(0)]
    out = []
    for b in raw:
        if 0xA0 <= b <= 0xFF:
            pair = table[(b - 0xA0) * 2:(b - 0xA0) * 2 + 2]
            out.append(pair.decode('latin1'))
        elif b == 0x0D:
            out.append('\n')
        elif 0x20 <= b < 0x7F:
            out.append(chr(b))
        else:
            out.append(f'[{b:02X}]')
    return ''.join(out).rstrip(' ')


def verify_disc_items() -> list[str]:
    fails: list[str] = []
    disc = (ROOT / 'build' / 't2_en_disc.bin').read_bytes()
    pris = (ROOT / 'build' / 't2_vwf.bin').read_bytes()
    table = (ROOT / 'build' / 'tr' / 'dte_dict_rec96.bin').read_bytes()

    # 1. Banner #44 Utopia @ 0x6307B8
    if disc[0x6307B7] != 0x50 or disc[0x6307B8:0x6307B8 + 12] != UB.build_plain('Utopia'):
        fails.append('0x6307B8 Utopia banner mismatch')

    # 2. runtime_names gate (77 battle $354E + 5 racetrack $353E)
    ok_rn, msg_rn = RN.gate_check(ROOT / 'build' / 't2_en_disc.bin')
    if not ok_rn:
        fails.append(f'runtime_names gate: {msg_rn}')

    # 3. 0x1343DF Trip Cape (plain ASCII in 12 B slot, preceded by pointer table ending `4f a7 ...`)
    s_1343df = LV.linear(disc, 0x1343DF, 13)
    if s_1343df != b'Trip Cape   \x00':
        fails.append(f'0x1343DF expected Trip Cape, got {s_1343df!r}')

    # 4. Voice Cast Card #4 @ 0xC008F1 (66 B across Mode-1 sector wall at 0xC00930)
    c4 = decode_disc_str(disc, 0xC008F1, 66, table)
    want_c4 = 'Voice Cast: Hideyuki Tanaka\nRyutaro Kajino\nKazuo Enomoto'
    if c4 != want_c4:
        fails.append(f'0xC008F1 Voice Cast Card #4 got {c4!r}, want {want_c4!r}')

    # 5. B0-headed strings (verify preceding B0 header bytes untouched AND English body matches)
    b0_checks = [
        (0xB287B5, 6, 0xB287BB, 21, "[81][97][10]'s\nparty came to their senses."),
        (0x3AD6C7, 6, 0x3AD6CD, 18, 'The spring drug worked.[1A]'),
        (0x12E601, 6, 0x12E607,  9, "Can't use now."),
    ]
    for hdr_off, hdr_len, txt_off, slot, want in b0_checks:
        if LV.linear(disc, hdr_off, hdr_len) != LV.linear(pris, hdr_off, hdr_len):
            fails.append(f'0x{hdr_off:06X} B0 pointer header altered!')
        got = decode_disc_str(disc, txt_off, slot, table)
        if got != want:
            fails.append(f'0x{txt_off:06X} got {got!r}, want {want!r}')

    # 6. Sound Room 0x12A464 & 0x12A471
    for txt_off, slot, want in [
        (0x12A464, 12, 'Switching to SFX.'),
        (0x12A471, 46, 'Cursor Up/Down: Select\n[11]: Sound Start\n[12]: Exit Music Room'),
    ]:
        got = decode_disc_str(disc, txt_off, slot, table)
        if got != want:
            fails.append(f'0x{txt_off:06X} got {got!r}, want {want!r}')

    # 7. Two 0x1E ellipsis records 0x37EBBC & 0x37F3E2
    for off in (0x37EBBC, 0x37F3E2):
        if disc[off] != 0x1E:
            fails.append(f'0x{off:06X} lost leading 0x1E')
        got = decode_disc_str(disc, off, 14, table, is_1e=True)
        if got != '... ... ...':
            fails.append(f'0x{off:06X} got {got!r}, want "... ... ..."')

    return fails


def main() -> int:
    disc_fails = verify_disc_items()
    for f in disc_fails:
        print('  FAIL disc:', f)
    if disc_fails:
        return 1
    print('  ok   all 11 s86g items verified on build/t2_en_disc.bin (headers, walls, terminators intact)')

    blob = bytearray((ROOT / 'build' / 'bj_disc.raw').read_bytes())
    bank68 = (ROOT / 'build' / 'bank68_install.bin').read_bytes()
    so, _ = var_region(bytes(blob), 'SysCardRAM')
    blob[so:so + BANK] = bank68

    # Copy a real battle overlay $C59A..$C65B block from the built disc into bank $84 ($C59A = offset $059A)
    disc_ud = RN.deframe((ROOT / 'build' / 't2_en_disc.bin').read_bytes())
    b_sites = RN.find_all(disc_ud, RN.BATTLE_ANCHOR_EN)
    assert len(b_sites) == 77
    overlay_slice = disc_ud[b_sites[0]:b_sites[0] + (0xC660 - 0xC59A)]

    co, csz = var_region(bytes(blob), 'CDRAM')
    cdr = bytearray(blob[co:co + csz])
    b84_off = (0x84 - 0x80) * BANK + 0x059A
    cdr[b84_off:b84_off + len(overlay_slice)] = overlay_slice
    blob[co:co + csz] = cdr

    o, sz = var_region(bytes(blob), 'BaseRAM')
    ram = bytearray(blob[o:o + sz])
    prog = program()
    ram[PROG - WORK:PROG - WORK + len(prog)] = prog
    ram[SAVE_SLOTS - WORK:SAVE_SLOTS - WORK + 80] = bytes(80)
    ram[OUT - WORK:OUT - WORK + 16] = bytes(16)
    blob[o:o + sz] = ram
    po, _ = var_region(bytes(blob), 'PC')
    blob[po:po + 2] = struct.pack('<H', PROG)
    raw_out = ROOT / 'build' / 'bdir_test.raw'
    ram_out = ROOT / 'build' / 'bdir_test_ram.bin'
    raw_out.write_bytes(bytes(blob))

    r = subprocess.run(
        [sys.executable, 'build/pceharness.py', '--state', str(raw_out),
         '--frames', '8', '--sysdir', 'build/vendor/stocksys', '--ram', str(ram_out)],
        cwd=str(ROOT), capture_output=True, text=True, timeout=180
    )
    if 'loaded' not in (r.stdout + r.stderr):
        print(r.stdout[-800:], r.stderr[-800:])
        raise SystemExit('state rejected')

    got = ram_out.read_bytes()
    out = got[OUT - WORK:OUT - WORK + 16]
    expected_strings = [
        (0,  b'the front\x00'),
        (1,  b'the back\x00'),
        (2,  b'the side\x00'),
        (3,  b'Toby  \x00'),
        (14, b'Attack\x00'),
    ]
    bad = 0
    if out[15] != 0xAA:
        print(f'  FAIL completion marker got ${out[15]:02X}, want $AA')
        return 1
    for slot_i, (idx, want_b) in enumerate(expected_strings):
        cell = got[SAVE_SLOTS - WORK + 16 * slot_i:SAVE_SLOTS - WORK + 16 * (slot_i + 1)]
        rx, rm5, rm6 = out[slot_i * 3:slot_i * 3 + 3]
        ok = (cell[:len(want_b)] == want_b and rx == 0x50 + slot_i and rm5 == 0x83 and rm6 == 0x84)
        bad += not ok
        print(f'  idx={idx:2d} -> {cell[:len(want_b)]!r:15s} X=${rx:02X} MPR5=${rm5:02X} MPR6=${rm6:02X} '
              f'{"ok" if ok else "FAIL"}')
    print('PASS' if not bad else f'FAIL ({bad})')
    return 0 if not bad else 1


if __name__ == '__main__':
    raise SystemExit(main())
