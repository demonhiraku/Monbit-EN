"""Scan Track 2 for sectors that look unused (all-zero / all-$FF data areas).

Purpose: find candidate sectors for a *new* code/font bank loaded at boot,
the way Tengai Makyou II added 4 x 64 KB banks out of unused disc sectors
(see build/vendor/_ref/tengai-makyou-2-pce-cd-main, "code-space strategy").

Reads the raw 2352-byte Track 2 image of the pristine dump. Sector 0 is the
first sector of the .bin; user data of data sectors starts at byte 24 (MODE1).
The 230-sector pregap (INDEX 01 = 00:03:05) is skipped when reporting "runs".

Usage: python build/scan_free.py [--min-sectors N] [--bin PATH]
"""
import argparse
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_BIN = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
SECTOR = 2352
DATA_OFF = 24
DATA_LEN = 2048
PREGAP = 230


def sector_kind(data):
    """all-zero, all-FF, or 'other' for the 2048-byte user data."""
    if not data.strip(b'\x00'):
        return 'zero'
    if not data.strip(b'\xff'):
        return 'ff'
    return 'other'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin', default=str(DEFAULT_BIN))
    ap.add_argument('--min-sectors', type=int, default=8)
    args = ap.parse_args()

    blob = pathlib.Path(args.bin).read_bytes()
    n = len(blob) // SECTOR
    print(f'{args.bin}: {len(blob)} B = {n} sectors of {SECTOR}')

    kinds = []
    for s in range(n):
        off = s * SECTOR + DATA_OFF
        kinds.append(sector_kind(blob[off:off + DATA_LEN]))

    counts = {k: kinds.count(k) for k in ('zero', 'ff', 'other')}
    print(f'sector data types: {counts}')

    # contiguous runs of zero/ff, from the pregap onwards
    runs = []
    s = PREGAP
    while s < n:
        if kinds[s] in ('zero', 'ff'):
            e = s
            while e + 1 < n and kinds[e + 1] == kinds[s]:
                e += 1
            runs.append((s, e, kinds[s]))
            s = e + 1
        else:
            s += 1
    runs.sort(key=lambda r: (r[1] - r[0] + 1), reverse=True)
    print(f'\nruns of >= {args.min_sectors} uniform sectors after the pregap:')
    shown = 0
    for a, b, k in runs:
        ln = b - a + 1
        if ln < args.min_sectors:
            break
        print(f'  sectors {a:6d}-{b:6d}  {ln:5d} sectors '
              f'({ln * DATA_LEN:9d} B)  LBA {a - PREGAP:6d}  {k}')
        shown += 1
    print(f'  ({shown} runs shown)')

    # where does real data end?
    last_other = max(i for i, k in enumerate(kinds) if k == 'other')
    print(f'\nlast sector with real data: {last_other} '
          f'(of {n}), {n - 1 - last_other} trailing sectors are uniform')
    print(f'total uniform sectors after pregap: '
          f'{sum(1 for k in kinds[PREGAP:] if k != "other")}')


if __name__ == '__main__':
    main()
