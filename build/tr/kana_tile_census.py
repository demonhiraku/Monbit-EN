"""Which savestates still SHOW stock kana from the 8x8 menu font (and where).

The `$FC` / composer engine draws one BAT word per byte: tile = byte + $80, out of the stock 8x8 font
block (VRAM tiles $080-$17F, raw on the disc at user-data 0x93000-0x94FFF, one copy). In the English
build, bytes $20-$7E reach the ASCII page ($A0-$FE); anything that still lands on the kana tiles is an
untranslated UI string. This reads the BAT of each state and reports rows with kana tiles on screen.

Kana tile ranges (stock font): $080-$09B and $100-$16E. Excluded on purpose: $09C-$09F (name packer),
$120-$125 + $16F-$171 (compass art; rows 1-2 are stock, row 3 moved by BUG-4), $177-$17F (cursor + frame), $A0-$FE (ASCII page).

  python build/tr/kana_tile_census.py build/states_in/*.ggs build/scratch/*.ggs
  python build/tr/kana_tile_census.py --cells STATE.ggs        # print every kana cell (row, col, tile)
  python build/tr/kana_tile_census.py --gate STATE.ggs ...      # exit 1 if any state shows kana

JP-pristine states (crc 1B764E84) are skipped. Off-screen rows are reported too: check the render.
"""
import argparse
import pathlib
import struct
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import ggs_render  # noqa: E402

JP_CRC = 0x1B764E84


ART = set(range(0x120, 0x126)) | {0x09B}   # compass rows 1-2 + the underline rule are art, not kana


def is_kana(t):
    return (0x080 <= t <= 0x09B or 0x100 <= t <= 0x16E) and t not in ART


def census(path, min_run=2):
    b = pathlib.Path(path).read_bytes()
    crc = struct.unpack_from('<I', b, 1)[0]
    if crc == JP_CRC:
        return crc, None
    vram, _pal, regs, _ri = ggs_render.load(str(path))
    w = struct.unpack('<32768H', bytes(vram))
    width = {0: 32, 1: 64, 2: 128, 3: 128}[(regs[9] >> 4) & 3]
    rows = {}
    for r in range(32):
        cells = [(c, w[r * width + c] & 0x7FF) for c in range(32) if is_kana(w[r * width + c] & 0x7FF)]
        if len(cells) >= min_run:
            rows[r] = cells
    return crc, rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('states', nargs='+')
    ap.add_argument('--cells', action='store_true')
    ap.add_argument('--gate', action='store_true')
    a = ap.parse_args()
    bad = 0
    for p in a.states:
        try:
            crc, rows = census(p)
        except Exception as e:          # not a .ggs, or a different layout
            print(f'SKIP {p}: {e}')
            continue
        if rows is None or not rows:
            continue
        bad += 1
        print(f'{pathlib.Path(p).name:36s} {crc:08X} ' + ' '.join(f'r{r}:{len(c)}' for r, c in sorted(rows.items())))
        if a.cells:
            for r, cells in sorted(rows.items()):
                print(f'    row {r:2d}: ' + ' '.join(f'c{c}=${t:03X}' for c, t in cells))
    print(f'{bad} state(s) show stock kana')
    return 1 if (a.gate and bad) else 0


if __name__ == '__main__':
    sys.exit(main())
