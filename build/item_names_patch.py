"""Translate the item / equipment name tables in place — ALL of them, in all 156 copies.

THREE TABLES, ONE REGION PER SCENE BANK (2026-11-28)
    JP SJIS, `00`-terminated, packed, no index and no fixed width. Per scene bank:

      consumables  0xAB791 .. 0xAB9F4   59 entries  光のつゆ草 .. ハレツキノコ
                   (s57d: the "13-byte junk record" was ハレツキノコ, 12 B + 00; then zeros, a 276-byte binary blob and an FF run)
      worn         0xABB24 .. 0xABC24   24 entries  破邪の矢じり .. 白いリボン (mantles/helmets/ribbons)
      equipment    0xABC24 .. 0xABFB8   94 entries  星の髪飾り .. かけら５   (armour/weapons/tools)

    = 176 names per copy, and there are **156 copies**, one per scene bank, at `0x12600`-byte
    stride. The consumables copy sits 1169 or 1171 bytes before the equipment one, so every region
    is found by ITS OWN first entry, never by arithmetic from another region. Same lesson as the
    marker-less messages: patching one copy leaves every other scene blank.

    Earlier passes had only the `0xABC1E` block and read its first 5 bytes as a "non-SJIS entry 0" —
    they are the tail of 白いリボン, i.e. the equipment table actually starts at 0xABC24. That is
    why the shop's first row (元気のコケ, 10 G) stayed blank after that pass: it is a consumables
    entry, a different table.

WHY IT DRAWS BLANK WITHOUT THIS
    The names reach work RAM `$38A5` verbatim and are drawn by `$7AC0` -> `$76FE`. Under our ASCII
    font every byte >= $80 draws nothing, and a raw SJIS pair is two such bytes, so the line is empty.

ENCODING — `--byte` (default)
    1 byte per character, space-padded to the JP entry's byte length so every following entry keeps
    its offset. Needs the drawer's narrow mode (`advance2` returns 1 for pure-ASCII strings in
    `$38A5..$38FF`), which is what lets a name use its full JP byte count.

    `--pair` writes (char, $82) pairs — the 2-bytes-per-glyph form that needs no renderer change but
    halves the budget (a 6-byte entry fits 3 characters), so most names overflow.

    python build/item_names_patch.py IMAGE.bin             # patch in place (asserts length)
    python build/item_names_patch.py IMAGE.bin --check     # report only, no write
    python build/item_names_patch.py IMAGE.bin --pair      # legacy pair encoding
"""

import argparse
import pathlib
import sys

