"""NAME-BANNER-1 data-half proof: build the 11 banner tiles for "Enter your name" and stamp them
into a copy of the JP name-entry state, then check them against the JP oracle.

No disc, no asm, no rebuild: this only proves the *data* (text fit, slice, colour indices, folds
untouched) before the painter/BAT half is wired into the build.
"""
import pathlib
import sys

sys.path.insert(0, r'C:/AIProject/build')
sys.path.insert(0, r'C:/AIProject/build/tr')
import ggs_state                     # noqa: E402
import name_font4x7 as F4            # noqa: E402

SRC = pathlib.Path('C:/AIProject/build/states_in/jp_nameentry_ready.state')
OUT = pathlib.Path('~/AppData/Local/hermes/cache/scratch/banner_proof.state')
V = ggs_state.VRAM_BASE_DEFAULT

# 5-px m/w (the 4-px ones read as n/u at this size); everything else from the shared font.
# ROWS 0-1 MUST BE BLANK: every lowercase glyph in the shared 4x7 font uses rows 2-6, and only 't'
# has an ascender. The first draft put a 2-px stub there and it shipped as a garbage pixel above the
# 'm' on the real screen (the user, 2026-12-08) - the render at 1x never showed it, the TV did.
M5 = ['.....', '.....', '#####', '#.#.#', '#.#.#', '#.#.#', '#.#.#']
W5 = ['.....', '.....', '#...#', '#...#', '#.#.#', '#.#.#', '.#.#.']

TEXT = 'Enter your name'
TILES = [0x19B + i for i in range(10)] + [0x100]   # cols 11-20, then col 21 -> $100
STRIP_X0 = 0                                        # 88 px strip = 11 tiles * 8


def glyph(ch):
    if ch == ' ':
        return ['....'] * 7
    if ch == 'm':
        return M5
    if ch == 'w':
        return W5
    return F4.FONT[ch]


def compose(text):
    cols = []          # list of 8-row? no: list of (7 rows) per column
    for i, ch in enumerate(text):
        g = glyph(ch)
        w = len(g[0])
        if i:
            cols.append(['.'] * 7)                 # 1-px gap
        for x in range(w):
            cols.append([g[r][x] for r in range(7)])
    return cols


def strip():
    cols = compose(TEXT)
    w = len(cols)
    pad = (88 - w)
    left = pad // 2
    px = [['.'] * 88 for _ in range(7)]
    for x, col in enumerate(cols):
        for r in range(7):
            px[r][left + x] = col[r]
    return px, w


def tile_bytes(px, k):
    """8 bytes, one per row: bit 7 = leftmost pixel of this tile."""
    out = []
    for r in range(7):
        b = 0
        for x in range(8):
            if px[r][k * 8 + x] == '#':
                b |= 0x80 >> x
        out.append(b)
    out.append(0)                                  # row 7 blank (JP kana sit rows 0-6)
    return out


def main():
    blob = bytearray(SRC.read_bytes())
    px, w = strip()
    print(f'text {TEXT!r}: {w} px wide, centred with {(88 - w) // 2} px left pad, 88 px strip')

    # --- is $100 free on this screen? scan every BAT word for tile $100
    hits = []
    for base in range(0x0000, 0x1000, 0x2):
        o = V + base
        word = blob[o] | (blob[o + 1] << 8)
        if (word & 0x3FF) == 0x100:
            hits.append((base, word))
    print(f'BAT cells pointing at tile $100 before the patch: {len(hits)}'
          f'{"" if not hits else " -> " + str(hits[:4])}')

    before = {t: bytes(blob[V + t * 32: V + t * 32 + 32]) for t in TILES + [0x198, 0x199, 0x19A, 0x1A5, 0x1A6]}
    for k, t in enumerate(TILES):
        b = tile_bytes(px, k)
        o = V + t * 32
        for r in range(8):                          # planes 0/1 interleaved
            blob[o + 2 * r] = b[r]
            blob[o + 2 * r + 1] = 0xFF
        for r in range(8):                          # planes 2/3 interleaved
            blob[o + 16 + 2 * r] = b[r]
            blob[o + 16 + 2 * r + 1] = 0x00

    # BAT col 21 must point at $100: the JP shares $19F with col 15, so without this the 11th
    # column repeats slice 5 instead of showing the last of the text. Keep the palette bits.
    bo = V + (4 * 64 + 21) * 2
    old = blob[bo] | (blob[bo + 1] << 8)
    new = (old & 0xF000) | 0x0100
    blob[bo] = new & 0xFF
    blob[bo + 1] = new >> 8
    print(f'BAT row 4 col 21: {old:04X} -> {new:04X} (palette bits kept, tile -> $100)')
    OUT.write_bytes(bytes(blob))

    # --- gate: text tiles must be index 2 / 7 only, folds must be byte-identical
    bad = []
    for t in TILES:
        o = V + t * 32
        pat = blob[o:o + 32]
        p0, p1, p2, p3 = pat[0:16:2], pat[1:16:2], pat[16:32:2], pat[17:32:2]
        if not (p0 == p2 and p1 == bytes([0xFF] * 8) and p3 == bytes(8)):
            bad.append(hex(t))
    fold_ok = all(blob[V + t * 32: V + t * 32 + 32] == before[t] for t in (0x198, 0x199, 0x19A, 0x1A5, 0x1A6))
    print(f'gate: text tiles deviating from p0==p2/p1=$FF/p3=0: {bad or "none"}')
    print(f'gate: folds $198/$199/$19A/$1A5/$1A6 byte-identical to JP: {fold_ok}')
    print(f'wrote {OUT} ({OUT.stat().st_size} B)')


if __name__ == '__main__':
    main()
