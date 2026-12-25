"""Romaji name entry for the disc-only build — the three writes that make the name grid read A-Z.

Runs on the built Track 02 image BEFORE edcre in `build/disc_only_assemble.sh` (every disc-stage
writer does: the sectors must carry the final bytes in their checksums). Idempotent: re-running on
an already-patched image reports "already" and changes nothing.

Pieces (all measured on hardware in session 6E, see build/archive/docs_2026-11-30/romaji_build_kickoff.md):

  A. code table  bank $85 $A3B6 = 90 bytes, block-1 column (offsets +0..4 of each of the 6 rows of
     15) rewritten to `$41..$5A` + four `$1A`. The accept routine `$A34C lda $A3B6,y` then stages
     `41` in `$36B0` and the field draws `A`, because the resident 8x8 font already has A-Z at
     codes `$41-$5A` (tiles `$C1-$DA`). Found by the unique 15-byte pattern, never by offset.

  B. grid labels bank $85, hooked at `$A25E` (3 bytes: `ad ab 20` = `lda $20AB` -> `jsr $A500`).
     `$A25E` runs after the panel is painted and before the clear loop; the routine at `$A500`
     (`build/helpers/romaji_labels.bin`, 125 B) writes the 16 bytes of each letter's own glyph
     record into plane 2 of its label tile, from a 30-cell table at `$A600` (540 B) that this
     script builds from the image's font page. Cells 26-29 are blanked.

  C. converter  bank $84, hooked at the string pump's entry `$CFE4` (3 bytes: `c2 b1 f8` =
     `cly / lda ($F8),y` -> `jsr $D400`). `build/helpers/romaji_name.bin` (82 B since s56 NAME-PAD-1: trailing pad cells are trimmed) turns the three
     name sources (`$36B0`, `$36B5`, `$36BA`) into one byte per code (`$1A` -> space) and lets the
     pump write its own `$00` terminator; every other source takes the untouched 2-byte path.

Both the painter code and the converter live in their hook's own bank, inside $FF padding the game
never uses, so no MPR register is swapped for them; only the tables need bank $68, which the painter
maps into MPR6 = $E8 for the duration of the copy:
  bank $85  $A500..$A6FF code (romaji_labels_v2.bin, 512 B; $A700+ is the scene's staging page)
  bank $68  $D200..$DA9B tables (CELLS..PAPER; $FF up to the DTE table at $DE00)
  bank $84  $D400..$D43C code (free $D3FF..$DFFF; the converter table ends at $D3FE)

Usage:
  python build/romaji_name_patch.py build/t2_en_disc.bin [--check]
"""
import argparse
import hashlib
import os
import pathlib
import sys

SECTOR = 2352
DATA = 2048
HEADER = 16

# unique byte patterns (verified against build/t2_en_disc.bin). Both anchors are bytes this patch
# does NOT touch, so --check still works on an already-patched image.
PROLOGUE = bytes.fromhex('c2a9b085f8a93685f9')                          # $A255 and $A279 (2 hits,
#                                                                         exactly $24 apart)
PUMP_TAIL = bytes.fromhex('c9fff0274429')                               # $CFE7, the pump's cmp #$FF
GLYPH_A = bytes.fromhex('000038006c00c600c600fe00c600c600')             # tile $C1 = 'A'
HANDLER_TAIL = bytes.fromhex('5ac8b17985f9c8b17985f8')                  # bank $81 $75EE (unique)
# The 8 KB bank-$68 image (renderer + dispatcher + installer) is appended to the disc by
# disc_only_install.py as 4 records and installed to card RAM at $C000-$DFFF by the IPL. The
# name-entry tables live in its $D200-$DA9C hole, so this patch writes them INTO THAT BLOB;
# the installer never touches them and the painter maps MPR6=$E8 to read them.
INSTALL_SIG = bytes.fromhex('a91085f8a98085fa')      # install.asm entry: lda #16 / sta $F8 / lda #$80
INSTALL_AT = 0xCA00                                   # install.asm's .org inside the bank image

TABLE = 0xA3B6              # bank $85 code table
CLEAR = 0xA255              # bank $85 name-clear routine (prologue anchor)
HOOK_LABELS = 0xA25E        # `lda $20AB`
HOOK_CURSOR = 0xA2A5        # `lda $389A` (cursor routine: repaints on every D-pad move)
# --- 6-letter field: the cell-address table and the 4 -> 6 constants -------------------------
CELL_POS = 0xA425           # the 90-cell cursor table (90 x [X lo][Y hi])
FIELD_TABLE = 0xA4E0        # the 6 cell-address pairs, moved out of $A331 (8 B there, $A339 follows)
# NOTE: the drawer reads the two halves at y = cursor*2 (`tya / asl a / tay`), so the table stays
# INTERLEAVED (lo,hi) per cell and only its length changes. Do not NOP the `asl` at $A2F9: that
# makes y = cursor and the halves interleave wrongly (measured: nothing drew at all).
FIELD_LO_OP = 0xA313        # operand of `$A312 lda $A331,y` (the low-byte table)
FIELD_HI_OP = 0xA2FC        # operand of `$A2FB lda $A332,y` (the high-byte table)
# PARTY-NAMES-1 (s84): the same screen names the dragon. Its stock slot $36BA has five bytes before $36BF, the first
# byte of the story flags, so six letters (and the clear loop's $FF) overwrote sixteen flags. The slot now starts one
# byte lower, $36B9-$36BE, and the $FF is not written: every reader stops after six letters.
DRAGON_OPS = (0xA264, 0xA288, 0xA2DB)   # `lda #$ba` immediates: clear, empty check, typed letter
CLEAR_END = 0xA274          # `lda #$FF / sta ($F8),y` after the clear loop
EMPTY_OP = 0xA297           # `cpy #$04` immediate in the "is the name empty" check
CLEAR_OP = 0xA271          # `cpy #$04` immediate in the clear loop
PENS = 0xA4F0               # cursor pen table, 6 pairs ($506C + $10*i). Must stay in bank $85: the
                            # game's own cursor code reads it with `lda $A4F0,y` and bank $68 is not
                            # mapped at that moment. $A4F0 is inside the image-$FF run at $A4D9.
