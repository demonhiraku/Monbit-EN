"""Phase 2 canon board: one entity, one English name, one source of truth.

Builds, from the legacy canon tables plus the dialogue corpus scan:

  build/tr/rewrite/canon_names.tsv   every entity (place, country, person, tribe, item, spell,
                                     enemy, title, creature) with JP surfaces, canon EN, approved
                                     short form (where a surface budget forces one), forbidden
                                     variants, observed legacy drift, mention counts, status.
  build/tr/rewrite/glossary.tsv      frozen UI labels, recurring terms, and one canonical
                                     template per battle/system message family (>1 legacy shape).
  build/tr/rewrite/canon_review.md   the short decision list for the maintainer (drift, better-fit
                                     candidates, collisions, honorifics, legacy defects).

Per the maintainer 2026-12-17: the legacy English names are the default canon. A row is flagged
`needs-user` only where the legacy spelling is inconsistent or a meaning-based name may fit
better; the maintainer makes the final call and a decision is one edit here.
the maintainer approved every name and term proposed so far on 2026-12-19 (`approved-user`).

Sources (all read-only): tile_labels_canon.tsv (frozen labels/banners/place fields),
name_normalize.NAMES (64 place/person names), enemy_names.tsv (297), spell_names.tsv (67),
item_names_patch.NAMES (177 keys, 176 items) + s61_desc/desc_names.FULL (65 full names, table
order = items 1..65), units.tsv (JP + legacy EN + display constraints), term_coherence.tsv.

Usage: python build/rewrite_canon.py [--out-dir build/tr/rewrite] [--quiet]
"""
import argparse
import collections
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'build'), str(ROOT / 'build/tr'), str(ROOT / 'build/tr/s61_desc')]
import name_normalize as NN          # noqa: E402
import item_names_patch as I         # noqa: E402
import desc_names as DN              # noqa: E402

REWRITE = ROOT / 'build/tr/rewrite'

COLS = ('entity_id', 'kind', 'jp_forms', 'en', 'short_en', 'meaning', 'role_note', 'surfaces',
        'budget', 'source', 'legacy_variants', 'forbidden_variants', 'units', 'mentions',
        'status', 'note')

# Kinds whose JP mention must carry the canon English in the row (name_presence_gate).
PRESENCE_KINDS = {'place', 'country', 'person', 'tribe', 'title', 'creature'}