# JP (shift_jis) -> English. Length must fit the JP entry's byte length; the rest is space padding.
NAMES = {
    # ---- consumables / quest items (region A) ----
    '光のつゆ草': 'Dewgrass',
    '進化のコケ': 'EvoMoss',
    'ハス舟の種': 'LotusSd',
    '蓮舟の種': 'LotusSd',          # one bank spells ハス舟の種 with kanji, 2 bytes shorter
    '魔法のダイス': 'Magic Dice',
    '父の手紙': 'Dad Note',
    'ドラゴンの卵': 'DragonEgg',
    'ミルク': 'Milk',
    'ドクトリ草': 'Doctgrass',
    '石像': 'Idol',
    'ププ': 'Pupu',
    'フープの輪': 'Hoop Ring',
    '元気のコケ': 'Vigor',
    '大元気のコケ': 'BigMoss',
    'ドーラの実': 'DoraFruit',
    'シビレの粉': 'NumbPwd',
    'おしゃぶり': 'Pacifier',
    'つるのロープ': 'Vine Rope',
    '目覚めの花粉': 'Pollen',
    '紙キレ': 'Paper',
    '遺跡の薬': 'Ruin Med',
    'ダンダの輪': 'Danda',
    '竜のウロコ': 'Scale',
    '竜のツメ': 'DrgnClaw',
    'まねきの粉': 'LurePwd',
    '泥人形': 'MudFig',
    'ドラシンの草': 'Drashin',
    '磁力の石': 'Magnet',
    '竜のキバ': 'DrgnFang',
    '金具': 'Bolt',
    '汚れた石': 'DirtRock',
    '汚れた壷': 'DirtyJar',
    '王家の証': 'RoySeal',
    'フープの玉': 'Hoop Gem',
    'ナップル弾': 'Napple',
    'ダイヤ': 'Diamnd',
    'ムラサキ真珠': 'PurPearl',
    'マホンの実': 'Mahon',
    '海神のツノ': 'SeaHorn',
    'アイスボンバ': 'IceBomb',
    '金の壷': 'GldJar',
    'サラマンの笛': 'Salaman',
    '真実の玉': 'TrueOrb',
    '復活の星砂': 'RevivSand',
    '復活の像': 'RevIdol',
    '汚れたドレス': 'Dirty',
    '汚れた宝石': 'DirtyGem',
    '木の人形': 'WoodDoll',
    '氷のテント': 'Ice Tent',
    '神火のランプ': 'Holy Lamp',
    '美しいドレス': 'Pretty',
    'ドラゴナッツ': 'DragNuts',
    '牢屋のカギ': 'Jail Key',
    '天使の矢': 'AngelAro',
    'ガラス': 'Glass',
    '壊れたヤカン': 'Kettle',
    '当たり券': 'WinTix',
    '捕われのツボ': 'Trapped',
    '虫めがね': 'Magnify',
    'ハレツキノコ': 'BurstShroom',  # s57d JP census: 156 copies still Japanese (descriptions say Burst Mushroom)
    # ---- mantles / helmets / ribbons (region B) ----
    '破邪の矢じり': 'BaneTip',
    'やわらか粉': 'SoftPwd',
    'オーロラの鏡': 'Aurora',
    'ぼろい傘': 'OldUmbrl',
    '聖なる原石': 'Holy Ore',
    '精霊の水': 'SpritWtr',
    'つぶれた鍋': 'Crushed',
    '旅のマント': 'Trip Cape',
    '丈夫なマント': 'SCloak',
    '戦士のマント': 'WarCape',
    'キュラマント': 'Kyura',
    '隼のマント': 'FalconCP',
    '毛皮のマント': 'Fur Cape',
    '旅の帽子': 'Trip Hat',
    '皮の兜': 'HideHL',
    '鉄の兜': 'IronHL',
    'ライガの仮面': 'Raiga',
    '変なお面': 'Odd Mask',
    '覇者の鉄仮面': 'LordsMk',
    '鉄仮面': 'IronMk',
    'ちえの兜': 'WisHL',
    '勇気の兜': 'BraveH',
    '大神官の兜': 'PriestHL',
    '白いリボン': 'Ribbon',
    # ---- armour / weapons / tools (region C) ----
    '星の髪飾り': 'Star Pin',
    '月のベール': 'Moon Veil',
    '水晶の王冠': 'Ice Crown',
    '光の王冠': 'SunCrown',
    '旅人の服': 'Traveler',
    '丈夫な服': 'SClothes',
    '皮の鎧': 'HideML',
    '銅の鎧': 'CopML',
    '鉄の鎧': 'IronML',
    '暗黒の鎧': 'DarkML',
    '鋼鉄の鎧': 'SteelML',
    '剛力の鎧': 'PowerML',
    '勇者の鎧': 'HeroML',
    '大神官の鎧': 'PriestML',
    '翼のドレス': 'Wing',
    'きぬのローブ': 'Silk Robe',
    '霧のローブ': 'Mist Robe',
    '魔法のローブ': 'MagicRb',
    '光のローブ': 'LiteRb',
    '皮の盾': 'HideSH',
    '銅の盾': 'CopSH',
    '鉄の盾': 'IronSH',
    'メガロの盾': 'MegaroSH',
    '笑いの盾': 'LaughSH',
    '鋼鉄の盾': 'SteelSH',
    '雷鳴の盾': 'ThndrSH',
    '正義の盾': 'JustSH',
    '勇者の盾': 'HeroSH',
    'ベナマスの盾': 'Venamas',
    '輝きの盾': 'ShineSH',
    '大神官の盾': 'PriestSH',
    '星の盾': 'StarSH',
    '三日月の盾': 'CrescentS',
    '満月の盾': 'FullMoon',
    '光の盾': 'LiteSH',
    '旅のナイフ': 'Trip Knife',
    '短剣': 'Dirk',
    '木の弓': 'WoodBW',
    '鉄の弓': 'IronBW',
    '木のボーガン': 'Wood Xbow',
    '鋼鉄ボーガン': 'StlXbow',
    '石の斧': 'StneAX',
    '鉄の斧': 'IronAX',
    '鋼鉄の斧': 'SteelAX',
    '鉄のボーガン': 'Iron Xbow',
    '銅の剣': 'CopSW',
    '鉄の剣': 'IronSW',
    '鋼鉄の剣': 'SteelSW',
    '勇者の剣': 'HeroSW',
    'メガロの剣': 'MegaroSW',
    '宝石の剣': 'JewelSW',
    '伝説の剣': 'LegendSW',
    '流星の剣': 'MeteorSW',
    '無敵の剣': 'UnbeatSW',
    '幻の剣': 'Mirage',
    '聖炎の剣': 'FlameSW',
    '太陽の剣': 'SunSW',
    '月光の盾': 'MoonSH',
    '大神官の剣': 'PriestSW',
    '水晶のナイフ': 'Crystal',
    '星のナイフ': 'StarKnife',
    'ブーメラン': 'Bmrng',
    '隼ブーメラン': 'Falcon',
    'チャクラム': 'Chakram',
    '風チャクラム': 'WindChk',
    '皮のムチ': 'HideWH',
    'トゲのムチ': 'ThornWhip',
    '流星のムチ': 'M.Whip',
    '招きの杖': 'Call Rod',
    '回復の杖': 'Heal Rod',
    '愛の杖': 'LoveRD',
    '幻夢の杖': 'DreamRod',
    '光の杖': 'LiteRD',
    'ハンマー': 'Hammer',
    'オオハンマー': 'BigHamr',
    '強力ハンマー': 'PwrHamr',
    '幸運の玉': 'LuckyOrb',
    '超元気のコケ': 'VigorMoss',
    '陽炎のマント': 'Haze Cape',
    '覇邪のマント': 'Bane Cape',
    '大神官マント': 'PrstCape',
    '王女の耳飾り': 'Earring',
    '幻想の耳飾り': 'Phantom',
    '魅惑の耳飾り': 'CharmEar',
    '光の耳飾り': 'LiteArr',
    '黄金の鎧': 'GoldML',
    '花の首飾り': 'Flower',
    'かけら１': 'Shard 1',
    'かけら２': 'Shard 2',
    'かけら３': 'Shard 3',
    'かけら４': 'Shard 4',
    'かけら５': 'Shard 5',
    # one scene bank names this differently (魔法の玉 instead of 幸運の玉)
    '魔法の玉': 'MagicOrb',
}

