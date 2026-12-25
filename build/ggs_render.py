"""APPROXIMATE render of a `.ggs` from its stored VDC registers (one scroll band); for the exact frame use ggs_frame.py.

A state holds only the LAST BXR/BYR written, so a raster-split screen (Monbit's cutscenes: picture band + message
box, switched by the RCR interrupt) comes out as one band - measured 2026-12-07 on s40_jp_transition_nextscene.ggs,
where this drew the box and sprites but not the picture. `build/ggs_frame.py` runs Geargrafx's own core (libretro)
on the state and is exact; keep this tool for quick looks at single-scroll screens and for its BAT/register dumps.

Original purpose: render the way the VDC is actually displaying it: BG + sprites.

Why: the MCP `get_screenshot` framebuffer lags the core arbitrarily, and a stale frame cannot be told
from a real one. VRAM, the palette and the VDC's own registers in a fresh `.ggs` are the live machine
state, so this renders what the video hardware is generating.

Session 30: the first version hardcoded `BAT=0x5C0, cols=32`. Measured on `qa_s26_menu_hang.ggs` that
is wrong for this screen and each wrong assumption looked like a different defect:

  * the BAT is ALWAYS at VRAM word 0 (`huc6270_vdc.md` section 12.1). "BATB from MWR" was invented.
  * the virtual screen is `MWR` bits 4-6 (R09), and this state has `MWR=0x0010` -> 64x32, not 32x32.
    Reading a 64-column map as 32 columns shifts every tile row and produced the magenta banding that
    looked like a bad palette.
  * the scroll is `BXR`/`BYR` (R07/R08) - this state has `BYR=32`, i.e. 4 tile rows down.
  * `CR` bit 6 is NOT a sprite gate on this core. Measured 2026-12-06 against the live Geargrafx
    framebuffer on the pristine JP disc: with `CR=0x008C` (bit 6 clear) the box was up AND sprite 0
    (x 128, y 131) was visibly drawn under it. The earlier reading of this file ("SB=0, sprites OFF,
    SAT entries stale") was wrong and made every offline render silently drop the sprite layer. Draw
    sprites whenever `--no-sprites` is absent; judge a sprite's visibility by whether its SAT entry
    is populated, never by CR bit 6.

Registers are read from the state (see `find_regs`), not assumed. SAT bit layout is from
`emdrtools/libpce/src/pce/PceSpriteId.h` (prior art in `build/vendor/_ref/`):

    W0: ------aaaaaaaaaa   a = Y (0-1023)      W1: ------bbbbbbbbbb   b = X (0-1023)
    W2: -----ccccccccccd   c = pattern (bits 1-10), d = CGX (bit 0)
    W3: e-ffg--hi---jjjj   e = V flip, f = height (0=16,1=32,2/3=64), g = H flip,
                           h = width (0=16,1=32), i = priority, j = palette (0-15)

A sprite pattern is 16x16 pixels in 64 VRAM words: `pat*64 + plane*16 + row`, bit 15 = leftmost
(measured in `build/vendor/_ref/snatcher-translated/pce/harness/pcefaces.py::sprite_cell`).
Sizes compose as pat(+1 across), pat(+16 down). SAT X/Y are biased by (32, 64).

Usage:
  python build/ggs_render.py in.ggs out.png [--regs 0x...] [--bat W] [--cols N] [--bxr N] [--byr N]
      [--pat-base N] [--layout a|b] [--no-sprites] [--pal-gap 24] [--verify-pal <hex>] [--dump-regs]
"""
import struct
import sys
import zlib
import pathlib

VRAM_BASE = 0x048C67          # Geargrafx 1.8.9 on this host; re-anchor with ggs_state.py info
W, H = 256, 240
PALETTE_SIG = bytes.fromhex('d001fc01fd01')
PAL_GAP = 24                  # huc6260 register tail between palette and VRAM (see notes)
SCREENS = {0: (32, 32), 1: (64, 32), 2: (128, 32), 3: (128, 32),
           4: (32, 64), 5: (64, 64), 6: (128, 64), 7: (128, 64)}