PEN_LO_OP = 0xA2AB          # operand of `$A2AA lda $A2BD,y`
PEN_HI_OP = 0xA2B4          # operand of `$A2B3 lda $A2BE,y`
LABELS = 0xA500             # clear-path entry   (bank $85)
LABELS_CURSOR = 0xA510      # cursor-path entry  (bank $85)
# Session 40: the tables moved OUT of bank $85 into CARD RAM bank $68 ($D200). Bank $85's tail is
# the scene's text staging page: measured non-$FF in shop ($A700+504, $A980+803) and battle
# ($A8B6+1233, $AD88+409) savestates, and $B000+ in every state. Bank $68 is the card the IPL
# installs and the game provably never maps, so it is the only region that is free in all 47 states.
# These addresses are WINDOW addresses (bank $68 at $C000-$DFFF); the bytes are written into the
# 8 KB install image at image offset $D200-$C000 = $1200, and the painter maps MPR6 = $68 to read
# them (a `tam` takes the real bank number; $E8 is the IPL header's $80-offset encoding and maps
# nothing — that bug cost s40-s44, see tr/s44_painter_ff_answer.md).
CELLS = 0xD200              # 99 records: 90 grid slots (7 passes 14/14/14/14/14/14/6) + 9 action
BANNER = 0xD854             # = CELLS + 90*18; 11 records x 10 B (MAWR word + 8 glyph rows)
ACTIONS = 0xD8C2            # = BANNER + 11*10
BAT_TABLE = 0xD964          # = ACTIONS + 9*18; 26 words x 4 B (BAT/tile word addr, replacement word)
PAPER = 0xD9CC              # = BAT_TABLE + 26*4; 2 word addresses x 2 B (planes 0/1 -> $FF)
HILO = 0xCFE4               # bank $84 string pump entry
HOOK_NAME = 0xCFE4
HOOK_STRIDE = 0x75EB        # bank $81: `inc $352D` in the dialogue name handler -> jsr $7919
ADVANCE_SITE = 0x7444       # bank $81: `jsr $7598`, the pump's per-cell pointer advance (index $6)
BOOTSTRAP = 0x7919
NAMECOPY = 0xD400           # RETIRED s59: was the copier in bank $84 (battle overwrites it); now bank $68 $DF40

MAP_TSV = pathlib.Path(__file__).resolve().parent / 'tr' / 's38_name_grid_map.tsv'
GRID8 = (pathlib.Path(__file__).resolve().parent / 'vwf' / 'grid8x8.bin').read_bytes()
if len(GRID8) != 96 * 8:
    raise SystemExit(f'grid8x8.bin is {len(GRID8)} B, expected {96 * 8}')
CELL_SIZE = 18
BANNER_REC = 10             # 2-byte MAWR word + 8 glyph rows (planes 0/1, then 2/3, on one MAWR)
BOOTSTRAP_SITE = 0x7915     # helpers/tramp.asm: jsr boot / rts (MPR3 = bank $81 in every scene)
DISP_BANNER = 0xCD40        # helpers/dispatch.asm: the index-B target (banner guard + painter)
# the prelude only: the JSR after it is the byte we rewrite, so a patched image still matches
BANNER_PRE = bytes.fromhex('a9808512a9008513')                  # unique in pristine + EN (raw 0x98751)
# DERIVED, NOT COPIED. The painter's four table bases must follow the record count build_cells()
# writes, and this ladder is the check that catches a drift. The s40 move to $D200 copied a
# 76-record painter's bases while build_cells() wrote 90 grid slots: BANNER was CELLS + 76*18 and
# every later table landed 0xFC short (the s42 disc stage died on it at $D8E4).
assert BANNER == CELLS + 90 * CELL_SIZE               # 90 grid slots, 7 passes
assert ACTIONS == BANNER + 11 * BANNER_REC            # 11 banner tiles, 10 B each
assert BAT_TABLE == ACTIONS + 9 * CELL_SIZE           # 9 action cells
assert PAPER == BAT_TABLE + 26 * 4                    # 26 word entries x 4 B
assert PAPER + 2 * 2 <= 0xDAA4                        # fits the hole disc_only.py reserves
PAD_TILE = 0x22F            # blank interior tile: padding records must never point at VRAM 0

# the 30-cell layout this tool used to write (block 1 only); kept so a rebuild chain can start from it
BLOCK1_TILES = (
    0x235, 0x236, 0x237, 0x238, 0x239, 0x24A, 0x24B, 0x24C, 0x24D, 0x24E,
    0x25F, 0x260, 0x261, 0x262, 0x263, 0x276, 0x277, 0x278, 0x279, 0x27A,
    0x28D, 0x28E, 0x28F, 0x290, 0x291, 0x2A1, 0x2A2, 0x2A3, 0x2A4, 0x2A5,
)


def load_map():
    """(tile, code) per cell, in the order the painter consumes them."""
    grid, banner, action = [], [], []
    for ln in MAP_TSV.read_text(encoding='utf-8').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) < 6 or not f[0].strip():
            continue
        group, tile, code = f[0].strip(), int(f[4], 16), int(f[5], 16)
        if group not in ('grid', 'banner', 'action'):
            continue                      # 'bat' rows document a word retarget, not a glyph record
        {'grid': grid, 'banner': banner, 'action': action}[group].append((tile, code))
    if (len(grid), len(banner), len(action)) != (81, 13, 9):
        raise SystemExit(f'{MAP_TSV.name}: {len(grid)}/{len(banner)}/{len(action)} cells, '
                         f'expected 81 grid + 13 banner + 9 action')
    return grid, banner, action


GRID_CELLS, BANNER_CELLS, ACTION_CELLS = load_map()

