"""Live English test on a real mid-typewriter savestate.

State: build/states_in/boxjustopened.state  (text ptr $B960, char index 1, cursor (4,0))
Patches, all located by byte pattern (see build/cdpatch.py):
  * our 8x12 ASCII table at CDRAM $A600 (the $A4D9 cave, 2855 B of 0xFF)
  * the fetch replacement at CDRAM $A520, wired in by rewriting the `jsr $e060` at $78AA
  * the live message body at $B961 -> our text codes + 0x0D newlines + 0x1B end

Text code 0x21+i selects table slot i ('A'+i); 0x3B is the blank slot used as a space.

Usage: python build/live_english2.py [--frames 20,40,80,150] [--text "HELLO WORLD|MONBIT"]
"""
import argparse
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import png_measure as P
import cdpatch as C
from rzip import unwrap
from transplant import parse as _parse
from fontpatch_str import record, fetch_routine, NSLOTS

STATE = pathlib.Path('build/states_in/boxjustopened.state')
FONT_CALL = bytes.fromhex('a92485faa92685fba90185ff2060e0')   # at CDRAM $389E (CPU $789E)
FONT_CALL_JSR_OFF = 0x0C                                        # jsr $e060 inside that block
MSG_HEAD = bytes.fromhex('1a236c236c498eed91b02b0d')            # start of the live message body
TABLE, FETCH = 0xA600, 0xA520
SPACE = 0x3B


def encode(lines):
    out = bytearray()
    for n, line in enumerate(lines):
        if n:
            out.append(0x0D)
        for ch in line.upper():
            out.append(SPACE if ch == ' ' else 0x21 + ord(ch) - ord('A'))
    out.append(0x1B)
    return bytes(out)


def _to_template(raw):
    tpl = bytearray(pathlib.Path('build/state_auto.raw').read_bytes())
    t, s = _parse(bytes(tpl)), _parse(raw)
    for name, (toff, tsz) in t.items():
        if name in s and s[name][1] == tsz:
            soff = s[name][0]
            tpl[toff:toff + tsz] = raw[soff:soff + tsz]
    return bytes(tpl)


def build(lines):
    blob = bytearray(_to_template(unwrap(STATE.read_bytes())))
    cd = C.cdram(blob)
    tbl = bytearray()
    for i in range(NSLOTS):
        tbl += record(chr(ord('A') + i) if i < 26 else ' ')
    blob[cd + TABLE:cd + TABLE + len(tbl)] = tbl
    blob[cd + FETCH:cd + FETCH + len(fetch_routine())] = fetch_routine()
    C.patch(blob, FONT_CALL, bytes([0x20, FETCH & 0xFF, FETCH >> 8]), at_relative=FONT_CALL_JSR_OFF)
    body = encode(lines)
    C.patch(blob, MSG_HEAD, body)
    blob[cd + C.find(blob, body)[0] + len(body)] = 0x00      # terminate right after our body
    pathlib.Path('build/live.raw').write_bytes(blob)
    return 'build/live.raw', body


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--frames', default='20,40,80,150')
    ap.add_argument('--text', default='HELLO WORLD|MONBIT')
    a = ap.parse_args()
    lines = a.text.split('|')
    st, body = build(lines)
    print(f'body ({len(body)} B): {body.hex()}')
    for f in [int(x) for x in a.frames.split(',')]:
        png = f'build/live_{f}.png'
        r = subprocess.run([sys.executable, 'build/pceharness.py', '--state', st,
                            '--frames', str(f), '--shot', png],
                           cwd='C:/AIProject', capture_output=True, text=True, timeout=900)
        if not pathlib.Path(png).exists():
            print(f'frame {f}: FAILED {r.stdout[-300:]}'); continue
        w, h, rows = P.read_png(png)
        print(f'--- frame {f}')
        for y in range(172, 200):
            line = ''.join('#' if P.lum(rows, x, y) > 110 else '.' for x in range(28, 150))
            if line.strip('.'):
                print(f'{y:3d} {line}')


if __name__ == '__main__':
    main()
