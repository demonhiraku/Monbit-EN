"""s61 DESC-NAME-1 (the user: "Full name alone"): item description rows open with the item's full English name.

JP draws `@[10]` (the menu name) then the kana reading in brackets. Ours drew the menu name and then the full
name ("Vigor Vigor Moss", tr/s61_desc/en_c3.png). Each row becomes: line 1 = full name, lines 2-3 = the
description, re-wrapped to the pipeline width. FULL maps offset -> (old name text to strip, full name); names
expand the menu abbreviation (item_names_patch.NAMES) and follow the JP item, canon names first (name_normalize).

  python build/tr/s61_desc/desc_names.py WORK.tsv OUT.tsv   (WORK = en_all_rec.tsv from before s61 DESC-NAME-1, e.g. git show ea53fcc:...)
"""
import re
import sys
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / 'build/tr'), str(ROOT / 'build')]
import review_fit as R    # noqa: E402
import page_fit as P      # noqa: E402

FULL = {
    '0X132D19': ('(Evolution Moss)', 'Evolution Moss'),
    '0X132D49': ('Lotus Seed', 'Lotus Seed'),
    '0X132D77': ('Magic Die', 'Magic Dice'),
    '0X132DAF': ("Father's Letter", "Father's Letter"),
    '0X132DE3': ('Dragon Egg', 'Dragon Egg'),
    '0X132E1A': ('(milk)', 'Milk'),
    '0X132E3D': ('Poison Herb', 'Doctor Grass'),
    '0X132E6F': ('Stone Statue', 'Stone Idol'),
    '0X132EAA': ('Pupu', 'Pupu'),
    '0X132ED8': ('Pupu Ring', 'Hoop Ring'),
    '0X132F0B': ('Vigor Moss', 'Vigor Moss'),
    '0X132F3F': ('Great Moss', 'Big Vigor Moss'),
    '0X132F75': ('Holy Fruit', 'Dora Fruit'),
    '0X132FA8': ('Numb Powder', 'Numb Powder'),
    '0X132FE0': ('Pacifier', 'Pacifier'),
    '0X133011': ('Vine Rope', 'Vine Rope'),
    '0X133046': ('Awakening Pollen', 'Awakening Pollen'),
    '0X133079': ('Scrap Paper', 'Scrap of Paper'),
    '0X1330A3': ('(secret medicine)', 'Ruin Medicine'),
    '0X1330CD': ('Escape Ring', 'Danda Ring'),
    '0X133108': ('Dragon Scale', 'Dragon Scale'),
    '0X133132': ('(dragon claw)', 'Dragon Claw'),
    '0X133159': ('(charm powder)', 'Lure Powder'),
    '0X133192': ('Mud Doll', 'Mud Figure'),
    '0X1331CE': ('Dragon Herb', 'Drashin Herb'),
    '0X133205': ('Magnetite', 'Magnet Stone'),
    '0X13322B': ('(Dragon Fang)', 'Dragon Fang'),
    '0X133384': ('(fitting)', 'Metal Bolt'),
    '0X1333A5': ('Dirty Stone', 'Dirty Rock'),
    '0X1333C4': ('Dirty Pot', 'Dirty Jar'),
    '0X1333E1': ('Royal Crest', 'Royal Seal'),
    '0X13340B': ('(warp orb)', 'Hoop Gem'),
    '0X13343E': ('(napalm ball)', 'Napple Bomb'),
    '0X133465': ('(gem)', 'Diamond'),
    '0X133482': ('Purple Pearl', 'Purple Pearl'),
    '0X1334BD': ('(magic berry)', 'Mahon Fruit'),
    '0X1334F7': ('(Sea Horn)', 'Sea Horn'),
    '0X133533': ('Ice Bomber', 'Ice Bomber'),
    '0X133568': ('', 'Gold Jar'),
    '0X133585': ('', 'Salaman Flute'),
    '0X1335B7': ('Truth Orb', 'Truth Orb'),
    '0X1335E8': ('Revival Sand', 'Revival Sand'),
    '0X133629': ('(Revival Statue)', 'Revival Idol'),
    '0X133666': ('Dirty Dress', 'Dirty Dress'),
    '0X133685': ('(Dirty Gem)', 'Dirty Gem'),
    '0X1336A7': ('Wood Doll', 'Wood Doll'),
    '0X1336E0': ('Ice Tent', 'Ice Tent'),
    '0X13371F': ('Genie Lamp', 'Holy Fire Lamp'),
    '0X133756': ('Fine Dress', 'Pretty Dress'),
    '0X133780': ('(dragon nut)', 'Dragon Nuts'),
    '0X1337A0': ('', 'Jail Key'),
    '0X1337C9': ('(angel arrow)', 'Angel Arrow'),
    '0X1337F6': ('(glass)', 'Glass'),
    '0X133818': ('', 'Broken Kettle'),
    '0X133836': ('(pick ticket)', 'Winning Ticket'),
    '0X133858': ('Sealed Pot', 'Trapped Jar'),
    '0X133891': ('(magnifier)', 'Magnifying Glass'),
    '0X1338C6': ('(Blast Shroom)', 'Burst Shroom'),
    '0X1338F8': ('(holy arrow)', 'Anti-Evil Arrowhead'),
    '0X133931': ('(Soft Rock)', 'Soft Powder'),
    '0X13395B': ('(Orola Mirror)', 'Aurora Mirror'),
    '0X133995': ('', 'Old Umbrella'),
    '0X1339B1': ('Holy Ore', 'Holy Ore'),
    '0X1339F4': ('(holy water)', 'Spirit Water'),
    '0X133A24': ('Crushed Pot', 'Crushed Pot'),
}
# description fixes the old name took with it (the text said the old, wrong name)
BODY = {   # reworded from the JP where the old text was cut short or garbled
    '0X132F0B': "Use on wounds to restore [12][15] HP. A medicinal moss.",   # "HP." was alone on line 3
    '0X132F3F': "Use on wounds to restore [17][10] HP. A medicinal moss.",
    '0X132F75': "Sacred fruit. Raises a dragon's nature and power.",
    '0X1335B7': "Mystic orb that reveals any true form.",
    '0X1339F4': "Spirit-filled water said to quench cursed flames.",
    '0X133046': "Pollen that wakes anyone, however deeply asleep.",
    '0X133159': "Its scent draws distant monsters near.",
    '0X133108': "Use in battle: Defense x [12].",
    '0X133132': "Use in battle: Speed x [12].",
    '0X13322B': "Use in battle: Attack x [12].",
    '0X133384': "Hook that moves the basket lift.",
    '0X1330A3': "A secret remedy handed down by the Monbit.",
    '0X13343E': "Bursts when thrown, dealing damage.",
    '0X1333C4': "A grimy, old-looking jar.",
    '0X133858': "Evil jar said to hold Rolook's people by a curse.",
    '0X1334BD': "Magic fruit that restores all MP. Carry only [11].",
    '0X1337C9': "Monsters it hits far off become confused.",
    '0X133931': "A potent ointment used to draw out thorns.",
    '0X133836': "Pick a chest at the races.",
    '0X1333E1': "Crest passed down in the Monbit royal line.",
    '0X132E1A': "Cow's milk. Also feeds a baby dragon.",
    '0X133780': "Stronger than Dora Fruit.",
    '0X1337F6': "A glass trinket made to look like a gem.",
}


