"""Freeze the translatable corpus: real messages out of build/dialogue_full.tsv.

The 2,323-row corpus is a *best-effort* scan (`0x1E .. 0x1B` over the whole Track 2), so it also
catches binary data that happens to look like a message.  Reinserting English there would corrupt
the track, so a row is only kept when every test below passes:

1. `offset < 0xE10000` — every real text table lives below that (measured: the highest clean
   cluster is 0xE04620, the next clean "hit" is 0x13D1C69 inside compressed data).
2. The body decodes with **zero** undecoded bytes (`⟨`) and **zero** binary gaps (`·XX·` other
   than the legal runtime variables 0x10-0x19/0x1F) — i.e. every byte is a real text byte.
3. At least 4 kana/kanji characters.
4. It sits in a cluster of >= 2 messages (messages are packed: the gap between neighbours in a
   text table is < 4096 B), or it is a long tagged message (>= 16 B with a tag/、), which is what
   the isolated real messages look like; a 40 B clean run is real by itself.

Rows that fail are *not* translated: they are never displayed (they are not text), so leaving the
original bytes is correct.  Output: build/dialogue_sel.tsv with the corpus column layout.

Usage:
  python build/build_corpus.py [--src "Games/...Track 2.bin"] [--out build/dialogue_sel.tsv]
"""
import argparse
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import decode as D  # noqa: E402

T2 = 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
CEIL = 0xE10000
VAR_OK = set(list(range(0x10, 0x1A)) + [0x1F])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', default=T2)
    ap.add_argument('--tsv', default='build/dialogue_full.tsv')
    ap.add_argument('--out', default='build/dialogue_sel.tsv')
    ap.add_argument('--drop-out', default='build/dialogue_dropped.tsv')
    a = ap.parse_args()

    blob = pathlib.Path(a.src).read_bytes()
    dec = D.Decoder(blob)
    rows = [ln.split('\t') for ln in
            pathlib.Path(a.tsv).read_text(encoding='utf-8', errors='replace').splitlines()[1:]]

    info = []
    for r in rows:
        off, n = int(r[0], 16), int(r[1])
        txt = D.to_text(dec.decode_range(off + 1, off + 1 + n))
        gaps = [g for g in re.findall(r'·([0-9A-F]{2})·', txt) if int(g, 16) not in VAR_OK]
        kn = sum(1 for ch in txt if '\u3040' <= ch <= '\u30ff' or '\u4e00' <= ch <= '\u9fff')
        info.append(dict(off=off, n=n, txt=txt, und=txt.count('⟨'), gaps=len(gaps), kn=kn,
                         raw=r[4]))
    clean = sorted([i for i in info if i['und'] == 0 and i['gaps'] == 0 and i['kn'] >= 4],
                   key=lambda i: i['off'])

    size = {}
    if clean:
        cur = [clean[0]]
        cl = [cur]
        for x, y in zip(clean, clean[1:]):
            if y['off'] - x['off'] < 4096:
                cur.append(y)
            else:
                cur = [y]
                cl.append(cur)
        for c in cl:
            for i in c:
                size[i['off']] = len(c)

    keep, drop = [], []
    for i in clean:
        tagged = ('{1A}' in i['txt'] or '{1E}' in i['txt'] or '、' in i['txt'])
        ok = (i['off'] < CEIL and size[i['off']] >= 2) or \
             (i['off'] < CEIL and ((i['n'] >= 16 and tagged) or i['n'] >= 40))
        (keep if ok else drop).append(i)

    with open(a.out, 'w', encoding='utf-8', newline='\n') as f:
        f.write('offset\tsrc_bytes\tlines\tja\tja_clean\n')
        for i in keep:
            lines = i['txt'].count('\n') + 1
            f.write(f"0x{i['off']:06X}\t{i['n']}\t{lines}\t{i['txt']!r}\t"
                    f"{i['txt'].replace(chr(10), ' / ')}\n")
    with open(a.drop_out, 'w', encoding='utf-8', newline='\n') as f:
        f.write('offset\tsrc_bytes\tja\n')
        for i in drop:
            f.write(f"0x{i['off']:06X}\t{i['n']}\t{i['txt'].replace(chr(10), ' / ')}\n")

    print(f'corpus {len(info)} rows -> keep {len(keep)} ({sum(i["n"] for i in keep)} B), '
          f'drop {len(drop)} ({sum(i["n"] for i in drop)} B)')
    print(f'  -> {a.out} / {a.drop_out}')
    bad = [i for i in info if i['off'] not in {k['off'] for k in keep}]
    print(f'  line count histogram: '
          f'{[sum(1 for i in keep if i["txt"].count(chr(10)) + 1 == n) for n in (1, 2, 3, 4, 5)]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
