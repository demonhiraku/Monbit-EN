"""Live English test: STOCK dshadoff IPS + five one-byte game patches.

The dispatcher ($74B6..$74D8) turns a text code into SJIS by adding a per-range
bias:  $F8 = code + bias,  $F9 = $82.  Three 1-byte edits make it emit ASCII:

    $74B9  bias  $7F -> $00   (biased value IS the code)
    $74D2  sta $f8 -> sta $f9 (ASCII lands in $F9, the byte EX_GETFNT reads)
    $74D7  sta $f9 -> sta $f8

plus

    $789F  $24 -> $26         (glyph buffer $2624 -> $2626: dshadoff's 8x12 font
                               starts at +0, the stock 12x12 font at +2)
    $78A7  $01 -> $03         ($FF = 3 selects the 8x12 ASCII set)

Text is then literal ASCII: 0x41='A', 0x20=space, 0x61='a'.  No encoding layer,
no glyph table, no cave, no custom System Card.  Japanese katakana codes now feed
$F9 >= $A0 and are rejected by EX_GETFNT (blank), so every message in this path
must be translated - see AGENTS.md.

Usage: python build/live_nufont2.py [--text "HELLO WORLD|MONBIT"] [--frames 120]
"""
import argparse
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import png_measure as P
import cdpatch as C
from rzip import unwrap
from live_english2 import _to_template, STATE

BRANCH = bytes.fromhex('a97f85fea98285ff800a')          # hiragana range handler
BRANCH_NEW = bytes.fromhex('a90085fea98285ff800a')
TAIL = bytes.fromhex('a5fe1865f885f86265ff85f9')        # shared bias/add tail
TAIL_NEW = bytes.fromhex('a5fe1865f885f96265ff85f8')
CALL = bytes.fromhex('a92485faa92685fba90185ff2060e0')  # EX_GETFNT call block
CALL_NEW = bytes.fromhex('a92685faa92685fba90385ff2060e0')
TAG = bytes.fromhex('814081498148815b81758176')          # 0x1A-0x1F glyph table at $750C
TAG_NEW = bytes.fromhex('204020492048205b20752076')      # $F9 = space -> tags draw nothing

# text codes 0x73-0x7F take a second bias (`cmp #$73 / bcc` at $74A6).  $CD+0x73 wraps to 0x40,
# so s t u v w x y z drew as @ A B C D E F G until this byte was zeroed as well.
KATA_LOW = bytes.fromhex('85f8a9cd85fea98285ff8016')
KATA_LOW_NEW = bytes.fromhex('85f8a90085fea98285ff8016')

SYSDIR = 'build/vendor/sysdir'          # stock dshadoff IPS output, untouched
FONT = pathlib.Path('tools/font/font8x12.bin')
HEAD = bytes.fromhex('1a236c236c498eed91b02b0d')        # live message body start


def encode(lines):
    out = bytearray()
    for n, line in enumerate(lines):
        if n:
            out.append(0x0D)
        out += line.encode('ascii')
    out.append(0x1B)
    return bytes(out)


def build(lines):
    blob = bytearray(_to_template(unwrap(STATE.read_bytes())))
    cd = C.cdram(blob)
    C.patch(blob, BRANCH, BRANCH_NEW)
    C.patch(blob, TAIL, TAIL_NEW)
    C.patch(blob, CALL, CALL_NEW)
    C.patch(blob, TAG, TAG_NEW)
    body = encode(lines)
    C.patch(blob, HEAD, body)
    blob[cd + C.find(blob, body)[0] + len(body)] = 0x00
    pathlib.Path('build/nufont.raw').write_bytes(blob)
    return 'build/nufont.raw', body


def ascii_art(png, y0=165, y1=215, x0=20, x1=200):
    w, h, rows = P.read_png(png)
    out = []
    for y in range(y0, min(y1, h)):
        line = ''.join('#' if P.lum(rows, x, y) > 110 else '.' for x in range(x0, min(x1, w)))
        if line.strip('.'):
            out.append(f'{y:3d} {line}')
    return w, h, out


def match(png, text):
    w, h, rows = P.read_png(png)
    f = FONT.read_bytes()
    res = []
    for ch in text:
        if ch == ' ':
            continue
        g = [[(f[(ord(ch) - 0x20) * 12 + r] >> (7 - c)) & 1 for c in range(8)] for r in range(12)]
        best = (999, None)
        for y0 in range(168, 212):
            for x0 in range(16, min(232, max(17, w - 8))):
                d = sum(1 for r in range(12) for c in range(8)
                        if g[r][c] != (1 if P.lum(rows, x0 + c, y0 + r) > 110 else 0))
                if d < best[0]:
                    best = (d, (x0, y0))
        res.append((ch, best[0], best[1]))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--text', default='HELLO WORLD|MONBIT')
    ap.add_argument('--frames', type=int, default=120)
    ap.add_argument('--sysdir', default=SYSDIR)
    a = ap.parse_args()
    lines = a.text.split('|')
    st, body = build(lines)
    print(f'body ({len(body)} B): {body.hex()}')
    png = f'build/nufont_{a.frames}.png'
    r = subprocess.run([sys.executable, 'build/pceharness.py', '--state', st,
                        '--frames', str(a.frames), '--shot', png, '--sysdir', a.sysdir],
                       cwd='C:/AIProject', capture_output=True, text=True, timeout=900)
    if not pathlib.Path(png).exists():
        print('FAIL: no screenshot'); print(r.stdout[-600:]); return 1
    w, h, art = ascii_art(png)
    print(f'screen {w}x{h}')
    for l in art:
        print(l)
    res = match(png, lines[-1])
    ok = sum(1 for _, d, _ in res if d <= 3)
    for ch, d, pos in res:
        print(f'  {ch}: hamming {d:3d} at {pos}')
    print(f'{ok}/{len(res)} letters matched (tolerance 3)')
    return 0 if ok == len(res) else 1


if __name__ == '__main__':
    raise SystemExit(main())
