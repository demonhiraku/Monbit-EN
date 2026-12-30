#!/usr/bin/env python3
"""TITLE-1 gate: the title screen must not change when the banner hook is enabled.

The s50 early hook painted the name-entry set onto the title and turned START/CONTINUE into
dashes. Every existing gate passed, because none of them looks at the title. This compares two
renders of the title taken at the same frame number by build/gg_scenarios/title_check.json.

    python build/title_gate.py REF.png RUN.png

Exit 0 when identical, 1 with a pixel count and bounding box when not, 2 on a usage/IO error.
"""
import sys, zlib, struct, pathlib


def read_png(path):
    """Minimal PNG reader: 8-bit RGB/RGBA, non-interlaced (what ggs_render writes)."""
    data = pathlib.Path(path).read_bytes()
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError(f'{path}: not a PNG')
    pos, idat = 8, b''
    w = h = 0
    bpp = 3
    while pos < len(data):
        ln, typ = struct.unpack_from('>I4s', data, pos)
        body = data[pos + 8:pos + 8 + ln]
        if typ == b'IHDR':
            w, h, depth, colour, _c, _f, interlace = struct.unpack('>IIBBBBB', body)
            if depth != 8 or colour not in (2, 6) or interlace:
                raise ValueError(f'{path}: unsupported PNG (depth {depth}, colour {colour})')
            bpp = 3 if colour == 2 else 4
        elif typ == b'IDAT':
            idat += body
        elif typ == b'IEND':
            break
        pos += 12 + ln
    if not w or not h:
        raise ValueError(f'{path}: no IHDR')
    raw = zlib.decompress(idat)
    stride = w * bpp
    out, prev = [], bytearray(stride)
    off = 0
    for _y in range(h):
        f = raw[off]
        line = bytearray(raw[off + 1:off + 1 + stride])
        off += 1 + stride
        for i in range(stride):                      # undo the per-scanline filter
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if f == 1:
                line[i] = (line[i] + a) & 0xFF
            elif f == 2:
                line[i] = (line[i] + b) & 0xFF
            elif f == 3:
                line[i] = (line[i] + ((a + b) >> 1)) & 0xFF
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        out.append(bytes(line))
        prev = line
    return w, h, bpp, out


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    try:
        w1, h1, b1, r1 = read_png(argv[1])
        w2, h2, b2, r2 = read_png(argv[2])
    except (OSError, ValueError) as e:
        print(f'FAIL {e}')
        return 2
    if (w1, h1) != (w2, h2):
        print(f'FAIL size {w1}x{h1} vs {w2}x{h2}')
        return 1
    if b1 != b2:
        print(f'FAIL channel count {b1} vs {b2}')
        return 1
    bad, x0, y0, x1, y1 = 0, w1, h1, -1, -1
    for y in range(h1):
        a, b = r1[y], r2[y]
        if a == b:
            continue
        for x in range(w1):
            pa = a[x * b1:x * b1 + 3]
            pb = b[x * b1:x * b1 + 3]
            if pa != pb:
                bad += 1
                x0, y0 = min(x0, x), min(y0, y)
                x1, y1 = max(x1, x), max(y1, y)
    if not bad:
        print(f'PASS title identical ({w1}x{h1}, {w1 * h1} px)')
        return 0
    print(f'FAIL title differs: {bad} px ({bad * 100.0 / (w1 * h1):.2f}%) '
          f'bbox x{x0}-{x1} y{y0}-{y1}')
    return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
