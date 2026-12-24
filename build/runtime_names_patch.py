#!/usr/bin/env python3
"""RUNTIME-NAMES-1 (s86g): $354E battle directions (x77) + $353E racetrack monster racers.

Covers the two remaining runtime RAM string tables discovered by the exhaustive 52.3 MB C5/C6/C7 sweep:

1. Battle $354E zone names (`前` / `後` / `横`, entries 0..2 of the 19-pointer table at CPU $C5B5,
   duplicated across all **77** battle overlays; first copy at raw 0x0B5D2B..0x0B5D33):
   - Used live in battle by `A light wall rose at\\n@[11].` (0x15A516) and `@[10] moved to\\n@[11].` (0x15A8C1).
   - Each pristine slot at $C5DB/$C5DE/$C5E1 is only 3 bytes (`91 4F 00`, `8C E3 00`, `89 A1 00`), and
     entries 3..18 (`Toby`..`MP` at 0x0B5D34..0x0B5DA4) are corpus claims whose `0x00` terminators are
     enforced by `write_invariant.py`.
   - Solution: hook the 27-byte loader `$C59A..$C5B4` in all 77 overlays to jump via `$C59F: jsr $7919`
     (`($C59F + 2) & $0F == 1` -> bank-$68 dispatcher slot 1 -> `bdir` at `$C680`, `build/helpers/bdir.asm`),
     which writes `"the front\\0"`, `"the back\\0"`, `"the side\\0"` into `$354E` for indices 0..2 and reads
     `$C5B5,Y` from the caller's battle bank (`$792D`) for indices 3..18. Also overwrites the 9 inline SJIS
     bytes at `$C5DB..$C5E3` with `Fr\\0Bk\\0Sd\\0` so zero Shift-JIS bytes survive on the disc.

2. Racetrack $353E monster-racer names (`ウシッペ　`, `カメッコ　`, `ムシロン　`, `ケロップ　`, `トリタン　` at
   raw 0xDD601A..0xDD604B, 5 x 10 B, 1 copy):
   - Copied 10 bytes into `$353E..$3547` (after `TAI $20FE,$353E,#$000C` zeroes `$353E..$3549`) by native
     routine `$BCB0` (`e0 52 b0 bc`), then expanded by `@[10]` in `A ticket for the @[10] course, then.`
     (0xDD5A90) and `@[11] rank\\n@[10]` (0xDD5CF5).
   - Replaced in place with NUL-padded 10-byte ASCII names (`Ushippe`, `Kamekko`, `Mushiron`, `Keroppu`,
     `Toritan`) so `@[10]` stops cleanly at the first NUL with no trailing space gap before `" course"`.

Usage:
  python build/runtime_names_patch.py [build/t2_en_disc.bin] --check
  python build/runtime_names_patch.py [build/t2_en_disc.bin] --write
  python build/runtime_names_patch.py [build/t2_en_disc.bin] --gate
  python build/runtime_names_patch.py --selftest
"""
from __future__ import annotations

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import patches_gate as PG  # noqa: E402

DISC_DEFAULT = ROOT / 'build' / 't2_en_disc.bin'
BDIR_BIN = ROOT / 'build' / 'helpers' / 'bdir.bin'
BDIR_ADDR = 0xC680
SECTOR, HEAD, USER = 2352, 16, 2048

EXPECT_BATTLE_COPIES = 77
EXPECT_RACE_COPIES = 1

# --- 1. Battle $C59A..$C5E3 (74 B = 27 B code + 38 B pointer table + 9 B 前/後/横) ---
BATTLE_CODE_JP = bytes.fromhex(
    'ad 7a 39 0a a8 b9 b5 c5 85 05 b9 b6 c5 85 06 '
    'c2 b1 05 99 4e 35 f0 03 c8 80 f6 60'
)
# $C59A: bra $c59f (80 03) / nop x3 (ea ea ea)
# $C59F: jsr $7919 (20 19 79) -> ($C59F+2)&$0F = $C5A1&$0F = 1
# $C5A2: rts (60) / nop x18
BATTLE_CODE_EN = bytes.fromhex(
    '80 03 ea ea ea 20 19 79 60 ' + ' '.join(['ea'] * 18)
)
BATTLE_PTRS = bytes.fromhex(
    'db c5 de c5 e1 c5 e4 c5 eb c5 f4 c5 fd c5 0c c6 15 c6 '
    '1a c6 1f c6 28 c6 2f c6 36 c6 3d c6 44 c6 4b c6 52 c6 57 c6'
)
BATTLE_DIRS_JP = bytes.fromhex('91 4f 00 8c e3 00 89 a1 00')   # 前\0後\0横\0
BATTLE_DIRS_EN = b'Fr\x00Bk\x00Sd\x00'

