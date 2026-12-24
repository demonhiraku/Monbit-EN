"""Gate: the relocated-text mechanism is consistent in the built disc (RELOC-FREE-SPACE-1).

Reads the BUILT image (not the source chain) and checks, for every manifest row:
  * the original Track-2 record begins with the 5-byte redirect stub (and is space-filled to
    slot_bytes after it). No 00 may appear inside the slot and the byte after it must still be the
    record's own terminator: the game finds message N by counting 00 bytes,
  * the relocated bank payload is at RELOC_LBA at the exact manifest bytes and the rest of each
    used bank is zero,
  * the installer's RELOC_LBA/RELOC_BANKS cells inside the appended bank-$68 blob carry the same
    LBA/count (the pre-install blob must ship those cells zero),
  * the manifest and source bounds validate with reloc_text.build.

Runtime direction (subs_msg stub redirect) is build/reloc_test.py; the boot loader is exercised by
build/tr/rewrite/reloc_boot_check2.json under Geargrafx.
"""
from __future__ import annotations
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import dte_compress as D  # noqa: E402
import linear_view as L  # noqa: E402
import page_fill_gate as PF  # noqa: E402
import reloc_text  # noqa: E402

DISC = ROOT / 'build' / 't2_en_disc.bin'
BLOB = ROOT / 'build' / 'bank68_install.bin'
TABLE = (ROOT / 'build/dte_table_rec.bin').read_bytes()
TRACK_LBA0 = 230
SECTOR, HEADER, DATA = 2352, 16, 2048
PRISTINE = (ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin').read_bytes()


def udirect(disc: bytes, lba: int, n: int) -> bytes:
    out = b''
    cur, rem = lba, n
    while rem > 0:
        off = (TRACK_LBA0 + cur) * SECTOR + HEADER
        take = min(DATA, rem)
        out += disc[off:off + take]
        rem -= take
        cur += 1
    return out


def main() -> int:
    fails = []
    if not DISC.exists():
        print('reloc_gate: build/t2_en_disc.bin missing')
        return 1
    disc = DISC.read_bytes()
    try:
        built = reloc_text.build(reloc_text.DEFAULT_MANIFEST, disc)
    except reloc_text.RelocError as exc:
        print(f'reloc_gate: FAIL manifest: {exc}')
        return 1
    blob = BLOB.read_bytes()
    if blob[0xBF8:0xBFC] != b'\0\0\0\0':
        fails.append('bank68_install.bin RELOC_LBA/RELOC_BANKS cells are not zero')
    # The disc's appended installer blob: find IPLBLK from the IPL block.
    ipl = udirect(disc, 1, 14)
    blk = int.from_bytes(ipl[:3], 'big')
    inst_blob = udirect(disc, blk, 8192)
    exp_lba = built['lba'].to_bytes(3, 'big') if built['bank_count'] else b'\0\0\0'
    exp_cnt = built['bank_count']
    if inst_blob[0xBF8:0xBFB] != exp_lba or inst_blob[0xBFB] != exp_cnt:
        fails.append(f"installer cells on disc: {inst_blob[0xBF8:0xBFC].hex(' ')} "
                     f"expected {exp_lba.hex(' ')} {exp_cnt:02x}")
    if not built['rows']:
        print('reloc_gate: no relocation rows (mechanism inactive, cells zero) — PASS')
        return 0 if not fails else 1
    for row in built['rows']:
        src, slot = row['src_offset'], row['slot_bytes']
        got = disc[src:src + slot]
        cpu = 0xA000 + row['target_offset']
        # written out here on purpose, not taken from the writer
        want = bytes([0x1E, 0x02, row['target_bank'] - 5, cpu & 0xFF, cpu >> 8])
        if got[:5] != want or got[5:] != b'\x20' * (slot - 5):
            fails.append(f"source {src:#x}: {got[:8].hex(' ')}, expected stub {want.hex(' ')} + 20 fill")
        if 0 in got:
            fails.append(f"source {src:#x}: a 00 inside the slot shifts every later message of the scene")
        if disc[src + slot] != PRISTINE[src + slot]:
            fails.append(f"source {src:#x}: the byte after the slot changed")
        if PRISTINE[src] != 0x1E or PRISTINE[src - 1] == 0x0D or PRISTINE[src + slot] != 0:
            fails.append(f"source {src:#x}: not a whole message (an inner page is never a redirect point)")
        # Pauses (s83): the box is not cleared at a pause, so either the JP's own number of pauses, or full boxes -
        # 3 lines on every page but the last. That every word arrived is script_gate's job. Never over 3 lines.
        jp = PF.pages_of(L.linear(PRISTINE, src, slot))
        en = [len(PF.lines_of(p)) for p in PF.pages_of(D.expand(row['data'], TABLE))]
        if len(en) != len(jp) and any(n != 3 for n in en[:-1]):
            fails.append(f"source {src:#x}: {len(en)} pages {en}, the JP has {len(jp)}, and a page is not full")
        if max(en) > max(3, *(len(PF.lines_of(p)) for p in jp)):
            fails.append(f"source {src:#x}: a page draws {max(en)} lines")
        if PRISTINE[src:src + slot].count(0):
            fails.append(f"source {src:#x}: the pristine slot spans a terminator")
        if cpu < 0xA000 or cpu >= 0xC000:
            fails.append(f"source {src:#x}: target pointer ${cpu:04X} outside $A000-$BFFF")
    payload = built['payload']
    if len(payload) != built['bank_count'] * 8192:
        fails.append('payload size does not equal bank_count*8192')
    if udirect(disc, built['lba'], len(payload)) != payload:
        fails.append(f"payload at LBA {built['lba']} differs from manifest bytes")
    # Check tail bytes of each target bank are zero (except where a row's data ends).
    for bi in range(built['bank_count']):
        bank = payload[bi * 8192:(bi + 1) * 8192]
        covered = bytearray(8192)
        for row in built['rows']:
            if row['target_bank'] == 0x6A + bi:
                off, n = row['target_offset'], len(row['data'])
                covered[off:off + n] = b'\1' * n
        for i, c in enumerate(covered):
            if not c and bank[i] != 0:
                fails.append(f"bank ${0x6A + bi:02X} byte {i:#x} is non-zero outside any row")
                break
    if fails:
        for f in fails:
            print('reloc_gate: FAIL', f)
        return 1
    print(f"reloc_gate: PASS ({len(built['rows'])} row(s), {built['bank_count']} bank(s), "
          f"LBA {built['lba']}, {len(payload)} B)")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
