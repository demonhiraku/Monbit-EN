"""Scale the $6DE9 cooked-stream column table from CELL indices to PIXELS, in place.

Why: the table at CPU $6DE9 is indexed by ($3522)>>1 and its entries are *cell* indices — the stock
12x12 font advances 12 px per cell, so entry k means x = k*12. Our VWF renderer's pen ($7B) is in
PIXELS instead, so every `$FB` record of a cooked stream drew at the first record's x: on the
start/continue screen START and CONTINUE landed on top of each other (measured: one 9-run word at
x=48..110, where JP has START at 53..109 and CONTINUE at 137..229).

With the table in pixels the same screen reads `▶ START   CONTINUE` at the JP positions. Max entry
$13 * 12 = $E4 stays inside a byte, so the change is 30 bytes in place, nothing moves.

    python build/column_table.py IMAGE.bin            # patch in place (asserts length)
    python build/column_table.py IMAGE.bin --check     # report only
"""
import argparse
import pathlib
import sys

# stock (cell indices), one unique occurrence in the image
CELLS = bytes.fromhex('0001010203030405050607070809090a0b0b0c0d0d0e0f0f101111121313')
SCALE = 12


def scaled(scale=SCALE):
    out = bytes(min(0xFF, b * scale) for b in CELLS)
    if len(out) != len(CELLS):
        raise SystemExit('refusing: scaling changed the table length')
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()

    path = pathlib.Path(a.image)
    src = path.read_bytes()
    want = scaled()

    def find(pat):
        hits, i = [], src.find(pat)
        while i != -1:
            hits.append(i)
            i = src.find(pat, i + 1)
        return hits

    cells, pixels = find(CELLS), find(want)
    print(f'{path}:')
    print(f'  cell-index form   {[hex(h) for h in cells]}')
    print(f'  already-in-pixels {[hex(h) for h in pixels]}')
    if not cells and not pixels:
        sys.exit('   !! table not found - wrong image, or the pattern moved')
    if len(cells) + len(pixels) != 1:
        sys.exit(f'   !! expected exactly one table, found {len(cells)} + {len(pixels)} - refusing to guess')
    if not cells:
        print('  nothing to do (already in pixels)')
        return
    if a.check:
        print(f'  would write {want.hex(" ")}')
        return

    out = bytearray(src)
    at = cells[0]
    out[at:at + len(CELLS)] = want
    if len(out) != len(src):
        sys.exit(f'ABORT: length changed {len(src)} -> {len(out)}')
    path.write_bytes(bytes(out))
    print(f'  wrote {at:#08x}: {want.hex(" ")}  ({len(out)} B, length unchanged)')


if __name__ == '__main__':
    main()
