"""Install the spleen 8x16 VWF font, its advance table and the VWF helper routines
into the System Card image that the project already ships.

Why the card and not the disc: Track 2 has **zero** unused sectors (build/scan_free.py:
25,459 sectors, all 'other'), so the Tengai Makyou II "new bank from free disc sectors"
trick does not transplant.  dshadoff's patch already lives in the card and already has an
8x16 mode ($FF=2) that emits exactly the 32-byte, 16-row, 2-bytes-per-row 1bpp cell
Monbit's blit reads - so the card is the code/data space.

Measured card layout (dshadoff IPS applied; card bank 0 = CPU $E000-$FFFF = file 0x0000,
card bank 1 = CPU $C000-$DFFF = file 0x2000):

    $CDBF  FONT1  8x16 table, 96 x 16 B = 1536 B   (file 0x2DBF)  <- spleen goes here
    $D3BF  FONT2  8x12 table, 96 x 12 B = 1152 B   (file 0x33BF)
    $D83F  FNTORG1 fetch routine                   (file 0x383F .. 0x38DB)
    $D8DC-$DFFF  free ($FF) = 1,824 B   -> width table at $D8E0, fetch stub at $D940
    $FF0A-$FFA9  free ($FF) = 160 B in bank 0 (always mapped) -> vwfShift / vwfAdvance
    $FFAA  "NUFONT" marker (dshadoff); reset vectors at $FFF6+

FONT1 is located by content (FONT2 is byte-identical to vendor/dshadoff/font8x12.bin and
FONT1 sits exactly 1536 B before it) and validated - dshadoff's 8x16 has O == 0 bitwise,
our spleen build does not - before anything is written.

Register contract (keep in sync with build/vwf_patch.py):
    vwfShift    $FF0A  jsr from CPU $7915 (game); replaces the fixed 4-px odd-column
                       shift.  Reads $1C (pixel x) + $35B8 (advance), shifts the 32-byte
                       cell at $2620 right by (x & 7) px, leaves the blit's ownership
                       masks in $02/$03.
    vwfAdvance  $FF6A  entered by jmp from CPU $7747.  x += advance, wrap at 192 px.
    vwfAdvance2 $FF80  jsr from CPU $771C (second draw path), no wrap, leaves A = 2.
    $D940       fetch stub: makes up dshadoff's STZ/SEC/SBC/STA and publishes the glyph's
                advance in $35B8 ($35B8 is unreferenced in the whole disassembly and 0 in
                every savestate on disk).

Usage:
    python build/cardfont.py            # -> build/card_vwf.pce
    python build/cardfont.py --check    # report the layout, write nothing
    python build/cardfont.py --nohlp    # font + width table only (stage-1 card)
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from fontpatch_test2 import Asm  # noqa: E402  (tiny 2-pass 6280 assembler)

SRC_CARD = ROOT / 'vendor/sysdir/syscard3.pce'
FONT12 = ROOT / 'vendor/dshadoff/font8x12.bin'
SPLEEN = ROOT / 'vwf/font8x16.bin'
WIDTHS = ROOT / 'vwf/fontwidth.bin'
OUT_CARD = ROOT / 'card_vwf.pce'

FONT1_SIZE = 96 * 16
WIDTH_ADDR = 0xD8E0          # card bank 1 free space ($D8DC-$DFFF is $FF)
FETCH_STUB = 0xD940          # right after the width table
HELPERS_ADDR = 0xFF0A        # card bank 0 free space ($FF0A-$FFA9 is $FF), always mapped
ADVANCE_ADDR = HELPERS_ADDR + 0x60      # $FF6A
ADVANCE2_ADDR = HELPERS_ADDR + 0x80     # $FF80

BANK1_FILE = 0x2000          # card bank 1 == CPU $C000 == file 0x2000
BANK0_FILE = 0x0000          # card bank 0 == CPU $E000 == file 0x0000

FETCH_PATCH = bytes.fromhex('64ee38e92085f8')     # STZ $EE / SEC / SBC #$20 / STA $F8


def cpu_to_file(addr):
    if 0xE000 <= addr <= 0xFFFF:
        return BANK0_FILE + (addr - 0xE000)
    if 0xC000 <= addr <= 0xDFFF:
        return BANK1_FILE + (addr - 0xC000)
    raise ValueError(hex(addr))


def hamming(a, b):
    return sum(bin(x ^ y).count('1') for x, y in zip(a, b))


def glyph(table, ch, h=16):
    i = ord(ch) - 0x20
    return table[i * h:(i + 1) * h]


def locate_fonts(card):
    f12 = FONT12.read_bytes()
    hits = [i for i in range(0, len(card) - len(f12)) if card.startswith(f12, i)]
    if len(hits) != 1:
        raise SystemExit(f'font8x12 table found {len(hits)}x in the card - refusing to guess')
    f2 = hits[0]
    f1 = f2 - FONT1_SIZE
    table = card[f1:f1 + FONT1_SIZE]
    if hamming(glyph(table, 'O'), glyph(table, '0')) != 0:
        raise SystemExit('table before font8x12 does not look like dshadoff 8x16 (O != 0)')
    return f1, f2, table


# ----------------------------------------------------------------- card-side asm
def shift_routine():
    """16-row 1bpp cell at $2620: shift the 16-bit row pair right by (x & 7) px.

    A row pair is (low byte = px 0-7, high byte = px 8-15), MSB = leftmost, so
    `lsr low / ror high` moves the pair one pixel right - the same primitive the stock
    routine uses four times for its fixed odd-column half-tile shift.
    """
    a = Asm(HELPERS_ADDR)
    a.db(0xA5, 0x1C)              # lda $1c          pixel x
    a.db(0x29, 0x07)              # and #$07         fineX
    a.branch(0xF0, 'masks')       # beq masks
    a.db(0xA8)                    # tay              fineX -> bit counter
    a.label('bits')
    a.db(0xA2, 0x00)              # ldx #$00
    a.label('rows')
    a.db(0x5E, 0x20, 0x26)        # lsr $2620,x
    a.db(0x7E, 0x21, 0x26)        # ror $2621,x
    a.db(0xE8, 0xE8)              # inx / inx
    a.db(0xE0, 0x20)              # cpx #$20
    a.branch(0xD0, 'rows')        # bne rows
    a.db(0x88)                    # dey
    a.branch(0xD0, 'bits')        # bne bits

    a.label('masks')
    # left mask: owned pixels are fineX..7 ($FF >> fineX).  Stock proves the
    # direction: its odd-column case (fineX 4, adv 12) leaves $02 = $0F, NOT $F0 --
    # $FF << fineX would erase exactly the columns this glyph writes.
    a.db(0xA5, 0x1C, 0x29, 0x07)  # lda $1c / and #$07
    a.db(0xA8)                    # tay
    a.db(0xA9, 0xFF)              # lda #$ff
    a.db(0xC0, 0x00)              # cpy #$00
    a.branch(0xF0, 'leftdone')
    a.label('lm')
    a.db(0x4A)                    # lsr a   (owned pixels move right with fineX)
    a.db(0x88)                    # dey
    a.branch(0xD0, 'lm')
    a.label('leftdone')
    a.db(0x85, 0x02)              # sta $02
    # right mask: k = fineX + advance - 8 ; top k bits are ours (k <= 0 -> nothing)
    a.db(0xA5, 0x1C, 0x29, 0x07)  # lda $1c / and #$07
    a.db(0x18)                    # clc
    a.db(0x6D, 0xB8, 0x35)        # adc $35b8        + advance
    a.db(0x38, 0xE9, 0x08)        # sec / sbc #$08
    a.branch(0x90, 'none')        # bcc none         (k < 0)
    a.branch(0xF0, 'none')        # beq none         (k == 0)
    a.db(0xC9, 0x09)              # cmp #$09
    a.branch(0xB0, 'full')        # bcs full         (k >= 8: whole byte)
    a.db(0xA8)                    # tay
    a.db(0xA9, 0xFF)              # lda #$ff
    a.label('rm')
    a.db(0x4A)                    # lsr a
    a.db(0x88)                    # dey
    a.branch(0xD0, 'rm')
    a.db(0x49, 0xFF)              # eor #$ff         -> top k bits
    a.branch(0x80, 'store')       # bra store
    a.label('full')
    a.db(0xA9, 0xFF)              # lda #$ff
    a.branch(0x80, 'store')
    a.label('none')
    a.db(0xA9, 0x00)              # lda #$00
    a.label('store')
    a.db(0x85, 0x03)              # sta $03
    a.db(0x60)                    # rts
    return a.assemble()


def advance_routine():
    """x += advance ; wrap when x reaches the 192 px box interior."""
    a = Asm(ADVANCE_ADDR)
    a.db(0xA5, 0x7B)              # lda $7b
    a.db(0x18)                    # clc
    a.db(0x6D, 0xB8, 0x35)        # adc $35b8
    a.db(0x85, 0x7B)              # sta $7b
    a.db(0xC9, 0xC0)              # cmp #$c0
    a.branch(0x90, 'ok')          # bcc ok
    a.db(0x64, 0x7B)              # stz $7b
    a.db(0x20, 0x5B, 0x77)        # jsr $775b    (engine newline: inc row / page)
    a.label('ok')
    a.db(0x60)                    # rts
    return a.assemble()


def advance2_routine():
    """Second draw path ($76FE) advances with inc $7b; give it the width instead and
    leave A = 2 for the instruction displaced at $771E (lda #$02)."""
    a = Asm(ADVANCE2_ADDR)
    a.db(0xA5, 0x7B)
    a.db(0x18)
    a.db(0x6D, 0xB8, 0x35)
    a.db(0x85, 0x7B)
    a.db(0xA9, 0x02)
    a.db(0x60)
    return a.assemble()


def fetch_stub():
    """Make up dshadoff's STZ $EE / SEC / SBC #$20 / STA $F8, then publish the advance."""
    a = Asm(FETCH_STUB)
    a.db(0x64, 0xEE)              # stz $ee      RET_CODE = 0 (ASCII accepted)
    a.db(0x38, 0xE9, 0x20)        # sec / sbc #$20
    a.db(0x85, 0xF8)              # sta $f8      _AL = glyph index
    a.db(0xAA)                    # tax
    a.db(0xBD, WIDTH_ADDR & 0xFF, WIDTH_ADDR >> 8)   # lda $d8e0,x
    a.db(0x8D, 0xB8, 0x35)        # sta $35b8
    a.db(0x60)                    # rts
    return a.assemble()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--nohlp', action='store_true', help='font + width table only')
    ap.add_argument('--out', default=str(OUT_CARD))
    a = ap.parse_args()

    card = bytearray(SRC_CARD.read_bytes())
    f1, f2, old = locate_fonts(bytes(card))
    spleen = SPLEEN.read_bytes()
    widths = WIDTHS.read_bytes()
    if len(spleen) != FONT1_SIZE or len(widths) != 96:
        raise SystemExit('build/vwf tables are the wrong size - run fontbuild_vwf.py')

    wa, sa, ha = cpu_to_file(WIDTH_ADDR), cpu_to_file(FETCH_STUB), cpu_to_file(HELPERS_ADDR)
    free = lambda off, n: card[off:off + n] == b'\xff' * n  # noqa: E731

    print(f'card {SRC_CARD.name}: {len(card)} B')
    print(f'  FONT1 (8x16) file 0x{f1:05X} = CPU $CDBF, {FONT1_SIZE} B  '
          f'(old O/0 hamming {hamming(glyph(old, "O"), glyph(old, "0"))})')
    print(f'  FONT2 (8x12) file 0x{f2:05X} = CPU $D3BF')
    print(f'  spleen O/0 hamming {hamming(glyph(spleen, "O"), glyph(spleen, "0"))}')
    print(f'  width table $D8E0 (file 0x{wa:05X}) 96 B   {"" if free(wa, 96) else "NOT "}free')
    print(f'  fetch stub  $D940 (file 0x{sa:05X}) 16 B   {"" if free(sa, 16) else "NOT "}free')
    print(f'  helpers     $FF0A (file 0x{ha:05X}) 160 B  {"" if free(ha, 160) else "NOT "}free')
    if a.check:
        return 0

    card[f1:f1 + FONT1_SIZE] = spleen
    card[wa:wa + 96] = widths
    writes = [(wa, widths), (f1, spleen)]
    if not a.nohlp:
        hits = [i for i in range(len(card)) if card.startswith(FETCH_PATCH, i)]
        if len(hits) != 1:
            raise SystemExit(f'fetch-stub site found {len(hits)}x - refusing to guess')
        stub, sh = fetch_stub(), shift_routine()
        ad, ad2 = advance_routine(), advance2_routine()
        if len(sh) > 0x60:
            raise SystemExit(f'shift routine {len(sh)} B does not fit the 0x60 window')
        if ADVANCE2_ADDR + len(ad2) > 0xFFAA:
            raise SystemExit('helpers overrun the NUFONT marker at $FFAA')
        # the SITE gets a jsr trampoline; the stub body goes to $D940.  Writing the body
        # over the site instead clobbers STZ <_AH / LDA <_DH / CMP #$2 / BEQ behind it,
        # which silently kills the mode dispatch and leaves the glyph cell unrefreshed.
        site = bytes([0x20, FETCH_STUB & 0xFF, FETCH_STUB >> 8]) + b'\xea' * (len(FETCH_PATCH) - 3)
        card[hits[0]:hits[0] + len(site)] = site
        card[sa:sa + len(stub)] = stub
        card[ha:ha + len(sh)] = sh
        a1 = cpu_to_file(ADVANCE_ADDR)
        card[a1:a1 + len(ad)] = ad
        a2 = cpu_to_file(ADVANCE2_ADDR)
        card[a2:a2 + len(ad2)] = ad2
        writes += [(hits[0], site), (sa, stub), (ha, sh), (a1, ad), (a2, ad2)]
        print(f'  fetch site  file 0x{hits[0]:05X}: {len(FETCH_PATCH)} B -> '
              f'jsr ${FETCH_STUB:04X} + NOPs')
        print(f'  fetch stub  ${FETCH_STUB:04X} = file 0x{sa:05X}, {len(stub)} B')
        print(f'  vwfShift    ${HELPERS_ADDR:04X}  {len(sh):2d} B  (budget 0x60)')
        print(f'  vwfAdvance  ${ADVANCE_ADDR:04X}  {len(ad):2d} B')
        print(f'  vwfAdvance2 ${ADVANCE2_ADDR:04X}  {len(ad2):2d} B')

    pathlib.Path(a.out).write_bytes(bytes(card))

    out = pathlib.Path(a.out).read_bytes()
    ok = all(out[o:o + len(d)] == d for o, d in writes)
    touched = set()
    for o, d in writes:
        touched.update(range(o, o + len(d)))
    ok_rest = all(out[i] == card[i] for i in range(len(out)) if i not in touched)
    print(f'\nwrote {a.out} ({len(out)} B)')
    print(f'  every write verifies: {ok}   nothing else changed: {ok_rest}')
    if not (ok and ok_rest):
        raise SystemExit('card verification failed')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