BATTLE_ANCHOR_JP = BATTLE_CODE_JP + BATTLE_PTRS + BATTLE_DIRS_JP
BATTLE_ANCHOR_EN = BATTLE_CODE_EN + BATTLE_PTRS + BATTLE_DIRS_EN

# --- 2. Racetrack $BCF0..$BD2B (60 B = 10 B 5-ptr table + 5 x 10 B SJIS racer names) ---
RACE_PTRS = bytes.fromhex('fa bc 04 bd 0e bd 18 bd 22 bd')
RACE_PAIRS: list[tuple[bytes, str]] = [
    (bytes.fromhex('83 45 83 56 83 62 83 79 81 40'), 'Ushippe'),   # ウシッペ　
    (bytes.fromhex('83 4a 83 81 83 62 83 52 81 40'), 'Kamekko'),   # カメッコ　
    (bytes.fromhex('83 80 83 56 83 8d 83 93 81 40'), 'Mushiron'),  # ムシロン　
    (bytes.fromhex('83 50 83 8d 83 62 83 76 81 40'), 'Keroppu'),   # ケロップ　
    (bytes.fromhex('83 67 83 8a 83 5e 83 93 81 40'), 'Toritan'),   # トリタン　
]


def encode_race_slot(name: str) -> bytes:
    b = name.encode('ascii')
    assert 1 <= len(b) <= 10 and all(0x20 <= c < 0x7F for c in b), name
    return b.ljust(10, b'\x00')


RACE_ANCHOR_JP = RACE_PTRS + b''.join(jp for jp, _ in RACE_PAIRS)
RACE_ANCHOR_EN = RACE_PTRS + b''.join(encode_race_slot(en) for _, en in RACE_PAIRS)


def deframe(raw: bytes) -> bytes:
    if len(raw) % SECTOR:
        raise SystemExit(f'not 2352-framed ({len(raw)} B)')
    return b''.join(raw[o + HEAD:o + HEAD + USER] for o in range(0, len(raw), SECTOR))


def write_ud_span(raw: bytearray, ud_off: int, payload: bytes) -> None:
    for i, byte in enumerate(payload):
        sec, rem = divmod(ud_off + i, USER)
        raw[sec * SECTOR + HEAD + rem] = byte


def find_all(buf: bytes, pat: bytes) -> list[int]:
    out, i = [], buf.find(pat)
    while i >= 0:
        out.append(i)
        i = buf.find(pat, i + 1)
    return out


def audit(ud: bytes) -> tuple[list[int], list[int], list[int], list[int], list[str]]:
    assert len(BATTLE_ANCHOR_JP) == len(BATTLE_ANCHOR_EN) == 74
    assert len(RACE_ANCHOR_JP) == len(RACE_ANCHOR_EN) == 60
    b_jp = find_all(ud, BATTLE_ANCHOR_JP)
    b_en = find_all(ud, BATTLE_ANCHOR_EN)
    r_jp = find_all(ud, RACE_ANCHOR_JP)
    r_en = find_all(ud, RACE_ANCHOR_EN)
    probs: list[str] = []
    if b_jp and b_en:
        probs.append(f'mixed battle $354E sites: {len(b_jp)} JP / {len(b_en)} EN')
    if (b_jp and len(b_jp) != EXPECT_BATTLE_COPIES) or (b_en and len(b_en) != EXPECT_BATTLE_COPIES):
        probs.append(f'battle $354E copies: JP={len(b_jp)} EN={len(b_en)} (expected {EXPECT_BATTLE_COPIES})')
    if not b_jp and not b_en:
        probs.append('battle $354E anchor not found in user data')
    if r_jp and r_en:
        probs.append(f'mixed racetrack $353E sites: {len(r_jp)} JP / {len(r_en)} EN')
    if (r_jp and len(r_jp) != EXPECT_RACE_COPIES) or (r_en and len(r_en) != EXPECT_RACE_COPIES):
        probs.append(f'racetrack $353E copies: JP={len(r_jp)} EN={len(r_en)} (expected {EXPECT_RACE_COPIES})')
    if not r_jp and not r_en:
        probs.append('racetrack $353E anchor not found in user data')
    return b_jp, b_en, r_jp, r_en, probs