PNG_MAGIC = bytes([0x89]) + b'PNG' + bytes([0x0D, 0x0A, 0x1A, 0x0A])
_VERIFY = None
_REG_OVERRIDE = None


def find_regs(blob, vram_base):
    """Locate the VDC's 20-register block. It sits adjacent to VRAM: measured at vram_end+4.

    Every candidate must satisfy constraints the hardware cannot fake, because the first version
    accepted a block shifted by 8 words (CR=0x00EF, MWR=0, "SAT"=0x0083) and rendered a different
    screen with no error:
      * DVSSR (R19) is a VRAM word address on a 256-word boundary (the SAT is 64 x 4 words);
      * HDR (R11) low 7 bits = HDW-1, i.e. 32 characters for this 256-pixel display;
      * VDR (R13) low 9 bits = the vertical display width-1, i.e. 200..263 lines;
      * RCR (R06) is a scanline value.
    Ties are broken by proximity to VRAM end (the block is stored after the VRAM image).
    """
    cands = []
    for o in (list(range(vram_base + 0x10000, vram_base + 0x10000 + 0x80, 2))
              + list(range(vram_base - 0x80, vram_base, 2))):
        if o < 0 or o + 40 > len(blob):
            continue
        r = struct.unpack_from('<20H', blob, o)
        if r[19] >= 0x8000 or r[19] & 0x7F:                       # SAT base: 256-word aligned
            continue
        if (r[11] & 0x7F) + 1 != 32:                             # 256-pixel display
            continue
        if not (200 <= (r[13] & 0x1FF) <= 263):                  # 240-line display
            continue
        if r[6] >= 0x400:                                        # RCR is a scanline
            continue
        s = (2 if r[5] & 0x0080 else 0) + (1 if r[5] & 0x0040 else 0)
        s += 1 if r[7] < 0x400 else 0
        s += 1 if r[8] < 0x400 else 0
        s += 1 if ((r[9] >> 4) & 7) in SCREENS else 0
        cands.append((s, -abs(o - (vram_base + 0x10000)), o, r))
    if not cands:
        return None, None
    cands.sort(reverse=True)
    return cands[0][2], cands[0][3]


def load(ggs, pal_gap=None, verify=None):
    blob = pathlib.Path(ggs).read_bytes()
    verify = _VERIFY if verify is None else verify
    vram = blob[VRAM_BASE:VRAM_BASE + 0x10000]
    gap = PAL_GAP if pal_gap is None else pal_gap
    pi = VRAM_BASE - 1024 - gap
    pal = struct.unpack_from('<512H', blob, pi)
    if verify:
        want = bytes.fromhex(verify.replace(' ', ''))
        got = blob[pi:pi + len(want)]
        print(f'palette anchor 0x{pi:06X} (gap {gap}): '
              + ('MATCH live palette' if got == want else f'MISMATCH, live starts {got.hex()}'))
    if not all((c & 0xFE00) == 0 for c in pal):
        pi = blob.find(PALETTE_SIG)
        if pi < 0:
            raise SystemExit('palette not at VRAM_BASE-1024 and signature not found - re-anchor')
        pal = struct.unpack_from('<512H', blob, pi)
    if _REG_OVERRIDE is not None:
        ri, regs = _REG_OVERRIDE, struct.unpack_from('<20H', blob, _REG_OVERRIDE)
    else:
        ri, regs = find_regs(blob, VRAM_BASE)
    return vram, pal, regs, ri


def tile_pixel(vram, pat, x, y, pat_base=0, layout='b'):
    """8x8 4bpp background tile, 32 bytes. layout 'b' = PCE planes (bytes 2r/2r+1 = planes 0/1,
    16+2r/16+2r+1 = planes 2/3); 'a' = 4 bytes per row. Measured on this game: 'b' 83.8% vs 'a' 14.8%
    against a real screenshot, and the wrong one renders the $3F fill as rainbow banding."""
    bit = 7 - (x & 7)
    if layout == 'a':
        o = (pat_base + pat * 32 + (y & 7) * 4) & 0xFFFF
        return sum((((vram[o + p] >> bit) & 1) << p) for p in range(4))
    o = (pat_base + pat * 32 + (y & 7) * 2) & 0xFFFF
    v = ((vram[o] >> bit) & 1) | (((vram[o + 1] >> bit) & 1) << 1)
    v |= (((vram[o + 16] >> bit) & 1) << 2) | (((vram[o + 17] >> bit) & 1) << 3)
    return v


