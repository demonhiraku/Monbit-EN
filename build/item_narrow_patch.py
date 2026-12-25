#!/usr/bin/env python3
"""Narrow proportional item-name font + card-RAM bank $7F table (s86d, ITEM-NAMES-NARROW-1).

All four item menus (Items, Equip, Shop, Battle Items) draw `$38A5` through `$7AC0 -> $76FE`.
This tool builds `build/bank7f.bin` (8,192 B, loaded from Track-2 LBA 25300 into card-RAM
bank $7F at boot) and patches the unique 16-B `$7AC0` routine in `build/t2_en_disc.bin` so
every item menu displays full English item names in a crisp narrow proportional font (0 extra
VRAM tiles, 0 WRAM buffer changes, 0 extra CD sectors).

Bank $7F layout (MPR5 = $A000-$BFFF):
  $A000-$A0FF  item_ptr_lo[0..255]  (indexed by item ID $385E = 1..177)
  $A100-$A1FF  item_ptr_hi[0..255]
  $A200-$ADFF  NUL-terminated ASCII item names (177 entries)
  $AE00-$AE5F  narrow proportional advance widths (96 B, ASCII $20..$7F)
  $B000-$B5FF  narrow proportional 1bpp font bitmaps (96 x 16 = 1,536 B, baseline row 11)
  $B800        build/helpers/itembank.bin ($B800 jmp b7f_glyph, $B803 jmp b7f_start)

Usage:
  python build/item_narrow_patch.py --build          # -> build/bank7f.bin
  python build/item_narrow_patch.py --check          # read-only check of built disc hook
  python build/item_narrow_patch.py --write          # patch $7AC0 in build/t2_en_disc.bin
  python build/item_narrow_patch.py --gate           # full built-disc byte + table gate
"""
from __future__ import annotations

import argparse
import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
JP_TRACK = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
CANON_TSV = ROOT / 'build/tr/rewrite/canon_names.tsv'
ITEMBANK_BIN = ROOT / 'build/helpers/itembank.bin'
ITEMDRAW_BIN = ROOT / 'build/helpers/itemdraw.bin'
BANK7F_OUT = ROOT / 'build/bank7f.bin'
DISC_DEFAULT = ROOT / 'build/t2_en_disc.bin'

SECTOR = 2352
HEADER = 16
DATA = 2048
TRACK_LBA0 = 230
ITEM_LBA = 25300
BANK_BASE = 0xA000
BANK_SIZE = 0x2000

ADPCM_BASE_UD = 0x86000
ADPCM_ITEMS_UD = 0x950C0
MAX_ITEM_ID = 177
MAX_INK_PX = 72          # Items/Equip VWF row canvas wraps at 9 tiles = 72 px (x=176..247)

STOCK_7AC0 = bytes.fromhex('a9a58579a938857a5ada20fe76fa7a60')
PATCH_7AC0 = bytes.fromhex('eaea2019795ada20fe76fa7a60002000')
ANCHOR_PRE = bytes.fromhex('b0360f0060')      # bytes immediately before $7AC0
ANCHOR_POST = bytes.fromhex('9c5f3820')       # bytes immediately after $7ACF

# Light full-word trims ONLY for the few canon names whose narrow ink width exceeds 74 px.
MENU_OVERRIDES = {
    "Champion's Iron Mask": "Champion's Mask",
    "Great Priest's Armor": "Priest's Armor",
    "Great Priest's Shield": "Priest's Shield",
    "Great Priest's Sword": "Priest's Sword",
    "Great Priest's Cape": "Priest's Cape",
    "Great Priest's Helm": "Priest's Helm",
    'Anti-Evil Arrowhead': 'Bane Arrowhead',
    'Sword of Holy Flame': 'Holy Flame Blade',
    "Princess's Earring": 'Princess Earring',
    "Traveler's Clothes": 'Traveler Clothes',
    'Falcon Boomerang': 'FalconBoomerang',
}

