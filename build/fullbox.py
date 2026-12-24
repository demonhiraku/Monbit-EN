"""Fully English box: patch messages BEFORE the box opens, then press talk.

Uses build/states_in/facingnpcnomenu.state (field, NPC in front, no box).  Applies
the same five-byte English-font code patch as build/live_nufont2.py, rewrites the
message bodies that are already resident in CDRAM, then presses buttons in-harness
so the box is drawn from scratch - every glyph then comes from our patch.

  python build/fullbox.py --all                 # rewrite every resident message
  python build/fullbox.py --msgs 0x00B926       # rewrite one (identify the NPC line)
"""
import argparse
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import png_measure as P
import cdpatch as C
from rzip import unwrap
from live_english2 import _to_template
from live_nufont2 import BRANCH, BRANCH_NEW, TAIL, TAIL_NEW, CALL, CALL_NEW, TAG, TAG_NEW, FONT

STATE = pathlib.Path('build/states_in/facingnpcnomenu.state')
def encode(lines):
    body = bytearray()
    for n, line in enumerate(lines):
        if n:
            body.append(0x0D)
        body += line.encode('ascii')
    return bytes(body)


def patch_message(blob, cd, off, lines, terminator=0x1B):
    """Rewrite the body in place as literal ASCII, DROPPING the original inline tags.

    A 0x1A tag costs two output cells (the tag glyph plus its parameter byte, which the
    dispatcher draws as an ordinary character) and each blank cell still advances the
    pen - Monbit's fetch never publishes a width for a tag, so $35B8 keeps the previous
    advance (3 px, a space) and a tag pair shows up as a 6-px hole ("WO<6px>RLD").
    The original Japanese tags are speaker/emotion markers with no English equivalent,
    so the English body simply leaves them out.  The body keeps its original length:
    what is not text is padded with 0x20 (never 0x00, which terminates a message).
    """
    data = blob[cd:cd + 65536]
    end = data.find(bytes([terminator]), off + 1)
    if end <= off:
        return -1
    body = bytes(data[off + 1:end])
    nlines = body.count(0x0D) + 0
    if len(lines) > nlines + 1:
        return -1
    out = bytearray()
    for i, line in enumerate(lines):
        if i:
            out.append(0x0D)
        out += line.encode('ascii')
    if len(out) > len(body):
        return -1
    out += b' ' * (len(body) - len(out))
    blob[cd + off + 1:cd + end] = out          # absolute slice: `end` is CDRAM-relative
    return len(body)


def build(offsets, lines, stage='font'):
    blob = bytearray(_to_template(unwrap(STATE.read_bytes())))
    cd = C.cdram(blob)
    import vwf_patch
    vwf_patch.patch_code(blob, stage)      # one home for the code patch set
    done = [(off, patch_message(blob, cd, off, list(lines))) for off in offsets]
    pathlib.Path('build/fullbox.raw').write_bytes(blob)
    return 'build/fullbox.raw', done


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--msgs', default='')
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--text', default='HELLO|THERE')
    ap.add_argument('--frames', type=int, default=50)
    ap.add_argument('--press', default='B:10')
    ap.add_argument('--art', type=int, default=1)
    ap.add_argument('--sysdir', default='build/vendor/sysdir',
                    help='dir holding syscard3.pce (build/vendor/carddir = spleen 8x16 card)')
    ap.add_argument('--font', default=str(FONT), help='glyph table for the matcher')
    ap.add_argument('--glyph-h', type=int, default=12)
    ap.add_argument('--stage', default='font', choices=['font', 'vwf'])
    a = ap.parse_args()

    if a.all:
        offsets = []
        for line in pathlib.Path('build/facing_msgs.tsv').read_text().splitlines()[1:]:
            if line.strip():
                offsets.append(int(line.split('\t')[0], 0))
    else:
        offsets = [int(x, 0) for x in a.msgs.split(',') if x.strip()]
    lines = a.text.split('|')

    st, done = build(offsets, lines, a.stage)
    for off, n in done:
        print(f'  {hex(off)} -> {"span " + str(n) + " B" if n > 0 else "SKIPPED"}')
    png = 'build/fullbox.png'
    subprocess.run([sys.executable, 'build/pceharness.py', '--state', st, '--frames',
                    str(a.frames), '--press', a.press, '--shot', png,
                    '--sysdir', a.sysdir], cwd='C:/AIProject', capture_output=True,
                   timeout=900)
    w, h, rows = P.read_png(png)
    print(f'screen {w}x{h}')
    if a.art:
        for y in range(170, 216):
            line = ''.join('#' if P.lum(rows, x, y) > 110 else '.' for x in range(0, min(w, 250)))
            print(f'{y:3d} {line}')
    f = pathlib.Path(a.font).read_bytes()
    gh = a.glyph_h
    hits = total = 0
    for word in lines:
        for ch in word.replace(' ', ''):
            total += 1
            g = [[(f[(ord(ch) - 0x20) * gh + r] >> (7 - c)) & 1 for c in range(8)] for r in range(gh)]
            best = 999
            for y0 in range(166, 216):
                for x0 in range(0, max(1, w - 8)):
                    d = sum(1 for r in range(gh) for c in range(8)
                            if g[r][c] != (1 if P.lum(rows, x0 + c, y0 + r) > 110 else 0))
                    best = min(best, d)
            if best <= 3:
                hits += 1
    print(f'letters matched: {hits}/{total} (glyph height {gh}, font {a.font})')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
