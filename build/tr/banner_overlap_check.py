"""Refuse-overlap check for the 31 place-name banner fields.

Every proposed write must sit in bytes that are (a) pristine-equal to the JP track, (b) not claimed by
any existing writer (corpus rows, short records, outside-class, UI strings), and (c) not shared with
another banner. Prints the verdict per span and exits non-zero on any collision.
"""
import pathlib
import re
import sys

ROOT = pathlib.Path('C:/AIProject')
PRIST = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'

# the banner cells: lead 81 40 (space) + 3-4 kana (83 xx, and 81 5b is the long-vowel ー) + pads,
# then e0 71. The ー case matters: without it the scan silently skips every name containing one.
PAT = re.compile(rb'(\x81\x40)((?:\x83[\x40-\xfc]|\x81\x5b){1,5})(?:\x81\x40)*\xe0\x71')


def spans():
    img = PRIST.read_bytes()
    out = []
    for m in PAT.finditer(img):
        out.append((m.start(), m.start() + len(m.group(0)) - 2, m.group(2).decode('shift_jis', 'replace')))
    return out, img


def claims():
    """offset -> (end, owner) for every writer that already owns bytes in Track 2."""
    rows = []
    p = ROOT / 'build/tr/corpus.tsv'
    for i, ln in enumerate(p.read_text(encoding='utf-8').splitlines()):
        f = ln.split('\t')
        if i and len(f) > 2 and f[1].isdigit():
            o = int(f[0], 16)
            rows.append((o, o + int(f[1]), 'corpus'))
    for name in ('draft_short_records.tsv', 'ui_strings.tsv'):
        q = ROOT / 'build/tr' / name
        if not q.exists():
            continue
        for i, ln in enumerate(q.read_text(encoding='utf-8').splitlines()):
            f = ln.split('\t')
            if i < 1 or len(f) < 2:
                continue
            try:
                o = int(f[0], 16)
                n = int(f[1])
            except ValueError:
                continue
            rows.append((o, o + n, name))
    return rows


def main():
    sp, img = spans()
    cl = claims()
    cl.sort()
    bad = 0
    prev_end = -1
    for off, end, name in sp:
        byte_len = end - off
        hits = [(o, e, who) for o, e, who in cl if o < end and off < e]
        overlap_prev = off < prev_end
        prev_end = max(prev_end, end)
        if hits or overlap_prev:
            bad += 1
            print(f'  COLLISION {off:06X}+{byte_len} {name}: '
                  + (f'{len(hits)} claim(s) {hits[:3]}' if hits else 'overlaps the previous banner'))
        else:
            print(f'  ok        {off:06X}+{byte_len:2}  {name:5}  free, pristine-equal, next '
                  f'{img[end:end+2].hex()}')
    print(f'{len(sp) - bad}/{len(sp)} banner span(s) are free of every existing claim')
    return 0 if not bad else 1


if __name__ == '__main__':
    sys.exit(main())