def wrap(words, width_ok):
    lines, cur = [], ''
    for w in words:
        cand = (cur + ' ' + w).strip()
        if cur and not width_ok(cand):
            lines.append(cur)
            cur = w
        else:
            cur = cand
    if cur:
        lines.append(cur)
    return lines


def rebuild(off, text):
    old, full = FULL[off]
    flat = re.sub(r'\s+', ' ', text.replace('\\n', ' ')).strip()
    end = ''
    if flat.endswith('[1B]'):
        flat, end = flat[:-4].rstrip(), '[1B]'
    assert flat.startswith('@[10]'), (off, flat)
    rest = flat[5:].strip()
    assert rest.startswith(old), (off, old, rest[:40])
    body = BODY.get(off, rest[len(old):].strip())
    ok = lambda s: P.RW.width(s) <= P.RW.WRAP    # noqa: E731
    lines = [full] + wrap(body.split(), ok)
    return '\\n'.join(lines) + end


def main(work, out):
    rows = {}
    for ln in open(work, encoding='utf-8'):
        f = ln.rstrip('\n').split('\t')
        if len(f) >= 3 and f[0].upper() in FULL:
            rows[f[0].upper()] = (int(f[1]), f[2])
    bad, res = [], []
    for off in FULL:
        n, t = rows[off]
        new = rebuild(off, t)
        _b, e, _ = R.check(new, n, orig=t)
        nl = new.count('\\n') + 1
        if nl > 3:
            e.append(f'{nl} lines')
        e = [x for x in e if not x.startswith("slots changed ['@[10]'] -> []")]   # the point of the change
        if e:
            bad.append((off, e, new))
        res.append((off, n, new, _b))
    for o, e, t in bad:
        print('BAD', o, e, t)
    print(f'{len(res)} rows, {len(bad)} bad')
    if not bad:
        pathlib.Path(out).write_text('offset\tsrc_bytes\ten\n' + ''.join(f'{o}\t{n}\t{t}\n' for o, n, t, _ in res),
                                     encoding='utf-8', newline='\n')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:3]))
