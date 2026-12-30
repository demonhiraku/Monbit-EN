"""Reconstruct the dialogue-box text rows straight from VRAM via the BAT, and
compare them with the model pen layout of a line.

This is the tile->screen measurement: it uses only the BAT (verified 99 % pixel
exact against the screenshot) plus the VRAM tile pixels, so it shows exactly what
the box holds and where each detected glyph sits.

Usage:
    python build/box_rows.py --state build/f160.state --text "THE WORLD HAS" \
        --row 21 --stride 27
"""
import argparse
import pathlib
import struct
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import vram_dump as V

FONT = pathlib.Path('build/vwf/font8x16.bin')
WIDTHS = pathlib.Path('build/vwf/fontwidth.bin')


def tile_bits(vram, t):
    b = vram[32 * t:32 * t + 32]
    return [''.join('#' if (b[2 * r] >> (7 - c)) & 1 else '.' for c in range(8)) for r in range(8)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--state', default='build/f160.state')
    ap.add_argument('--row', type=int, default=21, help='screen BG tile row of the upper half')
    ap.add_argument('--stride', type=int, default=0, help='tiles between the halves (BAT detect if 0)')
    ap.add_argument('--text', default='')
    ap.add_argument('--x0', type=int, default=32)
    a = ap.parse_args()

    blob = pathlib.Path(a.state).read_bytes()
    v = V.parse_vars(blob)

    def var(n):
        o, s = v[n]
        return blob[o:o + s]

    vram = var('VRAM')
    bxs = struct.unpack('<H', var('BXR'))[0]
    bys = struct.unpack('<H', var('BYR'))[0]
    sx, sy = bxs // 8, bys // 8

    def bat(bx, by):
        col = (bx + sx) % 64
        row = (by + sy) % 32
        return struct.unpack_from('<H', vram, 2 * (row * 64 + col))[0]

    # upper row: screen row `row`, 27 columns from bx 4 (x=32)
    tiles_top = [bat(4 + j, a.row) & 0xFFF for j in range(27)]
    tiles_bot = [bat(4 + j, a.row + 1) & 0xFFF for j in range(27)]
    print('top tiles   :', ' '.join(f'{t:03x}' for t in tiles_top))
    print('bottom tiles:', ' '.join(f'{t:03x}' for t in tiles_bot))

    img = []
    for r in range(8):
        img.append(''.join(tile_bits(vram, t)[r] for t in tiles_top))
    for r in range(8):
        img.append(''.join(tile_bits(vram, t)[r] for t in tiles_bot))

    print(f'\n-- box interior row 1, screen x {a.x0}..{a.x0 + 8 * 27 - 1} (VRAM only)')
    print('   ' + ''.join(str((a.x0 // 10 + j // 10) % 10) if j % 10 == 0 else ' ' for j in range(216)))
    for i, line in enumerate(img):
        print(f'{i:2d} ' + line)

    print('\n-- ink columns (bg x = 32+index):')
    ink = [sum(1 for i in range(16) if img[i][j] == '#') for j in range(216)]
    runs = []
    j = 0
    while j < 216:
        if ink[j]:
            k = j
            while k < 216 and ink[k]:
                k += 1
            runs.append((32 + j, 32 + k - 1, k - j))
            j = k
        else:
            j += 1
    print('   ' + ', '.join(f'{lo}-{hi}({n}px)' for lo, hi, n in runs))

    if a.text and FONT.exists():
        f = FONT.read_bytes()
        wd = WIDTHS.read_bytes()
        print(f'\n-- model pen layout for "{a.text}" (x0={a.x0}, pen+=advance)')
        pen = 0
        for ch in a.text:
            g = [[(f[(ord(ch) - 0x20) * 16 + r] >> (7 - c)) & 1 for c in range(8)] for r in range(16)]
            pred = a.x0 + pen
            # best match anywhere in the 216 px strip
            best = (999, -1)
            for x in range(-8, 216 - 8):
                d = 0
                for r in range(16):
                    for c in range(8):
                        sx_ = x + c
                        ch_ = img[r][sx_] if 0 <= sx_ < 216 else '.'
                        d += (ch_ == '#') != bool(g[r][c])
                if d < best[0]:
                    best = (d, x)
            print(f'   {ch!r} pen={pen:3d} fineX={pen & 7} adv={wd[ord(ch) - 0x20]:2d} '
                  f'predX={pred:3d} bestX={a.x0 + best[1]:3d} offset={best[1] - pen:+3d} ham={best[0]}')
            pen += wd[ord(ch) - 0x20]
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