# --- supplementary entities found in the JP dialogue by scan, absent from the legacy tables ---
# legacy_variants: observed spellings in the shipped corpus (counts from units.tsv legacy_en_hint).
# status: approved-legacy = one consistent legacy spelling; needs-user = legacy drift or a
# meaning-based name may fit better (the maintainer decides).
SUPP = [
    # characters
    ('person', 'アゼス', 'Azes', '', 'Azes, attendant of the Great Priest', 'Azes', '', 'approved-legacy',
     'consistent legacy Azes (13 tokens / 16 units)'),
    ('person', 'トビー', 'Toby', '', 'alchemist of the Monbit', 'Toby', '', 'approved-legacy',
     'consistent legacy Toby (12 tokens / 16 units)'),
    ('person', 'ジンタ', 'Jinta', '', 'blacksmith', 'Jinta', '', 'approved-legacy',
     'consistent legacy Jinta (6 units)'),
    ('person', 'ナーナ', 'Naana', '', 'village girl across the valley', 'Naana:3,Nana:3', 'Nana',
     'approved-user', 'legacy floats between Naana and Nana (3/3); propose Naana (closer to ナーナ)'),
    ('person', 'タウリー', 'Taury', '', 'village chief of Mokkoro', 'Taury:4,Tauri:1', 'Tauri',
     'approved-user', 'legacy mostly Taury, one Tauri; propose Taury'),
    ('person', 'トモホン', 'Tomohon', '', 'ronin, once beaten by Gheel; joins the party', 'Tomohon', '',
     'approved-legacy', 'consistent legacy Tomohon (6 units)'),
    ('person', 'エミー', 'Amy', '', 'bunny-girl dancer', 'Amy', '', 'approved-legacy',
     'consistent legacy Amy (3 units)'),
    ('person', 'ハーラ', 'Haara', '', "Baschi's younger brother (bowmaking line)", 'Haara', '',
     'approved-legacy', 'consistent legacy Haara'),
    ('person', 'エナ', 'Ena', '', "Baschi's descendant, sister of Nakka and Haara", 'Ena', '',
     'approved-legacy', 'consistent legacy Ena (9 tokens / 12 units)'),
    ('person', '石男のロック|岩男のロック|岩男ロック', 'Rock', '', 'the stone man (now rock man)', 'Rock', '', 'approved-legacy',
     'consistent legacy Rock (4 tokens / 9 units)'),
    ('person', 'ブン', 'Bun', '', 'scholar of Kaple researching medicine', 'Bun', '', 'approved-legacy',
     'consistent legacy Bun (6 tokens / 7 units)'),
    ('person', 'イムカ', 'Imuka', '', 'village child', 'Imuka', '', 'approved-legacy',
     'legacy Imuka (1 unit)'),
    ('person', 'トーイ', 'Toi', '', 'village child', 'Toi', '', 'approved-legacy',
     'legacy Toi (1 unit)'),
    ('person', 'セイドン', 'Seidon', '', 'giant sea creature (parent) that saved a village',
     "Seidon:16,Seidon's:5", '', 'approved-legacy', 'consistent legacy Seidon'),
    # places
    ('place', 'ストーク', 'Stoke', '', 'shrine in Sealand (ストークのほこら)', 'Stoke:3', '',
     'approved-legacy', 'consistent legacy Stoke'),
    # tribes / groups
    ('tribe', 'モンビット族|モンビット', 'Monbit', '', 'the Monbit tribe / people', 'Monbit:178', '',
     'approved-legacy', 'the maintainer: Monbit is fine; tile label Monbit Seal'),
    ('tribe', 'トスク族|トスク', 'Tosk', '', 'the Tosk tribe', 'Tosk:4', '', 'approved-legacy',
     'consistent legacy Tosk'),
    ('tribe', 'クマラ族', 'Kumara', '', 'the Kumara tribe (Selina village)', 'Kuma:1,Kumara:1', 'Kuma',
     'approved-user', 'legacy splits Kuma / Kumara; propose Kumara (full name)'),
    ('tribe', 'ギフル族', 'Gifuru', '', 'the Gifuru tribe (Utal village, pumpkin houses)', 'Gifuru:1', '',
     'approved-legacy', 'legacy Gifuru (single mention)'),
    ('tribe', 'タルブ族', 'Talb', '', 'the Talb tribe (Riska, Mokkoro)', 'Tarubu:1,Talb:1,Tarbes:1',
     'Tarubu|Tarbes', 'approved-user', 'legacy three ways (Tarubu/Talb/Tarbes); propose Talb'),
    ('tribe', 'コンダ族', 'Konda', '', 'the Konda tribe (Penon village)', 'Conda:1,Konda:2', 'Conda',
     'approved-user', 'legacy splits Conda / Konda; propose Konda'),
    ('tribe', 'ロシル族', 'Rosil', '', 'the Rosil tribe (Alma, Tomus)', 'Rosil', '', 'approved-legacy',
     'consistent legacy Rosil'),
    ('tribe', 'コッコ族', 'Kokko', '', 'the Kokko tribe (beaked, Tark village)', 'Kokko', '',
     'approved-legacy', 'consistent legacy Kokko'),
    ('tribe', 'ポコ族', 'Poko', '', 'the Poko tribe (Kaple, Zelus; hole homes)', 'Poko', '',
     'approved-legacy', 'consistent legacy Poko'),
    ('tribe', 'ノス族', 'Nos', '', 'the Nos tribe (Elpa; clay snow huts)', 'Nos:4', '',
     'approved-legacy', 'consistent legacy Nos'),
    ('tribe', 'トイジン族', 'Toijin', '', 'the Toijin tribe (Kabaro, Sania; 湯治 = hot-spring people?)',
     'Toyjin:1,Toijin:1', 'Toyjin', 'approved-user',
     'legacy splits Toyjin / Toijin; カバロ is the hot-spring village, so 湯治人 (spa-goers) is plausible: '
     'either Toijin or a meaning name such as Bathers'),
    ('tribe', 'コクル族', 'Kokuru', '', 'the Kokuru tribe (Yamp village)', 'Kokuru', '',
     'approved-legacy', 'legacy Kokuru (single mention)'),
    ('tribe', 'ナスト族', 'Nast', '', 'the Nast tribe (Beran village)', 'Nast', '', 'approved-legacy',
     'legacy Nast (single mention)'),
    ('tribe', 'ポッポ族', 'Poppo', '', 'the Poppo tribe (tree homes)', 'Poppo', '', 'approved-legacy',
     'legacy Poppo (single mention)'),
    ('tribe', 'コルボク族', 'Kolbok', '', 'the Kolbok tribe (Arji village)', 'Kolbok', '',
     'approved-legacy', 'legacy Kolbok (single mention)'),
    ('tribe', 'トロプ族', 'Trop', '', 'the Trop tribe (Talia village)', 'Trop', '', 'approved-legacy',
     'legacy Trop (single mention)'),
    ('tribe', 'トンテ族', 'Tonte', '', 'the Tonte tribe (Noor village)', 'Tonte', '', 'approved-legacy',
     'legacy Tonte (single mention)'),
    # titles / roles
    ('title', '大神官', 'Great Priest', '', 'leader of the Monbit; the hero\'s father', 'Great Priest', '',
     'approved-legacy', 'legacy everywhere; appears in 134 units'),
    ('title', '邪王', 'Evil King', '', 'title of the five evil kings', 'Evil King', '',
     'approved-legacy', 'legacy everywhere; appears in 125 units'),
    ('title', '邪帝', 'Evil Emperor', '', 'title of Gheel', 'Evil Emperor', '', 'approved-legacy',
     'legacy everywhere; appears in 131 units'),
    # named dragon forms (dragon-raising subplot)
    ('creature', 'ベビードラゴン', 'Baby Dragon', '', 'first dragon form', 'Baby Dragon', '',
     'approved-legacy', 'legacy Baby Dragon'),
    ('creature', 'チャイルドドラゴン', 'Child Dragon', '', 'second dragon form (Karia\'s mark)',
     'Child Dragon', '', 'approved-legacy', 'legacy Child Dragon'),
    ('creature', 'シードラゴン', 'Sea Dragon', '', 'dragon form (sea)', 'Sea Dragon', '',
     'approved-legacy', 'legacy Sea Dragon'),
    ('creature', 'スカイドラゴン', 'Sky Dragon', '', 'final dragon form (Aus\'s seal)',
     'Sky Dragon', '', 'approved-legacy', 'legacy Sky Dragon'),
    ('creature', 'ファイヤードラゴン', 'Fire Dragon', '', 'dragon form (fire)', 'Fire Dragon', '',
     'approved-legacy', 'legacy Fire Dragon'),
]

