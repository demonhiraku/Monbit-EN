; Enemy-name card-RAM trampoline — bank $68 home at $CC60 (index 0, s86).
;
; Called from all 77 battle-overlay copies of the $A635 name-copy routine via `jsr $7919` ->
; dispatcher slot 0 ($CD1E). At entry:
;   MPR6 = $68, game's original MPR6 (bank $84, holding record[AD] at $D400+) saved in $792D
;   ($05/$06) = record[AD] (CPU $C000-$DFFF in game's saved MPR6)
;   ($F8/$F9) = cell[AD]   ($9321 + 15n, 15-byte slot: up to 14 bytes + NUL)
;   MPR5      = battle overlay bank (MUST be restored before rts)
;
; Record field record[AD]+$41 (14 B):
;   - If byte 0 == $01: trampoline tag `01 <ptr_lo> <ptr_hi>` pointing to a NUL-terminated
;     ASCII string in card-RAM bank $69 ($B000-$BFFF, packed by build/enemy_names_patch.py).
;   - Otherwise: plain 14-byte fallback copy from record[AD]+$41 -> ($F8)+0..13, then NUL.
;
; All `tam` swaps run with IRQs disabled (`php / sei ... plp`).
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

.org $CC60
enemyname:
    php
    sei
    lda $79
    pha
    lda $7a
    pha
    tma #$20                ; save game's MPR5 (battle overlay)
    pha
    lda $792d               ; game's saved MPR6 (bank $84 holding record[AD])
    tam #$20                ; map it at MPR5 ($A000-$BFFF)
    lda $05
    sta $79
    lda $06
    sec
    sbc #$20                ; $C000-$DFFF -> $A000-$BFFF
    sta $7a
    ldy #$41
    lda ($79),y
    cmp #$01
    bne .plain
    iny
    lda ($79),y             ; ptr_lo in bank $69 ($B000-$BFFF)
    tax
    iny
    lda ($79),y             ; ptr_hi in bank $69
    stx $79
    sta $7a
    lda #$69                ; card-RAM bank $69 (upper half holds enemy names)
    tam #$20
    cly
.tloop:
    lda ($79),y
    beq .tdone
    sta ($f8),y
    iny
    cpy #$0e                ; cap at 14 bytes (15th byte is always NUL)
    bcc .tloop
.tdone:
    cla
    sta ($f8),y
    bra .out
.plain:
    clc
    lda $79
    adc #$41
    sta $79
    lda $7a
    adc #$00
    sta $7a
    cly
.ploop:
    lda ($79),y
    sta ($f8),y
    iny
    cpy #$0e
    bcc .ploop
    cla
    sta ($f8),y
.out:
    pla
    tam #$20                ; restore game's MPR5
    pla
    sta $7a
    pla
    sta $79
    plp
    rts
