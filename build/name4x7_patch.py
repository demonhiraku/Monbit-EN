#!/usr/bin/env python3
"""name4x7_patch — the $FC name-row hook at $6D86-$6DA2 (bank $81). RENDER-1, s45.

WHAT IT WRITES (29 bytes, replacing the stock prologue + the $FF walk loop)
    $6D86  20 19 79      jsr $7919        ; boot: stash MPR6 + A, map bank $68, dispatch
    $6D89  b0 0f         bcs $6D9A        ; C=1 from NAME: the row was packed -> plain rts
    $6D8B  5a c2 b1 07 c9 ff f0 06 20 50 6c c8 80 f4 7a 60   ; the stock loop, moved 8 B down
    $6D9B  ea x8                          ; spare
Everything else in the routine is byte-identical to stock: the loop's own branches still reach
`ply` and `lda ($07),y` because only the base moved.

WHY THIS IS A DISC-STAGE PATCH, NOT A REBUILD ITEM
    The routine lives in a scene-script bank ($81), which no assembler in this repo emits -- the
    bank-$68 half (PRE, tables and NAME) comes from `build/helpers/name4x7.asm` through
    `build/disc_only.py`. This is the same split as `romaji_name_patch.py`: it runs on the built
    Track-02 image BEFORE `edcre`, so the sector checksums carry the final bytes.

USAGE
    python build/name4x7_patch.py build/t2_en_disc.bin --check   # report only, exit 1 if wrong
    python build/name4x7_patch.py build/t2_en_disc.bin --write
Idempotent: a patched image reports "already patched".
"""
import argparse
import pathlib
import sys

SECTOR, HEADER, DATA = 2352, 16, 2048

STOCK = bytes.fromhex(
    'c8b9d7328507'          # $6D86 iny / lda $32D7,Y / sta $07
    'c8b9d7328508'          # $6D8C iny / lda $32D7,Y / sta $08
    'c85ac2b107c9fff00620506cc880f47a60')   # $6D92 iny / phy / cly / loop... ply / rts
NEW = (bytes.fromhex('201979')            # $6D86 jsr $7919
       + bytes.fromhex('b00f')            # $6D89 bcs $6D9A
       + bytes.fromhex('5ac2b107c9fff00620506cc880f47a60')   # $6D8B the stock loop, moved
       + b'\xea' * 8)                     # $6D9B-6DA2 spare
assert len(STOCK) == 29 and len(NEW) == 29, (len(STOCK), len(NEW))
AFTER = bytes.fromhex('c8b9d7328507')     # $6DA3 onwards must stay as it is (the $FB routine)

# RENDER-1 step 2 (tr/name_width_plan_s44.md Plan B): retarget the name rows at the 6-cell store.
# WHY: the drawer walks to $FF, and a 5+ letter name has none there - the tail `8F 19 11 99` and the
# LV/stats follow - so the walk keeps emitting byte+$80 tile words into the label font page (the
# lowercase glyphs we filled), which is the maintainer's "cde" under the name. The stub stops at 6 cells,
# so pointing the row at the store both fills the row and ends the overrun.
REC_STOCK = bytes.fromhex('fc0c3904')     # FC $390C 4  (the 5-byte field)
REC_NEW = bytes.fromhex('fcb03606')       # FC $36B0 6  (the save block, 6 cells)
REC_FLOOR = 70                            # measured 79 sites