def sprite_cell(words, pat, col, row):
    """One 16x16 cell (64 words, 4 planes x 16 rows) -> 4-bit index, or None if past VRAM."""
    o = pat * 64
    if o + 64 > len(words):
        return None
    bit = 15 - (col & 15)
    r = row & 15
    v = 0
    for plane in range(4):
        v |= ((words[o + plane * 16 + r] >> bit) & 1) << plane
    return v


def read_sat(vram, sat_word):
    """64 sprite entries: (y, x, pattern, cgx, palette, width, height, hflip, vflip, priority)."""
    words = struct.unpack_from('<32768H', vram, 0)
    out = []
    for i in range(64):
        o = (sat_word + i * 4) & 0x7FFF
        if o + 4 > 32768:
            break
        y, x, p, a = words[o], words[o + 1], words[o + 2], words[o + 3]
        height = {0: 16, 1: 32, 2: 64, 3: 64}[(a >> 12) & 3]
        # palette is word3 bits 0-3 and CGX is word2 bit 0 (`PceSpriteId.h`: W3 = e-ffg--hi---jjjj).
        # Reading the palette from word2 bits 12-15 (the BG BAT's field) gave every sprite palette 0,
        # whose colours 8-14 are the $3F magenta fill - the whole sprite layer came out as pink blocks.
        out.append((y & 0x3FF, x & 0x3FF, (p >> 1) & 0x3FF, p & 1, a & 0xF,
                    32 if a & 0x0100 else 16, height, (a >> 11) & 1, (a >> 15) & 1, (a >> 7) & 1))
    return out


