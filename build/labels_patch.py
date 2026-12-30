"""Translate the code-bank UI strings drawn by the $76FE string drawer, in place.

Covers the three strings that drawer renders from the game's own code bank:
  * START / CONTINUE  (the title-menu labels, cooked from $DEC5 -> $FB records)
  * はい　　　いいえ  (the YES/NO confirmation prompt, X=5 Y=2 - found by the
    `lda #lo / sta $79 / lda #hi / sta $7a ... jsr $76FE` pattern; one occurrence)

Why they are blank on our build (measured 2026-11-28, execution-aligned):

    $76FE STX $7B / STY $7C        save pen
    $7704 LDA ($79)                first text byte
    $770C STA $F9                  <- high byte
    $770E LDA ($79),Y  (Y = 1)
    $7710 STA $F8                  <- low byte
    $7712 JSR $7877                glyph fetch -> $78AA `jsr $E060` (or our disc_glyph at $C800)
    $771C JSR $7919                our VWF blit

The source text is raw 2-byte SJIS ("\x82\x72" = full-width S).  `disc_glyph.asm` reads `$F9` as the
character and blanks anything >= $80, so both menu labels draw as empty cells with no pen advance -
measured: 0 ink across the 47 label tiles vs 368 on the JP image.

The routine's byte order (`$F9` = first, `$F8` = second) is exactly the ASCII convention our fetcher
wants (`$F9` = char, `$F8` = $82), so a pair swap is enough: "\x82\x72" -> "S\x82".  Byte count is
unchanged, so the write is in place and nothing moves.

    python build/labels_patch.py IMAGE.bin            # patch in place (asserts length)
    python build/labels_patch.py IMAGE.bin --check    # report only
"""

import argparse
import pathlib
import sys

# pristine (JP) forms -> ASCII, one pair per character. A bytes value is used as-is (the prompt
# needs a $81 $40 wide space in the middle, which has no ASCII spelling).

# The prompt row: exactly 8 glyphs = 16 bytes, the slot the はい　　　いいえ string occupies.
#   "YES" + two $81 $40 wide spaces + "NO" + one trailing ASCII space
# $81 $40 is a FULL 12 px cell since the ninth session (disc_glyph.asm: $35B8 = 12), so this restores
# JP's 12 px grid: YES stays at 92..114 and NO moves 125 -> 139 (JP's いいえ is at 151; our glyphs are
# narrower, which is why NO does not reach 151). With ASCII 3 px spaces the whole row was 92..139 and
# the NO cursor had nowhere to sit but ON the S of YES -- measured, see the cursor note below.
PROMPT_YESNO = b'Y\x82E\x82S\x82' + b'\x81\x40\x81\x40' + b'N\x82O\x82' + b' \x82'

LABELS = [
    (b'\x82\x72\x82\x73\x82\x60\x82\x71\x82\x73', 'START'),
    (b'\x82\x62\x82\x6e\x82\x6d\x82\x73\x82\x68\x82\x6d\x82\x74\x82\x64', 'CONTINUE'),
    # the YES/NO confirmation prompt, drawn by the SAME string drawer ($76FE) and found by the
    # `lda #lo / sta $79 / lda #hi / sta $7a ... jsr $76FE` pattern (X=5, Y=2, one occurrence).
    # はい　　　いいえ = 8 full-width cells; the pair form is same-length.
    (b'\x82\xcd\x82\xa2\x81\x40\x81\x40\x81\x40\x82\xa2\x82\xa2\x82\xa6', PROMPT_YESNO),
]


# The prompt's column is a CALLER immediate, not the $6DE9 table: $767B is `ldx #$05` and our blit
# adds $7B to the box origin in PIXELS, so X=5 put the text 5 px in - on top of the ▶ cursor (measured:
# cursor 41-46 px, text starting at 41). Same unit bug as the label table, different consumer: 5 cells
# x 12 px = 60 (the engine's own cell pitch, the value the $6DE9 table is scaled to).
PROMPT_X_SITE = bytes.fromhex('a205a00220fe76')     # ldx #$05 / ldy #$02 / jsr $76FE
PROMPT_X_PX = 60

