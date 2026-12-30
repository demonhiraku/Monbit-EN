"""s64 SHOP-DESC-1: the shop description copies (Look panel) match the DESC-NAME-1 item-menu rows.

JP: the same item description exists twice on the disc - the UI table row 0x132D19.. (item menu, written
`＠·10·（reading）\n<body>`) and a per-shop/scene copy whose first line spells the name out:
`name（reading）\n<body>`. 84 shop rows over 10 items carry the same JP body as their UI row (79 exact,
plus 5 Napple rows whose JP says 「敵に投げつけると…」 "throw at a foe" - a longer JP variant).
EN: the shop copies kept an older translation (Energy Moss / Great Energy Moss / Numbing Powder /
Napple Bullet / Burst Mushroom, older bodies). Each copy takes the canon UI row's text; the 5 `敵に`
rows keep their "Throw at foe" body and only take the canon name.

  python build/tr/s64_shopdesc/shop_descs.py WORK.tsv OUT.tsv
"""
import collections
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / 'build/tr'), str(ROOT / 'build')]
import review_fit as R    # noqa: E402
import rec_work as W      # noqa: E402
import linear_view as L   # noqa: E402

JP = 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
NL = '\\n'
CUT = 220


def jp_of(raw, off):
    # loader's linear view: one copy (0X4FF49A) sits at a sector wall and continues in the next user area
    b = L.linear(raw, off, CUT)
    z = b.find(b'\x00')
    return W.tolerant_decode(b[:z if z >= 0 else CUT])


def norm(s):
    return re.sub(r'\s+', '', s)


def main(work, out):
    raw = (ROOT / JP).read_bytes()
    rows = {}
    for ln in open(work, encoding='utf-8'):
        f = ln.rstrip('\n').split('\t')
        if len(f) >= 3 and f[0].upper() != 'OFFSET':
            rows[f[0].upper()] = (int(f[1]), f[2])
    canon = [ln.split('\t')[0].upper()
             for ln in open(ROOT / 'build/tr/s61_desc/desc_names.tsv', encoding='utf-8').read().splitlines()[1:]]
    jp = {o: jp_of(raw, int(o, 16)) for o in rows}
    body = {}
    for o, j in jp.items():
        if not j or NL not in j:
            continue
        body[o] = (norm(j.split(NL, 1)[1]), j.split(NL, 1)[0])

    want = {}
    for co in canon:
        if co not in body:
            continue
        cb, cj = body[co]
        cm = re.match(r'＠·10·（(.*)）', cj)
        if not cm:
            continue
        cname = rows[co][1].split(NL, 1)[0]
        for o in rows:
            if o == co or o not in body:
                continue
            b, l1 = body[o]
            if b == cb:
                want[o] = (co, rows[co][1])                       # same JP body -> canon text
            elif b.endswith(cb) and l1.endswith('（' + cm.group(1) + '）') and '投げつける' in b:
                old = rows[o][1]
                new = cname + NL + old.split(NL, 1)[1]            # JP variant: canon name, own body
                want.setdefault(o, (co + ' (variant)', new))

    bad, res = [], []
    for off, (src, new) in sorted(want.items()):
        n, old = rows[off]
        j = jp[off]
        b, e, w = R.check(new, n, orig=old, jp=j)
        if e:
            bad.append((off, src, e, new))
        res.append((off, n, new, old, src, b))
    for t in bad:
        print('BAD', t)
    byitem = collections.Counter((src, new.split(NL)[0], old.split(NL)[0]) for _o, _n, new, old, src, _b in res)
    for k, v in sorted(byitem.items()):
        print(f'{v:>3}  {k[0]:>18}  {k[2]!r}  ->  {k[1]!r}')
    print(f'{len(res)} shop rows over {len(set(s for _, _, _, _, s, _ in res))} canon rows, {len(bad)} bad')
    if not bad:
        pathlib.Path(out).write_text('offset\tsrc_bytes\ten\n' + ''.join(f'{o}\t{n}\t{t}\n' for o, n, t, _o, _s, _b in res),
                                     encoding='utf-8', newline='\n')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:3]))
