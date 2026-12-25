#!/usr/bin/env python3
"""Menu NAME ROW: send the stock two-bytes-per-pass name copy to `namepad` (bank $68, dispatcher index B).

WHY (s59, traced on the JP disc - build/gg_scenarios/s59_namerow/trace_name_splice_jp.json)
    The item/equip menu builds its name row in WRAM $3868 (state offset 0x1868) at bank $83 $AD35:

        $AD3D  tai $20FE,$3868,#12        row = 81 40 x6 (six 12-px fullwidth spaces = the 72-px canvas)
        $AD44  stz $3875                  end marker
        $AD56  cly
        $AD57  lda ($FE),y / beq $AD67 / sta $386A,y / iny
        $AD5F  lda ($FE),y /             sta $386A,y / iny / bra $AD57

    The copy assumes 2-byte SJIS cells and tests only the FIRST byte of each pair for 00. An odd-length
    ASCII name ("the maintainer") writes its 00 into the row, the drawer stops, and the highlight bar ends after
    the name: 50 px against JP's 72 (`build/tr/ui_label_s59/verify_claude_s59.md`).

FIX
    The 17 bytes $AD56-$AD66 become

        $AD56  EA EA EA                   nop x3
        $AD59  20 19 79                   jsr $7919   (page-1 bootstrap; return-1 = $AD5B -> index B)
        $AD5C  80 09                      bra $AD67   (the stock continuation)
        $AD5E  EA x9

    and `namepad` (build/helpers/dispatch.asm, $CD8A) copies the name byte by byte, sums the advances
    from our width table, and pads with 12-px and 3-px spaces to fill the 72-px row.

    Located by the unique stock byte pattern (with its 5-byte lead-in) in the raw image; one sector, no
    boundary crossing. Runs BEFORE edcre like every disc-stage writer.

    python build/namerow_pad_patch.py build/t2_en_disc.bin [--check]
    python build/namerow_pad_patch.py build/t2_en_disc.bin --gate     # FAIL unless site + namepad shipped
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
LEAD = bytes.fromhex('bde05f85ff')                       # $AD51 lda $5FE0,x / sta $FF
STOCK = bytes.fromhex('c2b1fef00c996a38c8b1fe996a38c880f0')
FIXED = bytes.fromhex('eaeaea' '201979' '8009' + 'ea' * 9)
assert len(STOCK) == len(FIXED) == 17
DISPATCH_BIN = ROOT / 'helpers/dispatch.bin'
TBL = 0x1E                                              # tgtTbl offset in dispatch.bin ($CD1E; index 6 = advstride 5F C9)
NAMEPAD_HEAD = bytes.fromhex('a93c8d')                    # lda #60 / sta abs - namepad's first bytes


def find_all(buf, pat):
    out, i = [], buf.find(pat)
    while i != -1:
        out.append(i)
        i = buf.find(pat, i + 1)
    return out


def gate(img):
    stock, fixed = find_all(img, LEAD + STOCK), find_all(img, LEAD + FIXED)
    disp = DISPATCH_BIN.read_bytes()
    np_at = disp.find(NAMEPAD_HEAD, 0x8A)
    ok_site = len(fixed) == 1 and not stock
    ok_blob = disp[TBL + 12:TBL + 14] == bytes([0x5F, 0xC9]) and np_at == 0x8A and img.count(disp) >= 1 and disp[TBL + 2 * 0xB:][:2] == bytes([0x89, 0xCD])
    print(f'{"PASS" if ok_site and ok_blob else "FAIL"}: name-row site patched {len(fixed)}x, stock {len(stock)}x; '
          f'namepad at $CD{np_at:02X} in dispatch.bin, dispatch.bin on the disc: {img.count(disp)}x, '
          f'index B -> {disp[TBL + 2 * 0xB:][:2].hex(" ")}')
    return 0 if ok_site and ok_blob else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--gate', action='store_true')
    a = ap.parse_args()
    path = pathlib.Path(a.image)
    src = path.read_bytes()
    if a.gate:
        return gate(src)

    stock, fixed = find_all(src, LEAD + STOCK), find_all(src, LEAD + FIXED)
    print(f'name-row copy: stock {len(stock)} {[hex(h) for h in stock]}, patched {len(fixed)}')
    if fixed and not stock:
        print('  already patched (idempotent)')
        return 0
    if len(stock) != 1 or fixed:
        print('STOP: expected exactly one stock site and no patched one')
        return 1
    at = stock[0] + len(LEAD)
    if at // 2352 != (at + 16) // 2352:
        print('STOP: the site crosses a sector boundary')
        return 1
    if a.check:
        print(f'  would patch 0x{at:06X}: {STOCK.hex(" ")} -> {FIXED.hex(" ")}')
        return 0
    data = bytearray(src)
    data[at:at + 17] = FIXED
    path.write_bytes(bytes(data))
    print(f'  patched 0x{at:06X} -> jsr $7919 (index B, namepad) / bra $AD67')
    return 0


if __name__ == '__main__':
    sys.exit(main())