# Crisp proportional 1bpp bitmaps aligned to Spleen font8x16.bin vertical metrics:
#   uppercase A-Z & digits 0-9: rows 2..11 (10 px)
#   lowercase x-height:         rows 5..11 (7 px)
#   ascenders b,d,f,h,k,l,t:    rows 2..11 (10 px)
#   descenders g,j,p,q,y:       rows 5..14 (10 px)
# Format: (advance_px, dict_or_list_of_row_strings_top_at_row0).
# Each row string uses '#' for ink; left-justified in the 8-bit glyph byte (bit 7 = x=0).
_RAW_GLYPHS: dict[str, tuple[int, list[str]]] = {
    ' ': (3, []),
    # --- Uppercase (rows 2..11) ---
    'A': (5, ['....', '....', '.##.', '#..#', '#..#', '#..#', '####', '#..#', '#..#', '#..#', '#..#', '#..#']),
    'B': (5, ['....', '....', '###.', '#..#', '#..#', '#..#', '###.', '#..#', '#..#', '#..#', '#..#', '###.']),
    'C': (5, ['....', '....', '.##.', '#..#', '#...', '#...', '#...', '#...', '#...', '#...', '#..#', '.##.']),
    'D': (5, ['....', '....', '###.', '#..#', '#..#', '#..#', '#..#', '#..#', '#..#', '#..#', '#..#', '###.']),
    'E': (5, ['....', '....', '####', '#...', '#...', '#...', '###.', '#...', '#...', '#...', '#...', '####']),
    'F': (5, ['....', '....', '####', '#...', '#...', '#...', '###.', '#...', '#...', '#...', '#...', '#...']),
    'G': (5, ['....', '....', '.##.', '#..#', '#...', '#...', '#.##', '#..#', '#..#', '#..#', '#..#', '.###']),
    'H': (5, ['....', '....', '#..#', '#..#', '#..#', '#..#', '####', '#..#', '#..#', '#..#', '#..#', '#..#']),
    'I': (4, ['...',  '...',  '###',  '.#.',  '.#.',  '.#.',  '.#.',  '.#.',  '.#.',  '.#.',  '.#.',  '###']),
    'J': (5, ['....', '....', '..##', '...#', '...#', '...#', '...#', '...#', '...#', '#..#', '#..#', '.##.']),
    'K': (5, ['....', '....', '#..#', '#..#', '#.#.', '#.#.', '##..', '#.#.', '#.#.', '#..#', '#..#', '#..#']),
    'L': (5, ['....', '....', '#...', '#...', '#...', '#...', '#...', '#...', '#...', '#...', '#...', '####']),
    'M': (6, ['.....', '.....', '#...#', '##.##', '##.##', '#.#.#', '#.#.#', '#...#', '#...#', '#...#', '#...#', '#...#']),
    'N': (5, ['....', '....', '#..#', '##.#', '##.#', '#.##', '#.##', '#..#', '#..#', '#..#', '#..#', '#..#']),
    'O': (5, ['....', '....', '.##.', '#..#', '#..#', '#..#', '#..#', '#..#', '#..#', '#..#', '#..#', '.##.']),
    'P': (5, ['....', '....', '###.', '#..#', '#..#', '#..#', '###.', '#...', '#...', '#...', '#...', '#...']),
    'Q': (5, ['....', '....', '.##.', '#..#', '#..#', '#..#', '#..#', '#..#', '#..#', '#.##', '#..#', '.###']),
    'R': (5, ['....', '....', '###.', '#..#', '#..#', '#..#', '###.', '#.#.', '#.#.', '#..#', '#..#', '#..#']),
    'S': (5, ['....', '....', '.###', '#...', '#...', '#...', '.##.', '...#', '...#', '...#', '...#', '###.']),
    'T': (4, ['...',  '...',  '###',  '.#.',  '.#.',  '.#.',  '.#.',  '.#.',  '.#.',  '.#.',  '.#.',  '.#.']),
    'U': (5, ['....', '....', '#..#', '#..#', '#..#', '#..#', '#..#', '#..#', '#..#', '#..#', '#..#', '.##.']),
    'V': (5, ['....', '....', '#..#', '#..#', '#..#', '#..#', '#..#', '#..#', '#..#', '.##.', '.##.', '..#.']),
    'W': (6, ['.....', '.....', '#...#', '#...#', '#...#', '#...#', '#...#', '#.#.#', '#.#.#', '##.##', '##.##', '#...#']),
    'X': (5, ['....', '....', '#..#', '#..#', '#..#', '.##.', '.##.', '.##.', '#..#', '#..#', '#..#', '#..#']),
    'Y': (5, ['....', '....', '#..#', '#..#', '#..#', '#..#', '.##.', '.##.', '.##.', '.##.', '.##.', '.##.']),
    'Z': (5, ['....', '....', '####', '...#', '...#', '..#.', '..#.', '.#..', '.#..', '#...', '#...', '####']),
    # --- Lowercase (x-height rows 5..11, asc 2..11, desc 5..14) ---
    'a': (5, ['....', '....', '....', '....', '....', '.##.', '...#', '...#', '.###', '#..#', '#..#', '.###']),
    'b': (5, ['....', '....', '#...', '#...', '#...', '###.', '#..#', '#..#', '#..#', '#..#', '#..#', '###.']),
    'c': (4, ['...',  '...',  '...',  '...',  '...',  '.##',  '#..',  '#..',  '#..',  '#..',  '#..',  '.##']),
    'd': (5, ['....', '....', '...#', '...#', '...#', '.###', '#..#', '#..#', '#..#', '#..#', '#..#', '.###']),
    'e': (5, ['....', '....', '....', '....', '....', '.##.', '#..#', '#..#', '####', '#...', '#...', '.##.']),
    'f': (4, ['...',  '...',  '..#',  '.#.',  '.#.',  '###',  '.#.',  '.#.',  '.#.',  '.#.',  '.#.',  '.#.']),
    'g': (5, ['....', '....', '....', '....', '....', '.###', '#..#', '#..#', '#..#', '#..#', '#..#', '.###', '...#', '...#', '.##.']),
    'h': (5, ['....', '....', '#...', '#...', '#...', '###.', '#..#', '#..#', '#..#', '#..#', '#..#', '#..#']),
    'i': (2, ['.',    '.',    '.',    '#',    '.',    '#',    '#',    '#',    '#',    '#',    '#',    '#']),
    'j': (3, ['..',   '..',   '..',   '.#',   '..',   '.#',   '.#',   '.#',   '.#',   '.#',   '.#',   '.#',   '.#',   '.#',   '#.']),
    'k': (5, ['....', '....', '#...', '#...', '#...', '#..#', '#.#.', '##..', '#.#.', '#..#', '#..#', '#..#']),
    'l': (3, ['..',   '..',   '#.',   '#.',   '#.',   '#.',   '#.',   '#.',   '#.',   '#.',   '#.',   '.#']),
    'm': (6, ['.....', '.....', '.....', '.....', '.....', '##.#.', '#.#.#', '#.#.#', '#.#.#', '#.#.#', '#.#.#', '#.#.#']),
    'n': (5, ['....', '....', '....', '....', '....', '###.', '#..#', '#..#', '#..#', '#..#', '#..#', '#..#']),
    'o': (5, ['....', '....', '....', '....', '....', '.##.', '#..#', '#..#', '#..#', '#..#', '#..#', '.##.']),
    'p': (5, ['....', '....', '....', '....', '....', '###.', '#..#', '#..#', '#..#', '#..#', '#..#', '###.', '#...', '#...', '#...']),
    'q': (5, ['....', '....', '....', '....', '....', '.###', '#..#', '#..#', '#..#', '#..#', '#..#', '.###', '...#', '...#', '...#']),
    'r': (4, ['...',  '...',  '...',  '...',  '...',  '#.#',  '##.',  '#..',  '#..',  '#..',  '#..',  '#..']),
    's': (5, ['....', '....', '....', '....', '....', '.###', '#...', '#...', '.##.', '...#', '...#', '###.']),
    't': (4, ['...',  '...',  '.#.',  '.#.',  '.#.',  '###',  '.#.',  '.#.',  '.#.',  '.#.',  '.#.',  '..#']),
    'u': (5, ['....', '....', '....', '....', '....', '#..#', '#..#', '#..#', '#..#', '#..#', '#..#', '.###']),
    'v': (5, ['....', '....', '....', '....', '....', '#..#', '#..#', '#..#', '#..#', '.##.', '.##.', '..#.']),
    'w': (6, ['.....', '.....', '.....', '.....', '.....', '#...#', '#...#', '#...#', '#.#.#', '#.#.#', '##.##', '#...#']),
    'x': (5, ['....', '....', '....', '....', '....', '#..#', '#..#', '.##.', '.##.', '.##.', '#..#', '#..#']),
    'y': (5, ['....', '....', '....', '....', '....', '#..#', '#..#', '#..#', '#..#', '#..#', '#..#', '.###', '...#', '...#', '.##.']),
    'z': (5, ['....', '....', '....', '....', '....', '####', '...#', '..#.', '..#.', '.#..', '#...', '####']),
    # --- Digits (rows 2..11) ---
    '0': (5, ['....', '....', '.##.', '#..#', '#..#', '#.##', '#.##', '##.#', '##.#', '#..#', '#..#', '.##.']),
    '1': (4, ['...',  '...',  '.#.',  '##.',  '.#.',  '.#.',  '.#.',  '.#.',  '.#.',  '.#.',  '.#.',  '###']),
    '2': (5, ['....', '....', '.##.', '#..#', '...#', '...#', '..#.', '.#..', '#...', '#...', '#...', '####']),
    '3': (5, ['....', '....', '###.', '...#', '...#', '...#', '.##.', '...#', '...#', '...#', '...#', '###.']),
    '4': (5, ['....', '....', '..#.', '.##.', '#.#.', '#.#.', '#.#.', '####', '..#.', '..#.', '..#.', '..#.']),
    '5': (5, ['....', '....', '####', '#...', '#...', '#...', '###.', '...#', '...#', '...#', '...#', '###.']),
    '6': (5, ['....', '....', '.##.', '#...', '#...', '#...', '###.', '#..#', '#..#', '#..#', '#..#', '.##.']),
    '7': (5, ['....', '....', '####', '...#', '...#', '..#.', '..#.', '.#..', '.#..', '.#..', '.#..', '.#..']),
    '8': (5, ['....', '....', '.##.', '#..#', '#..#', '#..#', '.##.', '#..#', '#..#', '#..#', '#..#', '.##.']),
    '9': (5, ['....', '....', '.##.', '#..#', '#..#', '#..#', '.###', '...#', '...#', '...#', '...#', '.##.']),
    # --- Punctuation ---
    "'": (2, ['.', '#', '#', '#']),
    '-': (4, ['...', '...', '...', '...', '...', '...', '###']),
    '.': (2, ['.', '.', '.', '.', '.', '.', '.', '.', '.', '.', '#', '#']),
    ',': (3, ['..', '..', '..', '..', '..', '..', '..', '..', '..', '..', '.#', '.#', '#.']),
    '!': (2, ['.', '.', '#', '#', '#', '#', '#', '#', '#', '.', '#', '#']),
    '?': (5, ['....', '....', '.##.', '#..#', '...#', '...#', '..#.', '.#..', '.#..', '....', '.#..', '.#..']),
    ':': (2, ['.', '.', '.', '.', '.', '#', '#', '.', '.', '.', '#', '#']),
    ';': (3, ['..', '..', '..', '..', '..', '.#', '.#', '..', '..', '..', '.#', '.#', '#.']),
    '(': (3, ['..', '..', '.#', '#.', '#.', '#.', '#.', '#.', '#.', '#.', '#.', '.#']),
    ')': (3, ['..', '..', '#.', '.#', '.#', '.#', '.#', '.#', '.#', '.#', '.#', '#.']),
    '/': (5, ['....', '....', '...#', '...#', '...#', '..#.', '..#.', '.#..', '.#..', '#...', '#...', '#...']),
    '&': (5, ['....', '....', '.##.', '#..#', '#..#', '.##.', '#.#.', '#.##', '#..#', '#..#', '#..#', '.###']),
    '+': (4, ['...', '...', '...', '...', '...', '.#.', '###', '.#.']),
    '"': (4, ['...', '#.#', '#.#', '#.#']),
    '_': (5, ['....', '....', '....', '....', '....', '....', '....', '....', '....', '....', '....', '####']),
}