# extra glossary terms beyond term_coherence C (same format as its rows)
EXTRA_TERMS = [
    ('念波', 'Psi', 'frozen label menu_esp; legacy 217 Psi / 4 psychic / 2 none', 'frozen'),
    ('まじない', 'Charm', 'legacy spell:294 / charm:3 / magic:1', 'approved-legacy'),
    ('経験', 'EXP', 'legacy exp:97 / xp:8; EXP is the genre standard', 'approved-legacy'),
    ('ダメージ', 'damage', 'legacy 98 rows, lowercase in sentence context', 'approved-legacy'),
    ('現れた', 'appeared', 'legacy appear:76', 'approved-legacy'),
    ('かまえ', 'stance', 'legacy stance:33 / readies:1', 'approved-legacy'),
    ('先制攻撃', 'strikes first', 'legacy 75 rows', 'approved-legacy'),
    ('魔法を\\n使った', 'used magic', 'legacy used:76', 'approved-legacy'),
    ('物理攻撃', 'physical attack', 'battle wording (verify against JP rows before Phase 3)',
     'proposed'),
    ('レベル', 'Level', 'common menu/level-up term', 'approved-legacy'),
    ('ゴールド', 'Gold', 'currency, legacy gold', 'approved-legacy'),
    ('浮遊車', 'Hovercar', 'legacy drift floating car / hovercar; propose Hovercar', 'approved-user'),
    ('復活の泉', 'Spring of Revival', 'legacy Spring of Revival', 'approved-legacy'),
    ('オースの印', "Aus's seal", "legacy drift Aus's mark / Aus's seal; propose seal", 'approved-user'),
    ('邪悪の者', 'evil ones', 'legacy evil ones / the evil ones', 'approved-legacy'),
]

HONOR=re.compile(r'-(san|chan|sama|dono|kun|senpai|sempai)\b', re.I)


def slug(s):
    r = re.sub(r'[^a-z0-9]+', '_', s.lower()).strip('_')
    return r or 'x'


def load_units():
    p = REWRITE / 'units.tsv'
    rows = []
    for ln in p.read_text(encoding='utf-8').replace('\r', '').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) >= 16:
            rows.append({'unit_id': f[0], 'class': f[1], 'jp': f[3], 'constraints': f[9],
                         'en': f[14], 'copies': f[8]})
    return rows


def load_board(path=None):
    path = pathlib.Path(path) if path else REWRITE / 'canon_names.tsv'
    rows = []
    for ln in path.read_text(encoding='utf-8').replace('\r', '').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) != len(COLS):
            f = f + [''] * (len(COLS) - len(f))
        rows.append(dict(zip(COLS, f)))
    return rows


def surface_map(board):
    """longest surface first -> list of (surface, row)"""
    m = []
    for r in board:
        for s in [x for x in r['jp_forms'].split('|') if x]:
            m.append((s, r))
    m.sort(key=lambda t: -len(t[0]))
    return m


def scan_mentions(text, smap):
    """Left-to-right longest-match scan. Matched spans are masked so a surface inside a longer
    surface (ギール in 邪帝ギール) or a shorter entity name inside a longer one never double-fires."""
    s = text
    hits = []
    for surf, r in smap:
        if surf in s:
            for _ in range(s.count(surf)):
                hits.append(r['entity_id'])
            s = s.replace(surf, '\x00')
    return hits