# BAT word address -> replacement word, written at run time (the panel BAT is composed at load)
BAT_WORDS = (
    # banner: ONLY col 21. Every other banner cell keeps the JP map - cols 8-10 and 22-23 are the
    # ribbon's fold art ($198/$199/$1A5/$1A6) and must never be retargeted. Col 21 needs its own
    # tile because the JP shares $19F between cols 15 and 21, so without this the 11th column
    # repeats slice 5 ("Enter your name y" - caught by the s46 render).
    (0x0115, 0x0100),
    # OK at cols 23-24; blank old su/mu tiles at cols 25-26 (col 27 = right border, untouched!)
    (0x0557, 0x0299), (0x0558, 0x0297), (0x0559, 0x022F), (0x055A, 0x022F),
    # END at cols 19-21, 1-tile gap at col 22, BACK at cols 23-26 (K on freed interior tile $29A; col 27 = $2B1 border, untouched!)
    (0x05D3, 0x02AE), (0x05D4, 0x02AF), (0x05D5, 0x02B0), (0x05D6, 0x022F),
    (0x05D7, 0x02AB), (0x05D8, 0x02AC), (0x05D9, 0x02AD), (0x05DA, 0x029A),
    # continuous underline across the name field: the stock dashes live in tiles $1FF/$201/$204 at
    # BAT row 9 row 1 (8 px on, 8 px off); fill the three gap tiles. 0x00FF = FF 00 (plane 2 only),
    # 0xFFFF = both planes so the pixel lands on the same palette colour as the stock dashes.
    (0x2001, 0xFFFF), (0x2021, 0xFFFF), (0x2031, 0xFFFF),
    (0x2009, 0x00FF), (0x2029, 0x00FF), (0x2039, 0x00FF),
    # 7 harmless no-op padding slots to keep BAT_TABLE fixed at 26 entries (row 12 col 6 is already $022F in JP)
    (0x0306, 0x022F), (0x0306, 0x022F), (0x0306, 0x022F), (0x0306, 0x022F),
    (0x0306, 0x022F), (0x0306, 0x022F), (0x0306, 0x022F),
)

# planes 0/1 of every hijacked tile -> $FF (paper). Stock banner cells keep the kana in plane 0,
# which shows through a plane-2 glyph as colour fuzz; $297/$29A are freed/unused (col 27 $2B1 border is untouched).
PAPER_ADDRS = (
    # Only the two action tiles still need paper. The banner tiles now carry their own planes 0/1
    # (the record's $FF high byte), which is what removes the dark index-3 band; flattening them
    # here would undo it.
    0x2970, 0x29A0,
)

ROW_BASES = (0, 15, 30, 45, 60, 75)

# The space cell (grid row 5, col 20 = BAT tile $298, code $1A -> space) is a FUNCTION, not a letter,
# so there is no glyph for it in the 8x8 set and it shipped blank - the one thing on the screen a
# player cannot find. Draw a 3+1+3 px "Sp" label in its plane-2 record instead; the table keeps
# $1A for that cell, so selecting it still inserts a space.
SP_LIGATURE = bytes((0x00, 0xEE, 0x8A, 0xEE, 0x28, 0xE8, 0x08, 0x00))   # 8 rows, bit 7 = leftmost
SP_TILE = 0x298
# per row: (block 1 first code, block 2 first code, block 3 codes)
ROW_CODES = (
    (0x41, 0x61, (0x30, 0x31, 0x32, 0x33, 0x34)),
    (0x46, 0x66, (0x35, 0x36, 0x37, 0x38, 0x39)),
    (0x4B, 0x6B, (0x2E, 0x2C, 0x27, 0x2D, 0x3F)),
    (0x50, 0x70, (0x21, 0x26, 0x2F, 0x28, 0x29)),
    (0x55, 0x75, (0x1A, 0x1A, 0x1A, 0x1A, 0x1A)),   # block 3 row 5 = the Sp tile, blank code
    (0x5A, 0x7A, (0x1A, 0x1A, 0x1A, 0x1A, 0x1A)),   # block 3 row 6 = the action cells
)

# the stock kana grid (bank $85 $A3B6..$A40F), re-derived from the pristine image; the patch
# writes the second form, so a build that finds neither refuses to write
TABLE_PRISTINE = bytes.fromhex(
    '71727374758f909192930f1011121 3'
    '767778797a9798999a9b141516171 8'
    '7b7c7d7e7f9495969c9d6768696a6 b'
    '8081828384 00010203 046c6d6e6f1 9'
    '8586878889 05060708 091a1a1a1a1 a'
    '8a8b8c8d8e 0a0b0c0d0e1a1a1a1a1 a'.replace(' ', ''))
TABLE_PATCHED = bytearray(TABLE_PRISTINE)
for _k, _base in enumerate(ROW_BASES):
    _c1, _c2, _c3 = ROW_CODES[_k]
    for _i in range(5):
        TABLE_PATCHED[_base + _i] = _c1 + _i if _c1 + _i <= 0x5A else 0x1A
        TABLE_PATCHED[_base + 5 + _i] = _c2 + _i if _c2 + _i <= 0x7A else 0x1A
        TABLE_PATCHED[_base + 10 + _i] = _c3[_i]
TABLE_PATCHED = bytes(TABLE_PATCHED)
assert len(TABLE_PRISTINE) == 90 and len(TABLE_PATCHED) == 90

# the previous release's form: A-Z in block 1, stock kana in blocks 2/3. A rebuild chain starts from
# either the stock table or this one, so both are accepted; only TABLE_PATCHED is ever written.
TABLE_V1 = bytes.fromhex(
    '4142434445 8f90919293 0f10111213'
    '464748494a 9798999a9b 1415161718'
    '4b4c4d4e4f 9495969c9d 6768696a6b'
    '5051525354 0001020304 6c6d6e6f19'
    '5556575859 0506070809 1a1a1a1a1a'
    '5a1a1a1a1a 0a0b0c0d0e 1a1a1a1a1a'.replace(' ', ''))
assert len(TABLE_V1) == 90

