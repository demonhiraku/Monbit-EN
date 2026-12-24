"""Inventory EVERY decodable text region in Track 02 and check it against the known spans.

This is the "are we grasping at straws?" measurement. It does not guess slots: it walks the image with
the game's own token model (markerless_enumerate.text_run — SJIS pairs, 1-byte kana/markup, nothing
else), takes maximal regions of text bytes, and asks of each one: is it inside a span the pipeline
already owns (corpus record / marker-less block or run / UI string / protected), or not?

A region that is NOT owned is either (a) a real string no walk can see — the thing that draws as junk,
or (b) data that merely looks like text. The point of printing them with their context is that (b) is
recognisable in bulk and (a) is not, so the list is short enough to read rather than sample.

  python coverage_inventory.py [--min-chars 6] [--show 40] [--dump out.tsv]
"""
import argparse
import csv
import pathlib
import sys

ROOT = pathlib.Path('C:/AIProject')
sys.path.insert(0, str(ROOT / 'build'))
import rec_work as W                    # noqa: E402
import protected                        # noqa: E402
from markerless_enumerate import text_run as pump_text   # noqa: E402

SECTOR, HEADER, DATA = 2352, 16, 2048
IMG = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'


def spans_from(path, key_n='src_bytes'):
    out = []
    p = ROOT / path
    if not p.exists():
        return out
    for r in csv.DictReader(open(p, encoding='utf-8'), delimiter='\t'):
        try:
            o = protected.parse(r['offset'])
        except (KeyError, ValueError):
            continue
        n = r.get(key_n) or r.get('slot_bytes') or '0'
        try:
            n = int(n)
        except ValueError:
            n = 0
        out.append((o, o + max(1, n) + 1, path.rsplit('/', 1)[-1]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--min-chars', type=int, default=6)
    ap.add_argument('--show', type=int, default=40)
    ap.add_argument('--dump')
    a = ap.parse_args()

    img = IMG.read_bytes()
    spans = []
    spans += spans_from('build/dialogue_msg_rec.tsv')
    spans += spans_from('build/tr/markerless_enum.tsv', 'slot_bytes')
    spans += spans_from('build/tr/ui_strings.tsv')
    spans += [(lo, hi, 'protected') for lo, hi, _w in protected.PROTECTED]
    # item-name tables: written at the DISC stage by item_names_patch.py, 156 copies x 3 regions.
    # Without them the inventory reports `かけら` x780 as a miss, which is exactly the kind of false
    # positive that makes a coverage number worthless.
    import item_names_patch as INP
    spans += [(lo, hi, 'item-names') for lo, hi in INP.copy_spans(img)]
    spans.sort()
    print(f'known spans: {len(spans):,}')

    def owner(o, e):
        import bisect
        i = bisect.bisect_right([s[0] for s in spans], e) - 1
        while i >= 0 and spans[i][0] > o - 65536:
            lo, hi, who = spans[i]
            if lo <= o and e <= hi:
                return who
            i -= 1
        return None

    regions, unowned = [], []
    total = len(img) // SECTOR
    for sec in range(total):
        base = sec * SECTOR + HEADER
        end = min(base + DATA, len(img))
        i = base
        while i < end:
            # a region starts where a text token starts and the previous byte is not text
            if i > base and pump_text(img[i - 1:i + 1], 1) and W.tolerant_decode(img[i - 1:i + 1]):
                i += 1
                continue
            j = i
            while j < end and pump_text(img[j:j + 2], 1) and img[j] != 0x00:
                step = 2 if 0x81 <= img[j] <= 0x9F and j + 1 < end and 0x40 <= img[j + 1] <= 0xFC else 1
                j += step
            if j - i >= a.min_chars:
                txt = W.tolerant_decode(img[i:j]) or ''
                if '?>' not in txt:
                    regions.append((i, j, txt))
            i = max(j, i + 1)

    for o, e, t in regions:
        who = owner(o, e)
        if who is None:
            unowned.append((o, e, t))
    print(f'text regions: {len(regions):,}   owned: {len(regions) - len(unowned):,}   '
          f'NOT owned: {len(unowned):,}')

    # bulk character: a real missed string repeats across banks (the disc duplicates per scene)
    seen = {}
    for o, e, t in unowned:
        seen.setdefault(t, []).append(o)
    rep = sorted(seen.items(), key=lambda kv: -len(kv[1]))
    print(f'distinct unowned texts: {len(seen):,};  repeated in >=3 places: '
          f'{sum(1 for _t, v in rep if len(v) >= 3):,}')
    for t, v in rep[:a.show]:
        print(f'  {len(v):3d}x 0x{v[0]:06X} {t[:60]!r}')

    if a.dump:
        p = pathlib.Path(a.dump)
        with p.open('w', encoding='utf-8', newline='\n') as f:
            f.write('offset\tend\tcopies\tja\n')
            for t, v in sorted(seen.items(), key=lambda kv: kv[1][0]):
                f.write(f'0x{v[0]:06X}\t{v[0] + len(t) * 2}\t{len(v)}\t{t}\n')
        print(f'-> {p}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