def build_font() -> tuple[bytes, bytes]:
    """Return (widths_96B, bitmaps_1536B) for ASCII $20..$7F."""
    widths = bytearray(96)
    bitmaps = bytearray(96 * 16)
    for code in range(0x20, 0x80):
        ch = chr(code)
        adv, rows = _RAW_GLYPHS.get(ch, (5, []))
        widths[code - 0x20] = adv
        base = (code - 0x20) * 16
        for r, s in enumerate(rows[:16]):
            val = 0
            for c, px in enumerate(s[:8]):
                if px == '#':
                    val |= 0x80 >> c
            bitmaps[base + r] = val
    return bytes(widths), bytes(bitmaps)


def text_px(s: str, widths: bytes) -> int:
    """Total advance width in px."""
    return sum(widths[ord(c) - 0x20] for c in s)


def ink_px(s: str, widths: bytes) -> int:
    """Ink span in px (total advance minus trailing 1-px gap on last glyph)."""
    if not s:
        return 0
    return text_px(s, widths) - 1


def load_item_names() -> list[tuple[int, str, str]]:
    """Read all 177 item IDs from pristine ADPCM table and pair with canon English names."""
    jp_raw = JP_TRACK.read_bytes()
    ud = b''.join(jp_raw[i + HEADER:i + HEADER + DATA] for i in range(0, len(jp_raw), SECTOR))
    canon: dict[str, str] = {}
    with CANON_TSV.open(encoding='utf-8', newline='') as fh:
        for r in csv.DictReader(fh, delimiter='\t', quoting=csv.QUOTE_NONE):
            if r['kind'] == 'item':
                for jf in r['jp_forms'].split('|'):
                    canon[jf.strip()] = r['en']
    out: list[tuple[int, str, str]] = []
    for item_id in range(1, MAX_ITEM_ID + 1):
        rec = ud[ADPCM_ITEMS_UD + item_id * 7:ADPCM_ITEMS_UD + (item_id + 1) * 7]
        ptr = rec[0] | (rec[1] << 8)
        s_off = ADPCM_BASE_UD + ptr
        raw_s = ud[s_off:s_off + 20]
        jp = raw_s[:raw_s.find(0)].decode('cp932')
        if jp not in canon:
            raise SystemExit(f'FATAL: item {item_id} {jp!r} missing from canon_names.tsv')
        en = canon[jp]
        en = MENU_OVERRIDES.get(en, en)
        if not all(0x20 <= ord(c) < 0x80 for c in en):
            raise SystemExit(f'FATAL: item {item_id} {en!r} contains non-ASCII char')
        out.append((item_id, jp, en))
    return out


