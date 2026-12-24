"""NAME-BANNER-1 gate: does a name-entry state carry the English banner, drawn the JP way?

Checks one save against tr/jp_banner_ref.json (the JP oracle, captured s46):

  1. BAT row 4 cols 8-10 and 22-23 are the JP fold/ribbon tiles ($198 $199 $19A | $1A5 $1A6)
  2. BAT row 4 col 21 is tile $100 (the one new tile - the JP shares $19F with col 15, so without
     this the 11th column repeats slice 5)
  3. BAT rows 3 and 5 are byte-identical to the JP (the ribbon must not be touched)
  4. the five must-match tile patterns equal the JP's
  5. every text tile ($19B-$1A4, $100) is p0==p2, p1=$FF, p3=$00 -> index 2 or 7 only
  6. the strip is not blank (the s46 blank-name class)

  python build/banner_gate.py --state build/states_in/jp_nameentry_ready.state --expect jp
  python build/banner_gate.py --state <en name screen>.ggs --expect en

--expect jp exists so the gate can be proved to FAIL on an English screen and PASS on the oracle.
Exit 0 = every check passed, 1 = a check failed, 2 = the state could not be read.
"""
import argparse
import ast
import json
import pathlib
import struct
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ggs_render  # noqa: E402

REF = HERE / 'tr' / 'jp_banner_ref.json'
TEXT_TILES = [0x19B + i for i in range(10)] + [0x100]
ROW4_COLS = list(range(8, 24))          # cols 8..23 inclusive


def ref():
    d = json.loads(REF.read_text(encoding='utf-8'))
    rows = ast.literal_eval(d['bat_rows']) if isinstance(d['bat_rows'], str) else d['bat_rows']
    must = ast.literal_eval(d['must_match_tiles']) if isinstance(d['must_match_tiles'], str) else d['must_match_tiles']
    return {int(k): [int(x, 16) for x in v] for k, v in rows.items()}, \
           {int(k, 16): bytes.fromhex(''.join(v)) if isinstance(v, list) else v for k, v in must.items()}


def bat_rows(path):
    vram, _pal, regs, _ri = ggs_render.load(path)
    w = struct.unpack('<32768H', bytes(vram))
    width = {0: 32, 1: 64, 2: 128, 3: 128}[((regs[9] if regs else 0x40) >> 4) & 3]
    return w, width, bytes(vram)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--state', required=True)
    ap.add_argument('--expect', choices=('jp', 'en'), default='en')
    a = ap.parse_args()
    jp_rows, jp_tiles = ref()
    w, width, vram = bat_rows(a.state)

    def cell(r, c):
        return w[r * width + c] & 0x7FF

    def tile(t):
        return vram[t * 32:t * 32 + 32]

    fails, notes = [], []

    def check(cond, msg):
        notes.append(('PASS ' if cond else 'FAIL ') + msg)
        if not cond:
            fails.append(msg)

    # 1/2/3: the row-4 map
    for c in (8, 9, 10, 22, 23):
        check(cell(4, c) == jp_rows[4][c - 8], f'row4 col{c} == JP ${jp_rows[4][c - 8]:03X} (got ${cell(4, c):03X})')
    want21 = 0x19F if a.expect == 'jp' else 0x100
    check(cell(4, 21) == want21, f'row4 col21 == ${want21:03X} (got ${cell(4, 21):03X})')
    for r in (3, 5):
        got = [cell(r, c) for c in ROW4_COLS]
        check(got == jp_rows[r], f'row{r} cols 8-23 == JP word for word')

    # 4: fold art
    for t, want in jp_tiles.items():
        check(tile(t) == want, f'tile ${t:03X} pattern == JP')

    # 5: index rule on the text tiles ($100 only exists on the English screen)
    tiles = TEXT_TILES if a.expect == 'en' else [0x19B + i for i in range(10)]
    for t in tiles:
        p = tile(t)
        if len(p) < 32:
            check(False, f'tile ${t:03X} pattern missing')
            continue
        p0, p1, p2, p3 = p[0:16:2], p[1:16:2], p[16:32:2], p[17:32:2]
        check(p0 == p2 and p1 == b'\xff' * 8 and p3 == bytes(8),
              f'tile ${t:03X} is index 2/7 only (p0==p2, p1=$FF, p3=0)')

    # 6: not blank
    ink = sum(bin(b).count('1') for t in tiles for b in tile(t)[0:16:2])
    check(ink > 40, f'banner strip has ink ({ink} px set, > 40)')

    print(f'{pathlib.Path(a.state).name}: expect {a.expect}')
    for n in notes:
        print('  ' + n)
    print('PASS' if not fails else f'FAIL ({len(fails)} check(s))')
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