# --- A2. cell-id table (s59 NAME-ENTRY-1) -------------------------------------------------------
# bank $85 $A35C = 90 bytes, one per grid cell, copied to $3899 by the accept routine ($A352). The
# bank-$85 bytecode reads it three ways (measured, build/tr/s59_nameentry/name_entry_bugs.md):
#   $3899 == $55 -> END (empty check $A279, then $A1F8)      $3899 == $4A -> susumu: inc $389A only
#   $3899 == $59 -> BACK (dec $389A)                         $3899 == $FF -> the cursor SKIPS the cell
#   anything else -> write $39CA (the code from $A3B6) into the name at $389A
# The JP grid has no blank letter cells; ours has 8 (block 1/2 row 6 after Z/z) whose code is $1A, so
# they were selectable and typed a space. Give them id $FF, as the JP gap cells 71-73/86-88 have.
# The OK cell (idx 74) is the JP susumu ("advance the name cursor"): it never confirmed, which is
# what an "OK" label promises. Its id becomes $55, the END id, so it runs END's own path.
ID_TABLE = 0xA35C
ID_PRISTINE = bytes(range(0x47)) + b'\xff' * 3 + bytes(range(0x4A, 0x56)) + b'\xff' * 3 + b'\x59'
BLANK_CELLS = tuple(range(76, 80)) + tuple(range(81, 85))     # row 6: after Z (75) and after z (80)
OK_CELL, END_ID = 74, 0x55
ID_PATCHED = bytearray(ID_PRISTINE)
for _i in BLANK_CELLS:
    ID_PATCHED[_i] = 0xFF
ID_PATCHED[OK_CELL] = END_ID
ID_PATCHED = bytes(ID_PATCHED)
assert len(ID_PRISTINE) == 90
# every blank letter cell is one the patched code table types as $1A, except the Sp cell (70)
assert all(TABLE_PATCHED[_i] == 0x1A for _i in BLANK_CELLS) and TABLE_PATCHED[70] == 0x1A

HELP = pathlib.Path(__file__).resolve().parent / 'helpers'


