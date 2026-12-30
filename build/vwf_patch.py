"""VWF renderer patches: font size / glyph buffer / variable advance / fine shift.

Stage font : spleen 8x16 through the card's $FF=2 path, still 12 px advance.
Stage vwf  : + width lookups, coarseX/fineX advance and an arbitrary fine-X shift
             (the "mask/tiling" rework).

Every site is a byte pattern against the code bank as it sits in CDRAM (CPU $4000-$BFFF
== CDRAM 0x0000-$7FFF while MPR2..MPR5 = $80..$83), plus the card-side asm that
build/cardfont.py injects into the System Card image.  Sites are those documented in
build/renderer_notes.md §4, re-read from build/cdram_disasm.txt.  Never patch by address
arithmetic.

Card side (measured layout, see build/cardfont.py):
    $CDBF  8x16 glyph table  -> build/vwf/font8x16.bin (1536 B, drop-in)
    $D8E0  96-byte advance table (new)
    $FF0A  helpers, always-mapped card bank 0: vwfShift, vwfAdvance
    $D83F  FNTORG1 fetch routine -> +6 bytes: store the glyph's advance into $35B8

Game side:
    $789F  A9 26 -> A9 20   glyph buffer $2626 -> $2620 (16 rows fill the whole cell)
    $78A7  A9 03 -> A9 02   $FF = 2 (8x16 set) instead of 3 (8x12)
    $78AD  11-byte clear loop -> NOP (it zeroes rows 0,1,14,15 of a 16-row glyph)
    $78E5  (3*x)/2 -> x                  lda/4a/4a/4a                  [stage vwf]
    $7915  4-px odd-column shift -> jsr vwfShift                        [stage vwf]
    $7747  inc $7b -> jmp vwfAdvance                                    [stage vwf]

$35B8 is the RAM byte the card writes the current advance to.  It is unreferenced in
the whole disassembly and is 0 in every savestate on disk (measured); zero page, by
contrast, is 100 % referenced.

Usage:
    python build/vwf_patch.py --stage font                   # -> build/vwf_state.raw
    python build/vwf_patch.py --stage font --disc            # -> build/t2_vwf.bin
"""
import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import cdpatch as C
from rzip import unwrap
from live_english2 import _to_template
from live_nufont2 import BRANCH, BRANCH_NEW, TAIL, TAIL_NEW, CALL, CALL_NEW, TAG, TAG_NEW, \
    KATA_LOW, KATA_LOW_NEW

STATE = pathlib.Path('build/states_in/facingnpcnomenu.state')

ADV_BYTE = 0x35B8            # game RAM: advance of the glyph just fetched.
                             # NOT $35B8 - the number-string buffer at $353A-$3543
                             # overwrites it (s56 write watchpoint)
CARD_WIDTH_TAB = 0xD8E0      # card bank 1 free space
CARD_HELPERS = 0xFF0A        # card bank 0 free space, always mapped
CARD_FETCH = 0xD83F          # FNTORG1

# --- game-side patches ---------------------------------------------------------
# 8x16 mode: glyph buffer $2620, $FF = 2.  CALL_NEW is what discpatch/fullbox install now.
CALL_816 = bytes.fromhex('a92085faa92685fba90285ff2060e0')

# $78AD: the tail of $7877 zeroes $2620-$2623 and $263C-$263F (rows 0,1,14,15) - fatal
# for a 16-row glyph.  11 bytes of loop -> NOP, keep the RTS at $78B8.
CLEAR_LOOP = bytes.fromhex('a2039e20269e3c26ca10f7')
CLEAR_NOP = b'\xea' * len(CLEAR_LOOP)

# $78E5: lda $1c / asl / adc $1c / lsr  ((3*x)/2 tiles) -> lda $1c / lsr / lsr / lsr
ADV_MATH = bytes.fromhex('a51c0a651c4a')
ADV_MATH_NEW = bytes.fromhex('a51c4a4a4aea')      # + 1 NOP: same 6-byte span

# $7915..$793A: the fixed 4-px odd-column shift (40 B) -> jsr vwfShift + NOPs
SHIFT_ROUTINE = bytes.fromhex(
    'a9ff8502a9f08503'          # lda #$ff / sta $02 / lda #$f0 / sta $03
    '0f1c1a'                    # bbr0 $1c, $793a
    '82'                        # clx
    'a004'                      # ldy #$04
    '5e2026' '7e2126'           # lsr $2620,x / ror $2621,x
    '88d0f7'                    # dey / bne
    'e8' 'e8' 'e020' 'd0ef'     # inx / inx / cpx #$20 / bne
    'a90f8502a9ff8503'          # lda #$0f / sta $02 / lda #$ff / sta $03
    '60')                       # rts

# $7747: inc $7b ; then the caller-facing tail at $7749 (ldy #$04 ; lda ($77),y ...).
ADVANCE_SITE = bytes.fromhex('e67ba004b177')

# $771C: the other per-character advance (the $76FE draw-string path) is `inc $7b`
# followed by `lda #$02`; replace both with a call that advances by the width and
# leaves A = 2 for the displaced instruction.
SECOND_ADV = bytes.fromhex('e67ba902')


def jsr_stub(target, site_len):
    """jsr target at the start of the site, NOP the rest, keep an RTS last."""
    return (bytes([0x20, target & 0xFF, target >> 8])
            + b'\xea' * (site_len - 4) + b'\x60')


