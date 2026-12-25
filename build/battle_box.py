#!/usr/bin/env python3
"""battle_box - which script rows are drawn in the battle box, and a check that they fit it (BATTLE-WIDTH-1, s84).

The battle box is 20 cells = 160 px wide; the field box takes 188 px. Measured in the maintainer's battle save: a 159 px
line holds, a 167 px one breaks inside its last word ("strikes fir/st"). The original agrees: battle messages
never pass 13 characters (13 x 12 = 156 px), field text goes to 17.

The battle messages are stored once per battle overlay, 74 times over the disc, plus one set of boss speeches.
Names count: an actor slot `@[1x]` is priced at the widest enemy name (91 px, "Mega Demunga"); a six-letter
party name takes 48 at most. Slots that hold a number are priced at five digits (rewrap_corpus.width).

    python build/battle_box.py [--gate] [--corpus build/tr/corpus.tsv]
"""
import argparse
import csv
import functools
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'build'), str(ROOT / 'build/tr')]

PX = 160
LINES = 3
# one copy of everything: magic, boss speeches, Psi, the battle messages
SEED = ((0x130400, 0x130800), (0x135400, 0x138000), (0x150400, 0x150800), (0x15A0FD, 0x15AA50))
ANCHOR = 0x15A171                       # "@[12] damage to @[11]": its unit stands once in every battle block
BEFORE, AFTER = 0x1B0, 0xB50            # a block around its anchor, with room for the sector headers inside it


@functools.lru_cache(maxsize=None)
def rows():
    """Offsets (pristine) of every row drawn in the battle box."""
    at = {}
    with open(ROOT / 'build/tr/rewrite/instances.tsv', encoding='utf-8', newline='') as fh:
        for r in csv.DictReader(fh, delimiter='\t', quoting=csv.QUOTE_NONE):
            if r['pristine_offset'] and r['class'] != 'enemy-name':
                at[int(r['pristine_offset'], 16)] = r['unit_id']
    seed = {u for o, u in at.items() if any(a <= o < b for a, b in SEED)}
    blocks = [o for o, u in at.items() if u == at[ANCHOR]]
    if len(blocks) < 70:
        raise SystemExit(f'FATAL: only {len(blocks)} battle blocks found')
    return frozenset(o for o, u in at.items()
                     if u in seed or any(b - BEFORE <= o <= b + AFTER for b in blocks))


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--gate', action='store_true')
    ap.add_argument('--corpus', default=str(ROOT / 'build/tr/corpus.tsv'))
    a = ap.parse_args()
    import rewrap_corpus as W
    import reloc_text as T
    want, seen, bad = rows(), 0, []
    gone = [(r['src_offset'], r['src_offset'] + r['slot_bytes']) for r in T.load_manifest(T.DEFAULT_MANIFEST)]
    for ln in open(a.corpus, encoding='utf-8'):
        f = ln.rstrip('\n').split('\t')
        if len(f) < 3 or not f[0].lower().startswith('0x') or int(f[0], 16) not in want \
                or any(s <= int(f[0], 16) < e for s, e in gone):
            continue
        seen += 1
        for page in f[2].split('{1E}'):
            lines = re.split(r'\\n|\[1B\]', page)
            wide = [(W.width(x), x) for x in lines if W.width(x) > PX]
            bad += [f'{f[0]}: {w} px: {x!r}' for w, x in wide]
    # a moved message is drawn from its card-RAM copy, not from the corpus row at its old place
    import box_budget as BB
    moved = 0
    for row in T.load_manifest(T.DEFAULT_MANIFEST):
        if row['src_offset'] not in want:
            continue
        moved += 1
        text = BB.canonical_from_hex(row['data'].hex())      # expands the pairs itself
        for x in re.split(r'\n|\{1E\}|\[1B\]', text):
            if W.width(x) > PX:
                bad.append(f"moved {row['src_offset']:#x}: {W.width(x)} px: {x!r}")
    for x in bad[:20]:
        print('  FAIL', x)
    ok = not bad and seen > 5000
    print(f'{"PASS" if ok else "FAIL"} battle_box: {seen} rows + {moved} moved messages drawn in the battle box, {len(bad)} line(s) over {PX} px')
    return 0 if ok or not a.gate else 1


if __name__ == '__main__':
    sys.exit(main())