def build(outdir=REWRITE):
    units = load_units()
    alljp = '\n'.join(u['jp'] for u in units)

    tile_head = (REWRITE / 'tile_labels_canon.tsv').read_text(encoding='utf-8').replace('\r', '').splitlines()[0].split('\t')
    # tolerate trailing-empty fields lost by split on some rows
    T = []
    for ln in (REWRITE / 'tile_labels_canon.tsv').read_text(encoding='utf-8').replace('\r', '').splitlines()[1:]:
        if not ln.strip():
            continue
        f = ln.split('\t')
        d = {k: (f[i] if i < len(f) else '') for i, k in enumerate(tile_head)}
        T.append(d)

    enemies = []
    for ln in (ROOT / 'build/tr/enemy_names.tsv').read_text(encoding='utf-8').replace('\r', '').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) >= 3:
            enemies.append((f[0], f[1], f[2]))

    spells = []
    for ln in (ROOT / 'build/tr/spell_names.tsv').read_text(encoding='utf-8').replace('\r', '').splitlines():
        if not ln or ln.startswith('#') or ln.startswith('id\t'):
            continue
        f = ln.split('\t')
        if len(f) >= 3:
            spells.append((f[0], f[1], f[2]))

    items = list(I.NAMES.items())                    # table order; 177 keys incl. 蓮舟の種 alias
    fulls = list(DN.FULL.items())                    # 65 entries -> item indices 1..65

    rows = []
    byid = {}
    seen_names = collections.Counter()

    def add(kind, jp_forms, en, short_en='', meaning='', role='', surfaces='', budget='',
            source='', legacy='', forbidden='', status='approved-legacy', note=''):
        jp_forms = '|'.join(x for x in (jp_forms.split('|') if isinstance(jp_forms, str) else jp_forms) if x)
        eid = f"{kind}.{slug(en or jp_forms)}"
        base = eid
        while eid in byid:
            seen_names[base] += 1
            eid = f"{base}_{seen_names[base]+1}"
        r = dict(zip(COLS, [eid, kind, jp_forms, en, short_en or '', meaning, role, surfaces,
                            budget, source, legacy, forbidden, '0', '0', status, note]))
        rows.append(r)
        byid[eid] = r
        return r

    name_index = {}    # katakana key -> row id (for merging NAMES facts)

    # ---------------- places / countries from frozen tile labels ----------------
    for d in T:
        cls = d.get('class', '')
        if cls in ('tile-label-banner', 'tile-label-place'):
            kind = 'place' if cls == 'tile-label-banner' else 'country'
            jp, en = d.get('jp', ''), d.get('en', '')
            if not jp:
                continue
            key = (kind, jp)
            existing = next((x for x in rows if x['kind'] == kind and jp in x['jp_forms'].split('|')), None)
            if existing:
                if 'banner' in (d.get('surface') or '').lower() or cls.endswith('banner'):
                    if 'banner' not in existing['surfaces']:
                        existing['surfaces'] += ';banner'
                continue
            budget = f"{'banner' if kind=='place' else 'field'}:{d.get('cells','')} cells"
            r = add(kind, jp, en, meaning=en, role='place name' if kind == 'place' else 'country name',
                    surfaces=('banner' if kind == 'place' else 'place-field') + ';dialogue',
                    budget=budget, source='tile_labels_canon.tsv (frozen)', status='frozen',
                    note=d.get('note', ''))
            name_index[jp] = r['entity_id']
            # pull NAMES alternatives for the same key
            if jp in NN.NAMES:
                plaus, wrong = NN.NAMES[jp]
                legacy = ','.join(plaus)
                forb = '|'.join([x for x in plaus[1:] if x != en] + list(wrong))
                r['legacy_variants'] = legacy
                r['forbidden_variants'] = forb

    # ---------------- items ----------------
    # Full prose names for item rows whose legacy table label is a 6-cell abbreviation.
    # short_en stays the frozen menu label; en is the name used in dialogue/descriptions.
    ITEM_FULL_EN = {
        'オオハンマー': 'Great Hammer', 'ブーメラン': 'Boomerang', '勇気の兜': 'Brave Helm',
        '魅惑の耳飾り': 'Charm Earring', '銅の鎧': 'Copper Armor', '銅の盾': 'Copper Shield',
        '銅の剣': 'Copper Sword', '三日月の盾': 'Crescent Shield', '水晶のナイフ': 'Crystal Knife',
        '暗黒の鎧': 'Dark Armor', '幻夢の杖': 'Dream Rod', '王女の耳飾り': "Princess's Earring",
        '隼ブーメラン': 'Falcon Boomerang', '隼のマント': 'Falcon Cape',
        '聖炎の剣': 'Sword of Holy Flame', '花の首飾り': 'Flower Necklace',
        '満月の盾': 'Full Moon Shield', '黄金の鎧': 'Golden Armor',
        '勇者の鎧': "Hero's Armor", '勇者の盾': "Hero's Shield", '勇者の剣': "Hero's Sword",
        '皮の兜': 'Leather Helm', '皮の鎧': 'Leather Armor', '皮の盾': 'Leather Shield',
        '皮のムチ': 'Leather Whip', '鉄の斧': 'Iron Axe', '鉄の弓': 'Iron Bow',
        '鉄の兜': 'Iron Helmet', '鉄仮面': 'Iron Mask', '鉄の鎧': 'Iron Armor',
        '鉄の盾': 'Iron Shield', '鉄の剣': 'Iron Sword', '水晶の王冠': 'Crystal Crown',
        '鉄のボーガン': 'Iron Bowgun', '宝石の剣': 'Jewel Sword', '正義の盾': 'Shield of Justice',
        'キュラマント': "Kyura's Cape", '笑いの盾': 'Laughing Shield', '伝説の剣': 'Legendary Sword',
        '光の耳飾り': 'Light Earring', '光のローブ': 'Light Robe', '光の杖': 'Light Staff',
        '光の盾': 'Light Shield', '覇者の鉄仮面': "Champion's Iron Mask", '愛の杖': 'Love Staff',
        '幸運の玉': 'Lucky Orb', '流星のムチ': 'Meteor Whip', '魔法の玉': 'Magic Orb',
        '魔法のローブ': 'Magic Robe', 'メガロの盾': 'Megaro Shield', 'メガロの剣': 'Megaro Sword',
        '流星の剣': 'Meteor Sword', '幻の剣': 'Mirage Sword', '月光の盾': 'Moonlight Shield',
        '幻想の耳飾り': 'Phantom Earring', '剛力の鎧': 'Power Armor',
        '大神官の兜': "Great Priest's Helm", '大神官の鎧': "Great Priest's Armor",
        '大神官の盾': "Great Priest's Shield", '大神官の剣': "Great Priest's Sword",
        '大神官マント': "Great Priest's Cape", '強力ハンマー': 'Power Hammer',
        'ライガの仮面': "Raiga's Mask", '白いリボン': 'White Ribbon', '輝きの盾': 'Shining Shield',
        '星の髪飾り': 'Star Hairpin', '星のナイフ': 'Star Knife', '星の盾': 'Star Shield',
        '鋼鉄の斧': 'Steel Axe', '鋼鉄の鎧': 'Steel Armor', '鋼鉄の盾': 'Steel Shield',
        '鋼鉄の剣': 'Steel Sword', '鋼鉄ボーガン': 'Steel Bowgun', '石の斧': 'Stone Axe',
        '丈夫なマント': 'Sturdy Cloak', '丈夫な服': 'Sturdy Clothes', '光の王冠': 'Crown of Light',
        '太陽の剣': 'Sun Sword', '雷鳴の盾': 'Thunder Shield', 'トゲのムチ': 'Thorn Whip',
        '旅人の服': "Traveler's Clothes", '無敵の剣': 'Invincible Sword',
        'ベナマスの盾': 'Venamas Shield', '超元気のコケ': 'Super Vigor Moss',
        '戦士のマント': "Warrior's Cape", '風チャクラム': 'Wind Chakram', '翼のドレス': 'Winged Dress',
        'ちえの兜': 'Wisdom Helm', '木のボーガン': 'Wood Bowgun', '木の弓': 'Wooden Bow',
    }

    item_row_by_index = {}
    j = 0
    for idx, (jk, menu) in enumerate(items):
        if idx == 3:        # 蓮舟の種 alias of ハス舟の種 (same item; one bank spells it with kanji)
            continue
        if idx == 2:        # ハス舟の種 + 蓮舟の種 alias
            jk = 'ハス舟の種|蓮舟の種'
        full = fulls[j - 1] if 1 <= j <= len(fulls) else None
        # desc FULL list index i maps to deduped item number i+1 (FULL order follows the item table)
        full_name = full[1][1] if full else ''
        first_jp = jk.split('|')[0]
        if not full_name and first_jp in ITEM_FULL_EN:
            full_name = ITEM_FULL_EN[first_jp]
        en = full_name or menu
        r = add('item', jk, en, short_en=menu, meaning=en, role='item',
                surfaces='item-menu' + (';desc-line1' if full_name else '') + ';dialogue',
                budget='menu:table entry bytes', source='item_names_patch.NAMES' +
                (' + desc_names.FULL' if full_name else ''),
                status='approved-legacy', note=('full name from description' if full_name else ''))
        item_row_by_index[idx] = r
        j += 1

    # item collisions and short/full pairings for review
    menu_count = collections.Counter(I.NAMES.values())

    # ---------------- spells ----------------
    spell_by_jp = {}
    for sid, jp, en in spells:
        if not jp:
            continue
        if jp in spell_by_jp:                      # two records share a JP name (デルタスカ, ids 7 & 22)
            r = spell_by_jp[jp]
            r['note'] += f', {sid}'
            continue
        r = add('spell', jp, en, short_en=en, meaning=en, role='spell',
                surfaces='spell-grid;dialogue;battle', budget='grid:6 chars',
                source='spell_names.tsv', status='approved-legacy', note=f'spell id {sid}')
        spell_by_jp[jp] = r

    # ---------------- enemies ----------------
    enemy_by_jp = {}
    for jp, en, src in enemies:
        title = ''
        alias = []
        for t in ('邪帝', '邪王'):
            if jp.startswith(t):
                title = t
                alias = [jp[len(t):]]
        forms = jp + ('|' + '|'.join(alias) if alias and alias[0] else '')
        status = 'approved-legacy'
        note = f'src={src}'
        if 'the maintainer' in src:
            status = 'approved-user'
            note = f'src={src}'
        elif src.startswith('fit:'):
            status = 'approved-user'
            note = f'src={src}; name shortened to fit the record'
        elif src == 'corpus':
            status = 'approved-user' if jp == '邪王エロー' else 'approved-legacy'
        r = add('enemy', forms, en, short_en=en, meaning=en, role='enemy' + (f' ({title} of the evil kings)' if title else ''),
                surfaces='enemy-table;battle;dialogue', budget='record:table width',
                source='enemy_names.tsv', status=status, note=note)
        enemy_by_jp[jp] = r
        if jp in NN.NAMES:
            plaus, wrong = NN.NAMES[jp]
            r['legacy_variants'] = ','.join(plaus)
            r['forbidden_variants'] = '|'.join([x for x in plaus[1:] if x != en] + list(wrong))
        # legacy drift mined from the shipped rows for the boss names
        DRIFT = {'邪王エロー': ('Ero:28,Elow:4', 'Elow'), '邪王ブール': ('Buul:21,Boole:3', 'Boole')}
        if jp in DRIFT:
            r['legacy_variants'], r['forbidden_variants'] = DRIFT[jp]
        if title and title in NN.NAMES:
            pass
        # register alias and the bare JP name for NAMES merge
        name_index[jp] = r['entity_id']
        for a in alias:
            if a:
                name_index[a] = r['entity_id']

    # ---------------- NAMES entries not placed yet ----------------
    for k, (plaus, wrong) in NN.NAMES.items():
        en = plaus[0]
        if k in name_index:
            r = byid[name_index[k]]
            if k in r['jp_forms'].split('|') or r['jp_forms'] == k:
                continue
            # alias into existing row (e.g. トスク -> tribe.tosk)
            if k not in r['jp_forms'].split('|'):
                r['jp_forms'] += '|' + k
            continue
        if k == '破邪の矢じり':
            # merged item row carries the full name as canon
            for ir in item_row_by_index.values():
                if k in ir['jp_forms'].split('|'):
                    ir['legacy_variants'] = ','.join(plaus)
                    ir['forbidden_variants'] = '|'.join([x for x in plaus[1:] if x != ir['en']] + list(wrong))
            continue
        if k == 'デタスカ' and k in spell_by_jp:
            r = spell_by_jp[k]
            r['en'] = plaus[0]                    # Detaska (dialogue); grid keeps the 6-char short form
            r['legacy_variants'] = ','.join(plaus) + ',short:' + r['short_en']
            r['forbidden_variants'] = '|'.join([x for x in plaus[1:] if x != plaus[0]] + list(wrong))
            r['note'] += '; dialogue name Detaska, grid short form Detask (6 chars)'
            continue
        if k == 'トスク':
            # tribe member entity
            r = byid.get(name_index.get(k)) or next((x for x in rows if x['kind'] == 'tribe' and 'トスク' in x['jp_forms'].split('|')), None)
            if r:
                if k not in r['jp_forms'].split('|'):
                    r['jp_forms'] += '|' + k
                name_index[k] = r['entity_id']
            continue
        kind = 'person'
        # ロック the character vs ロック 'lock' (door is locked): only the stone-man forms name him
        forms = '石男のロック|岩男のロック|岩男ロック' if k == 'ロック' else k
        r = add(kind, forms, en, meaning=en, role='person',
                surfaces='dialogue', source='name_normalize.NAMES', status='approved-legacy',
                legacy=','.join(plaus), forbidden='|'.join([x for x in plaus[1:] if x != en] + list(wrong)))
        name_index[k] = r['entity_id']

    # ---------------- supplements ----------------
    for kind, jp, en, short_en, meaning, legacy, forbidden, status, note in SUPP:
        # skip duplicates of an existing row (e.g. NAMES/Tile already covered)
        exist = next((x for x in rows if x['kind'] == kind and set(x['jp_forms'].split('|')) & set(jp.split('|'))), None)
        if exist:
            continue
        add(kind, jp, en, short_en=short_en, meaning=meaning, role=kind, surfaces='dialogue',
            source='JP scan (units.tsv) + legacy EN corpus', legacy=legacy, forbidden=forbidden,
            status=status, note=note)

    # ---------------- stats: mentions in units ----------------
    smap = surface_map(rows)
    for u in units:
        for eid in set(scan_mentions(u['jp'], smap)):
            r = byid[eid]
            r['units'] = str(int(r['units']) + 1)
            try:
                r['mentions'] = str(int(r['mentions']) + max(1, int(u['copies'] or 1)))
            except ValueError:
                r['mentions'] = str(int(r['mentions']) + 1)

    # sort: kind order, then en
    korder = {k: i for i, k in enumerate(['place', 'country', 'person', 'tribe', 'title', 'creature',
                                           'item', 'spell', 'enemy'])}
    rows.sort(key=lambda r: (korder.get(r['kind'], 99), r['en'].lower(), r['entity_id']))

    # ---------------- glossary ----------------
    gloss = []   # key, kind, jp, en, scope, evidence, status
    for d in T:
        cls = d.get('class', '')
        if cls in ('tile-label-banner', 'tile-label-place'):
            continue
        label = d.get('en', '')
        if not label:
            continue
        k = d.get('key') or slug(label)
        gloss.append((k, 'ui-label', d.get('jp', ''), label, cls,
                      (d.get('patch_location', '') + '/' + (d.get('surface') or '')).strip('/'),
                      'frozen'))
    seen_t = set()
    for jp, en, ev, st in EXTRA_TERMS:
        k = 'term.' + slug(jp if jp.isascii() else en)
        if k in seen_t:
            continue
        seen_t.add(k)
        gloss.append((k, 'term', jp, en, 'recurring term', ev, st))
    # C terms from term_coherence that are not in EXTRA_TERMS
    tc = ROUTS = ROOT / 'build/tr/term_coherence.tsv'
    if tc.exists():
        for ln in tc.read_text(encoding='utf-8').replace('\r', '').splitlines()[1:]:
            f = ln.split('\t')
            if len(f) >= 4 and f[0] == 'C':
                jp, counts = f[2], f[3]
                if any(jp == x[0] for x in EXTRA_TERMS):
                    continue
                gloss.append(('term.' + slug(jp if jp.isascii() else counts.split(':')[0]),
                              'term', jp, '', 'recurring term', counts, 'open'))
    # template families: >1 legacy shape -> one canonical template (most frequent raw shape)
    tpl = build_templates()
    for i, (jp_tpl, canon, ev, st) in enumerate(tpl):
        gloss.append((f'tpl_{i+1:03d}', 'template', jp_tpl, canon, 'battle/system message template',
                      ev, st))

    outdir.mkdir(parents=True, exist_ok=True)
    with open(outdir / 'canon_names.tsv', 'w', encoding='utf-8', newline='\n') as o:
        o.write('\t'.join(COLS) + '\n')
        for r in rows:
            o.write('\t'.join(r[c].replace('\t', ' ') for c in COLS) + '\n')
    with open(outdir / 'glossary.tsv', 'w', encoding='utf-8', newline='\n') as o:
        o.write('key\tkind\tjp\ten\tscope\tevidence\tstatus\n')
        for g in gloss:
            o.write('\t'.join(x.replace('\t', ' ') for x in g) + '\n')
    write_review(outdir, rows, units, gloss, menu_count)
    counts = collections.Counter(r['kind'] for r in rows)
    st = collections.Counter(r['status'] for r in rows)
    print(f'canon_names.tsv: {len(rows)} entities ' + ' '.join(f'{k}={v}' for k, v in sorted(counts.items())))
    print('status: ' + ' '.join(f'{k}={v}' for k, v in sorted(st.items())))
    print(f'glossary.tsv: {len(gloss)} rows (' +
          ', '.join(f'{k}={v}' for k, v in sorted(collections.Counter(g[1] for g in gloss).items())) + ')')
    return rows, gloss, units


