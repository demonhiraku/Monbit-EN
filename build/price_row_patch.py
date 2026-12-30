"""Put the shop PRICE on its item's row instead of one line below it.

THE DEFECT (measured 2026-11-28)
    The shop list draws each item twice through the `$76FE` string drawer:

      name   `$7AC0` sets `$79/$7A = $38A5`, caller passes `Y = $70` (the row counter)
      price  the routine at `$DD35…` builds full-width digits at `$3870` (`lda #$82 / sta $3870`,
             `lda $358E / adc #$50 / sta $3871`) into `$3868`, then `ldx/clx`, `cly`, `jsr $76FE`

    `cly` passes `Y = 0`, so the price is drawn at row 0 of its own pen instead of on the row its
    name just used — on screen the price sits one line BELOW the name (JP draws them side by side,
    name left / price right), which doubles the list's height.

THE PATCH
    `82 C2` (`clx` / `cly`) immediately before `jsr $76FE` becomes `A4 70` (`ldy $70`) — the same
    row the name used. Two bytes, in place, length-preserving. `X` keeps whatever the caller left
    (the digit-count loop at `$DD6C…` leaves 0-3), so the price may sit up to 3 px right of stock;
    check it on screen before trusting it.

    Why a pattern and not an address: the address is in a SCENE bank, not the bank that holds
    `$76FE`, and a computed `PHYSICAL` write put two stray bytes into unrelated RAM code once
    already (`renderer_notes.md` §10c). `82 C2 20 FE 76` is unique in the 60 MB image.

    python build/price_row_patch.py IMAGE.bin            # patch in place (asserts length)
    python build/price_row_patch.py IMAGE.bin --check    # report only
"""

import argparse
import pathlib
import sys

SITE = bytes.fromhex('82c220fe76')          # clx / cly / jsr $76FE
FIXED = bytes.fromhex('a47020fe76')         # ldy $70 / jsr $76FE
# the bytes that must precede it: lda #$38 / sta $7a (ptr = $3868) / lda #$02 / sta $3539
# ($3539 is the VRAM COLOUR/plane index the glyph composes into, not a mode — build/blit_test.py)
CONTEXT = bytes.fromhex('38857aa9028d3935')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()

    path = pathlib.Path(a.image)
    img = bytearray(path.read_bytes())
    n = img.count(SITE)
    if n != 1:
        raise SystemExit(f'price site: {n} matches, expected exactly 1')
    off = img.find(SITE)
    if img[off - len(CONTEXT):off] != CONTEXT:
        raise SystemExit(f'0x{off:06X}: context is {img[off-len(CONTEXT):off].hex()} — '
                         f'not the "$3868 + jsr $76FE" price draw, refusing')
    print(f'price draw at 0x{off:06X}: {bytes(img[off:off+len(SITE)]).hex(" ")} -> '
          f'{FIXED.hex(" ")}')
    if a.check:
        print('  --check: nothing written')
        return 0
    before = len(img)
    img[off:off + len(FIXED)] = FIXED
    if len(img) != before:
        raise SystemExit('image length changed - refusing to write')
    path.write_bytes(bytes(img))
    print(f'  wrote {path}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
