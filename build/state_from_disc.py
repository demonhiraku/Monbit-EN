"""Re-place disc-side message bodies into a savestate's CDRAM, exactly as the game would load them.

Why this exists: a savestate was captured after the game had already copied the scene's script
block from Track 2 into CDRAM (`disc 0x22BFA4 -> CDRAM 0xB756`, delta 0x22084E, cross-checked on
14 messages of the block).  Loading a state therefore hides disc edits.  This tool closes that
gap without any address arithmetic: for every message the scene already holds, it finds the
original body **by content** in CDRAM and substitutes the body now present **on the patched
disc image** for the same slot.  The result is byte-for-byte what a fresh scene load from the
patched disc puts in CDRAM.

Usage:
  python build/state_from_disc.py --state build/vwf_facing.raw \
      --disc build/t2_proof.bin --src-orig "Games/...Track 2.bin" --out build/vwf_disc.raw
"""
import argparse
import pathlib
import struct
import sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))

TSV = 'build/dialogue_sel.tsv'


def var_region(blob, name):
    pos = 0
    while pos < len(blob) - 6:
        ln = blob[pos]
        nm = blob[pos + 1:pos + 1 + ln]
        if 1 <= ln <= 64 and all(32 <= c < 127 for c in nm):
            sz = struct.unpack('<I', blob[pos + 1 + ln:pos + 5 + ln])[0]
            if sz and pos + 5 + ln + sz <= len(blob):
                if nm.decode() == name:
                    return pos + 5 + ln, sz
                pos += 5 + ln + sz
                continue
        pos += 1
    raise SystemExit(f'var {name} not found')


def main():
    ap = argparse.ArgumentParser()
    # No default: the old one (`build/vwf_facing.raw`) was never in the tree, so the documented command
    # could not run as written (TASKS, 2026-11-30). Fail loudly and list what actually exists instead.
    ap.add_argument('--state', default=None,
                    help='mednafen var-stream capture (e.g. build/ab_facingnpcnomenu_disc.raw)')
    ap.add_argument('--disc', default='build/t2_en_disc.bin',
                    help='assembled Track-2 image (t2_proof.bin is long gone; the live image is t2_en_disc.bin)')
    ap.add_argument('--src-orig', default='Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin')
    ap.add_argument('--tsv', default=TSV)
    ap.add_argument('--out', default='build/vwf_disc.raw')
    ap.add_argument('--var', default='CDRAM')
    a = ap.parse_args()

    if not a.state:
        cands = sorted(p.name for p in pathlib.Path('build').glob('*.raw')
                       if b'CDRAM' in p.read_bytes()[:4096] or p.stat().st_size > 10000)
        print('ERROR: --state is required (no usable default exists).')
        print(f'  var-streams in build/ with a CDRAM region: {len(cands)}')
        for c in cands[:10]:
            print(f'    --state build/{c}')
        print('\n  A mednafen .ggs is NOT a var-stream: convert/capture first, or use ggs_state.py.')
        sys.exit(2)

    st = bytearray(pathlib.Path(a.state).read_bytes())
    orig = pathlib.Path(a.src_orig).read_bytes()
    disc = pathlib.Path(a.disc).read_bytes()
    off, size = var_region(st, a.var)
    cd = st[off:off + size]

    rows = [ln.split('\t') for ln in
            pathlib.Path(a.tsv).read_text(encoding='utf-8').splitlines()[1:]]
    n_hit = n_new = 0
    for r in rows:
        o, n = int(r[0], 16), int(r[1])
        old = orig[o + 1:o + 1 + n]
        new = disc[o + 1:o + 1 + n]
        if old == new:
            continue
        k = cd.find(old)
        if k < 0:
            continue
        n_hit += 1
        if n_hit == 1:
            print(f'  first hit: disc 0x{o:06X} -> CDRAM 0x{k:04X} '
                  f'(delta 0x{o - k:06X}), {n} B')
        cd = cd[:k] + new + cd[k + n:]
        n_new += 1
    print(f'{n_new} message bodies replaced in CDRAM ({a.var} @ 0x{off:X}, {size} B) '
          f'-> {a.out}')
    if n_new == 0:
        raise SystemExit('nothing replaced: is this the patched disc and the right state?')
    st = st[:off] + cd + st[off + size:]
    pathlib.Path(a.out).write_bytes(bytes(st))
    print(f'  wrote {pathlib.Path(a.out).stat().st_size} B')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