def build_bank7f() -> tuple[bytes, list[tuple[int, str, str]]]:
    widths, bitmaps = build_font()
    items = load_item_names()
    over = [(i, en, text_px(en, widths)) for i, _, en in items if text_px(en, widths) > MAX_INK_PX]
    if over:
        for i, en, px in over:
            print(f'OVER {i:3d}: {px}px > {MAX_INK_PX}px  {en!r}', file=sys.stderr)
        raise SystemExit(f'FATAL: {len(over)} item name(s) exceed {MAX_INK_PX} px')

    bank = bytearray(BANK_SIZE)
    cur = 0x0200                      # $A200: packed NUL-terminated strings
    for item_id, _, en in items:
        enc = en.encode('ascii') + b'\x00'
        if cur + len(enc) > 0x0E00:   # must end before $AE00 widths table
            raise SystemExit(f'FATAL: item strings exceed $A200-$ADFF at id {item_id}')
        addr = BANK_BASE + cur
        bank[item_id] = addr & 0xFF
        bank[0x0100 + item_id] = addr >> 8
        bank[cur:cur + len(enc)] = enc
        cur += len(enc)

    bank[0x0E00:0x0E60] = widths
    bank[0x1000:0x1600] = bitmaps
    if not ITEMBANK_BIN.exists():
        raise SystemExit(f'FATAL: {ITEMBANK_BIN} missing — assemble build/helpers/itembank.asm')
    code = ITEMBANK_BIN.read_bytes()
    if len(code) > 0x0800:
        raise SystemExit(f'FATAL: itembank.bin is {len(code)} B (> 2048 B)')
    bank[0x1800:0x1800 + len(code)] = code
    return bytes(bank), items