def gate_check(disc_path: pathlib.Path) -> tuple[bool, str]:
    raw = disc_path.read_bytes()
    ud = deframe(raw)
    b_jp, b_en, r_jp, r_en, probs = audit(ud)
    if probs:
        return False, '; '.join(probs)
    if len(b_en) != EXPECT_BATTLE_COPIES or b_jp:
        return False, f'battle $354E not patched ({len(b_en)}/{EXPECT_BATTLE_COPIES} EN, {len(b_jp)} JP)'
    if len(r_en) != EXPECT_RACE_COPIES or r_jp:
        return False, f'racetrack $353E not patched ({len(r_en)}/{EXPECT_RACE_COPIES} EN, {len(r_jp)} JP)'
    # Verify no raw SJIS 前\0後\0横\0 or ウシッペ　 survives anywhere in user data
    if BATTLE_DIRS_JP in ud:
        return False, 'raw SJIS 前/後/横 survived in user data'
    for jp, en in RACE_PAIRS:
        if jp in ud:
            return False, f'raw SJIS racer {en} survived in user data'
    # Verify bank-$68 bdir blob + dispatcher index 1 -> $C680 ($C67F)
    hits = PG.find_all(ud, PG.ANCHOR_DISPATCH)
    if not hits:
        return False, 'bank-$68 dispatcher anchor not found on disc'
    base = hits[0] - PG.DISPATCH
    idx1 = ud[base + 0xD1E + 2] | (ud[base + 0xD1E + 3] << 8)
    if idx1 != BDIR_ADDR - 1:
        return False, f'dispatcher index 1 holds ${idx1:04X}, expected ${BDIR_ADDR - 1:04X}'
    if not BDIR_BIN.exists():
        return False, f'{BDIR_BIN} missing'
    bdir_blob = BDIR_BIN.read_bytes()
    disc_bdir = ud[base + (BDIR_ADDR - 0xC000):base + (BDIR_ADDR - 0xC000) + len(bdir_blob)]
    if disc_bdir != bdir_blob:
        return False, 'bank-$68 $C680 bytes on disc do not match bdir.bin'
    for want in (b'the front\x00', b'the back\x00', b'the side\x00'):
        if want not in disc_bdir:
            return False, f'bdir blob missing {want!r}'
    return True, (f'{EXPECT_BATTLE_COPIES}/{EXPECT_BATTLE_COPIES} battle $354E hooks -> bdir@$C680 '
                  f'(the front/back/side) + {len(RACE_PAIRS)}/5 racetrack $353E names')


def selftest() -> int:
    assert len(BATTLE_CODE_JP) == len(BATTLE_CODE_EN) == 27
    # Check hook return-address nibble: $C59A + 5 = $C59F (`jsr $7919`), return PC-1 = $C5A1 -> & $0F == 1
    assert BATTLE_CODE_EN[5:8] == bytes.fromhex('20 19 79')
    assert ((0xC59A + 5 + 2) & 0x0F) == 1
    fake = BATTLE_ANCHOR_JP * EXPECT_BATTLE_COPIES + b'\x00' * 16 + RACE_ANCHOR_JP
    b_jp, b_en, r_jp, r_en, probs = audit(fake)
    assert not probs and len(b_jp) == EXPECT_BATTLE_COPIES and len(r_jp) == 1, probs
    patched = BATTLE_ANCHOR_EN * EXPECT_BATTLE_COPIES + b'\x00' * 16 + RACE_ANCHOR_EN
    b_jp2, b_en2, r_jp2, r_en2, probs2 = audit(patched)
    assert not probs2 and len(b_en2) == EXPECT_BATTLE_COPIES and len(r_en2) == 1, probs2
    mixed = BATTLE_ANCHOR_EN + BATTLE_ANCHOR_JP * (EXPECT_BATTLE_COPIES - 1) + RACE_ANCHOR_JP
    assert audit(mixed)[4], 'mixed image must fail audit'
    print('runtime_names_patch selftest: PASS')
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('image', nargs='?', default=str(DISC_DEFAULT))
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--gate', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    path = pathlib.Path(a.image)
    if a.gate:
        ok, msg = gate_check(path)
        print(f'runtime_names: {"PASS" if ok else "FAIL"} - {msg}')
        return 0 if ok else 1

    raw = bytearray(path.read_bytes())
    ud = deframe(bytes(raw))
    b_jp, b_en, r_jp, r_en, probs = audit(ud)
    if probs:
        print('runtime_names: REFUSE - ' + '; '.join(probs))
        return 1
    if not b_jp and not r_jp:
        print(f'runtime_names: already patched ({len(b_en)} battle $354E + {len(r_en)} racetrack $353E)')
        return 0
    if not a.write:
        print(f'runtime_names: would patch {len(b_jp)} battle $354E site(s) and {len(r_jp)} racetrack $353E site(s)')
        return 0
    for s in b_jp:
        write_ud_span(raw, s, BATTLE_ANCHOR_EN)
    for s in r_jp:
        write_ud_span(raw, s, RACE_ANCHOR_EN)
    path.write_bytes(bytes(raw))
    ud2 = deframe(path.read_bytes())
    _, b_en2, _, r_en2, probs2 = audit(ud2)
    if probs2 or len(b_en2) != EXPECT_BATTLE_COPIES or len(r_en2) != EXPECT_RACE_COPIES:
        print('runtime_names: FAIL post-write verification - ' + '; '.join(probs2))
        return 1
    print(f'runtime_names: patched {len(b_en2)} battle $354E site(s) + {len(r_en2)} racetrack $353E site(s)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