def deframe(raw):
    """MODEL1/2352 -> the 2048-byte user-data stream the CD BIOS actually reads."""
    if len(raw) % SECTOR:
        raise SystemExit(f'image is not a whole number of {SECTOR}-byte sectors')
    out = bytearray()
    for i in range(len(raw) // SECTOR):
        base = i * SECTOR + HEADER
        out += raw[base:base + DATA]
    return bytes(out)


def to_file(ud_off, n):
    """User-data offset -> file offset, refusing anything that crosses a sector boundary."""
    if (ud_off % DATA) + n > DATA:
        raise SystemExit(f'{n} B at ud {ud_off:#x} crosses a 2048-byte user-data boundary')
    return (ud_off // DATA) * SECTOR + HEADER + (ud_off % DATA)


def read_ud(raw, ud_off, n):
    """Read n bytes of the user-data stream, stitching across ECC gaps."""
    out = bytearray()
    while n:
        take = min(n, DATA - (ud_off % DATA))
        fo = to_file(ud_off, take)
        out += raw[fo:fo + take]
        ud_off += take
        n -= take
    return bytes(out)


def find_hits(ud, pat):
    hits, i = [], ud.find(pat)
    while i >= 0:
        hits.append(i)
        i = ud.find(pat, i + 1)
    return hits


def find(ud, pat, what, expect=1):
    """Unique-pattern locator: the only way sites are found here (2352-byte sector framing means
    file offsets drift, so never do address arithmetic on the image)."""
    hits = find_hits(ud, pat)
    if len(hits) != expect:
        raise SystemExit(f'{what}: pattern {pat.hex()} has {len(hits)} hits, expected {expect}'
                         f' - the image moved; re-derive before patching')
    return hits


class Writer:
    def __init__(self, raw, check):
        self.raw = bytearray(raw)
        self.check = check
        self.n_written = 0

    def put(self, ud_off, want, what, accept=(), prefix_ok=()):
        """Write `want` at user-data offset `ud_off`; refuse if the old bytes are neither an
        accepted form, $FF padding, nor a previous version of our own code (prefix_ok)."""
        have = read_ud(self.raw, ud_off, len(want))
        if have == want:
            print(f'  already  ${ud_off:04X}  {what}')
            return
        if have not in accept and not any(have.startswith(p) for p in prefix_ok):
            raise SystemExit(f'  REFUSE   ${ud_off:04X}  {what}: found {have[:12].hex(" ")}'
                             f'{"..." if len(have) > 12 else ""}, not an accepted form')
        if self.check:
            print(f'  WOULD    ${ud_off:04X}  {len(want):4d} B  {what}')
            return
        off, rest = ud_off, bytes(want)
        while rest:
            take = min(len(rest), DATA - (off % DATA))
            fo = to_file(off, take)
            self.raw[fo:fo + take] = rest[:take]
            off += take
            rest = rest[take:]
        self.n_written += 1
        print(f'  wrote    ${ud_off:04X}  {len(want):4d} B  {what}')



def glyph16(code, ud, t_a):
    """8x8 glyph -> the 16-byte plane-2 record (row lo, hi interleaved)."""
    if code == 0:
        return bytes(16)
    if 0x41 <= code <= 0x5A:                 # caps keep the shipped page's style
        o = t_a + (code - 0x41) * 32
        g = ud[o:o + 16]
        if len(g) != 16:
            raise SystemExit(f'glyph {code:#04x} runs past the font page at {o:#x}')
        return bytes(g)
    if not 0x20 <= code <= 0x7F:
        raise SystemExit(f'code {code:#04x} is outside the 8x8 set')
    o = (code - 0x20) * 8
    return bytes(b for row in GRID8[o:o + 8] for b in (row, 0))


def legacy_cells(ud, t_a):
    """The 30-record table the previous release wrote, padded to the new region size."""
    out = bytearray()
    for k, tile in enumerate(BLOCK1_TILES):
        addr = tile * 16 + 8
        out += bytes([addr & 0xFF, addr >> 8])
        out += glyph16(0x41 + k if k < 26 else 0, ud, t_a)
    out += b''.join(bytes([(0x506C + 0x08 * i) & 0xFF, (0x506C + 0x08 * i) >> 8]) for i in range(6))
    return bytes(out) + bytes([0xFF]) * (CELL_SIZE * 112 - len(out))


def cell_records(pairs, ud, t_a):
    """2-byte VRAM word address of plane 2, then the 16-byte glyph record, per cell."""
    out = bytearray()
    for tile, code in pairs:
        addr = tile * 16 + 8
        out += bytes([addr & 0xFF, addr >> 8])
        if tile == SP_TILE:                      # the space cell: draw the "Sp" label, keep the code
            out += b''.join(bytes((row, 0)) for row in SP_LIGATURE)
        else:
            out += glyph16(code, ud, t_a)
    if len(out) != CELL_SIZE * len(pairs):
        raise SystemExit(f'cell table is {len(out)} B, expected {CELL_SIZE * len(pairs)}')
    return bytes(out)


def build_cells(ud, t_a):
    """The 90 grid slots (81 cells + 9 padding records onto the blank interior tile)."""
    slots = GRID_CELLS + [(PAD_TILE, 0)] * (90 - len(GRID_CELLS))
    return cell_records(slots, ud, t_a)


def banner_records():
    """11 records of 10 B: the plane-0/1 word address, then the 8 glyph rows of one 8-px column.

    The painter writes (glyph,$FF) at that address and (glyph,$00) at the next eight words, so a
    record carries the glyph once. Text and centring come from tr/name_banner_gen.py (75 px,
    centred in the 88 px strip, 5-px m/w) - the module the s46 render proved against the JP oracle.
    """
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / 'tr'))
    import name_banner_gen as G
    px, w = G.strip()
    if w > 88:
        raise SystemExit(f'banner text is {w} px wide, the strip is 88')
    out = bytearray()
    for k, tile in enumerate(G.TILES):
        addr = tile * 16
        out += bytes([addr & 0xFF, addr >> 8])
        out += bytes(G.tile_bytes(px, k))
    if len(out) != len(G.TILES) * BANNER_REC:
        raise SystemExit(f'banner table is {len(out)} B, expected {len(G.TILES) * BANNER_REC}')
    return bytes(out), w


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('disc')
    ap.add_argument('--check', action='store_true', help='report only, write nothing')
    a = ap.parse_args()

    path = pathlib.Path(a.disc)
    raw = path.read_bytes()
    ud = deframe(raw)
    print(f'{path.name}: {len(raw)} B, {len(ud) // DATA} sectors of user data')

    # --- the two banks, located by unique patterns -------------------------------------------
    pro = find(ud, PROLOGUE, 'name-entry module prologue', expect=2)
    if pro[1] - pro[0] != 0x24:
        raise SystemExit(f'the two prologues are {pro[1] - pro[0]:#x} apart, expected $24')
    base85 = pro[0] - CLEAR
    base84 = find(ud, PUMP_TAIL, 'string pump cmp/beq/bsr', expect=1)[0] - (HOOK_NAME + 3)
    print(f'  bank $85 base {base85:#07x}   (code table ${TABLE:04X}, clear ${CLEAR:04X})')
    print(f'  bank $84 base {base84:#07x}   (pump ${HILO:04X})')
    # the bank-$68 image: located by the installer's own entry, then biased back to $C000
    hit = find(ud, INSTALL_SIG, 'bank $68 install blob (installer entry)', expect=1)
    base68 = hit[0] - (INSTALL_AT - 0xC000)
    ins = (HELP / 'install.bin').read_bytes() if (HELP / 'install.bin').exists() else b''
    if ins and ud[base68 + (INSTALL_AT - 0xC000): base68 + (INSTALL_AT - 0xC000) + len(ins)] != ins:
        raise SystemExit('the bank-$68 image does not hold the installer blob this tree built '
                         '(helpers/install.bin) - rebuild order is wrong')
    print(f'  bank $68 base {base68:#07x}   (card image: tables at ${CELLS:04X}-${PAPER + 32:04X})')

    w = Writer(raw, a.check)

    # --- A. grid code table ------------------------------------------------------------------
    print('\nA. grid code table (3 blocks: A-Z, a-z, digits+punct)')
    pristine = ud[base85 + TABLE: base85 + TABLE + len(TABLE_PRISTINE)]
    if pristine not in (TABLE_PRISTINE, TABLE_V1, TABLE_PATCHED):
        raise SystemExit(f'${TABLE:04X} holds neither the stock kana table nor ours:\n'
                         f'  {pristine.hex(" ")}\n  the grid moved; re-derive before patching')
    w.put(base85 + TABLE, TABLE_PATCHED, f'code table ${TABLE:04X} (3 blocks x 5 per row, $1A = blank)',
          accept=(TABLE_PRISTINE, TABLE_V1, TABLE_PATCHED))

    # --- A2. cell-id table: blank cells unselectable, OK = END -------------------------------
    print('\nA2. cell-id table ($A35C): 8 blank cells -> $FF, OK cell -> END id $55')
    w.put(base85 + ID_TABLE, ID_PATCHED, f'cell-id table ${ID_TABLE:04X} (90 B)',
          accept=(ID_PRISTINE, ID_PATCHED))

    # --- B. grid labels ----------------------------------------------------------------------
    print('\nB. grid labels (plane 2 of the label, banner and action tiles)')
    blob = (HELP / 'romaji_labels_v2.bin').read_bytes()
    # the 'A' record also appears inside the cell table we insert ourselves, so ignore our own
    # written regions and require exactly one other copy: the font page the game loads into tiles
    # $C0-$FF. There are two of them now - the painter code in bank $85 and the 112-record cell
    # table in bank $68 - and a rebuilt disc carries both, so a --check must skip both or it
    # reports the table's own A records as extra font pages (measured: 5 hits, s43).
    mine = [(base85 + LABELS, base85 + LABELS + len(blob)),
            (base68 + (CELLS - 0xC000), base68 + (CELLS - 0xC000) + CELL_SIZE * 112)]
    t_a = [h for h in find_hits(ud, GLYPH_A) if not any(lo <= h < hi for lo, hi in mine)]
    if len(t_a) != 1:
        raise SystemExit(f"'A' glyph record: {len(t_a)} hits outside our own block, expected 1")
    t_a = t_a[0]
    # --- B0. the 8x8 page for the field path --------------------------------------------------
    # typed characters draw tile = code + $80, so the page slot for a code must hold the same glyph
    # the grid shows. Caps are left alone (the shipped page already has them, and the grid uses them).
    print('\nB0. glyph page (codes the grid uses, except A-Z)')
    used = sorted({c for _, c in GRID_CELLS + BANNER_CELLS + ACTION_CELLS
                   if c and not 0x41 <= c <= 0x5A})
    for code in used:
        o = t_a + (code - 0x41) * 32
        want = glyph16(code, ud, t_a) + bytes(16)
        w.put(o, want, f'page slot ${code:02X} ({chr(code)!r}) at ud ${o:X}', accept=(ud[o:o + 32],))
    print(f'  {len(used)} slot(s): {", ".join(f"${c:02X}" for c in used)}')
    cells = build_cells(ud, t_a)
    old_banner = b''.join(bytes([(t * 16 + 8) & 0xFF, (t * 16 + 8) >> 8]) + glyph16(c, ud, t_a)
                          for t, c in BANNER_CELLS)
    origin = base85 + LABELS
    if origin + len(blob) > base85 + 0xA700:      # stay inside the proven $A500-$A6FF code page
        raise SystemExit(f'label routine is {len(blob)} B and would run past $A700')
    w.put(origin, blob, f'label routine ({len(blob)} B) at ${LABELS:04X}',
          accept=(bytes([0xFF]) * len(blob),),
          prefix_ok=(bytes.fromhex('2020a5'), bytes.fromhex('08780da25a')))
    w.put(base68 + (CELLS - 0xC000), cells, f'grid cell table ({len(cells)} B, 90 slots) at card ${CELLS:04X}',
          accept=(bytes(len(cells)), legacy_cells(ud, t_a)[:len(cells)]))
    actions_tbl = cell_records(ACTION_CELLS, ud, t_a)
    w.put(base68 + (ACTIONS - 0xC000), actions_tbl,
          f'action cell table ({len(actions_tbl)} B, 9 cells) at card ${ACTIONS:04X}',
          accept=(bytes(len(actions_tbl)),), prefix_ok=(old_banner[110:118],))
    bat = b''.join(bytes([w_ & 0xFF, w_ >> 8, v & 0xFF, v >> 8]) for w_, v in BAT_WORDS)
    w.put(base68 + (BAT_TABLE - 0xC000), bat, f'word table ({len(bat)} B, {len(BAT_WORDS)} entries) '
                                   f'at card ${BAT_TABLE:04X}', accept=(bytes(len(bat)),))
    paper = b''.join(bytes([p_ & 0xFF, p_ >> 8]) for p_ in PAPER_ADDRS)
    w.put(base68 + (PAPER - 0xC000), paper, f'paper table ({len(paper)} B, {len(PAPER_ADDRS)} tiles) '
                                 f'at card ${PAPER:04X}', accept=(bytes(len(paper)),))
    # --- B5. the banner records: 11 x 10 B, glyph rows only (the painter supplies $FF then $00) ------
    rec, text_w = banner_records()
    w.put(base68 + (BANNER - 0xC000), rec,
          f'banner records (11 x 10 B, "Enter your name" {text_w} px) at card ${BANNER:04X}',
          accept=(bytes(len(rec)),), prefix_ok=(old_banner[:8],))
    # --- B4. cursor sprite offset: +3 px on the X of every one of the 90 cells ------------------
    # Measured live (session 38): the sprite is anchored bottom-left of the cell, so stock sits ~2-3 px
    # left of the glyph. The table is 90 x [X lo][Y hi] at $A425, read by $A410. Data-only edit.
    print('\nB4. cursor cell table ($A425, 90 x 2 B): X +3')
    cur0 = ud[base85 + CELL_POS: base85 + CELL_POS + 180]
    # IDEMPOTENCE: the shift is absolute, not relative. The stock table's first X is $33 (the JP
    # track's $A425 reads 33 72 3b 72 ...); ours is $36. Adding 3 to an already-shifted table moved
    # the marker twice on a re-run, so the write is gated on which form is there.
    tag = cur0[0]
    if tag == 0x36:
        print(f'  already  ${CELL_POS:04X}  cursor cell table (X +3 px) at $A425')
    elif tag != 0x33:
        raise SystemExit(f'  REFUSE   ${CELL_POS:04X}  cursor cell table: first X is ${tag:02X}, '
                         f'expected $33 (stock) or $36 (ours) - the table moved; re-derive')
    else:
        cur1 = bytearray(cur0)
        for _i in range(0, 180, 2):
            cur1[_i] = (cur1[_i] + 3) & 0xFF
        w.put(base85 + CELL_POS, bytes(cur1), 'cursor cell table (90 cells, X +3 px) at $A425',
              accept=(cur0,))

    w.put(base85 + HOOK_LABELS, bytes([0x20, LABELS & 0xFF, LABELS >> 8]),
          f'hook ${HOOK_LABELS:04X}: lda $20AB -> jsr ${LABELS:04X}',
          accept=(bytes.fromhex('adab20'), bytes([0x20, LABELS & 0xFF, LABELS >> 8])))
    w.put(base85 + HOOK_CURSOR, bytes([0x20, LABELS_CURSOR & 0xFF, LABELS_CURSOR >> 8]),
          f'hook ${HOOK_CURSOR:04X}: lda $389A -> jsr ${LABELS_CURSOR:04X}',
          accept=(bytes.fromhex('ad9a38'), bytes([0x20, LABELS_CURSOR & 0xFF, LABELS_CURSOR >> 8])))
    # --- B6. the measured banner/fade hook: bank $80 $5C99, the 30-row BAT commit ----------------
    # MEASURED s50 (tr/trace_attr/banner_jp_attr.json): that commit is the LAST writer of the banner
    # row (frame 301, before the fade at ~330). ent_banner runs the stock jsr $4436 first, guards on
    # this bank's clear routine, then repaints. Located by OLD bytes, never by the bank base.
    # The hook can NOT jump straight into bank $85: $5C99 runs in every scene and MPR5 is only $85
    # on the name screen, so `jsr $A6xx` would land in whatever bank is mapped. It goes through the
    # page-1 bootstrap (`jsr $7915`, bank $81 = MPR3 in every scene and state measured), which maps
    # bank $68 and runs dispatcher index B; that routine guards on MPR5 + the clear signature, so
    # other scenes run the stock copy and nothing else.
    tbl = read_ud(raw, base68 + (0xCD1E - 0xC000) + 0x0F * 2, 2)   # tgtTbl base (dispatch.asm)
    if tbl != bytes([(DISP_BANNER - 1) & 0xFF, (DISP_BANNER - 1) >> 8]):
        raise SystemExit(f'dispatcher index F is {tbl.hex(" ")}, expected ${DISP_BANNER - 1:04X} - '
                         f'rebuild helpers (helpers/dispatch.asm)')
    # The hook is the instruction pair AFTER the stock copy, not the copy call itself: the
    # dispatcher maps bank $68 into MPR6 to reach this routine, and the stock copy reads its 32x30
    # screen map through ($05) = $C044 - inside that window. Calling the copy from the dispatcher
    # made it read OUR card RAM instead of bank $86 and stalled the screen build (s50; bisected,
    # diagnosed in tr/banner_hook_stall_s50_answer.md).
    #   $5C9C stock: 64 12 64 13   (STZ $12 / STZ $13)
    #   $5C9C ours : ea 20 19 79   (NOP / JSR $7919; the JSR at $5C9D pushes $5C9F -> index F)
    # $7919 is `boot` itself, NOT the $7915 wrapper: the wrapper does `jsr boot`, which pushes its
    # own return address ($7918) on top, and the dispatcher reads PCL & $0F off that - it saw $18
    # and went to table entry 8 instead of F (measured, s50: the paint never ran). Every other
    # patched site JSRs $7919 directly for the same reason.
    site = find(ud, BANNER_PRE, 'bank $80 30-row BAT commit prelude', expect=1)[0] + 11
    want = bytes([0xEA, 0x20, 0x19, 0x79])       # NOP / JSR $7919 (boot, not the $7915 wrapper)
    stock = bytes.fromhex('64126413')            # STZ $12 / STZ $13, which the routine re-runs
    have = ud[site:site + 4]
    if have not in (stock, want):
        raise SystemExit(f'  REFUSE   bank $80 ${site + 0x2000:04X}: found {have.hex(" ")}, '
                         f'expected 64 12 64 13 (stock) or {want.hex(" ")} (ours)')
    # DEFAULT ON. This site used to be opt-in (`BANNER_HOOK=1`), so a normal rebuild printed SKIP and
    # shipped a disc without the call: the painter then only ran from the late $A25E backstop, so the
    # name screen stayed kana through the fade (s51, `tr/fade_hook_dropped_s51.md`). No gate covered
    # those 4 bytes and every gate stayed green. Now `BANNER_HOOK=0` is the only way to drop it.
    if os.environ.get('BANNER_HOOK', '1') != '0':
        w.put(site, want, f'hook bank $80 $5C9C: stz $12/stz $13 -> nop + jsr $7919 '
                          f'(boot, dispatcher index F = $CD40 banner)', accept=(stock, want))
    else:
        print('  SKIP     bank $80 $5C9C banner hook (BANNER_HOOK=0 - deliberate opt-out)')

    # --- B2. six name cells at 8 px pitch -----------------------------------------------------
    print('\nB2. six field cells (8 px pitch, no artwork touched)')
    cells = bytearray()
    for k in range(6):
        addr = 0x020D + k        # 1 word per cell: 8 px pitch inside the blank run $020D-$0212
        # the drawer shifts the high byte left 6 and adds the low: entry = (addr>>6, addr&$3F)
        cells += bytes([addr & 0x3F, (addr >> 6) & 0xFF])
    w.put(base85 + FIELD_TABLE, bytes(cells), f'cell-address table ({len(cells)} B) at ${FIELD_TABLE:04X}',
          accept=(bytes([0xFF]) * len(cells),), prefix_ok=(bytes(cells[:2]),))
    w.put(base85 + FIELD_LO_OP, bytes([FIELD_TABLE & 0xFF, FIELD_TABLE >> 8]),
          f'${FIELD_LO_OP:04X}: lda $A331,y -> lda ${FIELD_TABLE:04X},y',
          accept=(bytes.fromhex('31a3'), bytes([FIELD_TABLE & 0xFF, FIELD_TABLE >> 8])))
    w.put(base85 + FIELD_HI_OP, bytes([(FIELD_TABLE + 1) & 0xFF, (FIELD_TABLE + 1) >> 8]),
          f'${FIELD_HI_OP:04X}: lda $A332,y -> lda ${FIELD_TABLE + 1:04X},y',
          accept=(bytes.fromhex('32a3'), bytes([(FIELD_TABLE + 1) & 0xFF, (FIELD_TABLE + 1) >> 8])))
    w.put(base85 + CLEAR_OP, b'\x06', f'${CLEAR_OP:04X}: clear loop cpy #$04 -> #$06',
          accept=(b'\x04', b'\x06'))
    w.put(base85 + EMPTY_OP, b'\x06', f'${EMPTY_OP:04X}: empty check cpy #$04 -> #$06',
          accept=(b'\x04', b'\x06'))

    for op in DRAGON_OPS:
        w.put(base85 + op - 1, b'\xA9\xB9', f'${op:04X}: dragon name slot $36BA -> $36B9',
              accept=(b'\xA9\xBA', b'\xA9\xB9'))
    w.put(base85 + CLEAR_END, b'\xEA' * 4, f'${CLEAR_END:04X}: no $FF after the six letters (it landed on the flags)',
          accept=(bytes.fromhex('a9ff91f8'), b'\xEA' * 4))

    # --- B3. the cursor clamp: the bytecode's `if $389A != 3 then inc` -------------------------
    # MEASURED (session 8, write breakpoint on system RAM $189A): the increment itself has NO bound
    # - it is bank $82 $81A0 (`b2 9c / 1a / 92 9c`, the variable address in ZP $9C/$9D). After the
    # cursor reaches 3 an accept press does not write $389A AT ALL, so the stop is a branch in the
    # bank-$85 bytecode. Two statements carry it:
    #     d0 9a 38    C3    ed    b3 06    d1 9a 38
    #     push var    push 3   !=   branch   inc var
    # The C-family opcode pushes its LOW NIBBLE as a constant ($80CD: `and #$0f`), `ed` is the
    # 16-bit `!=` compare ($82A3 -> push 1/0 via $82CA/$82CE) and `b3` is branch-if-nonzero ($817C).
    # So it reads "if the cursor is not 3, increment it" and six cells need `C5`.
    print('\nB3. cursor clamp (bytecode: `if $389A != 3 then inc` -> `!= 5`)')
    for _h in find(ud, bytes.fromhex('edb306d19a38'), 'bytecode cursor clamp', expect=2):
        if ud[_h - 1] not in (0xC3, 0xC5):
            raise SystemExit(f'clamp at ud ${_h - 1:X}: C-op is {ud[_h - 1]:#04x}, expected C3/C5')
        w.put(_h - 1, b'\xC5', f'clamp at ud ${_h - 1:X}: push $03 -> push $05',
              accept=(b'\xC3', b'\xC5'))

    # the cursor's own pen table: 4 pairs at $A2BD, read with y = cursor*2 and immediately followed
    # by code, so the 6-entry form moves out into the $FF padding. Stock values are $506C + $10*i -
    # i.e. a 16 px step, which is the OLD cell pitch (the cell table was $080D + 2*i = 2 words).
    # Six cells sit at 8 px ($020D + 1*i), so the pen must step 8 too: measured on hardware, the
    # 16 px step left the marker a full cell past the last one at cursor 5 ($3894 = $BC vs $94).
    pens = bytearray()
    for _i in range(6):
        _v = 0x506C + 0x08 * _i
        pens += bytes([_v & 0xFF, _v >> 8])
    w.put(base85 + PENS, bytes(pens), f'cursor pen table (12 B, 6 cells) at ${PENS:04X}',
          accept=(b'\xFF' * len(pens),), prefix_ok=(bytes(pens[:2]),))
    w.put(base85 + PEN_LO_OP, bytes([PENS & 0xFF, PENS >> 8]),
          f'${PEN_LO_OP:04X}: lda $A2BD,y -> lda ${PENS:04X},y',
          accept=(bytes.fromhex('bda2'), bytes([0x1C, 0xA9]), bytes([PENS & 0xFF, PENS >> 8])))
    w.put(base85 + PEN_HI_OP, bytes([(PENS + 1) & 0xFF, (PENS + 1) >> 8]),
          f'${PEN_HI_OP:04X}: lda $A2BE,y -> lda ${PENS + 1:04X},y',
          accept=(bytes.fromhex('bea2'), bytes([0x1D, 0xA9]), bytes([(PENS + 1) & 0xFF, (PENS + 1) >> 8])))

    # --- TEMP probe: who calls the accept routine ----------------------------------------------
    if os.environ.get('PROBE_CALLER'):
        print('\nP. TEMP probe: log the $A339 caller')
        w.put(base85 + 0xA339, bytes([0x20, BOOTSTRAP & 0xFF, BOOTSTRAP >> 8]),
              f'hook $A339: lda $3893 -> jsr ${BOOTSTRAP:04X} (dispatcher index $B)',
              accept=(bytes.fromhex('ad9338'), bytes([0x20, BOOTSTRAP & 0xFF, BOOTSTRAP >> 8])))

    # --- D. dialogue name stride ---------------------------------------------------------------
    # The pump draws one cell per call and advances the text pointer by $352E (stock: the SJIS pair
    # width, 2). A one-byte ASCII name needs stride 1 or every other letter draws ("SCOT" -> "SO").
    # The hook goes at the ADVANCE SITE $7444 (`jsr $7598`, 3 bytes -> `jsr $7919`), not at the
    # marker: $7405 recomputes $352E once per pump CALL, so a stride forced at the marker ($75EB)
    # desynchronises the rest of the message body - measured, "nbthll L'Aor noin 8or tle ... bel used
    # telepathy." - while $7444 runs once per CELL and can decide per cell from $352D (set by the
    # marker handler, cleared when the name buffer's $00 restores the message pointer).
    # Dispatcher index = (site+2) & $0F = $7446 & $0F = 6, which is free; $7441 would have been
    # index 3 (the DTE decode hook). Routine: $C960 (build/helpers/romaji_stride.asm).
    print('\nD. dialogue name stride (1 byte per glyph while the name is spliced)')
    base81 = find(ud, HANDLER_TAIL, 'dialogue name handler tail', expect=1)[0] - 0x75EE
    w.put(base81 + ADVANCE_SITE, bytes([0x20, BOOTSTRAP & 0xFF, BOOTSTRAP >> 8]),
          f'hook ${ADVANCE_SITE:04X}: jsr $7598 -> jsr ${BOOTSTRAP:04X} (index 6, advstride $C960)',
          accept=(bytes.fromhex('209875'), bytes([0x20, BOOTSTRAP & 0xFF, BOOTSTRAP >> 8])))

    # --- C. ASCII name converter --------------------------------------------------------------
    # s59 LV3-CRASH-1: the copier no longer lives in bank $84. $D400+ of that bank is the battle's
    # enemy-record area (every byte of $D400-$DFFF is written by some scene, 561 states), so `jsr $D400`
    # ran enemy data the first time a battle line pumped a name (the spell-learn message) and crashed
    # the game. The copier is now namecopy.bin in bank $68 at $DF40 (disc_only.NAMECOPY), reached through
    # the trampoline: index (site+2)&$0F = $CFE6&$0F = 6, shared with advstride, which forwards a $CFxx
    # caller (romaji_stride.asm). The disc's $D400 stays $FF padding, as the JP disc has it.
    print('\nC. name converter (one byte per code) - hook only; the copier is in bank $68 $DF40')
    w.put(base84 + HOOK_NAME, bytes([0x20, BOOTSTRAP & 0xFF, BOOTSTRAP >> 8]),
          f'hook ${HOOK_NAME:04X}: cly/lda ($F8),y -> jsr ${BOOTSTRAP:04X} (index 6 -> namecopy $DF40)',
          accept=(bytes.fromhex('c2b1f8'), bytes([0x20, BOOTSTRAP & 0xFF, BOOTSTRAP >> 8])))

    if a.check:
        print(f'\ncheck only: {w.n_written} write(s) would be made')
        return 0
    if len(w.raw) != len(raw):
        raise SystemExit('length changed — refusing to write')
    path.write_bytes(bytes(w.raw))
    digest = hashlib.sha1(bytes(w.raw)).hexdigest()[:8]
    print(f'\n-> {path.name}  {w.n_written} write(s)  sha1 {digest}  '
          f'({len(w.raw)} B; edcre still has to run over it)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