# (region name, first entry's JP text, entries expected). No fixed block length: one bank carries
# SHORTER variants (e.g. 舟の種 for ハス舟の種, -2 B), so a copy's block is whatever its own entries
# occupy — walk exactly `expected` entries from the anchor and use that span.
REGIONS = [
    ('consumables', '光のつゆ草', 59),     # s57d: the 59th is ハレツキノコ (was read as a junk record)
    ('worn', '破邪の矢じり', 24),
    ('equipment', '星の髪飾り', 94),
]
COPIES = 156                    # one per scene bank
SECTOR, HEADER, DATA = 2352, 16, 2048

# our own English, by its ASCII bytes: lets a second run report "already current"
ALREADY = {v.encode('ascii'): v for v in NAMES.values()}


def px_width(text, table):
    """Rendered width in pixels from the shipped 8x16 advance table (build/vwf/fontwidth.bin)."""
    if not table:
        return None
    return sum(table[ord(c) - 0x20] for c in text if 0x20 <= ord(c) < 0x80)


def encode(text, room, pairs):
    """English -> exactly `room` bytes, the STRING ENDING at the name, or None if it does not fit.

    The filler used to be `0x20`. It must still occupy the JP entry's byte count - the table is
    PACKED, not fixed-stride, so every following entry keeps its offset - but it is not drawn: the
    drawer stops at the `0x00` terminator, so `0x20` bytes render as SPACES. Measured live
    (2026-12-06, `0x2339C9` = `@M! This is @[11].`, item `Vigor`): the box drew `This is Vigor     .`
    and with the pads zeroed mid-draw it drew `This is Vigor.` (build/states_in/s34_item_name.ggs).

    A JP name fills its byte count (5 glyphs = 10 B), so the JP never shows the defect; an ASCII name
    does. Zero-fill keeps the offset AND ends the string where the name ends.
    """
    if pairs:
        body = b''.join(bytes([ord(c), 0x82]) for c in text)
    else:
        body = text.encode('ascii')
    if len(body) > room:
        return None
    return body + b'\x00' * (room - len(body))


