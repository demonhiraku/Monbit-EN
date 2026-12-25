"""spleen 8x16 -> Monbit VWF font: 1bpp glyphs + 96-byte advance table.

Mirrors tenmatools/tenma/src/fontbuild.cpp (the Tengai Makyou II builder):
  * font  = 1 byte per row, 8 px wide, MSB = leftmost pixel, 1 = ink
  * width = 1 byte per character, in code order

Differences for Monbit:
  * code order is literal ASCII 0x20..0x7F (Monbit text is ASCII after the
    11-byte dispatcher patch), so the tables are indexed by (byte - 0x20).
  * spleen is monospaced (8 px advance for every glyph). To get a real
    variable-width font the ink is trimmed to its bounding box per glyph and
    the advance is rebuilt as (ink width + tracking), i.e. cropping left/right
    side bearings. Nothing else about the glyph changes.

Outputs (build/vwf/):
  font8x16.bin    96 * 16 B = 1536 B   1bpp, cropped, MSB-first rows
  fontwidth.bin   96 B                 advance in px, index 0 = 0x20
  report.txt      per-char ink box, advance, and the verification results
  preview.png     a sample line rendered with the width table

Usage: python build/fontbuild_vwf.py [--tracking N] [--space N]
"""
import struct
import sys
import zlib
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent
PSFU = ROOT / 'vendor/spleen/spleen-8x16.psfu'
OUT = ROOT / 'vwf'

FIRST, LAST = 0x20, 0x7F
NCHARS = LAST - FIRST + 1


def parse_psf2(data, width=8, height=16):
    """Return (width, height, charsize, [glyph bytes], {unicode: glyph index}).

    Handles PSF2 (magic 72 b5 4a 86) *and* PSF1 (magic 36 04) -- spleen ships
    8x16 as PSF1+unicode table and 6x12 as PSF2, so both are needed.
    """
    if data[:2] == b'\x36\x04':
        mode, charsize = data[2], data[3]
        length = 512 if mode & 0x01 else 256
        base, flags = 4, (1 if mode & 0x02 else 0)
        if charsize != height:
            raise SystemExit(f'PSF1 charsize {charsize} != height {height}')
    elif data[:4] == b'\x72\xb5\x4a\x86':
        version, headersize, flags, length, charsize, height, width = struct.unpack(
            '<7I', data[4:32])
        base = headersize
    else:
        raise SystemExit('not a PSF1/PSF2 file')
    glyphs = [data[base + i * charsize: base + (i + 1) * charsize]
              for i in range(length)]
    uni = {}
    if flags & 1:
        off = base + length * charsize
        gi = 0
        while gi < length and off + 1 < len(data):
            (cp,) = struct.unpack('<H', data[off:off + 2])
            off += 2
            if cp == 0xFFFF:
                gi += 1
            else:
                uni.setdefault(cp, gi)
    return width, height, charsize, glyphs, uni


def ink_box(glyph, w, h):
    """Bounding box of set pixels: (x0, x1, y0, y1) inclusive, or None."""
    x0, x1, y0, y1 = w, -1, h, -1
    for r in range(h):
        row = glyph[r]
        if not row:
            continue
        for c in range(w):
            if row & (0x80 >> c):
                x0 = min(x0, c)
                x1 = max(x1, c)
                y0 = min(y0, r)
                y1 = max(y1, r)
    return None if x1 < 0 else (x0, x1, y0, y1)


def crop(glyph, h, x0, x1):
    """Shift the ink left by x0 columns; returns h bytes, 1 px per bit."""
    out = bytearray(h)
    for r in range(h):
        v = glyph[r] << x0 & 0xFF          # MSB-first: <<x drops the left gap
        out[r] = v
    return bytes(out)