# $6DE9: the cooked-stream column table (30 B), indexed by ($3522)>>1. Its entries are CELL indices:
# the stock 12x12 font advances 12 px per cell, so entry k means x = k*12. Our VWF pen ($7B) is in
# PIXELS, so the table must carry pixels or every $FB record in a cooked stream lands on top of the
# first one (the START/CONTINUE labels both drew at the first record's x). Scaling by 12 reproduces
# the JP layout: measured JP START x=53..109, CONTINUE x=137..229 = one 12 px cell per entry.
COLUMN_TABLE = bytes.fromhex('0001010203030405050607070809090a0b0b0c0d0d0e0f0f101111121313')


def column_table_px(scale=12):
    """Cell indices -> pixel x. Every entry * 12 stays under $FF (max $13*12 = $E4)."""
    return bytes(min(0xFF, b * scale) for b in COLUMN_TABLE)


def jsr_nop(target, site_len):
    """jsr target at the start of the site, NOP the rest — for a site that is MID-routine.

    The stub must fall through into the code that follows (advance2 leaves A = 2 for the
    displaced `lda #$02`); an RTS here returns out of the $76FE draw-string loop after one
    glyph, which is what made the title-menu labels invisible.
    """
    return bytes([0x20, target & 0xFF, target >> 8]) + b'\xea' * (site_len - 3)


def jmp_stub(target, site_len=3):
    return bytes([0x4C, target & 0xFF, target >> 8]) + bytes([0xEA]) * (site_len - 3)


def patch_raw(buf, pattern, data, expect=1, offset=0):
    """Pattern patch for a raw image (a savestate needs cdpatch.patch, which locates CDRAM)."""
    hits = []
    i = buf.find(pattern)
    while i >= 0:
        hits.append(i)
        i = buf.find(pattern, i + 1)
    if len(hits) != expect:
        raise SystemExit(f'pattern {pattern.hex()} found {len(hits)}x (expected {expect}) '
                         f'- refusing to guess')
    at = hits[0]
    buf[at:at + len(data)] = data
    return at


# name of the patch entry point for each target: state blobs vs raw images
PATCHERS = {'state': C.patch, 'raw': patch_raw}


def patch_code(blob, stage='font', where='state'):
    p = PATCHERS[where]
    if where == 'state':
        # a savestate carries the *pristine* code; a built disc (build/t2_en_disc.bin) already has the
        # 11-byte ASCII dispatcher patch, so it must not be re-applied to a raw image.
        p(blob, BRANCH, BRANCH_NEW)
        p(blob, TAIL, TAIL_NEW)
        p(blob, CALL, CALL_NEW)
        p(blob, TAG, TAG_NEW)
        # text codes 0x73-0x7F (s t u v w x y z) have their own bias byte at $74AD
        p(blob, KATA_LOW, KATA_LOW_NEW)
    p(blob, CALL_NEW, CALL_816)
    p(blob, CLEAR_LOOP, CLEAR_NOP)
    if stage == 'vwf':
        p(blob, ADV_MATH, ADV_MATH_NEW)
        p(blob, SHIFT_ROUTINE, jsr_stub(CARD_HELPERS, len(SHIFT_ROUTINE)))
        p(blob, ADVANCE_SITE, jmp_stub(CARD_HELPERS + 0x60, len(ADVANCE_SITE)))
        p(blob, SECOND_ADV, jsr_nop(CARD_HELPERS + 0x80, len(SECOND_ADV)))
        p(blob, COLUMN_TABLE, column_table_px())
    return blob


def patch_state(stage='font', out='build/vwf_state.raw'):
    blob = bytearray(_to_template(unwrap(STATE.read_bytes())))
    patch_code(blob, stage)
    pathlib.Path(out).write_bytes(blob)
    return out


def patch_disc(stage='font', src='build/t2_en_code.bin', out='build/t2_vwf.bin'):
    """Same patches on the Track 2 image.

    The 32 KB slice is only a *window* to search in, anchored on the measured hiragana-bias
    site (CPU $74B9 == T2 0x9A308); every site is still found by its byte pattern, and the
    patch lands at the real file offset.  Verified: stage font changes 13 bytes, stage vwf
    64 bytes, all in sectors 268/269 (e.g. the `$771C` site lands at T2 0x9A56C = CPU $771D
    with this anchor).  EDC/ECC then needs `edcre -k -s 230` (see discpatch.fix_edc).
    """
    base = 0x09A308 - 0x74B9
    data = bytearray(pathlib.Path(src).read_bytes())
    data[base:base + 0x8000] = patch_code(bytearray(data[base:base + 0x8000]), stage,
                                         where='raw')
    pathlib.Path(out).write_bytes(bytes(data))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', default='font', choices=['font', 'vwf'])
    ap.add_argument('--disc', action='store_true', help='patch Track 2 instead of a state')
    ap.add_argument('--out', default=None)
    a = ap.parse_args()
    if a.disc:
        p = patch_disc(a.stage, out=a.out or 'build/t2_vwf.bin')
    else:
        p = patch_state(a.stage, a.out or 'build/vwf_state.raw')
    print(f'wrote {p} (stage {a.stage}, {pathlib.Path(p).stat().st_size} B)')


if __name__ == '__main__':
    raise SystemExit(main())