def find_copies(img, jp_first):
    """Every copy's block head, found by whichever anchor the image still carries.

    Idempotent on purpose: once patched the SJIS anchor is gone, so a second run must still find the
    156 copies (by our own first name) and report them as already current instead of dying with
    "found 0 copies".
    """
    for anchor in (jp_first.encode('shift_jis'), NAMES[jp_first].encode('ascii')):
        out, i = [], img.find(anchor)
        while i >= 0:
            out.append(i)
            i = img.find(anchor, i + 1)
        if out:
            return out
    return []


def copy_spans(img):
    """[(start, end)] RAW offsets of every item-name copy block — 156 copies x 3 regions.

    The UI-string scanner must not book these as free-standing labels: this patcher owns them and
    writes them at the DISC stage with its own 8-glyph abbreviations, so a UI draft that also answers
    them produces "Iron Axe Iron Axe" in a 6-byte slot (measured 2026-11-28: 158 of a 187-row draft).

    s57d: walked in the LOADER'S LINEAR VIEW, like `main`. The 59th consumables name crosses a sector
    wall in every copy, so a raw walk read on into the EDC/ECC; each span's ends are mapped back to raw.
    """
    nsec = len(img) // SECTOR
    lin = b''.join(img[s * SECTOR + HEADER:s * SECTOR + HEADER + DATA] for s in range(nsec))
    raw = lambda i: (i // DATA) * SECTOR + HEADER + i % DATA
    spans = []
    for _name, jp_first, count in REGIONS:
        for base in find_copies(lin, jp_first):
            try:
                _ents, end = walk(lin, base, count)
            except SystemExit:
                continue
            spans.append((raw(base), raw(end - 1) + 1))
    return spans


def walk(img, base, count):
    """The first `count` 00-terminated entries starting at `base`: [(offset, jp_bytes)] plus end.

    A ZERO-FILLED entry (`name + 0x00 * pad`, see `encode`) leaves a RUN of zeros after its first
    terminator, so the walker skips that run before the next entry. Without this, every pad byte reads
    as an empty entry and a `--check` over an already-patched image desyncs the whole copy.
    """
    ents, i = [], base
    for _ in range(count):
        while i < len(img) and img[i] == 0x00:
            i += 1
        j = img.find(b'\x00', i)
        if j < 0:
            raise SystemExit(f'no terminator after 0x{i:06X}')
        ents.append((i - base, bytes(img[i:j])))
        i = j + 1
    return ents, i


def selftest():
    """The two rules that broke: the filler is the terminator's job, and zero-fill must still walk.

    Measured live 2026-12-06 (0x2339C9, item `Vigor`): with 0x20 padding the box drew
    `This is Vigor     .`; zeroed mid-draw it drew `This is Vigor.`. And a walker that does not skip
    the zero run reads every pad byte as an empty entry, which desyncs an already-patched copy.
    """
    bad = []
    e = encode('Vigor', 10, pairs=False)
    if e != b'Vigor' + b'\x00' * 5:
        bad.append(f'encode(Vigor,10) = {e!r} - want name + 5 zeros')
    if len(e) != 10:
        bad.append(f'encode length {len(e)} - the JP byte count must be preserved')
    if encode('Vigor', 4, pairs=False) is not None:
        bad.append('encode must refuse a name wider than its room')
    # a packed table of three zero-filled entries must walk back to the same names and offsets
    img = bytearray(64)
    names = [(4, b'ab'), (16, b'cde'), (28, b'f')]
    for off, nm in names:
        img[off:off + len(nm)] = nm
    ents, _end = walk(img, 0, len(names))
    got = [(off, nm) for off, nm in ents]
    if got != names:
        bad.append(f'walk over a zero-filled table gave {got} - want {names}')
    print(('FAIL: ' + '; '.join(bad)) if bad else
          'PASS: zero-fill keeps the byte count, ends the string, and the packed walk survives it')
    return 0 if not bad else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image', nargs='?')
    ap.add_argument('--check', action='store_true', help='report only, do not write')
    ap.add_argument('--pair', action='store_true', help='legacy 2-bytes-per-glyph encoding')
    ap.add_argument('--selftest', action='store_true', help='prove the filler/walk rules')
    args = ap.parse_args()
    if args.selftest:
        return selftest()

    path = pathlib.Path(args.image)
    raw = bytearray(path.read_bytes())
    # s57d: patch in the LOADER'S LINEAR VIEW. The 59th consumables name (ハレツキノコ) starts at sector
    # pos 2055 in all 156 copies, so 9 of its 13 bytes sit before the EDC and 4 after the next header;
    # a raw find/slice read it as junk. Every sector's user area is concatenated, patched, written back.
    nsec = len(raw) // SECTOR
    img = bytearray(b''.join(raw[s * SECTOR + HEADER:s * SECTOR + HEADER + DATA] for s in range(nsec)))
    src_len = len(img)
    written = skipped = overflow = 0
    unknown = {}
    # Width report: a JP entry occupies len(jp)//2 cells, i.e. len(jp)*6 px at the stock 12 px cell.
    # A name wider than that can collide with the column to its right (the shop price), so this is
    # the number to watch rather than the character count.
    wtab = pathlib.Path('build/vwf/fontwidth.bin')
    wtab = wtab.read_bytes() if wtab.exists() else None
    wide = []

    for name, jp_first, n_expected in REGIONS:
        copies = find_copies(img, jp_first)
        if len(copies) != COPIES:
            raise SystemExit(f'{name}: found {len(copies)} copies, expected {COPIES} '
                             f'— wrong image, or the block layout changed')
        reg_written = 0
        for base in copies:
            # each copy is walked on its own: some banks carry SHORTER variant names, so the block
            # an individual copy occupies is not always the same length as the primary's
            ents, _end = walk(img, base, n_expected)
            for off, jp in ents:
                if not jp:
                    continue
                try:
                    key = jp.decode('shift_jis')
                except UnicodeDecodeError:
                    unknown[jp] = unknown.get(jp, 0) + 1
                    continue
                eng = NAMES.get(key)
                if eng is None:
                    if jp.rstrip(b' ') in ALREADY:          # already patched by an earlier run
                        skipped += 1
                        continue
                    unknown[jp] = unknown.get(jp, 0) + 1
                    continue
                body = encode(eng, len(jp), args.pair)
                if body is None:
                    overflow += 1
                    print(f'  OVER BUDGET  {key} ({len(jp)} B) <- "{eng}"')
                    continue
                at = base + off
                if bytes(img[at:at + len(body)]) != body:
                    img[at:at + len(body)] = body
                    written += 1
                    reg_written += 1
                else:
                    skipped += 1
        print(f'{name:12s} {len(copies):3d} copies x {n_expected:3d} entries -> '
              f'{reg_written:5d} slots written')

    if len(img) != src_len:
        raise SystemExit('image length changed - refusing to write')
    for sec in range(nsec):                                   # user areas back into the raw image
        raw[sec * SECTOR + HEADER:sec * SECTOR + HEADER + DATA] = img[sec * DATA:(sec + 1) * DATA]

    if wtab:
        seen = {}
        for name, jp_first, n_expected in REGIONS:
            copies = find_copies(img, jp_first)
            ents, _ = walk(img, copies[0], n_expected)
            for _off, jp in ents:
                eng = None
                try:
                    eng = NAMES.get(jp.decode('shift_jis'))
                except UnicodeDecodeError:
                    pass
                if eng is None:
                    core = bytes(jp).rstrip(b' ')
                    eng = ALREADY.get(core)
                if not eng:
                    continue
                px = px_width(eng, wtab) or 0
                bud = len(jp) * 6
                if px > bud:
                    seen[eng] = (px - bud, px, bud, jp.decode('shift_jis', 'replace'))
        print(f'width: {len(wide)} slots ({len(seen)} distinct names) are wider than their JP '
              f'footprint (len(jp)*6 px at the stock 12 px cell):')
        for eng, (d, px, bud, jp) in sorted(seen.items(), key=lambda kv: -kv[1][0])[:12]:
            print(f'  +{d:3d}px  {px:3d} vs {bud:3d}  {eng!r} ({jp})')

    mode = 'pair (2 B/glyph)' if args.pair else 'byte (1 B/glyph)'
    print(f'total: {written} slots written, {skipped} already current, {overflow} over budget '
          f'[{mode}]')
    if unknown:
        for jp, n in sorted(unknown.items()):
            print(f'  unmapped ({n}x): {jp.hex()} {jp!r}')
    if args.check:
        print('  --check: nothing written')
        return 0
    path.write_bytes(bytes(raw))
    print(f'  wrote {path}')
    return 1 if overflow else 0


if __name__ == '__main__':
    sys.exit(main())
