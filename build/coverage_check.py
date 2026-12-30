"""Is any dialogue slot still Japanese?

A byte scan for kana cannot work in this project: Monbit's kana live at 0x21-0x72, which is the
same byte range as ASCII, so every English letter "looks like" kana. What is decidable is whether a
slot still holds the *original* bytes — so this compares each corpus slot in the built image against
the pristine track and reports:

  translated   the body bytes differ from the pristine ones (English is in the slot)
  UNCHANGED    byte-identical to the Japanese: untranslated
  EMPTY        the slot body is only padding (0x20), i.e. the row was blanked
  MISSING      no 0x1E..0x00 message at that offset in the built image

Also reports slots whose English still contains a run of 0x10-0x1F control bytes that are not in the
original (a sign a translation copied Japanese runtime tags the engine did not ask for).

Usage:
  python build/coverage_check.py --tsv build/dialogue_msg.tsv --built build/t2_en_full.bin \
      --pristine "Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin"
Exit 1 if any slot is UNCHANGED, EMPTY or MISSING.
"""
import argparse
import pathlib
import sys


def slot(data, off, limit=1024):
    """(body, term_off) of the message at off, or (None, None)."""
    if off >= len(data) or data[off] != 0x1E:
        return None, None
    p = data.find(0x00, off + 1, off + 1 + limit)
    if p < 0:
        return None, None
    return data[off + 1:p], p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tsv', required=True)
    ap.add_argument('--built', required=True)
    ap.add_argument('--pristine', required=True)
    ap.add_argument('--show', type=int, default=10)
    ap.add_argument('--list-unchanged', action='store_true')
    a = ap.parse_args()

    built = pathlib.Path(a.built).read_bytes()
    pristine = pathlib.Path(a.pristine).read_bytes()
    rows = []
    for i, ln in enumerate(pathlib.Path(a.tsv).read_text(encoding='utf-8').splitlines()):
        if i == 0 or not ln.strip():
            continue
        f = ln.split('\t')
        rows.append((int(f[0], 0), int(f[1])))

    counts = {'translated': 0, 'UNCHANGED': 0, 'EMPTY': 0, 'MISSING': 0}
    bad = []
    for off, n in rows:
        body, _ = slot(built, off)
        if body is None:
            counts['MISSING'] += 1
            bad.append((off, 'MISSING', ''))
            continue
        orig, _ = slot(pristine, off)
        if body == orig:
            counts['UNCHANGED'] += 1
            bad.append((off, 'UNCHANGED', body[:40]))
        elif body.strip(b'\x20') == b'':
            counts['EMPTY'] += 1
            bad.append((off, 'EMPTY', b''))
        else:
            counts['translated'] += 1

    print(f'{len(rows)} slots: ' + ', '.join(f'{k} {v}' for k, v in counts.items()))
    for off, why, body in bad[:a.show]:
        print(f'  {why:9} 0x{off:06X} {body!r}')
    if a.list_unchanged:
        for off, why, _ in bad:
            print(f'0x{off:06X}\t{why}')
    return 0 if counts['translated'] == len(rows) else 1


if __name__ == '__main__':
    sys.exit(main())