def build_templates():
    """Template families with >1 legacy English shape; canonical = most frequent raw EN shape."""
    import decode as D
    import linear_view as L
    cfit = ROOT / 'build/tr/en_all_rec.cfit.tsv'
    if not cfit.exists():
        return []
    P = (ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin').read_bytes()
    KATA = re.compile(r'[゠-ヿー・]{2,}')
    SLOT = re.compile(r'＠·1[0-9]·|＠[Ａ-Ｚ]')

    def shape(en):
        s = re.sub(r'\{1[AE]\}|\[1B\]|\\n', ' ', en)
        s = re.sub(r'@\[\d+\]|@[A-Z]', '@', s)
        s = re.sub(r'\b[A-Z][a-z]+(?: [A-Z][a-z]+)*\b', 'N', s)
        return re.sub(r'\s+', ' ', s).strip(' .').lower()

    fam = collections.defaultdict(list)
    for ln in cfit.read_text(encoding='utf-8').replace('\r', '').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) < 3 or not f[0].lower().startswith('0x'):
            continue
        try:
            o, n = int(f[0], 16), int(f[1])
            jp = ''.join(c for _, c, _ in D.Decoder(L.linear(P, o, n)).decode_range(0, n))
        except Exception:
            continue
        key = SLOT.sub('@', KATA.sub('N', jp))
        if len(key) < 60 and re.search(r'[\u3040-\u30ff\u4e00-\u9fff]', key):
            fam[key].append(f[2])
    out = []
    for key, ens in sorted(fam.items(), key=lambda kv: -len(kv[1])):
        if len(ens) < 2:
            continue
        sh = collections.Counter(shape(e) for e in ens)
        if len(sh) < 2:
            continue
        # raw shape vote
        raw = collections.Counter(ens)
        top, cnt = raw.most_common(1)[0]
        # does the top shape have a clear majority?
        top_shape = shape(top)
        shape_cnt = sh[top_shape]
        st = 'proposed' if shape_cnt > len(ens) / 2 else 'proposed:tie'
        ev = f'{shape_cnt}/{len(ens)} rows share the top shape'
        out.append((key, top, ev, st))
    return out