def pce_to_rgb(c):
    return (((c >> 3) & 7) * 255 // 7, ((c >> 6) & 7) * 255 // 7, (c & 7) * 255 // 7)


def render(ggs, out, bat_base=None, cols=None, bxr=None, byr=None, pat_base=0, layout='b',
           use_sprites=True, dump_regs=False):
    vram, pal, regs, ri = load(ggs)
    words = struct.unpack_from('<32768H', vram, 0)
    if regs is None:
        raise SystemExit('VDC register block not found near VRAM - pass --regs <offset>')
    cr, mwr, sat_word = regs[5], regs[9], regs[19]
    sw, sh = SCREENS.get((mwr >> 4) & 7, (32, 32))
    bat_base = 0 if bat_base is None else bat_base        # the BAT is ALWAYS at word 0
    cols = sw if cols is None else cols                   # virtual screen width in characters
    bxr = regs[7] if bxr is None else bxr
    byr = regs[8] if byr is None else byr
    if dump_regs:
        print(f'regs at 0x{ri:06X}  CR=0x{cr:04X} BG={"on" if cr & 0x80 else "OFF"} '
              f'CR6={"set" if cr & 0x40 else "clear (not a sprite gate)"}  MWR=0x{mwr:04X} '
              f'screen={sw}x{sh} BXR={bxr} BYR={byr} SAT=0x{sat_word:04X}')

    buf = [[(0, 0, 0)] * W for _ in range(H)]

    # ---- background
    if cr & 0x0080:
        for y in range(H):
            wy = (byr + y) % (sh * 8)
            row = (wy // 8) * cols
            for x in range(W):
                wx = (bxr + x) % (sw * 8)
                w = words[(bat_base + row + wx // 8) & 0x7FFF]
                px = tile_pixel(vram, w & 0xFFF, wx & 7, wy & 7, pat_base, layout)
                buf[y][x] = pce_to_rgb(pal[((w >> 12) & 0xF) * 16 + px])

    # ---- sprites: low priority first, SAT 63 first, SAT 0 on top.
    # NOT gated on CR bit 6: measured 2026-12-06, sprites render with CR=0x008C (bit 6 clear) - the
    # live framebuffer shows sprite 0 over the banner box in exactly that state. An empty SAT entry
    # (y=0, x=0, pat=0) is the only thing that means "no sprite here".
    if use_sprites:
        sat = read_sat(vram, sat_word)
        for i in sorted(range(len(sat)), key=lambda k: (sat[k][9], -k)):
            sy, sx, pat, _cgx, palno, wid, hgt, hflip, vflip, _pri = sat[i]
            mpat = pat & (0x3FE if wid == 32 else 0x3FF) & {16: 0x3FF, 32: 0x3FD, 64: 0x3F9}[hgt]
            x0, y0 = sx - 32, sy - 64
            if x0 >= W or y0 >= H or x0 + wid <= 0 or y0 + hgt <= 0:
                continue
            for dy in range(hgt):
                yy = y0 + dy
                if not (0 <= yy < H):
                    continue
                src_row = (hgt - 1 - dy) if vflip else dy
                for dx in range(wid):
                    xx = x0 + dx
                    if not (0 <= xx < W):
                        continue
                    src_col = (wid - 1 - dx) if hflip else dx
                    # Multi-cell sprites, as the core addresses them (Geargrafx huc6270.cpp RenderSprites,
                    # huc6270.h k_huc6270_sprite_mask_*): the pattern number is MASKED (32 wide clears bit 0,
                    # 32 tall bit 1, 64 tall bits 1-2) and every 16-px row of cells is 2 cells (128 words)
                    # further, WHATEVER the width. The old `* (wid // 16)` stride was right only for 32-wide
                    # sprites (the 32x64 logo it was measured on) and drew 16x32 / 16x64 sprites from the
                    # wrong cell below the first row (s40 states: sprites 0-2 - the visible corruption).
                    cell = mpat + (src_row // 16) * 2 + (src_col // 16)
                    idx = sprite_cell(words, cell, src_col, src_row)
                    if not idx:
                        continue                    # colour 0 = transparent
                    buf[yy][xx] = pce_to_rgb(pal[palno * 16 + idx])

    img = bytearray()
    for y in range(H):
        img.append(0)
        for x in range(W):
            img += bytes(buf[y][x])

    def chunk(t, d):
        c = t + d
        return struct.pack('>I', len(d)) + c + struct.pack('>I', zlib.crc32(c) & 0xFFFFFFFF)
    png = (PNG_MAGIC
           + chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 2, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(bytes(img), 9))
           + chunk(b'IEND', b''))
    pathlib.Path(out).write_bytes(png)
    print(f'wrote {out} ({W}x{H}) from {ggs}')
    return 0


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2:
        raise SystemExit(__doc__)
    kw = dict(bat_base=None, cols=None, bxr=None, byr=None, pat_base=0, layout='b',
              use_sprites=True, dump_regs=False)
    i = 2
    while i < len(a):
        v = a[i]
        nxt = a[i + 1] if i + 1 < len(a) else None
        if v == '--bat':
            kw['bat_base'] = int(nxt, 0); i += 2
        elif v == '--cols':
            kw['cols'] = int(nxt, 0); i += 2
        elif v == '--bxr':
            kw['bxr'] = int(nxt, 0); i += 2
        elif v == '--byr':
            kw['byr'] = int(nxt, 0); i += 2
        elif v == '--pat-base':
            kw['pat_base'] = int(nxt, 0); i += 2
        elif v == '--layout':
            kw['layout'] = nxt; i += 2
        elif v == '--pal-gap':
            PAL_GAP = int(nxt, 0); i += 2
        elif v == '--verify-pal':
            _VERIFY = nxt; i += 2
        elif v == '--regs':
            _REG_OVERRIDE = int(nxt, 0); i += 2
        elif v == '--no-sprites':
            kw['use_sprites'] = False; i += 1
        elif v == '--dump-regs':
            kw['dump_regs'] = True; i += 1
        else:
            raise SystemExit(f'unknown option {v}')
    sys.exit(render(a[0], a[1], **kw))
