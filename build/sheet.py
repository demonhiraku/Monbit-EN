"""Contact sheets for QA images and Geargrafx savestates: crop, zoom and JP-vs-EN pairs in one file.

WHY
    A visual proof of a translation is worth one image per batch, not one per state. The four
    `s37_stress_*` states show the same name-entry screen with `WWWWWW`, `AAAAAA`, `A` and an empty
    field, and four separate screenshots are unreadable in review; one 2-column sheet of the status
    panel crop at 2x, one cell per state labelled by its input name, settles "is the sixth cell
    there and does a 4-char name shift the layout" at a glance. Inputs may be `.png` or `.ggs`; a
    `.ggs` is rendered by `build/ggs_render.py`, the offline VDC renderer, and its output goes
    through exactly the same code path as a plain PNG. The emulator is never used. A sheet is a pure
    function of its inputs: same inputs, same bytes, no timestamp and no temp path in the output, so
    a gate can compare sheets byte for byte (`--pair` is the JP-vs-EN comparison, one row per pair).

    The PNG codec is adapted from the vendored prior art
    `build/vendor/_ref/translate-retro-game/skills/translate-retro-game/scripts/sheet.py`: its
    `read_png`/`write_png` decoder (filter types 0-4, 1/2/4-bit, palette, grey, RGB, RGBA) and its
    `crop`/`zoom` geometry. That repo is vendored read-only and is not modified.

Usage:
  python build/sheet.py --sheet OUT.png --title TEXT PATH[:LABEL] [PATH[:LABEL] ...]
      [--cols N] [--crop X,Y,W,H] [--zoom N] [--pair] [--label-scale N] [--bg R,G,B]

  python build/sheet.py --selftest

`PATH[:LABEL]` takes an optional label after the last colon (a `C:/...` drive letter is not mistaken
for one). Auto columns are `ceil(sqrt(n))`; `--pair` groups inputs two-at-a-time so each row holds
one JP-vs-EN pair, left input first.
"""
import argparse
import math
import os
import pathlib
import struct
import subprocess
import sys
import tempfile
import zlib

MAX_LABEL = 256  # glyphs kept per label; the grid width is derived from it

