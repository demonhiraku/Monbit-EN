"""Find every LZSS-compressed enemy record (79 B, name at +$41) on the pristine track.

The battle loader decompresses one record from a stream with the game's LZSS (`build/lzss.py`); the
record's 14-byte name field is Shift-JIS, which our 1-byte text engine cannot draw (BUG-5 part 2).
This scans every offset of Track 2 for a stream whose first 79 output bytes carry a SJIS name field:
>= 2 full-width characters, then NUL padding to +$4E.

  python build/tr/enemy_records.py          -> build/tr/enemy_records.tsv  (offset, used, name)
"""
import multiprocessing as mp
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'build'))
sys.path.insert(0, str(ROOT / 'build/tr'))
import lzss                              # noqa: E402

REC, NAME = 0x4F, 0x41
OUT = ROOT / 'build/tr/enemy_records.tsv'


def sjis_name(f):
    s = f.split(b'\0')[0]
    if len(s) < 4 or len(s) % 2 or any(f[len(s):]):
        return None
    try:
        t = s.decode('shift_jis')
    except UnicodeDecodeError:
        return None
    return t if len(t) * 2 == len(s) else None


def scan(args):
    lo, hi = args
    from menu_labels_patch import deframe
    import page_font as PF
    d = bytes(deframe(PF.JP_TRACK))
    hits = []
    for o in range(lo, min(hi, len(d) - 200)):
        try:
            out, used = lzss.decompress(d, REC, o)
        except IndexError:
            continue
        t = sjis_name(out[NAME:REC])
        if t:
            hits.append((o, used, t, out.hex()))
    return hits


def main():
    from menu_labels_patch import deframe
    import page_font as PF
    n = len(deframe(PF.JP_TRACK))
    step = 1 << 18
    with mp.Pool() as p:
        res = [h for part in p.imap(scan, [(i, i + step) for i in range(0, n, step)]) for h in part]
    OUT.write_text('ud\tused\tname\trecord_hex\n' + ''.join(
        f'{o:#x}\t{u}\t{t}\t{h}\n' for o, u, t, h in res), encoding='utf-8')
    print(f'{len(res)} record(s) -> {OUT.relative_to(ROOT)}')
    for o, u, t, _ in res:
        print(f'  {o:#x}  {u:3} B  {t}')


if __name__ == '__main__':
    main()