# The prompt's CURSOR is a second consumer of the same broken unit: $76D8 draws a separate 2-byte glyph
# ($76F6 = $81 $AC, the ▶) at column table[$76FA] = X,Y pairs (4,2) and (9,2) - cell columns for the
# YES and NO entries. JP (native capture) shows the ▶ at 139..145 with いいえ at 151, i.e. one cell left
# of the option, and は at 92 with the YES cursor at 80: origin 36 + col*12.
#
# MEASURED 2026-11-28 (tenth session, live breakpoint on the shop's "Anything else want to buy?" prompt):
#   $76CC  cla / X = $353C ^ 1   -> bsr $76D8   A=0 -> string $76F2 ($81 $40, erase) at the OTHER option
#   $76D2  lda #1 / X = $353C    -> bsr $76D8   A=1 -> string $76F6 ($81 $AC, the ▶) at the SELECTED one
# so X is an OPTION INDEX (0/1) and A picks erase-vs-arrow; $76FA is per-option, as the table shape said.
# Entry 0 (46) puts the arrow ink at 78..83, 9 px left of YES at 92 - correct. Entry 1 (79) puts it at
# 111..116, i.e. ON the S of YES: with ASCII 3 px spaces NO sat at 125 and the 11 px gap cannot hold a
# 6 px arrow plus its 9 px lead. That was the "cursor inks one cell into the S" defect - a LAYOUT
# problem (the row was 47 px wide against JP's 96), fixed by the $81 $40 wide spaces in PROMPT_YESNO.
# With NO now at 139, entry 1 is 96 -> pen 128, ink 128..133: 5 px clear of NO (JP's own ▶-to-word gap
# is 5-6 px). Entry 0 is 48 -> pen 80 (ink 80..85, 6 px before YES at 92). BOTH PENS ARE MULTIPLES OF 8
# (fineX 0) on purpose: a pen at fineX 6 (the 46 that puts it at 78) renders the ▶ as a 3 px sliver —
# its left edge only — on some frames, while fineX 0/4 were complete in every frame captured. The
# engine's own odd-column oracle is fineX 4 ($02 = $0F, $03 = $FF), so a pen on fineX 0 is the safest
# form of all. Re-fit by measurement if the prompt's font or spacing ever changes.
PROMPT_CURSOR_SITE = bytes.fromhex('04020902')      # X0,Y0,X1,Y1 at $76FA
PROMPT_CURSOR_PX = bytes.fromhex('30026002')        # 48,2 / 96,2 -> ink at 80 and 128


def prompt_x_fixed():
    b = bytearray(PROMPT_X_SITE)
    b[1] = PROMPT_X_PX
    return bytes(b)


def prompt_cursor_fixed():
    assert len(PROMPT_CURSOR_PX) == len(PROMPT_CURSOR_SITE)
    return PROMPT_CURSOR_PX


def ascii_pairs(text):
    """SJIS-pair text -> '<ascii><$82>' per character (the order the engine's $F9/$F8 want).

    A bytes replacement is returned as-is, so a row can carry $81 $40 (a full 12 px cell)."""
    if isinstance(text, bytes):
        return text
    out = bytearray()
    for ch in text:
        out += bytes([ord(ch), 0x82])
    return bytes(out)


def find(img, pat):
    hits, i = [], img.find(pat)
    while i != -1:
        hits.append(i)
        i = img.find(pat, i + 1)
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()

    path = pathlib.Path(a.image)
    src = path.read_bytes()
    out = bytearray(src)
    ok = True

    for pat, latin in LABELS:
        want = ascii_pairs(latin)
        assert len(want) == len(pat), (latin, len(want), len(pat))
        name = latin if isinstance(latin, str) else latin.hex(' ')
        hits = find(src, pat)
        done = find(src, want)
        print(f'{name:10s} pristine hits: {[hex(h) for h in hits]}   already-patched: {[hex(h) for h in done]}')
        for h in hits:
            print(f'   @0x{h:X}  {pat.hex(" ")}  ->  {want.hex(" ")}   (CPU $'
                  f'{h - 0x92F80:04X} by the -0x92F80 anchor)')
            out[h:h + len(pat)] = want
        if not hits and not done:
            ok = False
            print('   !! not found - image does not contain this string')

    # the prompt row's column immediate (caller of $76FE, not a table)
    fixed = prompt_x_fixed()
    hits = find(src, PROMPT_X_SITE)
    done = find(src, fixed)
    print(f'prompt x  pristine hits: {[hex(h) for h in hits]}   already at ${PROMPT_X_PX:02X}: {[hex(h) for h in done]}')
    for h in hits:
        print(f'   @0x{h:X}  {PROMPT_X_SITE.hex(" ")}  ->  {fixed.hex(" ")}')
        out[h:h + len(PROMPT_X_SITE)] = fixed
    if not hits and not done:
        ok = False
        print('   !! prompt column immediate not found')

    # the prompt row's cursor columns (X,Y pairs for YES and NO)
    fixed = prompt_cursor_fixed()
    hits = find(src, PROMPT_CURSOR_SITE)
    done = find(src, fixed)
    print(f'prompt cur pristine hits: {[hex(h) for h in hits]}   already fitted: {[hex(h) for h in done]}')
    for h in hits:
        print(f'   @0x{h:X}  {PROMPT_CURSOR_SITE.hex(" ")}  ->  {fixed.hex(" ")}')
        out[h:h + len(PROMPT_CURSOR_SITE)] = fixed
    if not hits and not done:
        ok = False
        print('   !! prompt cursor table not found')

    if len(out) != len(src):
        sys.exit(f'ABORT: length changed {len(src)} -> {len(out)}')
    if a.check:
        print('check only; image not written')
        return
    if bytes(out) == src:
        print('nothing to do (already patched)')
        return
    path.write_bytes(bytes(out))
    print(f'wrote {path} ({len(out)} B, length unchanged)')


if __name__ == '__main__':
    main()