# --------------------------------------------------------------------------- PNG codec

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def read_png(path):
    """(w, h, bpp, rows); bpp 3 = RGB, 4 = RGBA. Grey, grey+alpha and palette PNGs come back RGB(A)."""
    d = pathlib.Path(path).read_bytes()
    if d[:8] != PNG_MAGIC:
        raise ValueError(f"{path}: not a PNG")
    pos, idat, w, h, ct, depth, plte, trns = 8, b"", 0, 0, 0, 8, b"", b""
    while pos < len(d):
        ln, = struct.unpack(">I", d[pos:pos + 4])
        tag, body = d[pos + 4:pos + 8], d[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if tag == b"IHDR":
            w, h, depth, ct, _, _, interlace = struct.unpack(">IIBBBBB", body[:13])
            if depth == 16 or interlace or (depth < 8 and ct not in (0, 3)):
                raise ValueError(f"{path}: 16-bit, interlaced or sub-8-bit non-palette PNG not supported")
        elif tag == b"PLTE":
            plte = body
        elif tag == b"tRNS":
            trns = body
        elif tag == b"IDAT":
            idat += body
    if not idat:
        raise ValueError(f"{path}: no IDAT")
    chans = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ct]
    bpp = max(1, chans * depth // 8)  # filter unit in bytes
    stride = (w * chans * depth + 7) // 8
    rows = _unfilter(zlib.decompress(idat), h, stride, bpp)
    if ct in (2, 6):
        return w, h, chans, rows
    if depth < 8:  # unpack 1/2/4-bit samples to one byte each
        mask, per = (1 << depth) - 1, 8 // depth
        rows = [bytes((r[x // per] >> (8 - depth * (x % per + 1))) & mask for x in range(w)) for r in rows]
        if ct == 0:
            rows = [bytes(v * 255 // mask for v in r) for r in rows]
    if ct == 3:
        alpha = bool(trns)
        lut = [plte[i * 3:i * 3 + 3] + (bytes([trns[i] if i < len(trns) else 255]) if alpha else b"")
               for i in range(256)]
        return w, h, 4 if alpha else 3, [b"".join(lut[v] for v in r) for r in rows]
    if ct == 0:
        return w, h, 3, [bytes(v for v in r for _ in range(3)) for r in rows]
    return w, h, 4, [b"".join(bytes([r[x], r[x], r[x], r[x + 1]]) for x in range(0, len(r), 2)) for r in rows]


def _unfilter(raw, h, stride, bpp):
    rows, prev, i = [], bytearray(stride), 0
    for _ in range(h):
        f, line = raw[i], bytearray(raw[i + 1:i + 1 + stride])
        i += 1 + stride
        for x in range(stride):
            a = line[x - bpp] if x >= bpp else 0
            b = prev[x]
            c = prev[x - bpp] if x >= bpp else 0
            if f == 1:
                line[x] = (line[x] + a) & 255
            elif f == 2:
                line[x] = (line[x] + b) & 255
            elif f == 3:
                line[x] = (line[x] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(bytes(line))
        prev = line
    return rows


def write_png(path, w, h, rows):
    """Rows are RGB byte strings. Filter 0 on every row: lossless and byte-reproducible."""
    out = pathlib.Path(path)
    if out.parent and not out.parent.exists():
        out.parent.mkdir(parents=True, exist_ok=True)

    def chunk(t, b):
        return struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b) & 0xFFFFFFFF)
    out.write_bytes(PNG_MAGIC
                   + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                   + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + r for r in rows), 9))
                   + chunk(b"IEND", b""))


def _filter_row(f, cur, prev, bpp):
    """PNG filter one row: encoder side, so the selftest can feed types 1-4 to the decoder."""
    out = bytearray(len(cur))
    for i in range(len(cur)):
        a = cur[i - bpp] if i >= bpp else 0
        b = prev[i] if prev else 0
        c = prev[i - bpp] if (prev and i >= bpp) else 0
        if f == 0:
            v = cur[i]
        elif f == 1:
            v = cur[i] - a
        elif f == 2:
            v = cur[i] - b
        elif f == 3:
            v = cur[i] - ((a + b) >> 1)
        else:
            p = a + b - c
            pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
            pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
            v = cur[i] - pr
        out[i] = v & 255
    return bytes(out)


def encode_filters(path, w, h, rows, filters):
    """Write a PNG choosing the filter type per row: lets the selftest feed the decoder filter
    types 0,1,2,3,4 as zlib writes them, not just the type-0 output this tool emits."""
    if len(filters) != h:
        raise ValueError("one filter per row")
    raw = bytearray()
    prev = None
    for f, r in zip(filters, rows):
        raw.append(f)
        raw += _filter_row(f, r, prev, 3)
        prev = r
    pathlib.Path(path).write_bytes(PNG_MAGIC
                                  + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                                  + _chunk(b"IDAT", zlib.compress(bytes(raw), 9))
                                  + _chunk(b"IEND", b""))


# --------------------------------------------------------------------------- bitmap font

# 5x7 glyphs: '#' is ink, rows top-to-bottom. A-Z, 0-9 and . : - _ / plus a space.
FONT = {
    " ": [".....", ".....", ".....", ".....", ".....", ".....", "....."],
    "A": [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "B": ["####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."],
    "C": [".####", "#....", "#....", "#....", "#....", "#....", ".####"],
    "D": ["####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."],
    "E": ["#####", "#....", "#....", "####.", "#....", "#....", "#####"],
    "F": ["#####", "#....", "#....", "####.", "#....", "#....", "#...."],
    "G": [".####", "#....", "#....", "#..##", "#...#", "#...#", ".####"],
    "H": ["#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "I": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "#####"],
    "J": ["....#", "....#", "....#", "....#", "....#", "#...#", ".###."],
    "K": ["#...#", "#..##", "#.#.#", "##..#", "#.#.#", "#..##", "#...#"],
    "L": ["#....", "#....", "#....", "#....", "#....", "#....", "#####"],
    "M": ["#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"],
    "N": ["#...#", "#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#"],
    "O": [".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "P": ["####.", "#...#", "#...#", "####.", "#....", "#....", "#...."],
    "Q": [".###.", "#...#", "#...#", "#...#", "#.#.#", "#..#.", ".##.#"],
    "R": ["####.", "#...#", "#...#", "####.", "#.#.#", "#..##", "#...#"],
    "S": [".####", "#....", "#....", ".###.", "....#", "....#", "####."],
    "T": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
    "U": ["#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "V": ["#...#", "#...#", "#...#", "#...#", "#...#", ".#.#.", "..#.."],
    "W": ["#...#", "#...#", "#...#", "#.#.#", "#.#.#", "##.##", "#...#"],
    "X": ["#...#", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "#...#"],
    "Y": ["#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."],
    "Z": ["#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"],
    "0": [".###.", "#...#", "#..##", "#.#.#", "##..#", "#...#", ".###."],
    "1": ["..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "2": [".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"],
    "3": ["####.", "....#", "....#", ".###.", "....#", "....#", "####."],
    "4": ["...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."],
    "5": ["#####", "#....", "####.", "....#", "....#", "#...#", ".###."],
    "6": [".###.", "#....", "#....", "####.", "#...#", "#...#", ".###."],
    "7": ["#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."],
    "8": [".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."],
    "9": [".###.", "#...#", "#...#", ".####", "....#", "....#", ".###."],
    ".": [".....", ".....", ".....", ".....", ".....", ".....", "..##."],
    ":": [".....", "..#..", "..#..", ".....", "..#..", "..#..", "....."],
    "-": [".....", ".....", ".....", "..##.", ".....", ".....", "....."],
    "_": [".....", ".....", ".....", ".....", ".....", ".....", "#####"],
    "/": ["....#", "....#", "...#.", "..#..", ".#...", "#....", "#...."],
    "?": ["#####", "....#", "....#", "...#.", ".....", "..#..", "..#.."],
}


def _fill(canvas, x, y, w, h, color):
    for yy in range(y, y + h):
        canvas[yy][x * 3:(x + w) * 3] = bytes(color) * w


def draw_text(text, scale=1, color=(255, 255, 255), bg=(0, 0, 0)):
    """(w, h, rows) for one line, tight to the ink plus 1px side padding. Unknown chars are '?'."""
    if not text:
        return 0, 0, []
    text = text.upper()[:MAX_LABEL]      # the built-in font is A-Z only; '?' for everything else
    w = len(text) * 6 * scale + 2
    h = 7 * scale + 2
    canvas = [bytearray(bytes(bg) * w) for _ in range(h)]
    for i, ch in enumerate(text):
        x = 1 + i * 6 * scale
        for gy, line in enumerate(FONT.get(ch, FONT["?"])):
            for gx, bit in enumerate(line):
                if bit == "#":
                    _fill(canvas, x + gx * scale, 1 + gy * scale, scale, scale, color)
    return w, h, canvas


def _blit(canvas, x, y, rows):
    for j, r in enumerate(rows):
        canvas[y + j][x * 3:x * 3 + len(r)] = r


def label_strip(lines, width, scale=2, color=(255, 255, 255), bg=(16, 16, 20)):
    """A strip `width` px wide holding one text line per entry, centred. Returns (h, rows)."""
    slot = 7 * scale + 4
    h = slot * len(lines)
    canvas = [bytearray(bytes(bg) * width) for _ in range(h)]
    for i, text in enumerate(lines):
        tw, th, rows = draw_text(text[:MAX_LABEL], scale=scale, color=color, bg=bg)
        x = max(0, (width - tw) // 2)
        y = i * slot + max(0, (slot - th) // 2)
        _blit(canvas, x, y, rows)
    return h, canvas


# --------------------------------------------------------------------------- image helpers

def rgb(img):
    """Normalise to (w, h, 3, rows), compositing alpha on the background colour."""
    w, h, bpp, rows = img
    if bpp == 3:
        return img
    return w, h, 3, [bytes((rows[y][i] * rows[y][i + 3] + 32 * (255 - rows[y][i + 3]) + 127) // 255
                          for i in range(0, len(rows[y]), 4) for _ in range(3))
                     for y in range(h)]


def crop(img, box):
    """(x, y, w, h) in source pixels, clamped to the image. An empty box raises."""
    x, y, w, h = box
    iw, ih, _, _ = img
    x0, y0 = max(0, min(x, iw - 1)), max(0, min(y, ih - 1))
    w0, h0 = max(0, min(w, iw - x0)), max(0, min(h, ih - y0))
    if w0 <= 0 or h0 <= 0:
        raise ValueError(f"crop {box} is empty for image {iw}x{ih}")
    return w0, h0, img[2], [r[x0 * img[2]:(x0 + w0) * img[2]] for r in img[3][y0:y0 + h0]]


def zoom(img, n):
    """Nearest-neighbour upscale by an integer factor; n=1 returns the same image."""
    if n == 1:
        return img
    w, h, bpp, rows = img
    out = []
    for r in rows:
        out += [b"".join(r[x * bpp:(x + 1) * bpp] * n for x in range(w))] * n
    return w * n, h * n, bpp, out


def compose_side(left, right, gap=2):
    """Left and right images joined on one canvas, gap separator px, both to the taller height."""
    a, b = rgb(left), rgb(right)
    h = max(a[1], b[1])
    rows = []
    for y in range(h):
        ra = a[3][y] if y < a[1] else bytes(a[0] * 3)
        rb = b[3][y] if y < b[1] else bytes(b[0] * 3)
        rows.append(ra + bytes([28]) * gap * 3 + rb)
    return a[0] + gap + b[0], h, 3, rows


# --------------------------------------------------------------------------- inputs / layout

class Cell(object):
    """One grid cell: an optional left image, an optional right image (a pair), and its labels."""

    __slots__ = ("left", "right", "lines")

    def __init__(self, left, right, lines):
        self.left = left
        self.right = right
        self.lines = list(lines)

    @property
    def img(self):
        return compose_side(self.left, self.right) if self.right is not None else self.left


def split_spec(spec):
    """`PATH[:LABEL]` -> (path, label). Splits on the last colon, so `C:/...` drive letters survive."""
    drive, rest = os.path.splitdrive(spec)
    i = rest.rfind(":")
    if i > 0:
        return drive + rest[:i], rest[i + 1:]
    return spec, ""


def resolve(spec, project, tmpdir, idx):
    """-> (label, img). A .ggs is rendered by build/ggs_render.py into tmpdir, never the emulator."""
    path, label = split_spec(spec)
    if not path:
        raise ValueError(f"empty input: {spec!r}")
    label = label or pathlib.Path(path).name
    if path.lower().endswith(".ggs"):
        png = pathlib.Path(tmpdir) / f"cell_{idx}.png"
        script = pathlib.Path(__file__).resolve().parent / "ggs_render.py"
        proc = subprocess.run([sys.executable, str(script), str(pathlib.Path(path).resolve()), str(png)],
                              capture_output=True, text=True, cwd=str(project))
        if proc.returncode != 0 or not png.exists():
            raise RuntimeError(f"ggs_render.py failed on {path}: {(proc.stderr or proc.stdout).strip()}")
        return label, read_png(png)
    return label, read_png(path)


def prepare(cells, box=None, zoom_n=1):
    """Apply --crop and --zoom to every cell (both sides of a pair)."""
    out = []
    for c in cells:
        left = zoom(rgb(crop(c.left, box)) if box else rgb(c.left), zoom_n)
        right = None
        if c.right is not None:
            right = zoom(rgb(crop(c.right, box)) if box else rgb(c.right), zoom_n)
        out.append(Cell(left, right, c.lines))
    return out


def auto_cols(n):
    return max(1, int(math.ceil(math.sqrt(n))))


def layout(cells, cols, pad=2, gap=2, label_scale=2, title=None, title_scale=2):
    """(W, H, rows, rects, top). rects[i] = {'img': (x, y, w, h), 'label': (x, y, w, h)}."""
    if not cells:
        raise ValueError("no cells")
    cols = max(1, min(cols, len(cells)))
    label_w = max(draw_text(t[:MAX_LABEL], scale=label_scale)[0] for c in cells for t in c.lines)
    cell_w = max(max(c.img[0] for c in cells) + 2 * pad, label_w + 2 * pad)
    title_h = draw_text(title[:MAX_LABEL], scale=title_scale)[1] + 2 * pad if title else 0
    top = gap + title_h

    rows, rects = [], []
    y = top
    for start in range(0, len(cells), cols):
        chunk = cells[start:start + cols]
        img_h = max(c.img[1] for c in chunk)
        label_h = max(label_strip(c.lines, cell_w - 2 * pad, scale=label_scale)[0] for c in chunk)
        cell_h = 2 * pad + img_h + 1 + label_h
        rows.append((chunk, img_h, label_h, cell_h))
        for j, c in enumerate(chunk):
            x = gap + j * cell_w
            iy = y + pad + (img_h - c.img[1]) // 2
            rects.append({"img": (x + pad, iy, c.img[0], c.img[1]),
                          "label": (x + pad, y + pad + img_h + 1, cell_w - 2 * pad, label_h)})
        y += cell_h + gap
    W = cols * cell_w + (cols + 1) * gap
    H = y - gap
    return W, H, rows, rects, top


def draw(cells, out, title=None, cols=None, label_scale=2, bg=(24, 24, 28),
         label_bg=(16, 16, 20), title_text=(255, 255, 255), pad=2, gap=2):
    """Lay out, blit and write the sheet. Returns (path, W, H, n_cells, cols_used)."""
    cols_used = max(1, min(cols or auto_cols(len(cells)), len(cells)))
    W, H, rows, rects, top = layout(cells, cols_used, pad=pad, gap=gap,
                                    label_scale=label_scale, title=title)
    canvas = [bytearray(bytes(bg) * W) for _ in range(H)]
    if title:
        tw, th, trows = draw_text(title[:MAX_LABEL], scale=2, color=title_text, bg=bg)
        _blit(canvas, (W - tw) // 2, pad, trows)
    for rect, c in zip(rects, cells):
        img = c.img
        x, y, w, h = rect["img"]
        for i, r in enumerate(img[3]):
            canvas[y + i][x * 3:(x + w) * 3] = r
        lx, ly, lw, lh = rect["label"]
        _, lrows = label_strip(c.lines, lw, scale=label_scale, bg=label_bg)
        _blit(canvas, lx, ly, lrows)
    write_png(out, W, H, canvas)
    return out, W, H, len(cells), cols_used


# --------------------------------------------------------------------------- selftest

def _selftest():
    """Prove the codec, the font, the layout and the output are real, not stubbed."""
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))
        ok = bool(ok and cond)

    def png(path, w, h, rows, filters=None):
        if filters is None:
            write_png(path, w, h, rows)
        else:
            encode_filters(path, w, h, rows, filters)
        return read_png(path)

    with tempfile.TemporaryDirectory() as td:
        def grey_png(path, w, h, rows):
            """A real colour-type-0 PNG: one sample per pixel, bpp 1."""
            raw = b"".join(b"\0" + r for r in rows)
            pathlib.Path(path).write_bytes(
                PNG_MAGIC + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
                + _chunk(b"IDAT", zlib.compress(raw)) + _chunk(b"IEND", b""))
            return read_png(path)

        # 1. a grey 8-bit PNG
        g = grey_png(os.path.join(td, "grey.png"), 3, 2, [bytes([10, 20, 30]), bytes([40, 50, 60])])
        check("grey 8-bit decodes", g[:2] == (3, 2) and g[2] == 3
              and g[3][0] == bytes([10, 10, 10, 20, 20, 20, 30, 30, 30]), str(g[:3]))

        # 2. one file carrying all five filter types as zlib writes them
        src = [bytes([r * 40, (r * 17) % 256, (r * 91) % 256]) * 4 for r in range(5)]
        src = [bytearray(r) for r in src]
        src[0][0:3] = bytes([200, 30, 30])
        src[2][6:9] = bytes([30, 200, 30])
        src[4][9:12] = bytes([30, 30, 200])
        src = [bytes(r) for r in src]
        got = png(os.path.join(td, "filters.png"), 4, 5, src, [0, 1, 2, 3, 4])
        check("filters 0,1,2,3,4 round trip", got[3] == src)

        # 3. a 2x2 pattern for the zoom/crop assertions: (0,0) red (1,0) green / (0,1) blue (1,1) white
        a = (255, 0, 0), (0, 255, 0)
        b = (0, 0, 255), (255, 255, 255)
        png(os.path.join(td, "a.png"), 2, 2, [bytes(sum(a, ())), bytes(sum(b, ()))])
        png(os.path.join(td, "b.png"), 2, 1, [bytes([1, 2, 3, 4, 5, 6])])
        png(os.path.join(td, "c.png"), 3, 2, [bytes([7, 7, 7, 8, 8, 8, 9, 9, 9]) for _ in range(2)])

        # 4. palette PNG (8-bit, filter 0)
        pal_png = os.path.join(td, "pal.png")
        raw = b"\0\0\1\1" + b"\0\0\1\1"
        pathlib.Path(pal_png).write_bytes(
            PNG_MAGIC + _chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 3, 0, 0, 0))
            + _chunk(b"PLTE", bytes([255, 0, 0, 0, 0, 255]))
            + _chunk(b"IDAT", zlib.compress(raw)) + _chunk(b"IEND", b""))
        p = read_png(pal_png)
        check("palette PNG decodes", p[:2] == (2, 2) and p[3][0] == bytes([255, 0, 0, 0, 0, 255]),
              str(p[3][0]))

        # 5. the three synthetic inputs -> 3 cells, auto columns = ceil(sqrt(3)) = 2
        la, ia = resolve(os.path.join(td, "a.png") + ":AAAA", os.getcwd(), td, 0)
        lb, ib = resolve(os.path.join(td, "b.png") + ":BBBB", os.getcwd(), td, 1)
        lc, ic = resolve(os.path.join(td, "c.png") + ":CCCC", os.getcwd(), td, 2)
        cells = [Cell(rgb(ia), None, [la]), Cell(rgb(ib), None, [lb]), Cell(rgb(ic), None, [lc])]
        check("auto columns = ceil(sqrt(n))", auto_cols(3) == 2 and auto_cols(4) == 2 and auto_cols(9) == 3)
        # 2x the inputs so the sheet check can see N x N blocks
        cells = prepare(cells, zoom_n=2)
        W, H, rows, rects, top = layout(cells, 2, label_scale=2, title="SELFTEST")
        check("grid has 2 rows / 3 cells", len(rects) == 3 and len(rows) == 2 and len(rows[1][0]) == 1)

        # 6. zoom is exactly N x N blocks
        z = zoom(rgb(ia), 2)
        check("zoom() is exactly N x N blocks", z[0] == 4 and z[1] == 4
              and z[3][0] == bytes([255, 0, 0]) * 2 + bytes([0, 255, 0]) * 2
              and z[3][2] == bytes([0, 0, 255]) * 2 + bytes([255, 255, 255]) * 2, f"{z[0]}x{z[1]}")

        # 7. crop respects offsets: (1,1,1,1) of a.png is the blue pixel
        cr = crop(rgb(ia), (0, 1, 1, 1))
        check("crop respects offsets", cr[0] == 1 and cr[1] == 1 and cr[3][0] == bytes([0, 0, 255]), str(cr[:2]))

        # 8. make a sheet, re-decode it, and check labels are actually drawn
        out1 = os.path.join(td, "sheet1.png")
        draw(cells, out1, title="SELFTEST", cols=2, label_scale=2)
        back = read_png(out1)
        check("sheet decodes back", back[0] == W and back[1] == H, f"{back[0]}x{back[1]} vs {W}x{H}")
        lit = 0
        for r in rects:
            lx, ly, lw, lh = r["label"]
            ink = 0
            for y in range(ly, ly + lh):
                for x in range(lx * 3, (lx + lw) * 3, 3):
                    if back[3][y][x:x + 3] != bytes([16, 16, 20]):
                        ink += 1
            lit += 1 if ink > 30 else 0
        check("labels rendered non-blank", lit == 3, f"{lit}/3")

        # 9. the first cell really is the 2x2 pattern in 2x2 blocks
        lx, ly, lw, lh = rects[0]["img"]
        check("sheet image is zoomed 2x2 blocks", lw == 4 and lh == 4
              and back[3][ly][lx * 3:(lx + lw) * 3] == bytes([255, 0, 0]) * 2 + bytes([0, 255, 0]) * 2
              and back[3][ly + 2][lx * 3:(lx + lw) * 3] == bytes([0, 0, 255]) * 2 + bytes([255, 255, 255]) * 2)

        # 10. --crop 0,1,1,1 --zoom 3 gives that pixel as 3x3 blocks
        cut = prepare([Cell(rgb(ia), None, ["CUT"])], box=(0, 1, 1, 1), zoom_n=3)
        Wc, Hc, rowsc, rectsc, _ = layout(cut, 1, label_scale=2)
        out2 = os.path.join(td, "sheet2.png")
        draw(cut, out2, cols=1, label_scale=2)
        back2 = read_png(out2)
        lx, ly, lw, lh = rectsc[0]["img"]
        check("sheet crop+zoom matches crop(zoom)", lw == 3 and lh == 3
              and back2[3][ly][lx * 3:(lx + lw) * 3] == bytes([0, 0, 255]) * 3
              and back2[3][ly + 2][lx * 3:(lx + lw) * 3] == bytes([0, 0, 255]) * 3)

        # 11. deterministic bytes: same inputs twice, identical file
        out3 = os.path.join(td, "sheet3.png")
        draw(cells, out3, title="SELFTEST", cols=2, label_scale=2)
        check("deterministic bytes", open(out1, "rb").read() == open(out3, "rb").read())

        # 12. --pair puts two images side by side in one row, two label lines, a separator between
        pair_cells = [Cell(rgb(ia), rgb(ib), ["LEFT", "RIGHT"])]
        Wp, Hp, rowsp, rectsp, _ = layout(pair_cells, 1, label_scale=2)
        out4 = os.path.join(td, "pair.png")
        draw(pair_cells, out4, cols=1, label_scale=2)
        back4 = read_png(out4)
        lx, ly, lw, lh = rectsp[0]["img"]
        check("pair side by side with separator",
              lw == 2 + 2 + 2
              and back4[3][ly][(lx + 2) * 3:(lx + 3) * 3] == bytes([28, 28, 28])
              and back4[3][ly][(lx + 3) * 3:(lx + 4) * 3] == bytes([28, 28, 28])
              and back4[3][ly][lx * 3:(lx + 2) * 3] == bytes([255, 0, 0]) + bytes([0, 255, 0])
              and back4[3][ly][(lx + 4) * 3:(lx + 5) * 3] == bytes([1, 2, 3]))
        check("pair keeps two label lines", rectsp[0]["label"][3] > rects[0]["label"][3])

        # 13. input parsing: drive letter vs label, and missing input is reported, not skipped
        check("split_spec keeps a drive letter",
              split_spec("C:/AIProject/build/states_in/x.ggs:NAME") ==
              ("C:/AIProject/build/states_in/x.ggs", "NAME"))
        check("split_spec leaves a bare path alone",
              split_spec("build/states_in/s37_stress_A.ggs") ==
              ("build/states_in/s37_stress_A.ggs", ""))
        try:
            resolve(os.path.join(td, "missing.ggs"), os.getcwd(), td, 9)
            check("missing input raises", False)
        except (RuntimeError, ValueError, FileNotFoundError):
            check("missing input raises", True)

    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


# --------------------------------------------------------------------------- cli

def _crop_arg(s):
    try:
        vals = [int(v) for v in s.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError(f"--crop wants X,Y,W,H integers, got {s!r}")
    if len(vals) != 4:
        raise argparse.ArgumentTypeError(f"--crop wants 4 values, got {len(vals)}")
    return tuple(vals)


def _rgb_arg(s):
    try:
        vals = [int(v) for v in s.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError(f"--bg wants R,G,B, got {s!r}")
    if len(vals) != 3 or any(v < 0 or v > 255 for v in vals):
        raise argparse.ArgumentTypeError(f"--bg wants three 0-255 values, got {s!r}")
    return tuple(vals)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--sheet', metavar='OUT.png', help='output contact sheet')
    ap.add_argument('--title', default='', help='one-line title drawn across the top (not a tile)')
    ap.add_argument('--cols', type=int, help='columns (default ceil(sqrt(n)), or 2 with --pair)')
    ap.add_argument('--crop', type=_crop_arg, metavar='X,Y,W,H', help='crop every input to this box')
    ap.add_argument('--zoom', type=int, default=1, help='integer nearest-neighbour upscale')
    ap.add_argument('--pair', action='store_true', help='group inputs two-at-a-time: one JP-vs-EN row')
    ap.add_argument('--label-scale', type=int, default=2, help='5x7 font scale for labels (default 2)')
    ap.add_argument('--bg', type=_rgb_arg, default=(24, 24, 28), help='sheet background R,G,B')
    ap.add_argument('--selftest', action='store_true', help='run the built-in self test and exit')
    ap.add_argument('inputs', nargs='*', metavar='PATH[:LABEL]')
    a = ap.parse_args(argv)

    if a.selftest:
        return _selftest()
    if not a.sheet:
        ap.error('--sheet OUT.png is required (or --selftest)')
    if not a.inputs:
        ap.error('at least one PATH[:LABEL] input is required')
    if a.zoom < 1:
        ap.error('--zoom must be >= 1')
    if a.label_scale < 1:
        ap.error('--label-scale must be >= 1')

    project = pathlib.Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory(prefix='sheet_') as tmp:
        cells = []
        for i, spec in enumerate(a.inputs):
            label, img = resolve(spec, project, tmp, i)
            cells.append(Cell(img, None, [label]))
        if a.pair:
            grouped = []
            k = 0
            while k < len(cells):
                if k + 1 < len(cells):
                    l, r = cells[k], cells[k + 1]
                    grouped.append(Cell(l.left, r.left, [l.lines[0], r.lines[0]]))
                else:
                    grouped.append(cells[k])
                k += 2
            cells = grouped
        cols = a.cols or auto_cols(len(cells))
        prepared = prepare(cells, a.crop, a.zoom)
        out, W, H, n, used = draw(prepared, a.sheet, title=a.title, cols=cols,
                                  label_scale=a.label_scale, bg=a.bg)
    print(f"wrote {out} ({W}x{H}, {n} cell(s), {used} column(s))")
    for i, c in enumerate(prepared):
        print(f"  [{i}] {c.lines[0]}")
    return 0


if __name__ == '__main__':
    sys.exit(main())