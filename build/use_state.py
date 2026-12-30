"""One command: a savestate from build/states_in -> a state the harness can load.

The states in `build/states_in/` are the *clean* captures (mid-typewriter boxes, menus, shop/inn
scenes). They are RetroArch `#RZIP` blobs (or already-unwrapped `.state.raw`), **418,976 bytes**; the
harness core wants **418,951** and `retro_unserialize` hard-rejects anything else, so every one of them
needs one conversion before `pceharness --state` will take it.

    python build/use_state.py boxjustopened            # -> build/boxjustopened.raw  (+ prints the next cmd)
    python build/use_state.py monbit_talk --disc       # same, but also drops the disc's message bodies in

Resolution order for <name>: .state, .state.raw, .state.auto, .raw
The transplant template `build/state_auto.raw` is gitignored; it is regenerated automatically (a 3-frame
run writes a valid 418,951-byte layout) if it is missing.
"""
import argparse
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).parent
ROOT = HERE.parent
STATES = ROOT / 'build/states_in'
TEMPLATE = ROOT / 'build/state_auto.raw'


def resolve(name):
    for suffix in ('.state', '.state.raw', '.state.auto', '.raw'):
        p = STATES / (name + suffix)
        if p.exists():
            return p
    p = pathlib.Path(name)
    if p.exists():
        return p
    raise SystemExit(f'no state called {name!r} in {STATES} '
                     f'(have: {", ".join(sorted(q.name for q in STATES.glob("*.state*"))[:8])} …)')


def ensure_template():
    if TEMPLATE.exists():
        return
    print('template build/state_auto.raw missing (gitignored) — regenerating with a 3-frame run')
    subprocess.run([sys.executable, str(HERE / 'pceharness.py'),
                    '--content', 'build/monbit_rec.cue',
                    '--sysdir', 'build/vendor/stocksys',
                    '--frames', '3', '--save-state', 'build/state_auto.raw'],
                   cwd=str(ROOT), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not TEMPLATE.exists():
        raise SystemExit('could not regenerate build/state_auto.raw')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name')
    ap.add_argument('--out', default=None, help='output path (default build/<name>.raw)')
    ap.add_argument('--disc', default=None,
                    help='also run state_from_disc with this image (needs --src-orig)')
    ap.add_argument('--src-orig', default='Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin')
    a = ap.parse_args()

    src = resolve(a.name)
    raw = src
    if src.read_bytes()[:5] == b'#RZIP':
        subprocess.run([sys.executable, str(HERE / 'rzip.py'), str(src)], cwd=str(ROOT), check=True)
        cand = pathlib.Path(str(src) + '.raw')
        if not cand.exists():
            cand = src.with_suffix('.raw')
        if not cand.exists():
            raise SystemExit(f'rzip did not produce a .raw next to {src}')
        raw = cand
        print(f'unwrapped -> {raw}')

    ensure_template()
    out = pathlib.Path(a.out) if a.out else (ROOT / 'build' / (src.name.split('.')[0] + '.raw'))
    subprocess.run([sys.executable, str(HERE / 'transplant.py'), str(raw), '-o', str(out)],
                   cwd=str(ROOT), check=True)

    if a.disc:
        out2 = out.with_name(out.stem + '_msg.raw')
        subprocess.run([sys.executable, str(HERE / 'state_from_disc.py'), '--state', str(out),
                        '--disc', a.disc, '--src-orig', a.src_orig, '--out', str(out2)],
                       cwd=str(ROOT), check=True)
        out = out2

    print(f'\nready: {out.relative_to(ROOT) if str(out).startswith(str(ROOT)) else out}')
    print('next:')
    print(f'  python build/disc_only_state.py --state {out} --out build/{out.stem}_disc.raw')
    print(f'  python build/pceharness.py --state build/{out.stem}_disc.raw --content build/monbit_rec.cue '
          f'--sysdir build/vendor/stocksys --frames 700 --press A:60 --shot build/shots/{out.stem}.png')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
