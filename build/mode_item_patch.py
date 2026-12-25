"""MODE panel: the first list row (`道具`) is TEXT drawn from the tile row's own bytes.

Measured 2026-11-29 (fifteenth session) on the JP build with an execute breakpoint at `$6DA3`,
the `$FB` cooked-row handler (`$C8 / lda $32D7,y` x3 -> `$07/$08` = text ptr, `$341D` = param,
`$3205`-style column from `$6DE9`, then `jsr $76FE`). The MODE panel's source stream is

    0x0B6C70  21 FB E3 DA 03 FE     row 0: ptr $DAE3 = file 0x0B6C93, param 03   <- 道具, AS TEXT
    0x0B6C76  21 FB E8 DA 03 FE     row 1: ptr $DAE8 = file 0x0B6C98, param 03   <- 魔法
    0x0B6C7C  21 FB ED DA 05 FE     row 2: ptr $DAED = file 0x0B6CA2, param 05   <- メッセージ
    0x0B6C82  21 FB F8 DA 04 FE     row 3: ptr $DAF8 = file 0x0B6CAD, param 04   <- 世界地図

(the file->CPU delta is the same for all three offsets: they sit in one sector's user area;
proven live: `$DAE8` held `96 82 96 40 00` = the bytes at file 0x0B6C98.)

Row 0 is special: it points INTO the tile row `F6 7D 93 B9 8B EF 00` at 0x0B6C91, four bytes in.
Those four bytes are kanji text for the MODE list (`道具`) AND tile indices for the field menu's
どうぐ row, so they can NOT be rewritten in place without breaking the field menu. Under our ASCII
font they draw as blank cells - the "top box is empty" the maintainer saw on the MODE panel.

Fix, no relocation of anything else:
  * write `Item\\0` at 0x0B6D08 - after the `Fast` slot's own terminator at 0x0B6D07 (s59 fix)
  * repoint row 0's record: `21 FB E3 DA 03` -> `21 FB 58 DB 03`  ($DB58 = 0x0B6D08 on the -0xA91B0
    anchor, same sector as the record)

There is exactly ONE copy of this stream in the image (checked: 1 hit for `21 FB E3 DA`), so this
is a single-site patch, unlike the 156-copy item-name tables.

    python build/mode_item_patch.py build/t2_en_disc.bin [--check]
"""
import argparse
import pathlib
import sys

RECORD = bytes.fromhex('21fbe3da03')          # 21 FB <ptr lo> <ptr hi> 03
RECORD_FIXED = bytes.fromhex('21fb58db03')    # -> "Item" at $DB58 (file 0x0B6D08)
# s59: 0x0B6D07 was the TERMINATOR of the 6-byte `Fast` slot (0x0B6D01..06), so writing there made
# the Fast row draw `Fast  Item` (the maintainer's `label resizeevidence.state`). The first free byte is +1.
SLOT = 0x0B6D08
SLOT_END = SLOT + 5
BODY = b'Item\x00'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()

    path = pathlib.Path(a.image)
    data = bytearray(path.read_bytes())
    src = bytes(data)

    hits, i = [], src.find(RECORD)
    while i != -1:
        hits.append(i)
        i = src.find(RECORD, i + 1)
    done = src.find(RECORD_FIXED)

    print(f'record 21 FB E3 DA 03: {len(hits)} hit(s) {[hex(h) for h in hits]}   '
          f'already repointed: {"yes" if done != -1 else "no"}')
    if len(hits) != 1 and done == -1:
        print('STOP: expected exactly one unfixed record')
        return 1

    if done == -1:
        # the body must be free and hold no live string
        if any(src[SLOT:SLOT_END]):
            print(f'STOP: slot 0x{SLOT:06X} is not zero: {src[SLOT:SLOT_END].hex(" ")}')
            return 1
        # sanity: the three translated rows must still be where the records point
        if src[0x0B6C98:0x0B6C98 + 4] != b'Mag ':
            print(f'STOP: 0x0B6C98 is not "Mag " ({src[0x0B6C98:0x0B6C9C]!r}) - wrong image?')
            return 1
        if a.check:
            print(f'  would write {BODY!r} at 0x{SLOT:06X} and patch 0x{hits[0]:06X}: '
                  f'{RECORD.hex(" ")} -> {RECORD_FIXED.hex(" ")}')
            return 0
        data[SLOT:SLOT_END] = BODY
        data[hits[0]:hits[0] + len(RECORD)] = RECORD_FIXED
        print(f'  wrote {BODY!r} at 0x{SLOT:06X}; record 0x{hits[0]:06X} -> {RECORD_FIXED.hex(" ")}')
    else:
        print('  already patched (idempotent)')

    if len(data) != len(src):
        sys.exit(f'ABORT: length changed {len(src)} -> {len(data)}')
    if a.check:
        print('check only; image not written')
        return 0
    path.write_bytes(bytes(data))
    print(f'wrote {path} ({len(data)} B, length unchanged)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