def _read_ud(raw: bytes, lba: int, nbytes: int) -> bytes:
    out = bytearray()
    cur, rem = lba, nbytes
    while rem > 0:
        off = (TRACK_LBA0 + cur) * SECTOR + HEADER
        take = min(DATA, rem)
        out.extend(raw[off:off + take])
        rem -= take
        cur += 1
    return bytes(out)


def _find_7ac0(raw: bytes) -> tuple[int, str]:
    """Return (user_data_offset, state) for the unique $7AC0 routine inside raw Track 2."""
    ud = b''.join(raw[i + HEADER:i + HEADER + DATA] for i in range(0, len(raw), SECTOR))
    stock_hits = []
    pos = 0
    while True:
        i = ud.find(STOCK_7AC0, pos)
        if i < 0:
            break
        if ud[i - 5:i] == ANCHOR_PRE and ud[i + 16:i + 20] == ANCHOR_POST:
            stock_hits.append(i)
        pos = i + 1
    patch_hits = []
    pos = 0
    while True:
        i = ud.find(PATCH_7AC0, pos)
        if i < 0:
            break
        if ud[i - 5:i] == ANCHOR_PRE and ud[i + 16:i + 20] == ANCHOR_POST:
            patch_hits.append(i)
        pos = i + 1
    if len(stock_hits) == 1 and not patch_hits:
        return stock_hits[0], 'stock'
    if len(patch_hits) == 1 and not stock_hits:
        return patch_hits[0], 'patched'
    raise SystemExit(f'FATAL: ambiguous $7AC0 anchors (stock={stock_hits}, patched={patch_hits})')