def deframe(raw: bytes) -> bytearray:
    out = bytearray()
    for off in range(0, len(raw) - SECTOR + 1, SECTOR):
        out += raw[off + HEADER:off + HEADER + DATA]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('disc')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--write', action='store_true')
    a = ap.parse_args()
    if not (a.check or a.write):
        raise SystemExit('pick --check or --write')

    p = pathlib.Path(a.disc)
    raw = p.read_bytes()
    ud = deframe(raw)
    hits = []
    i = 0
    while True:
        i = ud.find(STOCK, i)
        if i < 0:
            break
        hits.append(i)
        i += 1
    fresh = []
    i = 0
    while True:
        i = ud.find(NEW, i)
        if i < 0:
            break
        fresh.append(i)
        i += 1

    # --- step 2: the name-row retarget (independent of the hook, so check both every run) ---
    rec_stock, rec_new = [], []
    i = 0
    while True:
        i = ud.find(REC_STOCK, i)
        if i < 0:
            break
        rec_stock.append(i)
        i += 1
    i = 0
    while True:
        i = ud.find(REC_NEW, i)
        if i < 0:
            break
        rec_new.append(i)
        i += 1
    print(f'name rows: {len(rec_stock)} at `FC 0C 39 04`, {len(rec_new)} already at `FC B0 36 06`')
    if rec_stock and len(rec_stock) < REC_FLOOR:
        print(f'FAIL: only {len(rec_stock)} stock name row(s) (floor {REC_FLOOR}) - wrong image?')
        return 1
    if len(rec_stock) + len(rec_new) < REC_FLOOR:
        print(f'FAIL: {len(rec_stock) + len(rec_new)} name row(s) in total (floor {REC_FLOOR})')
        return 1

    if len(hits) == 0 and len(fresh) == 1:
        # the hook is already in: --check is satisfied, --write still has to do the retarget
        if a.check and not rec_stock:
            print(f'already patched: hook at ud 0x{fresh[0]:06X}, {len(rec_new)} name row(s) '
                  f'retargeted, 0 stock')
            return 0
        if a.check:
            print(f'hook in place; {len(rec_stock)} name row(s) still read `FC 0C 39 04`')
            return 0
        if a.write:
            buf = bytearray(raw)
            wrote = 0
            for off in rec_stock:
                if (off % DATA) + len(REC_NEW) > DATA:
                    print(f'FAIL: the record at ud 0x{off:06X} would cross a sector wall')
                    return 1
                r = (off // DATA) * SECTOR + HEADER + (off % DATA)
                buf[r:r + len(REC_NEW)] = REC_NEW
                wrote += 1
            if wrote:
                p.write_bytes(bytes(buf))
                print(f'retargeted {wrote} name row(s) to `FC B0 36 06` (hook untouched)')
            else:
                print('nothing to do: hook and name rows are both in place')
            return 0
    if len(hits) != 1:
        print(f'FAIL: the stock $6D86 prologue occurs {len(hits)} time(s) in the maintainer data, '
              f'expected exactly 1 - refusing to guess which copy is the renderer')
        return 1
    ud_off = hits[0]
    if ud[ud_off + 29:ud_off + 29 + len(AFTER)] != AFTER:
        print(f'FAIL: the bytes after the routine are not the $FB prologue '
              f'({ud[ud_off + 29:ud_off + 35].hex(" ")}) - wrong copy?')
        return 1
    print(f'stock prologue at ud 0x{ud_off:06X} (bank $81, CPU $6D86); 29 B to replace')
    if a.check:
        print('ready: the stock prologue is exactly where it should be (nothing patched yet)'
              if not len(fresh) else 'ready: hook already in place')
        return 0

    sector = (ud_off // DATA)
    raw_off = sector * SECTOR + HEADER + (ud_off % DATA)
    if (ud_off % DATA) + len(NEW) > DATA:
        print('FAIL: the patch would cross a sector wall in the raw image')
        return 1
    buf = bytearray(raw)
    if not fresh:
        buf[raw_off:raw_off + len(NEW)] = NEW
        print(f'wrote {len(NEW)} B at ud 0x{ud_off:06X} / raw 0x{raw_off:06X} (the $6D86 hook)')
    # step 2: retarget every name row (4-byte record, never crosses a user-data boundary in this image)
    wrote = 0
    for off in rec_stock:
        if (off % DATA) + len(REC_NEW) > DATA:
            print(f'FAIL: the record at ud 0x{off:06X} would cross a sector wall')
            return 1
        r = (off // DATA) * SECTOR + HEADER + (off % DATA)
        buf[r:r + len(REC_NEW)] = REC_NEW
        wrote += 1
    p.write_bytes(bytes(buf))
    if wrote:
        print(f'retargeted {wrote} name row(s) from `FC 0C 39 04` to `FC B0 36 06`')
    print(f'wrote {len(NEW)} B at ud 0x{ud_off:06X} / raw 0x{raw_off:06X}; '
          f'edcre must run over this image afterwards')
    return 0


if __name__ == '__main__':
    sys.exit(main())
