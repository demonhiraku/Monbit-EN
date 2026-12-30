; VWF shift/mask blitter for the disc-only build (WLA DX HuC6280).
; Byte-identical to cardfont.py's shift_routine(); only the base address changes ($C750).
; The Python copy is the reference: 80 bytes.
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

ADV = $C671                  ; glyph advance in px, in our own bank $68 (mapped at $C000) at a byte
                             ; the bank-$68 layout never uses: stock never maps bank $68. NOT $35B8
                             ; ($35B5-$35BA is a stock string buffer copied from $38BC), NOT $353D
                             ; (one byte below name slot 0; nothing stock reads it). See disc_glyph.asm.

.org $C750
shift:
    lda $1c
    and #$07
    beq masks
    tay
bits:
    ldx #$00
rows:
    lsr $2620, x
    ror $2621, x
    inx
    inx
    cpx #$20
    bne rows
    dey
    bne bits
masks:
    lda $1c
    and #$07
    tay
    lda #$ff
    cpy #$00
    beq leftdone
lm:
    lsr a
    dey
    bne lm
leftdone:
    sta $02
    lda $1c
    and #$07
    clc
    adc ADV
    sec
    sbc #$08
    bcc none
    beq none
    cmp #$09
    bcs full
    tay
    lda #$ff
rm:
    lsr a
    dey
    bne rm
    eor #$ff
    bra store
full:
    lda #$ff
    bra store
none:
    lda #$00
store:
    sta $03
    rts
