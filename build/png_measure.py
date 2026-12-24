"""Decode a PNG written by pceharness.write_png (RGB8, filter 0) and measure
glyph ink widths in the framebuffer. Stdlib only.

Usage:
  python build/png_measure.py build/font.png --ascii x0,y0,x1,y1
  python build/png_measure.py build/font.png --cols x0,y0,x1,y1   (column ink profile)
"""
import argparse
import struct
import sys
import zlib
import pathlib


def read_png(path):
    d = pathlib.Path(path).read_bytes()
    assert d[:8] == b"\x89PNG\r\n\x1a\n", "not a png"
    pos, idat, w = 8, b"", None
    while pos < len(d):
        (ln,) = struct.unpack(">I", d[pos:pos + 4])
        tag = d[pos + 4:pos + 8]
        body = d[pos + 8:pos + 8 + ln]
        if tag == b"IHDR":
            w, h, depth, ctype, _, _, _ = struct.unpack(">IIBBBBB", body)
            assert depth == 8 and ctype == 2, f"unsupported png {depth}/{ctype}"
        elif tag == b"IDAT":
            idat += body
        elif tag == b"IEND":
            break
        pos += 12 + ln
    raw = zlib.decompress(idat)
    stride = w * 3
    rows = []
    for y in range(h):
        f = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        if f == 1:  # Sub
            for i in range(3, len(line)):
                line[i] = (line[i] + line[i - 3]) & 0xFF
        elif f == 2:  # Up
            prev = rows[-1]
            line = bytearray((line[i] + prev[i]) & 0xFF for i in range(len(line)))
        elif f == 3:  # Average
            prev = rows[-1]
            for i in range(len(line)):
                a = line[i - 3] if i >= 3 else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif f == 4:  # Paeth
            prev = rows[-1]
            for i in range(len(line)):
                a = line[i - 3] if i >= 3 else 0
                b = prev[i]
                c = prev[i - 3] if i >= 3 else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        rows.append(bytes(line))
    return w, h, rows


def lum(rows, x, y):
    r = rows[y]
    return (r[x * 3] * 299 + r[x * 3 + 1] * 587 + r[x * 3 + 2] * 114) // 1000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("png")
    ap.add_argument("--ascii", default=None, help="x0,y0,x1,y1")
    ap.add_argument("--cols", default=None, help="x0,y0,x1,y1 : print per-column ink counts")
    ap.add_argument("--rows", default=None, help="x0,y0,x1,y1 : print per-row ink counts")
    ap.add_argument("--thresh", type=int, default=110, help="ink = luminance above this (bright text)")
    ap.add_argument("--dark", action="store_true", help="ink = luminance BELOW thresh")
    ap.add_argument("--bin", type=int, default=1, help="ascii downsample factor")
    a = ap.parse_args()
    w, h, rows = read_png(a.png)
    print(f"{a.png}: {w}x{h}")

    def box(s):
        x0, y0, x1, y1 = (int(v) for v in s.split(","))
        return x0, y0, min(x1, w), min(y1, h)

    ink = (lambda L: L < a.thresh) if a.dark else (lambda L: L > a.thresh)

    if a.ascii:
        x0, y0, x1, y1 = box(a.ascii)
        for y in range(y0, y1):
            print(f"{y:3d} " + "".join(
                "#" if ink(lum(rows, x, y)) else "." for x in range(x0, x1)))
        print("    " + "".join(str(x // 10 % 10) for x in range(x0, x1)))
        print("    " + "".join(str(x % 10) for x in range(x0, x1)))
    if a.cols:
        x0, y0, x1, y1 = box(a.cols)
        prof = [sum(1 for y in range(y0, y1) if ink(lum(rows, x, y))) for x in range(x0, x1)]
        for x, c in zip(range(x0, x1), prof):
            print(f"x={x:3d} {c:2d} {'#' * c}")
    if a.rows:
        x0, y0, x1, y1 = box(a.rows)
        for y in range(y0, y1):
            c = sum(1 for x in range(x0, x1) if ink(lum(rows, x, y)))
            print(f"y={y:3d} {c:2d} {'#' * c}")


if __name__ == "__main__":
    sys.exit(main())