def write_review(outdir, rows, units, gloss, menu_count):
    L = []
    A = L.append
    A('# Canon board review — decisions for the maintainer (Phase 2)\n')
    A('Generated by `build/rewrite_canon.py`. Per your 2026-12-17 ruling the legacy English names are')
    A('the default canon. You approved all 19 proposed names and the 2 terms on 2026-12-19, so sections 1, 2 and 4')
    A('list a row only when a new question comes up. A decision is one edit to')
    A('`build/rewrite_canon.py` (or say the word and I flip it), then regenerate the board.\n')
    A('## 1. Names where legacy is inconsistent or a meaning name may fit better (`needs-user`)\n')
    A('| kind | JP | proposed canon | legacy variants seen | why |')
    A('|---|---|---|---|---|')
    for r in rows:
        if r['status'] == 'needs-user' and r['kind'] not in ('enemy', 'item'):
            A(f"| {r['kind']} | {r['jp_forms']} | **{r['en']}** | {r['legacy_variants']} | {r['note']} |")
    A('')
    A('## 2. Enemy names flagged (`needs-user`)\n')
    A('- `fit:` rows were shortened by the legacy pass to fit the enemy record; check whether the short')
    A('  name still says what the JP monster is (e.g. ツノシシ Boar → legacy `Tusker`, 雪男 Snowman →')
    A('  `Ape` — you kept Ape 2026-12-13, イワウニ Rock Urchin → legacy `Urchin`, クモ魔道 Spider Mage →')
    A('  legacy `Spider`). Nothing changes unless you say so.\n')
    for r in rows:
        if r['kind'] == 'enemy' and r['status'] == 'needs-user':
            A(f"- `{r['jp_forms']}` → **{r['en']}** — {r['note']}")
    A('')
    A('## 3. Item names: collisions and short/full pairs\n')
    by_short = collections.defaultdict(list)
    for r in rows:
        if r['kind'] == 'item' and r['short_en']:
            by_short[r['short_en']].append(r['jp_forms'])
    dups = sorted(k for k, v in by_short.items() if len(v) > 1)
    if dups:
        A(f'- Menu labels used by more than one item: `{dups}`')
        for k in dups:
            A(f'  - `{k}`: ' + ', '.join(by_short[k]) + ' — they need distinct short labels (full prose names already differ).')
    else:
        A('- No item menu label is shared by two different items.')
    nfull = sum(1 for r in rows if r['kind'] == 'item' and r['en'] and r['short_en']
                and r['en'] != r['short_en'])
    A(f'- {nfull} items have a full prose name (`en`) longer than the menu label (`short_en`), e.g.')
    A('  EvoMoss / Evolution Moss, CopSW / Copper Sword, Ice Crown / Crystal Crown. The board treats')
    A('  the menu label as the frozen 6-cell short form (byte budget) and `en` as the canon name for')
    A('  descriptions and dialogue. s75 rewrote every prose description/dialogue item mention from')
    A('  `en`, no bracketed kana reading; legacy menu labels stay in `short_en` for Phase 4.')
    A('- 55 legacy item descriptions printed a bracketed second name after `@[10]` (TERM-COHERENCE-1);')
    A('  the Phase 3 rewrite opens with `en` and drops the bracket.')
    A('')
    A('## 4. Glossary terms waiting for your call\n')
    for g in gloss:
        if g[1] == 'term' and g[6] == 'needs-user':
            A(f"- `{g[2]}` → **{g[3]}** ({g[5]})")
    A('- 念波 → **Psi** (frozen HUD tile label `menu_esp`), まじない → **Charm**, 経験 → **EXP**,')
    A('  かまえ → **stance**, 先制攻撃 → **strikes first**. These follow the frozen labels/legacy majority.')
    A('- Phase 3 pinned the five country seals (`Yua\'s/Aus\'s/Karia\'s/Ameri\'s/Shia\'s seal`) and')
    A('  `コマ要塞` → **Koma Fortress**; these now have zero term drift in `final_en.tsv`.')
    A('## 5. Template families\n')
    nt = sum(1 for g in gloss if g[1] == 'template')
    ntie = sum(1 for g in gloss if g[1] == 'template' and g[6] == 'proposed:tie')
    A(f'- {nt} battle/system message families have more than one legacy English shape; the glossary')
    A(f'  records the most frequent legacy shape as the proposed canonical template ({ntie} without a')
    A('  clear majority, marked `proposed:tie`). These need a rewrite-era pass, not a blocking decision.')
    A('')
    A('## 6. Honorifics and legacy defects (measured, not approved)\n')
    A('- Style rule: no Japanese honorifics (`-san/-sama/-dono/-chan/-kun/-senpai`) except `Gheel-sama` when a')
    A('  minion speaks to him (the maintainer, 2026-12-19; the lines are in `style_allowlist.tsv`), and no `Mr./Mrs./Ms.`')
    A('  in the rewrite; `Lord` stays for さま/どの where it is a rank, plain `miss/young lady` is allowed')
    A('  as English address for おじょうさん.')
    A('')
    A('## 7. Board totals\n')
    c = collections.Counter(r['kind'] for r in rows)
    A('  ' + ', '.join(f'{k} {v}' for k, v in sorted(c.items())))
    A('')
    (outdir / 'canon_review.md').write_text('\n'.join(L) + '\n', encoding='utf-8')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--out-dir', default=str(REWRITE))
    a = ap.parse_args()
    build(pathlib.Path(a.out_dir))