def _write_ud_bytes(raw: bytearray, ud_off: int, data: bytes) -> None:
    for k, b in enumerate(data):
        sec, rem = divmod(ud_off + k, DATA)
        raw[sec * SECTOR + HEADER + rem] = b


def cmd_build() -> int:
    bank, items = build_bank7f()
    widths = bank[0x0E00:0x0E60]
    BANK7F_OUT.write_bytes(bank)
    widest = max((ink_px(en, widths), en) for _, _, en in items)
    str_end = 0xA200 + sum(len(en) + 1 for _, _, en in items)
    print(f'wrote {BANK7F_OUT.relative_to(ROOT)} ({len(bank)} B): '
          f'{len(items)} items ($A200..${str_end - 1:04X}, {str_end - 0xA200} B), '
          f'widest={widest[1]!r} ({widest[0]}/{MAX_INK_PX} px ink)')
    return 0


def cmd_check_or_write(disc_path: pathlib.Path, write: bool) -> int:
    raw = bytearray(disc_path.read_bytes())
    ud_off, state = _find_7ac0(raw)
    if state == 'patched':
        print(f'item_narrow $7AC0 (ud {ud_off:#x}): already patched')
        return 0
    if not write:
        print(f'item_narrow $7AC0 (ud {ud_off:#x}): stock (would patch 16 B)')
        return 0
    _write_ud_bytes(raw, ud_off, PATCH_7AC0)
    disc_path.write_bytes(raw)
    print(f'item_narrow $7AC0 (ud {ud_off:#x}): patched 16 B -> jsr $7919 (idx 4) + dummy $7ACE')
    return 0


