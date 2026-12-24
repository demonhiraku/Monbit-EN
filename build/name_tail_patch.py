#!/usr/bin/env python3
"""Give the player name six characters in the SAVE PAYLOAD, by moving one TII's tail.

WHY
    The name-entry screen accepts six characters and the drawer draws six, but a save
    always came back with five. The cause is one instruction, not a count:

        CPU $999D (bank $82, image 0x0A04FD):
            73 B3 99 B5 36 05 00     TII $99B3,$36B5,#$0005

    $99B3 holds the literal tail template `8F 19 11 99 FF`, and TII copies those five
    bytes onto $36B5 - which is exactly the SIXTH character's cell. So the sixth
    character IS typed and IS written; the tail then stamps over it. Measured live:
    with six `A`s entered, RAM $36B0 read `41 41 41 41 41 8F 19 11 99 FF FF FF FF FF FF 01`
    and the save block carried the same five.

FIX
    Move the tail one cell later and shorten it to three bytes ($36B6-$36B8).
    PARTY-NAMES-1 (s84): the tail is Marble's name (slot $36B5). Nothing reads it any more - name4x7.asm and
    namecopy.asm draw "Marble" from a constant - and $36B9-$36BE is now the dragon's six letters, so a fourth
    byte here would overwrite the dragon's first letter. The block stays 16 bytes and the payload
    stays 420, so NOTHING downstream moves: no length word, no checksum, no fixed
    offset, no save-format change. The live state byte at +0x0F is untouched.

        73 B3 99 B5 36 05 00   ->   73 B3 99 B6 36 03 00
                    ^  ^                  ^  ^
                   +3 +5                 +3 +5

    Byte offsets are in build/t2_en_disc.bin: 0x0A0500 (dst low byte) and
    0x0A0502 (length low byte). Sector 279, user offset 429/430 - user data, so it
    must be written BEFORE `edcre -k -s 230` recomputes EDC/ECC.

USAGE
    python build/name_tail_patch.py --check     # report, write nothing
    python build/name_tail_patch.py --write     # patch build/t2_en_disc.bin in place
    python build/name_tail_patch.py --gate      # FAIL unless the six-cell tail is in place

    Idempotent and pattern-located: refuses if the TII is neither the stock five-cell
    form nor the six-cell form, so a moved blob stops the build instead of mispatching.
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path('C:/AIProject')
DISC = ROOT / 'build/t2_en_disc.bin'

OFF = 0x0A04FD                      # TII $99B3,$36B5,#$0005 in CPU $999D (bank $82)
STOCK = bytes.fromhex('73B399B5360500')   # 5 bytes -> $36B5 (clobbers char 6)
FIXED = bytes.fromhex('73B399B6360300')   # 3 bytes -> $36B6..$36B8 (keeps char 6 and the dragon's slot $36B9)
DST_OFF = OFF + 3                   # 0x0A0500: destination low byte
LEN_OFF = OFF + 5                   # 0x0A0502: length low byte


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--gate', action='store_true')
    a = ap.parse_args()

    if not DISC.exists():
        print(f'FAIL: {DISC} missing - assemble the disc first')
        return 1
    img = bytearray(DISC.read_bytes())
    cur = bytes(img[OFF:OFF + 7])

    if cur not in (STOCK, FIXED):
        print(f'FAIL: no name-tail TII at {OFF:06X}; found {cur.hex(" ").upper()}\n'
              f'      the blob moved - re-locate $999D by its signature '
              f'`73 ?? ?? B5 36 05 00` before trusting this patch')
        return 1

    if a.gate:
        ok = cur == FIXED
        print(f'  {"PASS" if ok else "FAIL"} name tail at {OFF:06X}: {cur.hex(" ").upper()}'
              f'  ({"6 cells, dstr $36B6" if ok else "5 cells, over the 6th character"})')
        if not ok:
            return 1
        # geometry, not just the bytes: the tail must land exactly one cell after the sixth, keep the
        # block at 16 bytes, and leave the live state byte at +0x0F alone.
        dst = cur[3] | (cur[4] << 8)
        ln = cur[5] | (cur[6] << 8)
        NAME_START, STATE_OFF, DRAGON = 0x36B0, 0x36BF, 0x36B9
        cells = dst - NAME_START
        end = dst + ln - 1
        g_ok = cells == 6 and end < DRAGON and DRAGON + 6 <= STATE_OFF
        print(f'  {"PASS" if g_ok else "FAIL"} geometry: name 6 cells at ${NAME_START:04X}..'
              f'${NAME_START+5:04X}, tail {ln} B at ${dst:04X}..${end:04X}, state byte ${STATE_OFF:04X} intact')
        # the literal template the TII copies - if the blob moved, this catches it
        tpl = img[OFF + 0x16: OFF + 0x16 + 5]
        t_ok = tpl[:4] == bytes.fromhex('8F191199')
        print(f'  {"PASS" if t_ok else "FAIL"} template at {OFF+0x16:06X}: {tpl.hex(" ").upper()}'
              f' (expect 8F 19 11 99 FF)')
        return 0 if (g_ok and t_ok) else 1

    if cur == FIXED:
        print(f'already: {OFF:06X} = {cur.hex(" ").upper()} (six-cell tail)')
        return 0

    if a.write:
        img[OFF:OFF + 7] = FIXED
        DISC.write_bytes(bytes(img))
        print(f'wrote:  {OFF:06X} {STOCK.hex(" ").upper()} -> {FIXED.hex(" ").upper()}'
              f'  (dst $36B5 -> $36B6, len 5 -> 3; sector 279 user offset 429/430)')
        return 0

    print(f'pending: {OFF:06X} = {cur.hex(" ").upper()} (still five cells)')
    print(f'         would write {FIXED.hex(" ").upper()} at {OFF:06X}')
    print(f'         dst byte  {DST_OFF:06X}: {img[DST_OFF]:02X} -> B6')
    print(f'         len byte  {LEN_OFF:06X}: {img[LEN_OFF]:02X} -> 03')
    return 0


if __name__ == '__main__':
    sys.exit(main())
