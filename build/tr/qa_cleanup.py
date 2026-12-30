"""s58c QA cleanup: fix what corpus_qa still flags after CORPUS-REVIEW-1. Each fix is a rule with evidence.

Writes `tr/draft_manual_zzzzzzzzzzzzzzz_cleanup_s58.tsv`. It is the newest z-name, and `rec_assemble.sh` lists
it first in EXTRA. It covers every corpus row a rule changes, and each change is checked with
`review_fit.check` (budget, width, 3 lines, slots, numbers and [1B] against the row it replaces).

  python build/tr/qa_cleanup.py --check     # report only
  python build/tr/qa_cleanup.py             # write the draft

Rules:
  Z1  `{1A}` used as a mid-line space. The encoder drops `{1A}`, so "used{1A}@[10]" draws "usedApe"
      (13 rows). Fix: a real space.
  Z2  a slot glued to a word: "@[11]points", "MP@[11]", "Priest@M". Fix: insert a space.
      `@[1x]G` (an amount + G for gold, "100G") is kept as the RPG convention.
  Z3  whole-text templates, matched exactly:
      - "@[10] has charged at" (75 offsets, 体当たりしてきた) -> "@[10] rammed you!"
      - "@[10]'s @[12]stage hit" (75 offsets, ＠·12·段攻撃) -> "@[10] hits @[12] times"
      - and single-row repairs (see TEMPLATES).
  Z4  per-offset rewrites (OFFSETS).
"""
import argparse
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import review_fit as F          # noqa: E402

CORPUS = HERE / 'corpus.tsv'
DRAFT = HERE / 'draft_manual_zzzzzzzzzzzzzzz_cleanup_s58.tsv'

TEMPLATES = {
    # s59, the maintainer: the spell-learn line. JP ＠·11·の魔法をおぼえた = "(the hero) learned the spell @[11]";
    # @[11] is the spell name (SPELL-NAMES-1 substitutes the English name), so "@[11] learned magic" read as
    # if the spell did the learning. 74 offsets.
    '@[11] learned magic {1A}[1B]': 'Learned @[11]!{1A}[1B]',
    '@[10] has charged at[1B]': '@[10] rammed you![1B]',
    "@[10]'s @[12]stage hit": '@[10] hits @[12] times',
    'Dracin grass grows on the\\npoison swamp island to the\\nnorth. Hurry, @Mdo.':
        'Dracin grass grows on the\\npoison swamp island to the\\nnorth. Hurry, @M!',
    'This too is the work of the\\nevil Evil King Redda.': 'This too is the work of\\nEvil King Redda.',
    'GooPee\\nSooPeeZuzu\\nGooGoo': 'Snore...\\nZzz... snort!\\nSnooore!',
    # s59, the maintainer: drop every "-chan" from the name presets (8 x 15-byte table, 77 copies; entry 0 `Abe` is
    # written by build/name_list_patch.py). Short names also fit the 6-letter name entry and the 4-cell panel.
    'Waka-chan': 'Waka', 'Uri-chan': 'Uri', 'Oka-chan': 'Oka', 'Naga-chan': 'Naga',
    'San-chan': 'San', 'Yon-chan': 'Yon', 'Gon-chan': 'Gon',
}