def cmd_gate(disc_path: pathlib.Path) -> int:
    fails: list[str] = []
    if not disc_path.exists():
        print(f'FAIL item_narrow: missing {disc_path}')
        return 1
    raw = disc_path.read_bytes()
    ref_bank, items = build_bank7f()
    widths = ref_bank[0x0E00:0x0E60]

    # 1. ITEM_LBA metadata cell at bank $68 $CBF4-$CBF6
    ipl = _read_ud(raw, 1, 14)
    b68_lba = int.from_bytes(ipl[:3], 'big')
    b68 = _read_ud(raw, b68_lba, BANK_SIZE)
    cell = int.from_bytes(b68[0x0BF4:0x0BF7], 'big')
    if cell != ITEM_LBA:
        fails.append(f'bank-$68 $CBF4 ITEM_LBA = {cell}, expected {ITEM_LBA}')

    # 2. bank $7F on disc matches build/bank7f.bin byte-for-byte
    disc_b7f = _read_ud(raw, ITEM_LBA, BANK_SIZE)
    if disc_b7f != ref_bank:
        diffs = sum(1 for a, b in zip(disc_b7f, ref_bank) if a != b)
        fails.append(f'LBA {ITEM_LBA}..{ITEM_LBA+3} differs from generated bank7f.bin ({diffs} B)')

    # 3. $7AC0 hook patched & anchored
    try:
        ud_off, state = _find_7ac0(raw)
        if state != 'patched':
            fails.append(f'$7AC0 (ud {ud_off:#x}) is still stock')
    except SystemExit as exc:
        fails.append(str(exc))

    # 4. itemdraw.bin resident at bank $68 $C9A0 and dispatch entries 4 & C
    idraw = ITEMDRAW_BIN.read_bytes()
    if b68[0x09A0:0x09A0 + len(idraw)] != idraw:
        fails.append('bank-$68 $C9A0 != build/helpers/itemdraw.bin')
    idx4 = b68[0x0D1E + 8] | (b68[0x0D1E + 9] << 8)
    idxC = b68[0x0D1E + 24] | (b68[0x0D1E + 25] << 8)
    if idx4 != 0xC9BF:
        fails.append(f'dispatch index 4 = ${idx4:04X}, expected $C9BF')
    if idxC != 0xC99F:
        fails.append(f'dispatch index C = ${idxC:04X}, expected $C99F')

    # 5. Decode every item string straight off the built disc's bank $7F
    bad_items = 0
    for item_id, _, want in items:
        ptr = disc_b7f[item_id] | (disc_b7f[0x0100 + item_id] << 8)
        off = ptr - BANK_BASE
        nul = disc_b7f.find(b'\x00', off)
        got = disc_b7f[off:nul].decode('ascii', errors='replace') if nul >= 0 else ''
        if got != want or text_px(got, widths) > MAX_INK_PX:
            bad_items += 1
            if bad_items <= 5:
                fails.append(f'item {item_id}: got {got!r} ({text_px(got, widths)} px adv), want {want!r}')

    if fails:
        for f in fails:
            print(f'FAIL item_narrow: {f}')
        return 1
    widest = max((text_px(en, widths), en) for _, _, en in items)
    print(f'PASS item_narrow: bank $7F at LBA {ITEM_LBA} ({BANK_SIZE} B), '
          f'177/177 items <= {MAX_INK_PX} px adv (widest {widest[1]!r} = {widest[0]} px), '
          f'$7AC0 hooked, dispatch 4/C -> $C9C0/$C9A0')
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--build', action='store_true')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--gate', action='store_true')
    ap.add_argument('--disc', default=str(DISC_DEFAULT))
    a = ap.parse_args()
    disc = pathlib.Path(a.disc)
    if a.build:
        return cmd_build()
    if a.write:
        return cmd_check_or_write(disc, write=True)
    if a.check:
        return cmd_check_or_write(disc, write=False)
    if a.gate:
        return cmd_gate(disc)
    ap.print_help()
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
