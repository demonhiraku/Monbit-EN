"""Field-menu / save-list labels: draw English words where the JP composer drew kana.

WHY A SECOND WRITER AND NOT PLAIN ASCII
  Each label is 3 cells wide (the row-5 seal line is 7). The page's bold ASCII is 8 px a glyph, so
  3 cells hold 3 letters - "Magic", "Stats", "Equip", "Mode" do not fit. So each label's word is
  rendered with the shared 4x7 font (`tr/name_font4x7.py`: 5 px pitch, 5 px m/w, 3 px i/l/t) and
  sliced into 8-px cells, exactly like the place names at ud 0x89071. The row bytes stay the same
  length, padded with the space code $20 that the JP rows already use.

THE TILE BUDGET (measured, `--census`)
  Byte b in a drawn row draws tile b+$80 from the resident page. The page has 256 cells; a cell is
  only safe to repaint if no string that is still drawn reaches it. `--census` walks every drawn row
  in the UI clusters - a row is a text run between `FE` opcodes, so the plain `FE 21` rows, the
  flag-tested rows (`FE F9 ...`, the shop/attack lists) and the row that OPENS a block (no leading
  FE, the magic list) all count - and adds the three users a row walk cannot see: all of $20-$7E
  (item names reach the page as ASCII), the six place-name fields at ud `0x89071`, and the
  companion name `8F 19 11 99` that `FC b5 36` draws out of RAM at `$36B5`. Everything left is the
  pool - blank cell or not, dakuten block or not (s55: 93 cells once the art rows are rewritten).
  The pool is *declared*, never guessed: `--allow-wide` names it, and `--gate` re-derives the census
  from the built disc and FAILS if an allocated code appears in a live row.

  WHY THE OLD CENSUS UNDER-MEASURED (s55, CENSUS-1): it trusted only `FE 21`, so it missed
  `FE <opcode>` rows and block-opening rows. Measured on ud 0x89000-0x897FF: パンチ (0x89449),
  すばやさ (0x89173) and なめる (0x8945F) draw $14/$BD/$C5 - three cells the s54 art had borrowed -
  and `のろいとく` (0x89561) draws $C4 from the row that opens its block, which is the `k` the
  field menu's top-right list showed.

  python build/menu_labels_patch.py --census            # what is live on the page, and the pool
  python build/menu_labels_patch.py --check             # ledger + widths + ASCII art, writes nothing
  python build/menu_labels_patch.py --check --allow-wide
  python build/menu_labels_patch.py --write --allow-wide
  python build/menu_labels_patch.py --gate              # reads the BUILT disc
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build' / 'tr'))
import page_font as PF          # noqa: E402

DISC = ROOT / 'build/t2_en_disc.bin'
JP_TRACK = PF.JP_TRACK
TSV = ROOT / 'build/tr/menu_labels.tsv'

DATA, SECTOR, HEADER = PF.DATA, PF.SECTOR, PF.HEADER
PAGE_UD = PF.PAGE_UD
PAD = 0x20                 # the space code the JP rows already pad with (its cell is blank)
TOP = 1                    # glyph rows 1-7: the stock kana's baseline is row 7
OPCODES = {0xF2, 0xF4, 0xF9, 0xFB, 0xFC, 0xFD, 0xFE, 0xFF}
ASCII_LIVE = range(0x20, 0x7F)     # item names reach the page as ASCII -> these cells are never free
# Rows live in three runs of the UI block; a composer row found outside them is a false positive
# (code that happens to read `FE 21`), so the census only trusts these.
CLUSTERS = ((0x89000, 0x89800), (0x8DC00, 0x8E200))
# The dakuten katakana block. It is no longer a special case in `pool()` (the wide pool admits any
# cell no live string draws), but it is still the cheapest, densest source of spare cells, and
# `--census` reports it so a future writer can see where the room is. Two of its cells are live:
#   $11 ブ - the companion's name `マーブル` = 8F 19 11 99 sits in RAM at $36B5 and is drawn through
#            `FC b5 36` (ud 0x8921D, 0x89331); it is still Japanese in the EN build.
#   $0E ド - four place-name fields (ud 0x89071) draw it.
DAKUTEN = [c for c in range(0x01, 0x19)]
KEEP_LIVE = set()          # s85: $0E (ド) and $11 (ブ) are no longer drawn (place names + dragon_fruit English; Marble via name4x7)
# s84 PARTY-NAMES-1 draws Marble from constant at $DFFA into RUNTIME_OWNED tiles $88-$8B,
# so Marble's old kana codes `8F 19 11 99` are no longer drawn on the resident page.
FC_NAME_CODES = frozenset()
# LAID BLOCKS (s84, MENU-ROWS-1). The drawer moves down HALF a row (8 px) per `FE`, so every row needs its two
# `FE`s: an English word that borrowed one pulled all later rows of its box up 8 px (the maintainer's Charm master box:
# Raise/Curse touching). These boxes are therefore rebuilt whole, in the JP block's own bytes: each row
# `<opcodes> <text> FE FE`, the last one ending in a single `FE` (the drawer needs one to end the line and
# nothing is drawn under it). Value = ud of the first row byte; the block ends at the JP `FE FE FF`.
LAID = (0x8918C, 0x8941F, 0x89553, 0x8968F, 0x896AB, 0x89728)

# The six 6-cell place-name fields the field-menu panel draws (ud 0x89071) - six rows, no `FE 21`.
PLACE_UD, PLACE_FIELDS, PLACE_LEN = 0x89071, 6, 6

# Cells a real screen draws even though NO string names them - the pool's only blind spot, and the
# reason the s55 place names first landed on the compass. Measured with `bat_crawl` over the 56
# states in build/states_in: a VISIBLE BAT references tile `code + $80` for these codes, while no
# drawn row (plain, flag-tested or block-opening), no place field and no `8F 19 11 99` reaches them.
#   $A0-$A5  the compass arrows, tiles $120-$125 (s52 had them in a comment; s55 proved them live)
#   $84 $93  chest/shop panel glyphs, referenced in 24 states
#   $BF $D6 $DB $E2 $EE   HUD/panel glyphs, referenced in 1-24 states
#   $F5-$F8 $FA           high-page glyphs, referenced in 5-48 states
#   $1B      the battle status panel's divider under LV (tile $9B, palette E, BAT row 9 cols 1-6).
#            Missed because no crawled state had the battle panel up; ATTR-ORBS put the orb art
#            there and the line became a row of 'cherries' (s56, battletextoverflowwithcherries.state
#            vs states_in/battle_pre_jp.ggs talked into battle: same BAT word E09B, JP pattern = a line).
#   $B0      the dragon attribute meter's empty 2-pip bar cell (`LDA #$B0` at ud 0x91A53, tile $130).
#            Missed because it is loaded by immediate in bank code, not by a composer row; place_names_patch
#            overwrote it with `Yourland`'s tail (`nd`), turning every empty bar into `ıdıdıdıdıd` (ATTR-PAGE-1).
# Subtract them from the pool: an inked tile is not a correct tile, and a cell a screen fetches is
# not free even when the text walk cannot see who asked for it.
ART_OWNED = frozenset({
    0x1B, 0x84, 0x93, 0xB0, 0xBF, 0xD6, 0xDB, 0xE2, 0xEE, 0xF5, 0xF6, 0xF7, 0xF8, 0xFA,
}) | frozenset(range(0xA0, 0xA6))

# VRAM tiles the game rewrites at runtime. `name4x7` uploads the packed player name to tiles
# $09C-$09F (code + $80) - helpers/name4x7.asm L49-50 `BASE_TILE $9C` / `VRAM_WORD $09C0`, and L259-282
# `n4_up` (L269) blasts the 128-byte payload there, plane 0, `jsr $4250` at L285, every time an
# `FC B0 36` row draws (the status panel, 237 sites). The cells are BLANK on the disc page, so the census used to call them free and the
# menu's first row drew the player's name over "Talk/Psi". They were reserved for the name in
# tr/name_width_plan_s44.md L35-37/L58 and listed off-limits in tr/menu_kana_translation_s47.md L100;
# this set is that rule, enforced. Gate fails if any label lands here.
#
# $80 (tile $100): the name-entry screen's banner col 21 is retargeted to "free tile $100"
# (romaji_name_patch.BAT_WORDS 0x0115 -> 0x0100, tr/s38_name_grid_map.tsv L102) and its painter
# stamps a banner slice there with paper planes. The field menu never reloads that tile, so after a
# NEW GAME the place name that owned $80 ("Yourland"'s Y) drew as a solid red block (s56, the maintainer's
# screenshot); a save load reloads the page and hid it. `romaji_page_codes()` re-derives this from
# the painter's own tables and the gates fail if it is not a subset of this set.
#
# $1A (tile $09A): the name-entry engine's BLANK code (s59 NAME-ENTRY-1). Bank $85 $A26B fills the name
# buffer $36B0 with $1A, $A28F tests "empty" against it, the Sp cell types it, and the field drawer
# $A2C5 draws every typed cell as tile = code + $80 - so the Sp cell draws tile $09A. The JP page holds
# a blank there; s54's art pool saw a pristine blank no composer row draws and gave it to "Talk"
# (pin 1A,CE,C4), so Sp drew "Ta" in the name field (build/tr/s59_nameentry/name_entry_bugs.md).
# $88-$8B and $E8-$EB (s84): the same packer's tiles for Marble's and the dragon's names (name4x7.asm TILE_MARBLE
# $108, TILE_DRAGON $168). Marble's old kana codes `8F 19 11 99` are no longer drawn.
RUNTIME_OWNED = {0x1A, 0x1C, 0x1D, 0x1E, 0x1F, 0x80} | set(range(0x88, 0x8C)) | set(range(0xE8, 0xEC))

BAT_WORDS_END = 0x0800      # the BAT is VRAM words $0000-$07FF (64x32); above it a word is tile data


def romaji_page_codes():
    """Page codes (tile - $80) whose VRAM tile the name-entry painter writes at run time.

    Read from romaji_name_patch's own tables, so a retarget there cannot slip past the census:
    glyph records (grid/banner/action tiles), BAT retargets (the tile a BAT word is pointed at),
    tile-data words (address >> 4), paper fills and the pad/Sp tiles. Only tiles inside the resident
    page ($080-$17F) can collide with a page cell.
    """
    import romaji_name_patch as R
    tiles = {t for grp in (R.GRID_CELLS, R.BANNER_CELLS, R.ACTION_CELLS) for t, _ in grp}
    for addr, word in R.BAT_WORDS:
        tiles.add(word & 0x7FF if addr < BAT_WORDS_END else addr >> 4)
    tiles |= {a >> 4 for a in R.PAPER_ADDRS}
    tiles |= {R.SP_TILE, R.PAD_TILE}
    return {t - 0x80 for t in tiles if 0x80 <= t < 0x80 + PF.NCODES}


def deframe(path):
    raw = pathlib.Path(path).read_bytes()
    return bytearray(b''.join(raw[o + HEADER:o + HEADER + DATA]
                              for o in range(0, len(raw) - SECTOR + 1, SECTOR)))


def save(img):
    """Write the ud-relative work image back in the framing the file already has.

    main() reads the disc DE-FRAMED (25,543 x 2048) because every offset in this patcher is a ud
    offset, and the first version wrote that image straight back - which silently replaced the
    2352-byte-framed disc with a 52,312,064-byte one and made edcre report "nothing done" (s53).
    A disc-stage writer must preserve the framing; reframe the touched user data into the original
    sector layout instead.
    """
    size = DISC.stat().st_size
    raw = size % SECTOR == 0 and size % DATA != 0
    if raw:
        buf = bytearray(DISC.read_bytes())
        n = len(buf) // SECTOR
        if len(img) != n * DATA:
            raise SystemExit(f'{DISC.name}: image is {len(img)} B but the disc holds '
                             f'{n} x {DATA} B of user data')
        for i, o in enumerate(range(0, len(buf) - SECTOR + 1, SECTOR)):
            buf[o + HEADER:o + HEADER + DATA] = img[i * DATA:(i + 1) * DATA]
    else:
        buf = bytes(img)
    DISC.write_bytes(buf)
    if len(buf) % SECTOR not in (0,):
        raise SystemExit(f'{DISC.name}: wrote {len(buf)} B, not a whole number of sectors')


def read_ledger():
    rows = []
    for line in TSV.read_text(encoding='utf-8').splitlines():
        if not line.strip() or line.startswith('#') or line.startswith('key\t'):
            continue
        parts = line.split('\t')
        key, ud, cells, ja, en = parts[:5]
        mode = parts[5] if len(parts) > 5 else 'art'
        pin = [int(c, 16) for c in parts[6].split(',')] if len(parts) > 6 and parts[6] else []
        rows.append(dict(key=key, ud=int(ud, 16), cells=int(cells),
                         ja=bytes.fromhex(ja), en=en, mode=mode, pin=pin))
    return rows


def laid_rows(jp, start):
    """[(prefix bytes, text ud, text length)] of one laid block, and the ud of its closing FF."""
    i, out = start, []
    while jp[i] != 0xFF:
        a = i
        while jp[i] == 0x21 or jp[i] in ROW_OPS:
            i += 1 + ROW_OPS.get(jp[i], 0)
        t = i
        while jp[i] < 0xF0:
            i += 1
        if jp[i:i + 2] != b'\xfe\xfe' or i == t:
            raise SystemExit(f'laid block 0x{start:06X}: no `<text> FE FE` row at 0x{a:06X}')
        out.append((bytes(jp[a:t]), t, i - t))
        i += 2
    return out, i


_LAID_UDS = None


def is_laid(r):
    global _LAID_UDS
    if _LAID_UDS is None:
        jp = jp_image()
        _LAID_UDS = {t for s in LAID for _, t, _ in laid_rows(jp, s)[0]}
    return r['ud'] in _LAID_UDS


_JP_IMAGE = None


def jp_image():
    global _JP_IMAGE
    if _JP_IMAGE is None:
        _JP_IMAGE = bytes(deframe(JP_TRACK))
    return _JP_IMAGE


def laid_blocks(rows, fields):
    """[(start, block bytes, {row key: text ud in the new layout})] for every laid block."""
    jp = jp_image()
    text = {r['ud']: (r['key'], bytes(f)) for r, f in zip(rows, fields)}
    out = []
    for start in LAID:
        parts, end = laid_rows(jp, start)
        body, where = bytearray(), {}
        for n, (prefix, ud, _) in enumerate(parts):
            if ud not in text:
                raise SystemExit(f'laid block 0x{start:06X}: row 0x{ud:06X} has no ledger entry')
            key, f = text[ud]
            if 0xF9 in prefix and prefix[-1] < len(f):
                raise SystemExit(f'{key}: the flag test skips {prefix[-1]} bytes, the text is {len(f)}')
            where[key] = start + len(body) + len(prefix)
            body += prefix + f + (b'\xfe' if n == len(parts) - 1 else b'\xfe\xfe')
        room = end - start - len(body)
        if room < 0:
            raise SystemExit(f'laid block 0x{start:06X} is {-room} byte(s) too long')
        body += b'\xfe' * min(room, 1)                 # the JP's own second FE where there is room
        if room > 1:                                   # anything else is blank cells after the last text
            at = len(body) - 2
            body[at:at] = b' ' * (room - 1)
        out.append((start, bytes(body), where))
    return out


def row_bytes(img, r):
    """The bytes an ascii row must hold: the English padded to the JP row's own cell count.

    A composer row is `FE 21 <text> FE FE`, so the last text byte can be pushed one cell right into
    the spare terminator - but only if the spare is really there, which is checked here.
    """
    f = r['en'].encode('ascii')
    if is_laid(r):
        return f
    cur = bytes(img[r['ud']:r['ud'] + len(r['ja'])])
    # three states are legitimate: the JP row, our English padded to the JP width, and an ascii row
    # whose English runs one byte past it into the spare terminator (only where that spare is real)
    ok = (r['ja'], f[:len(r['ja'])].ljust(len(r['ja']), b' '))
    if r['mode'] == 'ascii' and len(f) == len(r['ja']) + 1:
        ok += (f[:len(r['ja'])],)
    if cur not in ok:
        raise SystemExit(f'{r["key"]}: ud 0x{r["ud"]:06X} holds {cur.hex(" ")}, not the ledger ja '
                         f'{r["ja"].hex(" ")} nor its English - the row moved')
    if not 1 <= len(f) <= len(r['ja']) + 1:
        raise SystemExit(f'{r["key"]}: {r["en"]!r} is {len(f)} cells, the row holds '
                         f'{len(r["ja"])} (+1 spare)')
    if len(f) > len(r['ja']) and bytes(img[r['ud']:r['ud'] + len(f)]) != f:
        # idempotent: once the row carries the one-byte-longer English, the "spare" is our own letter
        spare = bytes(img[r['ud'] + len(r['ja']):r['ud'] + len(r['ja']) + 2])
        if spare != b'\xfe\xfe':
            raise SystemExit(f'{r["key"]}: no spare terminator after the row (found {spare.hex(" ")})')
    return f.ljust(len(r['ja']), b' ')


# --- the census -----------------------------------------------------------------------------
# Composer opcode widths inside a row (opcode + operands). Bytes >= $F0 are never text, and one of
# these that is not in the table means the run is not a row: bail out rather than guess.
# `FC lo hi len` takes 3 operand bytes (verified on all 23 composer FC sites; s85 fixed from 2 -> 3
# so the length byte $04/$05/$06 is no longer misread as kana).
ROW_OPS = {0xF2: 1, 0xF4: 1, 0xF6: 2, 0xF9: 5, 0xFB: 3, 0xFC: 3, 0xFD: 3}
_TERM = (0xFE, 0xFF, 0x21, 0x00)
_F4_PALS = (0x00, 0x02, 0xD0, 0xE0, 0xF0)


def composer_rows(img):
    """Every drawn row inside the UI clusters -> [(ud, text bytes)].

    KNOWN BLIND SPOT (s56): a block may open `df 21 <text> FE` (the shop's ものをかう, あずける, おかね,
    つかう were all found that way, by the maintainer, not by this walker). Those rows are in tr/menu_labels.tsv now;
    a census for new ones should also scan for `21 <kana run> FE` anywhere in the clusters.

    A row is a text run that ends at an `FE` and is made of page codes; `21` (the cursor cell) is
    skipped, and so are the opcode/operand pairs (flag tests, `FC` string refs, `FB` gaps). A row may
    begin four ways and all four are drawn:
      * `FE 21`  - the plain row the pre-s55 census only trusted;
      * `FE <op>` - a row whose line opens with a flag test, e.g. パンチ / すばやさ / なめる in the
        shop and attack lists at ud 0x894xx;
      * `21` straight after a `FE FF` block terminator - the first row of a block carries no leading
        FE, e.g. the magic list row at ud 0x89553 (and `のろいとく` at 0x89561, the $C4 = と the
        field menu's top-right panel drew);
      * `F4 <pal>` - panel headers opening with a palette switch (e.g. `ワ ザ` at 0x89416 and
        `ドーラのみ` at 0x894DD; s85 ATTR-PAGE-1).
    """
    out = []
    for lo, hi in CLUSTERS:
        for i in range(lo, hi):
            b = img[i]
            if b == 0xFE:
                start = i + 1
            elif b == 0x21 and b'\xfe\xff' in img[max(lo, i - 16):i]:
                start = i + 1
            elif b == 0xF4 and i + 1 < hi and img[i + 1] in _F4_PALS:
                start = i + 2
            else:
                continue
            text = _parse_row(img, start, hi)
            if text:
                out.append((i, text))
    return out


def _parse_row(img, j, hi, limit=64):
    """Text bytes of one row, or None if the run is not a well-formed row."""
    text = bytearray()
    steps = 0
    while j < hi and steps < limit:
        b = img[j]
        steps += 1
        if b == 0xFE:
            nxt = img[j + 1] if j + 1 < hi else 0
            return bytes(text) if text and nxt in _TERM else None
        if b == 0x21:                      # the row's cursor cell: draws nothing of its own
            j += 1
            continue
        if b in ROW_OPS:
            j += 1 + ROW_OPS[b]
            continue
        if b >= 0xF0:                      # 0xFF ends the block, anything else is malformed
            return None
        text.append(b)
        j += 1
    return None


def place_codes(img):
    """The codes the six place-name fields draw (ud 0x89071) - a panel string, not a row."""
    return set(img[PLACE_UD:PLACE_UD + PLACE_FIELDS * PLACE_LEN])


def live_codes(img):
    """Codes a drawn string can still reach: drawn rows + ASCII (item names) + the two declared users."""
    live = set(ASCII_LIVE) | {PAD}
    for _, text in composer_rows(img):
        live |= set(text)
    live |= FC_NAME_CODES
    # The Japanese place names are still there when the build runs this writer, and place_names_patch replaces all
    # six fields right after it, so their kana are free (s84). On the finished disc the fields are ours and count.
    if place_codes(img) != place_codes(jp_image()):
        live |= place_codes(img)
    return live


def with_rows_converted(img):
    """The image as it will be once every ledger row is English: ascii rows written, art rows' kana
    blanked. The census must be taken there, because a label's own kana stop being drawn the moment
    the label is replaced - counting them as live is what made the pool read 27 instead of 42."""
    work = with_ascii_rows(img)
    for r in read_ledger():
        if r['mode'] == 'art':
            work[r['ud']:r['ud'] + len(r['ja'])] = b'\x20' * len(r['ja'])
    return work


def own_codes(rows):
    """The kana codes the art rows themselves used, in ledger order."""
    out = []
    for r in rows:
        if r['mode'] == 'art':
            out += [c for c in r['ja'] if c not in out]
    return out


def pool(img, allow_wide, rows=None):
    """(blank cells, extra cells) that no live string draws.

    Blank = the cell on the pristine page is empty (it draws nothing, so repainting it loses nothing).
    Extra = every other cell this build has not repainted and no live string reaches - the dakuten
    block, the hiragana nobody draws, and each art label's own former codes. `allow_wide` is the
    switch: without it only the blanks are offered, because "no live string draws it" is a claim
    re-derived by `--gate` and a writer has to ask for it.

    A cell only counts if our build has not repainted it (the compass art now sits in $EF-$F1), so
    `built == pristine` is part of the test - and `ART_OWNED` cells are never offered at all, because
    a screen can fetch a cell that no string ever names (s55: the place names landed on the compass
    arrows at $A0-$A5 and gibbered the HUD).
    """
    rows = read_ledger() if rows is None else rows
    live = live_codes(with_rows_converted(img)) | KEEP_LIVE
    pristine = _pristine()
    blanks, extra = [], []
    for code in range(PF.NCODES):
        if code in live or code in OPCODES or code in ASCII_LIVE or code in RUNTIME_OWNED:
            continue
        if code in ART_OWNED:
            continue
        cell = PF.page_cell(pristine, code)
        if PF.page_cell(img, code) != cell:
            continue                                   # already ours: not a free cell
        if cell == bytes(32) and code != 0x21:         # $21 is the composer's cursor cell
            blanks.append(code)
        elif allow_wide:
            extra.append(code)
    for code in own_codes(rows):
        if code in live or code in OPCODES or code in ASCII_LIVE or code in RUNTIME_OWNED:
            continue
        if code in ART_OWNED:
            continue
        if code in blanks or code in extra:
            continue
        if PF.page_cell(img, code) != PF.page_cell(pristine, code):
            continue
        extra.append(code)
    return blanks, extra


_PRISTINE = None


def _pristine():
    global _PRISTINE
    if _PRISTINE is None:
        _PRISTINE = JP_TRACK.read_bytes()
    return _PRISTINE


# --- the patch ------------------------------------------------------------------------------
def with_ascii_rows(img):
    """A copy of the image with the ascii rows already written.

    The ASCII rows are what pay for the art: each one replaces kana, so its cells stop being live.
    The pool must therefore be measured on the image as it will be *after* those rows, otherwise a
    writer that is safe end-to-end looks impossible mid-way (and the gate, which reads the built
    disc, would disagree with the plan). Idempotent, so it is harmless once they are written.
    """
    work = bytearray(img)
    for r in read_ledger():
        if is_laid(r):
            work[r['ud']:r['ud'] + len(r['ja'])] = b' ' * len(r['ja'])
        elif r['mode'] == 'ascii':
            f = row_bytes(work, r)
            work[r['ud']:r['ud'] + len(f)] = f
    return work


def plan(img, allow_wide=False):
    rows = read_ledger()
    ink = PF.ink_index(PF.page_cell(_pristine(), INK_CODE))
    blanks, extra = pool(img, allow_wide, rows)
    live = live_codes(with_rows_converted(img)) | KEEP_LIVE
    free = blanks + extra
    alloc, fields = [], []
    for r in rows:
        if r['mode'] == 'ascii':
            fields.append(row_bytes(img, r))
            continue
        laid = is_laid(r)
        if not laid and r['cells'] not in (len(r['ja']), len(r['ja']) + 1):
            raise SystemExit(f'{r["key"]}: cells {r["cells"]} vs {len(r["ja"])} JP cell(s) - a row may '
                             f'spend its own cells plus the one spare `FE`, nothing more')
        still_jp = bytes(img[r['ud']:r['ud'] + len(r['ja'])]) == r['ja']
        if not laid and r['cells'] == len(r['ja']) + 1 and still_jp and img[r['ud'] + len(r['ja'])] != 0xFE:
            raise SystemExit(f'{r["key"]}: row asks for {r["cells"]} cells but the byte after the JP '
                             f'text is ${img[r["ud"] + len(r["ja"])]:02X}, not the spare FE')
        grids, width = PF.render_strip(r['en'], r['cells'], ink, top=TOP)
        need = (width + 7) // 8
        if need - len(r['pin']) > len(free):
            raise SystemExit(f'{r["key"]}: {r["en"]} needs {need} cells, {len(free)} left in the pool')
        codes = [PAD] * r['cells']
        pin = r['pin']
        for c in range(need):
            if c < len(pin):                       # pinned: keep the s53 cell unless the rules forbid it
                code = pin[c]
                if code in RUNTIME_OWNED:
                    raise SystemExit(f'{r["key"]}: pinned cell ${code:02X} is RUNTIME_OWNED')
                if code in live:
                    raise SystemExit(f'{r["key"]}: pinned cell ${code:02X} is drawn by a live string - '
                                     f're-pin it to a cell --census lists as free')
                if code in free:
                    free.remove(code)
            else:
                code = free.pop(0)
            cell = PF.encode(grids[c])
            if dict(alloc).get(code, cell) != cell:
                raise SystemExit(f'{r["key"]}: cell ${code:02X} already holds another label\'s art')
            if (code, cell) not in alloc:              # two labels may share a cell that is the same picture
                alloc.append((code, cell))
            codes[c] = code
        fields.append(bytes(codes))
    return ink, rows, fields, alloc, (blanks, extra)


INK_CODE = 0xCA           # tile $14A = は (tile = code + $80): the stock kana the labels replace,
#                           so its ink index is known good in every palette the menu uses.
INK_TILE = INK_CODE


def cmd_census(img):
    ledger = read_ledger()
    back, painted = pre_write(img, ledger)      # as this writer sees it: its own art back to pristine
    work = with_rows_converted(back)
    live = live_codes(work) | KEEP_LIVE
    rows = composer_rows(back)
    blanks, extra = pool(back, True)
    print(f'{len(rows)} drawn rows in the clusters; {len(live)} codes reachable by a drawn string')
    drawn = sorted(c for c in live if c not in ASCII_LIVE)
    print('non-ASCII codes drawn:', ' '.join(f'{c:02X}' for c in drawn))
    print('declared users the row walk cannot see:',
          'FC name', ' '.join(f'{c:02X}' for c in sorted(FC_NAME_CODES)),
          '| place fields', ' '.join(f'{c:02X}' for c in sorted(place_codes(back))))
    print(f'pool: {len(blanks)} blank cells ' + ' '.join(f'{c:02X}' for c in blanks))
    print(f'      {len(extra)} further cells no live string draws '
          + ' '.join(f'{c:02X}' for c in extra))
    art = [r for r in ledger if r['mode'] == 'art']
    need = sum(-(-PF.render_strip(r['en'], r['cells'], 1)[1] // 8) for r in art)
    print(f'{len(art)} art rows need {need} cells ({len(painted)} of the pool are this writer\'s '
          f'own cells); {len(ledger) - len(art)} ascii rows need none '
          f'({len(blanks) + len(extra)} available)')
    print('RUNTIME_OWNED (name packer, never free):', ' '.join(f'{c:02X}' for c in sorted(RUNTIME_OWNED)))
    free = set(blanks) | set(extra)
    bad = 0
    for r in art:
        for c in r['pin']:
            if c in live or c in RUNTIME_OWNED:
                print(f'  PIN COLLISION {r["key"]:<11} ${c:02X} '
                      f'({"live" if c in live else "RUNTIME_OWNED"})')
                bad = 1
            elif c not in free:
                print(f'  PIN NOT FREE  {r["key"]:<11} ${c:02X}')
                bad = 1
    for code in sorted(FC_NAME_CODES | {c for c in place_codes(work)}):
        if code not in live:
            print(f'  CENSUS HOLE   ${code:02X} is declared live but no string claims it')
            bad = 1
    return 1 if bad or need > len(blanks) + len(extra) else 0


def cmd_check(img, allow_wide):
    ink, rows, fields, alloc, (blanks, extra) = plan(img, allow_wide)
    # the census as it will be once every ledger row is English - the same set pool() allocates from
    live = live_codes(with_rows_converted(img)) | KEEP_LIVE
    print(f'ink {ink}; pool {len(blanks)} blank' +
          (f' + {len(extra)} wide' if allow_wide else ' (wide cells not allowed)'))
    bad = 0
    for start, body, _ in laid_blocks(rows, fields):
        cur = bytes(img[start:start + len(body)])
        jp = jp_image()[start:start + len(body)]
        if cur not in (body, jp):
            print(f'  FAIL laid block 0x{start:06X} is neither the JP nor ours: {cur.hex(" ")}')
            bad = 1
        print(f'  laid 0x{start:06X} {"ours" if cur == body else "JP -> write"}: {body.hex(" ")}')
    for r, f in zip(rows, fields):
        cur = f if is_laid(r) else bytes(img[r['ud']:r['ud'] + len(f)])
        state = ('English' if cur == f else 'JP -> write' if cur[:len(r['ja'])] == r['ja']
                 else 'UNEXPECTED ' + cur.hex(' '))
        if state.startswith('UNEXPECTED'):
            bad = 1
        if r['mode'] == 'ascii':
            print(f'  {r["key"]:<11} {r["en"]:<12} ascii  {f.hex(" ")}  {state}')
            continue
        grids, width = PF.render_strip(r['en'], r['cells'], ink, top=TOP)
        print(f'  {r["key"]:<11} {r["en"]:<12} {width:>2} px  {f.hex(" ")}  {state}')
        for c in f:
            if c != PAD and c in live:
                print(f'    FAIL ${c:02X} is drawn by a live string')
                bad = 1
    print(f'  {len(alloc)} art cells: ' + ' '.join(f'{c:02X}' for c, _ in alloc))
    for r, f in zip(rows, fields):
        if r['mode'] != 'art':
            continue
        print(f'  {r["key"]} "{r["en"]}":')
        grids = [PF.decode(dict(alloc)[c]) if c in dict(alloc) else [[0] * 8 for _ in range(8)]
                 for c in f]
        for y in range(8):
            print('    ' + ''.join(''.join('#' if g[y][x] else '.' for x in range(8)) for g in grids))
    return bad


def cmd_write(img, allow_wide):
    ink, rows, fields, alloc, _ = plan(img, allow_wide)
    for code, cell in alloc:
        off = PAGE_UD + code * 32
        img[off:off + 32] = cell
    for r, f in zip(rows, fields):
        if not is_laid(r):
            img[r['ud']:r['ud'] + len(f)] = f
    for start, body, _ in laid_blocks(rows, fields):
        img[start:start + len(body)] = body
    save(img)
    print(f'wrote {len(alloc)} page cells and {len(fields)} rows into {DISC.name} '
          f'({DISC.stat().st_size} B, {DISC.stat().st_size // SECTOR} sectors)')
    print('run edcre afterwards (disc-stage writer) and then --gate')
    return 0


def pre_write(img, rows):
    """The image as it was before this writer ran: the ledger rows back to their Japanese and the
    cells those rows reference back to the pristine page. Everything else (the compass art in
    $EF-$F1, the name tables) is left exactly as built, so the gate still sees the pipeline's own
    claims. The cell budget has to be re-derived here - `pool()` refuses a cell our build repainted,
    and after a successful write all 32 of them are ours."""
    back = bytearray(img)
    painted = []
    jp = jp_image()
    lens = [b' ' * (r['cells'] if r['mode'] == 'art' else len(r['en'])) for r in rows]
    art = {r['key']: r['cells'] for r in rows if r['mode'] == 'art'}
    for start, body, where in laid_blocks(rows, lens):
        if back[start:start + len(body)] != jp[start:start + len(body)]:
            painted += [c for k, ud in where.items() if k in art for c in back[ud:ud + art[k]] if c != PAD]
        back[start:start + len(body)] = jp[start:start + len(body)]
    for r in rows:
        if is_laid(r):
            continue
        grew = ((r['mode'] == 'art' and r['cells'] == len(r['ja']) + 1) or
                (r['mode'] == 'ascii' and len(r['en'].encode('ascii')) == len(r['ja']) + 1))
        # read the row as wide as this writer writes it: an art row that spends the spare `FE` is one
        # cell wider than its JP text, and reading only len(ja) bytes loses that cell's code - which
        # is how $7F and $83 went missing from the painted list while the plan still allocated them.
        n = r['cells'] if r['mode'] == 'art' else len(r['ja'])
        cur = bytes(back[r['ud']:r['ud'] + n])
        back[r['ud']:r['ud'] + len(r['ja'])] = r['ja']
        if grew:
            back[r['ud'] + len(r['ja'])] = 0xFE          # the spare terminator we borrowed
        before = r['ja'] + (b'\xfe' if grew else b'')
        if r['mode'] == 'art' and cur != before:
            painted += [c for c in cur if c != PAD]      # PAD is the page's blank cell, not allocated
    pristine = _pristine()
    for code in painted:
        back[PAGE_UD + code * 32:PAGE_UD + code * 32 + 32] = PF.page_cell(pristine, code)
    return back, painted


def cmd_gate(img, allow_wide=False):
    rows_all = read_ledger()
    back, painted = pre_write(img, rows_all)
    ink, rows, fields, alloc, _ = plan(back, allow_wide)
    live = live_codes(with_rows_converted(back)) | KEEP_LIVE
    fail = 0
    codes = [c for c, _ in alloc]
    if sorted(set(painted)) != sorted(codes):
        print('FAIL the painted cells are ' + ' '.join(f'${c:02X}' for c in sorted(painted)) +
              ' but the plan allocates ' + ' '.join(f'${c:02X}' for c in sorted(codes)))
        fail = 1
    for start, body, _ in laid_blocks(rows, fields):
        cur = bytes(img[start:start + len(body)])
        if cur != body:
            print(f'FAIL laid block 0x{start:06X}: {cur.hex(" ")} != {body.hex(" ")}')
            fail = 1
    jp = jp_image()
    for lo, hi in CLUSTERS:                            # MENU-ROWS-1: no other row may lose a half-row step
        inside = {x for s in LAID for x in range(s, laid_rows(jp, s)[1])}
        lost = [x for x in range(lo, hi) if jp[x] == 0xFE and img[x] != 0xFE and x not in inside]
        if lost:
            print('FAIL a label ate a row break at ' + ' '.join(f'0x{x:06X}' for x in lost))
            fail = 1
    for r, f in zip(rows, fields):
        if is_laid(r):
            continue
        cur = bytes(img[r['ud']:r['ud'] + len(f)])
        if cur != f:
            print(f'FAIL {r["key"]}: {cur.hex(" ")} != {f.hex(" ")}')
            fail = 1
    for code, cell in alloc:
        got = PF.page_cell(img, code)
        if got != cell:
            print(f'FAIL page cell ${code:02X} is not its planned art')
            fail = 1
    for code, _ in alloc:
        if code in live:
            print(f'FAIL page cell ${code:02X} is drawn by a live string')
            fail = 1
        if code in RUNTIME_OWNED:
            print(f'FAIL page cell ${code:02X} is RUNTIME_OWNED: a run-time painter (name4x7 or '
                  f'the name-entry banner) rewrites tile ${code + 0x80:03X}')
            fail = 1
    missing = romaji_page_codes() - RUNTIME_OWNED
    if missing:
        print('FAIL the name-entry painter writes page tiles ' +
              ' '.join(f'${c + 0x80:03X}' for c in sorted(missing)) +
              ' but RUNTIME_OWNED does not reserve them')
        fail = 1
    if not fail:
        n_ascii = sum(1 for r in rows if r['mode'] == 'ascii')
        print(f'gate OK: {len(rows) - n_ascii} labels, {n_ascii} ascii rows, '
              f'{len(alloc)} art cells')
    return fail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--census', action='store_true')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--gate', action='store_true')
    ap.add_argument('--allow-wide', '--allow-dakuten', dest='allow_wide', action='store_true',
                    help='allocate any cell no live string draws, blank or not (see --census); '
                         '--allow-dakuten is the pre-s55 name of the same switch')
    a = ap.parse_args()
    img = deframe(DISC)
    if a.census:
        return cmd_census(img)
    if a.check:
        return cmd_check(img, a.allow_wide)
    if a.write:
        return cmd_write(img, a.allow_wide)
    if a.gate:
        return cmd_gate(img, a.allow_wide)
    ap.print_help()
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
