; ASCII name converter for the disc-only build: the name buffers expand as plain ASCII, one byte
; per code, instead of the engine's two-bytes-per-code SJIS glyph pairs.
;
; Where it lives: bank $84 = the bank the string pump itself executes from ($CFE4 is in MPR6), so
; no MPR work is needed. $D3FF-$DFFF of that bank is $FF padding right after the pump's converter
; tables (the table ends at $D3FE), so nothing the game uses is touched.
;
; Hook (patch $CFE4, 3 bytes): `c2 b1 f8` (cly / lda ($F8),y) -> `20 00 d4` (jsr $D400).
;   Execution resumes at $CFE7 (`cmp #$FF`), so the normal path must reproduce both displaced
;   instructions and leave A = src[Y]. Nothing about the pump's flow or stack changes.
;
; The pump ($CFE4) is entered with $F8/$F9 = source, $FA/$FB = destination, once per string:
;   the name expander at $99B8 walks 82:$99D2 = ($36B0->$3695, $36B5->$369E, $36BA->$36A7).
; For those three sources this routine copies up to SIX codes as ONE byte each ('A'-'Z' from the
; grid's $41-$5A code table), maps the blank code $1A to a space, trims trailing spaces (s56), and then advances $FA/$FB past
; the glyphs and returns A = $FF. The pump's `cmp #$FF` therefore takes its end path, whose
; `cla : sta ($FA)` writes the $00 terminator right after the last letter — the renderer advances
; one byte per glyph when both bytes are < $80, which is what makes that legal here (measured
; design note: build/romaji_build_kickoff.md PROVEN 5).
;
; Every other source falls through to the untouched 2-byte converter path.
.memorymap
defaultslot 0
slotsize $10000
slot 0 $0000
.endme

.rombankmap
bankstotal 1
banksize $10000
banks 1
.endro

.bank 0 slot 0

.org $D400
nameascii:
    ldy #$00             ; the displaced CLY
    lda $f9
    cmp #$36
    bne .normal
    lda $f8
    cmp #$b0             ; $36B0 -> $3695
    beq .ascii
    cmp #$b5             ; $36B5 -> $369E: with 6 letters this is the tail of the name, not a
    beq .empty           ; separate buffer, so leave the slot empty instead of copying garbage
    cmp #$ba             ; $36BA -> $36A7
    beq .empty
.normal:
    lda ($f8),y          ; the displaced LDA ($F8),Y
    rts                  ; -> $CFE7 `cmp #$FF`, the stock pump
.ascii:
    ldy #$00
.copy:
    lda ($f8),y
    cmp #$80             ; $FF = end of entry; $8F = name entry's UNUSED cell (the JP grid's blank
    bcs .done            ; code). Neither is a letter: stop, or the box draws a bogus 6th glyph
                         ; that reads as a space ("PLAYER." - measured 2026-11-30).
    cmp #$1a             ; untouched cell: a space, not a $1A byte
    bne .store
    lda #$20
.store:
    sta ($fa),y          ; one byte per glyph
    iny
    cpy #$06             ; SIX letters: 6 ASCII bytes + $00 = 7 of the 9-byte slot
    bne .copy
    bra .done            ; six full cells have no $FF inside them: fall into .done, NOT .empty
                         ; (.empty's `sta ($fa)` would write $00 over the FIRST letter - measured)
.empty:
    lda #$00             ; one $00 at the destination; the pump's end path writes it again
    sta ($fa)
    lda #$ff
    rts
.done:
    cpy #$00             ; NAME-PAD-1 (s56): trim trailing pad cells. A 5-letter name left its 6th
    beq .adv             ; cell $1A -> ' ', so the slot held "the user " and every @M drew a space
    dey                  ; before the next character ("the user , on my travels",
    lda ($fa),y          ; spaceafternamecall.state). A space INSIDE a name is kept; the pump then
    cmp #$20             ; writes $00 right after the last letter.
    beq .done
    iny
.adv:
    tya
    clc
    adc $fa
    sta $fa
    lda $fb
    adc #$00
    sta $fb              ; $FA/$FB = just past the last letter
    lda #$ff             ; the pump's end path writes the $00 terminator there and returns
    rts