# ---------------------------------------------------------------------------------------------
# Shared helpers for the Phase 2 gates (name_canon_all, name_presence, style_gate)
# ---------------------------------------------------------------------------------------------

def word_rx(s, plural=False):
    """Whole-token match: a name never matches inside a longer word (Alma != Karma, Banir != Banirx).
    With plural=True a trailing s/es is accepted (Evil King -> evil kings)."""
    tail = r'(?:s|es)?' if plural else ''
    return re.compile(r'(?<![A-Za-z0-9])' + re.escape(s) + tail + r'(?![A-Za-z0-9])', re.I)


def norm_en(en):
    """Unit English with the pipeline's literal markup turned into spaces so a name right after
    \n or {1A} still sits on a word boundary."""
    s = en.replace(chr(92) + 'n', ' ').replace('[1B]', ' ')
    s = re.sub(r'\{[0-9A-Fa-f]{2}\}', ' ', s)
    return re.sub(r'\s+', ' ', s)


def load_work(work=None, units=None):
    """Target English per unit: explicit --work TSV (unit_id, en columns) > final_en.tsv if present
    > the legacy English shipped in units.tsv. Returns (label, units-with-en)."""
    units = units if units is not None else load_units()
    if work is None:
        p = REWRITE / 'final_en.tsv'
        if p.exists():
            work = p
    if work is None:
        return 'legacy units.tsv legacy_en_hint', units
    work = pathlib.Path(work)
    lines = work.read_text(encoding='utf-8').replace('\r', '').splitlines()
    head = lines[0].split('\t')
    if 'unit_id' not in head or 'en' not in head:
        raise SystemExit(f'{work}: expected a header with unit_id and en columns (rewrite final_en format)')
    iu, ie = head.index('unit_id'), head.index('en')
    m = {}
    for ln in lines[1:]:
        f = ln.split('\t')
        if len(f) > max(iu, ie):
            m[f[iu]] = f[ie]
    missing = [u['unit_id'] for u in units if u['unit_id'] not in m]
    if missing:
        raise SystemExit(f'{work}: {len(missing)} unit_id(s) missing (e.g. {missing[0]}); '
                         f'coverage is Phase 3 exit, not a default')
    out = []
    for u in units:
        v = dict(u)
        v['en'] = m[u['unit_id']]
        out.append(v)
    return f'work {work}', out


def table_expectation(board):
    """JP surface -> (expected EN, kind, entity_id) for table rows that print one name."""
    exp = {}
    for r in board:
        for s in [x for x in r['jp_forms'].split('|') if x]:
            exp.setdefault(s, (r, r))
    return exp
