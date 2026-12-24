"""Assemble the disc-only (System Card free) renderer image and its BaseRAM entry stubs.

Layout decided in build/disc_only_audit.md §3f, all addresses measured:

  bank $68, mapped at CPU $C000 (MPR6 = $68 while our code runs)
      $C000  font        1,536 B   96 glyphs x 16 rows, 1bpp
      $C600  width          96 B   per-glyph advance in px
      $DE00  DTE table     192 B   96 codes x 2 ASCII chars (was $C660 / 176 B)
      $C710  decoder        58 B   expands $A0-$F7 into two characters
      $C750  shift/mask     80 B   VWF blit (re-based, byte-identical to the card copy)
      $C7B0  advance        18 B
      $C7C2  advance2       37 B  (1-byte stream for ASCII in the $38A5 name buffers, else 2)
      $C800  glyph         280 B   replaces `jsr $E060`; ASCII + full-width digit/letter map

  BaseRAM $39CA (461 B gap, zero in 8/8 savestates, always mapped) - entry stubs:
      save MPR6, map bank $68, jsr target, restore MPR6, rts          (~16 B each)

Everything here is byte-for-byte the code that already renders correctly from the card; only its
address changes, plus one genuinely new routine (the glyph deposit) which was written and assembled
with WLA DX (`build/helpers/disc_glyph.asm`, verified byte-identical to the Python model).

Usage: python build/disc_only.py            # writes build/bank68.bin + build/baseram.bin + a map
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / 'build'))

import cardfont as C          # noqa: E402  the assembler + the three helper sources
import dte_patch as D         # noqa: E402  the DTE decoder source
from fontpatch_test2 import Asm   # noqa: E402

# the three routines are vendored with their WLA DX sources (build/helpers/*.asm + *.bin);
# build/vendor/wla holds the assembler, see build/helpers/build.sh
WLA = ROOT / 'build/helpers'
BANK_BASE = 0xC000
FONT = 0xC000
WIDTH = 0xC600
BDIR = 0xC680          # s86g: $354E battle direction trampoline (bdir.asm, index 1)
TABLE = 0xDE00         # moved out of $C660: a 96-code table is 192 B and would run into the
                       # decoder at $C710. $CD40-$DFFF is free (the bank is used to $CD00+0x40).
DECODER = 0xC710
SHIFT = 0xC750
ADV = 0xC7B0
ADV2 = 0xC7C2
GLYPH = 0xC800
STRIDE = 0xC950         # dialogue name stride (romaji_stride.asm), between glyph end and itemdraw
ITEMDRAW = 0xC9A0       # s86d: narrow item-name stub (itemdraw.asm, index 4/C, bank $7F)
BANK_SIZE = 0x2000

BRAM = 0x39CA          # BaseRAM stub area
# NOTE: every stub is exactly 20 bytes, so they must be spaced 0x14 apart. (0x10 spacing makes each
# stub overwrite the tail of the previous one — the advance/glyph/decoder stubs then execute garbage
# while the first one still works, which looks like "only one glyph renders".)
STUB_LEN = 20
# Every stub is the same 28-byte shape (30 for the glyph, which also has to block interrupts), so
# space them 0x20 apart. The stub MUST preserve A both ways: the decoder *returns* the character in A
# and advance2 has to leave the text-pointer stride in A (2, or 1 in narrow mode),
# and restoring MPR6 loads the old bank number into A.
STUB_SHIFT = BRAM
STUB_ADV = BRAM + 0x20
STUB_ADV2 = BRAM + 0x40
STUB_GLYPH = BRAM + 0x60
STUB_DECODER = BRAM + 0x80
COPY_STUB = BRAM + 0xA0
INSTALL = 0xCA00        # boot installer (build/helpers/install.asm)
DISPATCH = 0xCD00       # renderer dispatcher, in bank $68 (build/helpers/dispatch.asm)
SUBS = 0xCE00           # voice subtitles (s56): hooks + WAIT pre-decoder + cue table (build/helpers/subs.asm)
TABLES = 0xD200         # name-entry tables (romaji_labels_v2: 90 grid + 9 action records, 11 banner
                        # records, word/paper tables), 0x8A4 B reserved, $D200-$DAA3; s50 uses to $D9D0.
                        # LEFT AS ZEROS HERE: romaji_name_patch.py writes them
                        # into this image on the finished disc (it needs the font page to build them),
                        # and the IPL installs the whole bank, so they arrive in card RAM for free.
NEWBLOBS = 0xCC00       # the five patched call sites, concatenated
ENEMYNAME = 0xCC60      # s86: enemy-name trampoline (enemyname.asm, index 0, bank $69 $B000)
NAME4X7 = 0xDAC1        # s45: the $FC name-row packer blob (NAME4X7..$DDCF, scratch $DEC0)
SCRATCH = 0xDEC0        # name4x7's 128 B tile payload; the first byte after the DTE table ($DEBF)
SPELLS = 0xD000         # s59 SPELL-NAMES-1: English spell names (spells.bin, build/spell_names.py), read by namecopy
NAMECOPY = 0xDF40       # s59: the pump's ASCII name copier (namecopy.asm), moved out of bank $84 $D400
                        # (battle writes enemy records there); $DF40-$DFFF was free (bank_layouts.md),
                        # zero in all 450 EN states measured s59


def slot_fits(addr, size, limit, label):
    """A blob may not run into the bank's NEXT occupant, not merely into the end of some nominally
    larger slot. Measured failure (found in the s33 audit, fixed s46c): the glyph deposit was checked
    against DISPATCH ($CD00) — a 1,280 B window — while its real neighbour is the dialogue name stride
    at $C950 (336 B). A 343 B glyph blob (7 B over) would have overwritten the stride and *every* gate
    would still have passed; only the assembler noticed, because it recomputes the stride start."""
    if limit is not None and addr + size > limit:
        raise SystemExit(f'{label} is {size} B but only {limit - addr} B fit '
                         f'(${addr:04X}..${limit:04X}, next occupant ${limit:04X})')


def stub_slot(used, at, name):
    """A BaseRAM stub must fit in the gap before its slot: the call sites jump to the slot ADDRESS, so
    a stub that overruns it silently shifts every later stub while the code keeps calling `at` — the
    same failure the 0x10 spacing produced (each stub overwrote the previous one's tail)."""
    if used > at - BRAM:
        raise SystemExit(f'stub {name}: {used} B already placed but its slot starts at ${at:04X} '
                         f'({at - BRAM} B) - the stubs would overlap')


def bank64k(font, width, table):
    """Lay the data + code out in one 8 KB bank image addressed at $C000."""
    img = bytearray(BANK_SIZE)

    def put(addr, blob, label):
        off = addr - BANK_BASE
        end = off + len(blob)
        if end > BK:
            raise SystemExit(f'{label} runs past the bank ({end} > {BK})')
        if any(img[off:end]):
            raise SystemExit(f'{label} overlaps something at ${addr:04X}')
        img[off:end] = blob
        print(f'  ${addr:04X}  {len(blob):5d} B  {label}')

    def code(addr, blob, label):
        # code may not collide either; callers pad between routines
        put(addr, blob, label)

    return img, put, code


def new_bytes():
    """The five call-site replacements the installer writes into CD RAM at boot.

    Every site becomes `jsr $7919` — the page-1 bootstrap in build/helpers/tramp.asm — which saves A
    and MPR6, maps bank $68 and dispatches to the right routine by looking at the return address.
    Inside the 38 bytes at $7915 that the card build already replaces, so no RAM is needed.
    """
    BOOT = 0x7919
    jsr = bytes([0x20, BOOT & 0xFF, BOOT >> 8])
    out = bytearray()
    out += (WLA / 'tramp.bin').read_bytes()                      # $7915: 38 B incl. bootstrap + ret2
    out += jsr + b'\x60' + b'\xEA' * 2                          # $7747: 6 B  jsr/rts (was a jmp)
    # $771C: 4 B. MID-ROUTINE: this site sits inside the $76FE draw-string loop, and advance2
    # leaves A = 2 *for the displaced `lda #$02`* at $771E — the stock tail ($7720 clc / adc $79 /
    # sta $79 / cla / adc $7a / sta $7a / bra $7702) is still there and must be reached. An RTS
    # here returns out of $76FE after ONE character (the cooked $FB records draw one glyph each,
    # so the title-menu START/CONTINUE labels come out blank). The byte must be a NOP.
    out += jsr + b'\xEA'
    out += jsr                                                   # $78AA: 3 B  (was jsr $E060)
    out += jsr + bytes.fromhex('90554c1974')                     # $7411: 8 B  pump hook
    # the line-break sites: the card build points them at its own helper ($FF5A in bank 0), which on a
    # stock card is BIOS ROM. Ours is the 7-byte helper at $7934 (lda #$03 / sta $7b / jmp $775b).
    out += bytes([0x20, 0x34, 0x79, 0xEA, 0xEA])                 # $7506: box newline (5 B)
    out += bytes([0x20, 0x34, 0x79, 0xEA, 0xEA])                 # $7755: auto-wrap  (5 B)
    return bytes(out)


def main():
    global BK
    BK = BANK_SIZE
    font = (ROOT / 'build/vwf/font8x16.bin').read_bytes()
    width = (ROOT / 'build/vwf/fontwidth.bin').read_bytes()
    table = (ROOT / 'build/dte_table_rec.bin').read_bytes()
    if len(font) != 1536:
        raise SystemExit(f'font is {len(font)} B, expected 1536')
    if len(width) != 96:
        raise SystemExit(f'width table is {len(width)} B, expected 96')
    if len(table) not in (176, 192):
        raise SystemExit(f'DTE table is {len(table)} B, expected 176 (88 codes) or 192 (96 codes)')

    # --- re-base the proven routines ------------------------------------------------
    # the decoder references TABLE and FLAG; the helpers only their own base. The flag must be a byte
    # of OUR bank: BaseRAM $35B5-$35BA is a stock string buffer (copy from $38BC).
    old_tbl, old_flag = D.TBL, D.FLAG
    D.TBL = TABLE
    D.FLAG = D.FLAG_B68
    dec = D.decoder()
    D.TBL, D.FLAG = old_tbl, old_flag

    b = bytearray(BANK_SIZE)

    def place(addr, blob, label, limit=None):
        off = addr - BANK_BASE
        slot_fits(addr, len(blob), limit, label)
        if any(b[off:off + len(blob)]):
            raise SystemExit(f'{label} overlaps at ${addr:04X}')
        b[off:off + len(blob)] = blob
        print(f'  ${addr:04X}  {len(blob):5d} B  {label}'
              + (f'   (slot ${addr:04X}-${limit - 1:04X}, {limit - addr - len(blob)} B spare)'
                 if limit else ''))

    print('bank $68 image:')
    # Every blob is bounded by the NEXT occupant of bank_layouts.md, never by a nominal slot end.
    place(FONT, font, 'font (8x16, 96 glyphs)', WIDTH)
    place(WIDTH, width, 'width / advance table', BDIR)
    bdirf = WLA / 'bdir.bin'
    if not bdirf.exists():
        raise SystemExit('FATAL: build/helpers/bdir.bin is missing - assemble bdir.asm')
    place(BDIR, bdirf.read_bytes(), 'battle direction $354E trampoline (index 1)', DECODER)
    place(TABLE, table, f'DTE table ({len(table)//2} codes)', SCRATCH)
    place(DECODER, dec, f'decoder (TBL -> ${TABLE:04X})', SHIFT)

    shift = (WLA / 'helper_shift.bin').read_bytes() if (WLA / 'helper_shift.bin').exists() else None
    adv = (WLA / 'helper_adv.bin').read_bytes() if (WLA / 'helper_adv.bin').exists() else None
    glyph = (WLA / 'disc_glyph.bin').read_bytes() if (WLA / 'disc_glyph.bin').exists() else None
    if shift is None or adv is None or glyph is None:
        print('\nwaiting for WLA outputs: helper_shift.bin / helper_adv.bin / disc_glyph.bin')
        return 1
    # Sizes were pinned to exact values, which blocked a legitimate 14-byte fix (the $8140
    # ideographic space needs its own 12 px path). The real constraints are the slot bounds, and each
    # bound is the NEXT OCCUPANT, not a nominal window: SHIFT at $C750 -> ADV at $C7B0, ADV spans
    # $C7B0..$C7FF -> GLYPH at $C800, and GLYPH's neighbour is the dialogue name STRIDE at $C950
    # (336 B: 335 used, 1 spare) — not the dispatcher at $CD00, which is 1,280 B away and let a 343 B
    # glyph blob through (found in the s33 audit, fixed s46c).
    for name, blob, base, limit in (('shift', shift, SHIFT, ADV),
                                    ('adv', adv, ADV, GLYPH),
                                    ('glyph', glyph, GLYPH, STRIDE)):
        if len(blob) > limit - base:
            raise SystemExit(f'{name} blob is {len(blob)} B but only {limit - base} B fit '
                             f'(${base:04X}..${limit:04X})')
    place(SHIFT, shift, 'VWF shift/mask', ADV)
    place(ADV, adv[:18], 'advance', ADV2)
    place(ADV2, adv[18:], 'advance2', GLYPH)
    place(GLYPH, glyph, 'glyph deposit (replaces jsr $E060)', STRIDE)
    stridef = WLA / 'romaji_stride.bin'
    if stridef.exists():
        place(STRIDE, stridef.read_bytes(), 'dialogue name stride (for the $75EB hook)', ITEMDRAW)
    # s86d: narrow proportional item-name stub (dispatcher index 4/C -> $C9C0/$C9A0, bank $7F).
    idrawf = WLA / 'itemdraw.bin'
    if not idrawf.exists():
        raise SystemExit('FATAL: build/helpers/itemdraw.bin is missing - assemble itemdraw.asm')
    place(ITEMDRAW, idrawf.read_bytes(), 'narrow item-name stub (index 4/C, bank $7F)', INSTALL)
    # s86: enemy-name trampoline (dispatcher index 0 -> $CC60, reads bank $69 $B000-$BFFF).
    enmf = WLA / 'enemyname.bin'
    if not enmf.exists():
        raise SystemExit('FATAL: build/helpers/enemyname.bin is missing - assemble enemyname.asm')
    place(ENEMYNAME, enmf.read_bytes(), 'enemy name trampoline (index 0, bank $69 $B000)', DISPATCH)
    dispfile = WLA / 'dispatch.bin'
    if dispfile.exists():
        place(DISPATCH, dispfile.read_bytes(),
              'renderer dispatcher + target table (called from the page-1 bootstrap)', SUBS)
    # s56 voice subtitles: dispatcher indices 2/5 (voice-line start), A (message start) and 3 (the
    # pump byte, in front of the decoder) land in subs.asm's jump table at $CE00. FAIL CLOSED: the
    # dispatcher table now points there, so a missing subs.bin would send every pump byte to $0000.
    subsf = WLA / 'subs.bin'
    if not subsf.exists():
        raise SystemExit('FATAL: build/helpers/subs.bin is missing - run build/voice_subs_build.py '
                         'then bash build/helpers/build.sh (dispatch.asm points indices 2/3/5/A at it)')
    place(SUBS, subsf.read_bytes(), 'voice subtitles: hooks, WAIT pre-decoder, cue table', SPELLS)
    # s59 SPELL-NAMES-1: FAIL CLOSED - namecopy's spell branch reads names here by id ($3860).
    spf = WLA / 'spells.bin'
    if not spf.exists():
        raise SystemExit('FATAL: build/helpers/spells.bin is missing - run python build/spell_names.py')
    place(SPELLS, spf.read_bytes(), 'English spell names (namecopy, source $38BC)', TABLES)
    # RENDER-1 (s45): the $FC name-row packer. PRE (9 B) saves the game's X/Y for the dispatcher,
    # the tables follow, NAME is the index-8 target at $DC80. Free run $DAA4-$DDFF; payload buffer
    # at $DEC0. Only the 3-byte hook at $6D86 stays a disc-stage patch (it lives in bank $81).
    n47 = WLA / 'name4x7.bin'
    if n47.exists():
        # Its neighbour is the DTE TABLE at $DE00, not the payload buffer: the buffer ($DEC0-$DF3F)
        # sits AFTER the table, so a blob may not grow into it.
        place(NAME4X7, n47.read_bytes(), 'name4x7: PRE + tables + NAME ($FC name-row packer)', TABLE)
    # s59 LV3-CRASH-1: FAIL CLOSED - the pump hook (bank $84 $CFE4) dispatches here through advstride.
    ncf = WLA / 'namecopy.bin'
    if not ncf.exists():
        raise SystemExit('FATAL: build/helpers/namecopy.bin is missing - run bash build/helpers/build.sh '
                         '(the $CFE4 pump hook forwards to $DF40)')
    place(NAMECOPY, ncf.read_bytes(), 'pump ASCII name copier (index 6 via advstride, $CFxx caller)',
          BANK_BASE + BANK_SIZE)

    bank_img = bytes(b)                 # keep it: the stub loop below rebinds `b`
    (ROOT / 'build/bank68.bin').write_bytes(bytes(b))
    if any(b[TABLES - BANK_BASE: TABLES - BANK_BASE + 0x8A4]):
        raise SystemExit(f'the ${TABLES:04X} hole reserved for the name-entry tables is not empty')
    used = max(FONT, WIDTH, TABLE, DECODER, SHIFT, ADV, ADV2, GLYPH, DISPATCH,
               NAME4X7 + (n47.stat().st_size if n47.exists() else 0),
               TABLES + 0x8A4 - 0x40) + 0x40 - BANK_BASE
    print(f'-> build/bank68.bin ({BANK_SIZE} B, {used} used, '
          f'{BANK_SIZE - used} free in the bank)')

    # --- BaseRAM entry stubs -------------------------------------------------------
    # MPR6 is selected with `tam #$40` (bit 6), NOT #$06 — dshadoff's listing and the card
    # trampoline both use $40; #$60 would map two MPRs at once and unmap CD RAM.
    # Flags are preserved because the pump tests the decoder's carry to pick the kanji path.
    stubs = bytearray()
    print()
    print('BaseRAM stubs at $%04X (28 B each, MPR6 via #$40, A and flags preserved):' % BRAM)
    scratch = BRAM + 0xC0
    scratch2 = BRAM + 0xC2
    for name, target, at in (('shift', SHIFT, STUB_SHIFT), ('advance', ADV, STUB_ADV),
                             ('advance2', ADV2, STUB_ADV2), ('glyph', GLYPH, STUB_GLYPH),
                             ('decoder', DECODER, STUB_DECODER)):
        b = bytearray()
        if name == 'glyph':
            b += bytes([0x78])                                     # sei (long routine, IRQ would
                                                                   # run the page-6 handler out of $68)
        b += bytes([0x48,                                          # pha            keep A
                    0x43, 0x40,                                    # tma #$40       A = MPR6
                    0x8D, scratch & 0xFF, scratch >> 8,            # sta scratch
                    0xA9, 0x68,                                    # lda #$68
                    0x53, 0x40,                                    # tam #$40       map bank $68
                    0x68,                                          # pla            A = caller's
                    0x20, target & 0xFF, target >> 8,              # jsr target
                    0x8D, scratch2 & 0xFF, scratch2 >> 8,          # sta scratch2   keep the result A
                    0x08,                                          # php            keep the flags
                    0xAD, scratch & 0xFF, scratch >> 8,            # lda scratch
                    0x53, 0x40,                                    # tam #$40       restore MPR6
                    0x28,                                          # plp
                    0xAD, scratch2 & 0xFF, scratch2 >> 8,          # lda scratch2   A = result (C kept)
                    0x60])                                         # rts
        if name == 'glyph':
            b = b[:-1] + bytes([0x58, 0x60])                       # cli / rts
        stub_slot(len(stubs), at, name)
        if at - BRAM > len(stubs):
            stubs += bytes(at - BRAM - len(stubs))
        stubs += b
        print(f'  ${at:04X}  {len(b)} B  {name} -> ${target:04X}')
    (ROOT / 'build/baseram.bin').write_bytes(bytes(stubs))
    print(f'-> build/baseram.bin ({len(stubs)} B, base $%04X)' % BRAM)

    # --- boot install blob: the 4 records the IPL loads into bank $68 and runs at $CA00 ----------
    # 4 records = 8,192 B = the WHOLE bank, i.e. exactly the $C000-$DFFF window MPR6 maps. It used to
    # be 2 records ("the renderer lives below $C800"), which silently truncated the image once the DTE
    # table moved to $DE00 (offset $1E00): the decoder read zeros and every code drew a blank. Install
    # the full window so a datum can never again be placed outside the copy.
    install = WLA / 'install.bin'
    stale = ROOT / 'build/bank68_install.bin'
    # FAIL CLOSED. This used to be `if install.exists(): ... else: print(...)`, so a missing
    # install.bin left the PREVIOUS blob on disk to be appended as if it were current: a 4096 B
    # blob from the abandoned 2-record design shipped, the DTE table never reached bank $68, and
    # every text code expanded to $00 (2026-11-30). Never continue, and never leave the old file.
    if not install.exists():
        if stale.exists():
            stale.unlink()
        raise SystemExit('FATAL: build/helpers/install.bin is missing - run '
                         '"bash build/helpers/build.sh" first. Deleted the stale '
                         'build/bank68_install.bin so it cannot be shipped by a later stage.')
    blob = bytearray(4 * 2048)                  # IPLBLN = 4
    blob[:] = bank_img[:4 * 2048]               # the entire bank image, table included
    print()
    print('boot install blob (4 records -> bank $68 at $C000-$DFFF):')
    for addr, data, label in (
            (INSTALL, install.read_bytes(), 'installer stub (CD_READ + patch + jmp $4000)'),
            (NEWBLOBS, new_bytes(), 'five patched call sites (jsr $7919 + tails)')):
        off = addr - BANK_BASE
        if any(blob[off:off + len(data)]):
            raise SystemExit(f'{label} overlaps at ${addr:04X}')
        blob[off:off + len(data)] = data
        print(f'  ${addr:04X}  {len(data):5d} B  {label}')
    assert len(blob) == 8192, f'install blob must be 8192 B (4 records), got {len(blob)}'
    (ROOT / 'build/bank68_install.bin').write_bytes(bytes(blob))
    print('-> build/bank68_install.bin (8192 B = 4 records)')
    print('\nnext: patch the 4 call sites (shift/advance/advance2/glyph) and the pump hook at $7411')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
