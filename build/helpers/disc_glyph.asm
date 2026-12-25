; Glyph fetch for the disc-only Monbit build - replaces the System Card `jsr $E060` (EX_GETFNT).
;
; Entry (set by the engine's own routine at CPU $7880, unchanged):
;   $F9 = character (_AH of the BIOS _AX = SJIS pair, per the Hu7 CD BIOS manual $E060:
;   "IN _AX: Kanji code (SHIFT JIS CODE) / _BX: transfer destination / _DH: mode / OUT AREG").
;   ASCII arrives as $20-$7F in $F9; anything else is drawn blank so the pen never runs away.
; Exit the engine expects:
;   $2620-$263F = 16 rows x 2 bytes, glyph in the LOW byte (px 0-7), high byte clear
;   ADV ($C671) = advance in px, $EE = 0 (ASCII accepted)
;
; SESSION 56 — why ADV is not $353D any more, and not $35B8 either. Nothing stock reads `$353D`, but
; it sits one byte below name slot 0 ($353E-$354D), the 16-byte record the game splices item names and
; numbers into ("１００" = 82 50 82 4F 82 4F is at $353E-$3543 in 10/10 states, never at $353A).
; The first move put the advance at $35B8 — which turned out to be inside a stock string buffer:
; $35B5-$35BA is the destination of a copy from $38BC that writes up to five characters plus a
; terminator, so both our FLAG and our advance had to leave BaseRAM entirely.
; $C671 lives in our own bank ($68, mapped at $C000) at a byte the bank-$68 layout never uses:
; stock cannot map bank $68 at all, so the address is unreachable by the game by construction.
ADV = $c671
;
; Y is an 8-bit index, so the 1,536-byte font is addressed 16 glyphs per 256-byte page:
; Y = (index & 15) * 16, and one of six copy loops picks the page. No zero-page pointer is used -
; the game owns the zero page here.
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

FONT  = $C000
WIDTH = $C600

.org $C800
glyph:
    ; --- advance2's stride: how many BYTES of the string this cell consumed --------------------------
    ; Measured 2026-12-08 (trace probe_item_draw_20261208_232425, EN item box, name `AAAAAA`):
    ;   F9=81          stride 2   lead pad, correct -> 12 px blank
    ;   F9=41 F8=41    stride 1   letters 1-5
    ;   F9=41 F8=81    stride 2   <- BUG: the 6th 'A' is followed by the pad's lead $81
    ;   F9=40 F8=81    stride 2   <- so the drawer landed on the pad's TRAIL and drew $40 = '@'
    ;   F9=40 F8=00    stride 1   <- second pad's trail, a second '@'  (row read `AAAAAAŒ`)
    ; The title menu is the reason the old $F8 test exists: its strings are (ASCII letter, $82) cells
    ; (CD-RAM bank $87 / CPU $DED5, `53 82 54 82 41 82 ...` = START, CONTINUE), so F9 = the letter (< $80)
    ; and F8 = $82, and those cells must step 2. Dropping the $F8 test outright drew the title as
    ; `SS 35 C0 5C0 5  6` - the `S5T A3R5T` class in notes/history.md:567.
    ; So: F9 >= $80 is a real SJIS pair (2 bytes); otherwise the NEXT byte decides, and only $81 is exempt
    ; because it starts the following cell (the wide-space pad `81 40`). Every other next byte, $82
    ; included, keeps the old 2-byte step.
    ; KNOWN RESIDUE: an ASCII letter followed by a real full-width $82 xx character would still lose that
    ; $82. No measured string does that (title cells are the only (ASCII,$82) pair and they WANT 2).
    lda #$02
    sta $c67a                   ; stride hint in OUR bank (was BaseRAM $3A8E, R-11; s59 writer audit), read by advance2 ($C7C2): default 2 bytes
    lda $f9
    bmi .stride_done            ; F9 >= $80: a real SJIS pair
    lda $f8
    cmp #$82
    bcs .stride_done            ; F8 >= $82: the title's filler byte, keep the 2-byte step
    dec $c67a                   ; F8 < $82 (ASCII, or $81 = the next cell's lead): 1 byte
.stride_done:
    lda $f9                     ; reload byte0: the glyph logic below starts from it
    ; Measured at this site (ring in the free BaseRAM gap, stubs fixed): $FA/$FB = $2620 (BIOS _BX),
    ; $FF = 2 (mode), $F9 = the character (BIOS _AH of _AX), $F8 = $82. So read $F9.
    cmp #$82
    beq .fw82                   ; s61: lead $82 = full-width Latin/digits only
    cmp #$81
    beq .fullwidth              ; lead $81 = space / next-page marker / arrows, else blank
    cmp #$80
    bcc .inrange
    jmp .blank          ; SJIS/kanji: no glyph in an ASCII font -> blank cell
; --- SJIS $81A5 = the message box's blinking "next page" marker --------------------------------
; It is NOT one of the $750C aliases: the box's own code ($753F) writes $F8 = $A5 with $F9 = $81 and
; calls $7877 every blink, so it arrives here like a kanji and used to fall through .fw_bad ->
; .blank. Result: the marker cell stayed empty and every English box lost its blinking cursor
; (measured 2026-12-06 against the JP disc, state build/states_in/jp_box_first.ggs: JP line 3 ends
; with a down-triangle at x188-198, row 25; ours drew nothing at the same BAT cells).
; Draw our own triangle, one 12 px cell - the JP marker occupies a full cell at pen $3533/$3534.
.marker_up:
    ldy #$08            ; the up-triangle rows follow the down-triangle's in marker_rows
    bra .mk_go          ; (not the BIT-abs skip: $00A0 is MPR0 = $FF, the VDC I/O page)
.marker:
    ldy #$00
.mk_go:
    ldx #$00            ; .ispace's clear loop expects X = 0 on entry (Y is untouched by it)
    jsr .ispace         ; clears $2620-$263F, then falls into the shared $353D/$EE tail; leaves X = $20
.mk:
    lda marker_rows, y  ; rows 4..11, one byte each; the high byte stays 0 from the clear
    sta $2608, x        ; s61: X runs $20..$2F (left by .ispace), so $2608+X = $2628.. as before
    inx
    inx                 ; 2 bytes per row: low byte = pixels, high byte = 0
    iny
    cpx #$30            ; 8 rows (X steps 2 from $20): Y may start at 0 (down) or 8 (up)
    bne .mk
    bra .cell12         ; shared tail: one 12 px cell, RET_CODE = 0
.fullwidth:
    ; Full-width Latin/digits ($82 $4F..$58 = 0-9, $82 $60..$79 = A-Z, $82 $81..$9A = a-z) and the
    ; ideographic space ($81 $40) arrive as a pair with $F9 = the lead. Map them onto the ASCII
    ; glyphs we already ship instead of blanking them: the shop PRICE column is drawn this way
    ; (measured 2026-11-28: the JP capture shows prices in 3 full-width cells, and on our build
    ; they were invisible because every byte >= $80 drew nothing). The cell is still 2 bytes, so
    ; the drawer's 2-byte advance is unchanged and the price simply comes out narrower than JP.
    lda $f8
    cmp #$a5            ; $81A5 = the box's next-page marker (see .marker above)
    beq .marker
    ; NAME-SHIFT-1 (s61): $81AB = ↓ and $81AA = ↑ head the battle item window's name row on page 1/2
    ; ($3868 = `81 AB`/`81 AA`, then the name; bank $82 $904D copies them from the page table $908A).
    ; Both used to fall into .blank, which leaves ADV stale, and neither drawer reads RET_CODE
    ; ($76FE -> $771C and $7428 -> $7747 add ADV unconditionally), so the name moved with whatever
    ; glyph was drawn last (3 px on the maintainer's page 1, 8 px on page 2). JP draws a 12 px arrow cell here.
    cmp #$ab
    beq .marker
    cmp #$aa
    beq .marker_up
    cmp #$40
    ; The 2026-12-06 KNOWN GAP (trail-only tests: $82A5 ぇ would draw a triangle) is CLOSED (s61): only
    ; lead $81 reaches this branch now, and any other $81 trail is a blank cell. Before, $81 $4F..$9A
    ; fell into the Latin map too ($8169 （ drew `J`, $8181 ＝ drew `a`) - residual-JP only.
    bne .fw_bad
    ; $81 $40 = ideographic space: a FULL 12 px cell, blank. Mapping it to an ASCII space (3 px)
    ; collapsed every wide indent in a JP-layout string — measured on the shop list, where the
    ; price line is "　　　　10G" and the 4 wide spaces are what push the price to the right edge
    ; (JP: name x195, price x275). With 3 px spaces the price drew at x165, just under the name.
    ldx #$00
.ispace:
    stz $2620, x
    inx
    cpx #$20
    bne .ispace
.cell12:               ; shared tail: one 12 px cell, RET_CODE = 0 (ideographic space / marker)
    lda #$0c
    sta ADV
    stz $ee
    rts
.fw82:
    lda $f8
.fw_digit:
    cmp #$4f
    bcc .fw_bad
    cmp #$59
    bcs .fw_upper
    sec
    sbc #$4f
    clc
    adc #$30            ; '0'
    bra .inrange
.fw_upper:
    cmp #$60
    bcc .fw_bad
    cmp #$7a
    bcs .fw_lower
    sec
    sbc #$60
    clc
    adc #$41            ; 'A'
    bra .inrange
.fw_lower:
    cmp #$81
    bcc .fw_bad
    cmp #$9b
    bcs .fw_bad
    sec
    sbc #$81
    clc
    adc #$61            ; 'a'
    bra .inrange
.fw_bad:
    jmp .blank          ; absolute jmp: .blank is too far for a relative branch from here
.inrange:
    cmp #$20
    bcc .fw_bad         ; control code -> .blank (s61: via the jmp at .fw_bad, 3 B less than bcs+jmp)
    sec
    sbc #$20            ; index 0..95
    pha
    and #$0f
    asl a
    asl a
    asl a
    asl a               ; Y = (index & 15) * 16
    tay
    ldx #$00            ; s61: hoisted out of the six copy loops (before the lsr, which sets Z for beq)
    pla
    pha
    lsr a
    lsr a
    lsr a
    lsr a               ; page 0..5
    beq .p0
    dea                 ; s61: dea/beq (3 B) instead of cmp/beq (4 B)
    beq .p1
    dea
    beq .p2
    dea
    beq .p3
    dea
    beq .p4             ; page 5 falls through (s61: saves the bra)
.p5:
.l5:
    lda FONT + $500, y
    sta $2620, x
    inx
    stz $2620, x
    inx
    iny
    cpx #$20
    bne .l5
    bra .adv
.p0:
.l0:
    lda FONT + $000, y
    sta $2620, x
    inx
    stz $2620, x
    inx
    iny
    cpx #$20
    bne .l0
    bra .adv
.p1:
.l1:
    lda FONT + $100, y
    sta $2620, x
    inx
    stz $2620, x
    inx
    iny
    cpx #$20
    bne .l1
    bra .adv
.p2:
.l2:
    lda FONT + $200, y
    sta $2620, x
    inx
    stz $2620, x
    inx
    iny
    cpx #$20
    bne .l2
    bra .adv
.p3:
.l3:
    lda FONT + $300, y
    sta $2620, x
    inx
    stz $2620, x
    inx
    iny
    cpx #$20
    bne .l3
    bra .adv
.p4:
.l4:
    lda FONT + $400, y
    sta $2620, x
    inx
    stz $2620, x
    inx
    iny
    cpx #$20
    bne .l4             ; falls into .adv
.adv:
    pla                 ; glyph index
    tax
    lda WIDTH, x
    sta ADV             ; publish the advance
    stz $ee             ; RET_CODE = 0: accepted
    rts

.blank:                 ; untranslated kanji / control: empty cell, RET_CODE = 1 - what the BIOS reports
    ldx #$00            ; for a code it cannot draw. CORRECTION (s61, NAME-SHIFT-1): ADV is NOT written
.bl:                        ; here and no drawer reads RET_CODE ($76FE->$771C and $7428->$7747 add ADV
                            ; unconditionally), so a blank cell steps by the LAST glyph's width. Give a
                            ; code that must hold its place its own cell above, as $81AA/$81AB now do.
    stz $2620, x
    inx
    cpx #$20
    bne .bl
    lda #$01
    sta $ee
    rts

; The box's next-page marker: 16 rows x 8 px, bit 7 = leftmost (same convention as FONT).
; A filled down-triangle, 8 rows of ink in the lower half so it sits like the JP glyph.
marker_rows:
    .db $ff, $7e, $7e, $3c, $3c, $18, $18, $18
marker_rows_up:         ; NAME-SHIFT-1 (s61): the same triangle, point up, for $81AA
    .db $18, $18, $18, $3c, $3c, $7e, $7e, $ff