# Z4  single-row rewrites, by offset (s58c). Each was read against its JP and passes review_fit with the JP:
#     spell descriptions that drew "1group70pts", 4-line pages, lines over 188 px, pages that paused on
#     "on the | wind". Not here: 0x52F816 (its "and" continues into the next record, as the JP's does) and
#     0x50A6A1 (its trailing blank lines are the JP's).
# s59 item-name table (hiragana, 0x1343EC..0x134B0E): meanings aligned with item_names_patch.NAMES
# (Cape = マント, Hide = 皮, Helm = 兜, Cop. = 銅, High Priest = 大神官); the maintainer 2026-12-13. Each fits its slot.
ITEM_FIX = {
    0x1343ec: 'Sturdy Cape',
    0x1343fd: 'Warrior Cape',
    0x13440c: 'Kyura Cape',
    0x134419: 'Falcon Cape',
    0x13442a: 'Fur Cape',
    0x134439: 'Travel Hat',
    0x134446: 'Hide Helm',
    0x134453: 'Iron Helm',
    0x134460: 'Raiga Mask',
    0x13447c: "Lord's Iron Mask",
    0x1345ca: 'Wisdom Helm',
    0x1345d7: 'Courage Helm',
    0x1345e6: 'High Priest Helm',
    0x13464c: 'Travel Clothes',
    0x13466a: 'Hide Armor',
    0x1346d3: 'High Priest Armor',
    0x1346e8: 'Wing Dress',
    0x134704: 'Mist Robe',
    0x13472f: 'Hide Shld',
    0x13473a: 'Cop. Shld',
    0x134745: 'Iron Shld',
    0x134750: 'Megaro Shld',
    0x134786: 'Justice Shld',
    0x1347a2: 'Venamas Shld',
    0x1347c0: 'High Priest Shld',
    0x1347de: 'Crescent Shld',
    0x1347ed: 'Full Moon Shld',
    0x134816: 'Dagger',
    0x134881: 'Cop. Sword',
    0x1348b3: 'Megaro Sword',
    0x1348ef: 'Peerless Swd',
    0x13490b: 'Flame Sword',
    0x13491a: 'Sun Sword',
    0x134929: 'Moonlight Shld',
    0x134938: 'High Priest Sword',
    0x13494b: 'High Priest Sword',
    0x1349b6: 'Hide Whip',
    0x134a04: 'Dream Staff',
    0x134a49: 'Lucky Orb',
    0x134a58: 'Super Vigor Moss',
    0x134a6b: 'Fur Cape',
    0x134a7a: 'Haze Cape',
    0x134a8b: 'Bane Cape',
    0x134a9a: 'High Priest Cape',
    0x134ac2: 'Fantasy Earrings',
    0x134ad7: 'Charm Earrings',
}

OFFSETS = {
0x770e26:"Ah, I am Daokan... I did try to\\nbreak the ice and make a\\nroad.\\n{1E}\\nBut the ice is very thick, my\\nhands freeze up, so I gave\\nup.\\n{1E}\\nJust east of the village,\\ndeep in the bay, there is ice\\nI thinned by breaking\\n{1E}\\nit. Oh my. No more is possible\\nnow. Unless I use Ice Bomb.\\n{1E}\\nBut I can't get one.",
0x131cf9:"<@[10]> MP @[11] [11] near\\nfoe: ~[12][15][10] pts. All far\\nfoes: ~[11][12][15] pts.\\n{1E}\\n@[12]Piercing Light spell",
0x131a7a:"<@[10]> MP @[11]\\nHits [11] group, ~[17][10] pts.\\n@[12]Thunder spell",
0x1324d3:"<@[10]> MP @[11]\\nHits [11] foe, ~[13][10][10] pts.\\n@[12]Fireball spell",
0x13250b:"<@[10]> MP @[11]\\nHits [11] foe, ~[13][16][10] pts.\\n@[12]Fireball spell",
0x132543:"<@[10]> MP @[11]\\nHits [11] foe, ~[14][10][10] pts.\\n@[12]Fireball spell",
0x134048:"@[14] Restores some MP",
0x282ffb:"Your fee, then.\\nReceived @[12] gold.",
0x7a0610:"A flute sound rang out.[1B]\\nSomehow @[10] and co.\\ncould not move.",
0x4b341e:"Oh, I see! Thank you.\\nHere's 500 gold.\\n@M takes 500 gold\\n{1E}\\nand gives @[10] to him.",
0x50aaa6:"Each country has a god\\nstatue that protects our\\nworld.\\n{1E}\\nIf one is stolen again, we'd\\nfail Lord @M. We'll all\\nkeep guarding them.",
0x52f5a7:"Safe return! Always keep\\nlove and trust, and help\\neach other as you travel.",
0x74b87b:"I saw the evil one take [11]\\nmen to the [13] row houses\\non Sealand's north coast.",
0x12ea7b:"The Karia seal, set in the\\nMonbit ring, shines green\\nwith earth's bounty.[1B]",
0x269e05:"But with no light now, I\\ncan't search for it again.\\nIs the light gone for good?",
0x3eed42:"Lord @M! Glad you're\\nwell, hahaha. I've heard of\\nyour deeds on the wind.",
0x41f2ed:"Please search the ruins.\\nIf you find medicine,\\nplease give it to me.",
0x7e985a:"Hee~ You crossed the sea?\\nAmazing! You're brave.\\nOur village has a hero too!",
0x2ac2f5:"You are the one who will be\\nthe savior. With your and\\nthe dragon's power, beat\\n{1E}\\nGheel!",
0x67ed52:"A girl as brave, strong,\\nand kind as you is rare,\\njust like the Monbit tribe.",
0x88f8c7:"The spider sorcerer in the\\ncave nearby tricked us.\\n{1E}\\nIt stole the guardian\\nstone statue.\\n{1E}\\nUnless we take it back and\\nlift the evil curse, this\\ncontinent stays ruined.",
0x3b4b76:"Oh, it's you!",
0x2f5b15:"@[10] used Psi[1B] Text\\nappeared on the tablet[1B]\\n{1E}\\nFrom the egg bathed in\\nlight, led by Yua's mark,\\nthe great dragon is born.\\n{1E}\\nRaising the dragon is\\nthe Great Priest's duty.\\nIt cries when hungry.\\n{1E}\\nGive it milk to calm it.\\nA Great Priest must\\nraise it with care.",
}

