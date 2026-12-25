"""Does any VISIBLE frame of the name-entry fade show the Japanese banner? (NAME-FADE-1 check)

Reads a folder of savestates taken every few frames through the fade (gg_scenarios/probe_fade_dense.json),
or any list of .ggs/.state files, and for each one reports:
  * lit      - the brightest BG colour in palette 0, or 0 while CR has the background off (nothing visible)
  * painted  - our painter has run: BAT row 4 col 21 ($0115) points at tile $100 (the JP has $019F there)
  * banner   - the banner row 4 cols 8-23 as BAT words
FAIL (exit 1) if any state is lit while not painted: the player can see the kana. Also prints the first lit
frame and the first painted frame, which is the margin the hook has.

  python build/tr/fade_paint_check.py build/scratch/gg_runs/fade_dense
  python build/tr/fade_paint_check.py a.ggs b.ggs ...

Card RAM and CD-RAM are inside each state, so the result describes the code that was running when the state
was saved - not the disc on disk. A state saved on an older disc shows the OLD hook.
"""
import pathlib
import re
import struct
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import ggs_render  # noqa: E402

PAINTED_COL21 = 0x0100
JP_COL21 = 0x019F


def brightness(pal):
    words = struct.unpack('<512H', bytes(pal)) if len(pal) == 1024 else list(pal)
    # palette 0 (BG) entries 1-15: G bits 6-8, R 3-5, B 0-2
    return max(((v >> 6) & 7) + ((v >> 3) & 7) + (v & 7) for v in words[1:16])


def check(path):
    vram, pal, regs, _ri = ggs_render.load(str(path))
    w = struct.unpack('<32768H', bytes(vram))
    width = {0: 32, 1: 64, 2: 128, 3: 128}[(regs[9] >> 4) & 3]
    row = [w[4 * width + c] & 0x0FFF for c in range(8, 24)]
    col21 = w[4 * width + 21] & 0x0FFF
    bg_on = bool(regs[5] & 0x80)              # CR bit 7: background enabled
    return (brightness(pal) if bg_on else 0), col21, row


def frame_no(p):
    m = re.search(r'(\d+)', p.stem)
    return int(m.group(1)) if m else -1


def main(argv):
    files = []
    for a in argv:
        p = pathlib.Path(a)
        files += sorted(list(p.glob('*.ggs')) + list(p.glob('*.state'))) if p.is_dir() else [p]
    files.sort(key=frame_no)
    if not files:
        print('no states given')
        return 2
    bad, first_lit, first_painted = [], None, None
    for p in files:
        lit, col21, row = check(p)
        if row[0] != 0x198:                     # not the name-entry screen (yet)
            print(f'--  {p.name:16s} not the name screen (row4 col8 = {row[0]:03X})')
            continue
        painted = col21 == PAINTED_COL21
        if lit and first_lit is None:
            first_lit = p.name
        if painted and first_painted is None:
            first_painted = p.name
        tag = 'OK ' if (painted or not lit) else 'KANA'
        if tag == 'KANA':
            bad.append(p.name)
        note = 'JP col21' if col21 == JP_COL21 else ('painted' if painted else f'col21={col21:03X}')
        print(f'{tag} {p.name:16s} lit={lit:2d} {note:10s} row4: ' + ' '.join(f'{x:03X}' for x in row))
    print(f'first lit state: {first_lit}; first painted state: {first_painted}')
    if bad:
        print(f'FAIL: {len(bad)} lit state(s) still show the JP banner: {", ".join(bad[:8])}')
        return 1
    print('PASS: no lit state shows the JP banner')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