def write_png(path, px, w, h, scale=3, bg=(16, 16, 24), fg=(235, 235, 240)):
    """Minimal grayscale-ish RGB PNG writer (no PIL)."""
    rows = []
    for y in range(h * scale):
        row = bytearray([0])
        for x in range(w * scale):
            v = px[(y // scale) * w + (x // scale)]
            c = fg if v else bg
            row += bytes(c)
        rows.append(bytes(row))
    raw = b''.join(rows)

    def chunk(tag, payload):
        return (struct.pack('>I', len(payload)) + tag + payload
                + struct.pack('>I', zlib.crc32(tag + payload) & 0xFFFFFFFF))

    png = (b'\x89PNG\r\n\x1a\n'
           + chunk(b'IHDR', struct.pack('>IIBBBBB', w * scale, h * scale, 8, 2, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(raw, 9))
           + chunk(b'IEND', b''))
    path.write_bytes(png)


def main():
    argv = sys.argv[1:]
    tracking = 1
    space = 3
    if '--tracking' in argv:
        tracking = int(argv[argv.index('--tracking') + 1])
    if '--space' in argv:
        space = int(argv[argv.index('--space') + 1])

    w, h, charsize, glyphs, uni = parse_psf2(PSFU.read_bytes())
    if (w, h) != (8, 16):
        raise SystemExit(f'expected 8x16, got {w}x{h}')
    if charsize != h:
        raise SystemExit(f'unexpected charsize {charsize}')

    OUT.mkdir(exist_ok=True)
    font = bytearray()
    widths = bytearray()
    lines = []
    ink_rows = {}

    for c in range(FIRST, LAST + 1):
        gi = uni.get(c)
        if gi is None:
            # spleen has no DEL; keep the table 96 entries wide (0x20-0x7F) so
            # the byte-0x20 index stays trivial, and give it a blank glyph.
            if c == 0x7F:
                font += bytes(h)
                widths.append(space)
                lines.append(f'0x{c:02X} DEL    ink=-      adv={space}  (blank: no spleen glyph)')
                continue
            raise SystemExit(f'no glyph for U+{c:04X}')
        g = glyphs[gi][:h]
        box = ink_box(g, w, h)
        if box is None:                      # space and friends
            font += bytes(h)
            widths.append(space)
            lines.append(f'0x{c:02X} {chr(c)!r:6} ink=-      adv={space}')
            continue
        x0, x1, y0, y1 = box
        font += crop(g, h, x0, x1)
        adv = (x1 - x0 + 1) + tracking
        widths.append(adv)
        ink_rows[c] = (y0, y1)
        lines.append(f'0x{c:02X} {chr(c)!r:6} ink=x{x0}-{x1} y{y0}-{y1} '
                     f'w={x1 - x0 + 1:2} adv={adv}')

    (OUT / 'font8x16.bin').write_bytes(font)
    (OUT / 'fontwidth.bin').write_bytes(widths)
    assert len(font) == NCHARS * h and len(widths) == NCHARS

    # ---- verification -------------------------------------------------------
    checks = []

    # 1. every stored glyph is a left-cropped copy of its spleen source
    bad = []
    for i, c in enumerate(range(FIRST, LAST + 1)):
        if c not in uni:                    # DEL: blank by construction
            assert font[i * h:(i + 1) * h] == bytes(h)
            continue
        gi = uni[c]
        g = glyphs[gi][:h]
        box = ink_box(g, w, h)
        want = bytes(h) if box is None else crop(g, h, box[0], box[1])
        got = bytes(font[i * h:(i + 1) * h])
        if got != want:
            bad.append(c)
    checks.append(f'glyph table == cropped spleen bitmaps: '
                  f'{"PASS" if not bad else "FAIL " + repr(bad)} ({NCHARS} glyphs)')

    # 2. the point of the font swap: O/0 and I/1/l must all differ
    def ham(a, b):
        return sum(bin(x ^ y).count('1') for x, y in zip(a, b))

    def gl(c):
        return bytes(font[(c - FIRST) * h:(c - FIRST + 1) * h])

    pairs = [('O', '0'), ('I', '1'), ('I', 'l'), ('l', '1'), ('O', 'o')]
    dist = {f'{a}/{b}': ham(gl(ord(a)), gl(ord(b))) for a, b in pairs}
    checks.append('distinctness hamming: ' + ', '.join(
        f'{k}={v}' for k, v in dist.items())
        + ('  PASS' if all(v > 0 for v in dist.values()) else '  FAIL'))

    # 3. descenders survive (ink below the x-height baseline row)
    desc = [chr(c) for c in (ord('g'), ord('j'), ord('p'), ord('q'), ord('y'))
            if ink_rows.get(c, (0, 0))[1] >= 12]
    checks.append(f'descenders below row 11: {desc} '
                  f'{"PASS" if len(desc) == 5 else "FAIL"}')

    # 4. advance table sanity
    advs = list(widths)
    total = sum(advs)
    checks.append(f'advance table: min={min(a for a in advs if a)} '
                  f'max={max(advs)} mean={total / len(advs):.2f} '
                  f'sum={total}  (monospace 8x16 would be {8 * NCHARS})')

    # 5. a full 16-char Monbit line still fits 12 px * 16 = 192 px
    sample = 'The quick brown fox'
    run = 0
    worst = 0
    for ch in sample + ''.join(chr(c) for c in range(0x20, 0x7F)):
        run += widths[ord(ch) - FIRST]
        worst = max(worst, run)
    checks.append(f'widest run over the whole table: {worst} px '
                  f'(192 px = the old 16-char/12px line)')

    # ---- preview ------------------------------------------------------------
    samples = [
        'The quick brown fox jumps',
        'over the lazy dog. 0O Il1',
        '"Gheel!" said the elder,',
        'MONBIT 0123456789 #@&%?!',
    ]
    scale = 3
    pad = 4
    pw = 200
    ph = len(samples) * (h + pad) + pad
    px = bytearray(pw * ph)
    for si, text in enumerate(samples):
        x = pad
        y = pad + si * (h + pad)
        for ch in text:
            idx = ord(ch) - FIRST
            if not 0 <= idx < NCHARS:
                continue
            adv = widths[idx]
            for r in range(h):
                v = font[idx * h + r]
                for c in range(8):
                    if v & (0x80 >> c):
                        xx, yy = x + c, y + r
                        if 0 <= xx < pw and 0 <= yy < ph:
                            px[yy * pw + xx] = 1
            x += adv
    write_png(OUT / 'preview.png', px, pw, ph, scale=scale)

    report = ['# spleen 8x16 -> Monbit VWF font build', '',
              f'source: {PSFU.name} (fcambus/spleen 2.3.0, PSF2 {w}x{h})',
              f'tracking: +{tracking} px per glyph, space = {space} px', '',
              '## verification', '']
    report += [f'* {c}' for c in checks]
    report += ['', '## glyphs', '']
    report += lines
    (OUT / 'report.txt').write_text('\n'.join(report) + '\n', encoding='utf-8')

    for c in checks:
        print(c)
    print(f'\nwrote {OUT/"font8x16.bin"} ({len(font)} B), '
          f'{OUT/"fontwidth.bin"} ({len(widths)} B), '
          f'{OUT/"preview.png"}, {OUT/"report.txt"}')
    print('widths hex: ' + widths.hex())


if __name__ == '__main__':
    main()