Z1 = re.compile(r'(?<!\\)([A-Za-z0-9.,!?\'")\]])\{1A\}(?=[A-Za-z@(]|\[1[0-9]\])')
WORDS = r'(?:Gold|gold|points|pts|more|Damage|damage|bolt|stage|times|HP|XP|EXP)\b'
Z2_AFTER = re.compile(r'(@\[1[0-7]\]|@[A-Z])(?=' + WORDS + ')')
Z2_BEFORE = re.compile(r'(?<=[a-z]|P)(?<!\\n)(@\[1[0-7]\]|@[A-Z])(?![a-z])')


# Z5  label text by (text, slot bytes), s59: a label row ships plain ASCII (no DTE, ascii_lane_gate), so its
#     text must fit the slot uncompressed. The 76 scene-bank copies of the battle command row 魔法 carried
#     "Magic" in 4 bytes; the proven copy at 0x0A45B1 (plain_label_patch) says "Mag".
SLOT_TEMPLATES = {('Magic', 4): 'Mag',
                  # 旅の少年 in the $C6xx status/name table (77 copies, 8 B). the maintainer chose "Wanderer" (s59);
                  # "Young Nomad"/"Young traveler" do not fit 8 bytes.
                  ('Traveler', 8): 'Wanderer'}


# Z6  item names capitalise every word (the maintainer, s59). The hiragana item-name table at 0x1343EC..0x134B0E is
#     label rows only (plain ASCII lane); "legend sword" -> "Legend Sword", "great priest shiel" -> "Great
#     Priest Shiel". Length never changes, so the slot still fits.
ITEM_TABLE = (0x1343EC, 0x134B0E)


def item_caps(text):
    return ' '.join(w[:1].upper() + w[1:] for w in text.split(' '))


def fix(en, off=None, budget=None):
    new = ITEM_FIX.get(off) or OFFSETS.get(off, TEMPLATES.get(en, SLOT_TEMPLATES.get((en, budget), en)))
    if off is not None and ITEM_TABLE[0] <= off <= ITEM_TABLE[1] and '\\' not in new and '{' not in new:
        new = item_caps(new)
    new = Z1.sub(r'\1 ', new)
    new = Z2_AFTER.sub(r'\1 ', new)
    new = Z2_BEFORE.sub(r' \1', new)
    return new


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    rows = [l.split('\t') for l in CORPUS.read_text(encoding='utf-8').splitlines()[1:] if l.strip()]
    old = {}                      # idempotent: corpus.tsv is snapshotted WITH this draft, so a row it already
    if DRAFT.exists():            # applied shows no change - keep it while the corpus still holds its text
        old = {l.split('\t')[0]: l.split('\t')[2] for l in DRAFT.read_text(encoding='utf-8').splitlines()[1:]}
    out, bad = [], []
    for off, budget, en in ((r[0], int(r[1]), r[2]) for r in rows if len(r) > 2):
        new = fix(en, int(off, 16), budget)
        if new == en:
            if old.get(off) == en:
                out.append((off, budget, en))
            continue
        b, e, _ = F.check(new, budget, en)
        if e:
            bad.append(f'{off}: ' + '; '.join(e) + f'  | {new[:70]}')
            continue
        out.append((off, budget, new))
    print(f'{len(out)} row(s) fixed, {len(bad)} refused')
    for x in bad[:30]:
        print('  REFUSED', x)
    if not a.check:
        DRAFT.write_text('offset\tsrc_bytes\ten\n' + ''.join(f'{o}\t{b}\t{t}\n' for o, b, t in out), encoding='utf-8')
        print(f'-> {DRAFT.relative_to(HERE.parents[1])}')


if __name__ == '__main__':
    main()
