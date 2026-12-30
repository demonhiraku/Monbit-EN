; Battle-direction ($354E) trampoline — bank $68 home at $C680 (dispatcher index 1, s86g).
;
; Called from all 77 battle-overlay copies of the $C59A string-copy routine via:
;   $C59A: bra $c59f / nop x3
;   $C59F: jsr $7919 / rts      ; ($C59F + 2) & $0F = $C5A1 & $0F = 1 -> disp index 1 ($C680)
;
; At entry:
;   MPR6      = $68 (game's battle overlay MPR6 saved by boot at $792D)
;   $DAB0     = caller's X (saved by PRE before disp's tsx)
;   $397A     = $354E table index 0..18:
;                 0..2  = battle zones 前 / 後 / 横 -> "the front" / "the back" / "the side"
;                         (used by "A light wall rose at\n@[11]." and "@[10] moved to\n@[11].")
;                 3..18 = NPC / body-part / stat strings at $C5B5,Y in the caller's battle bank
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

.define savex $DAB0

.org $C680
bdir:
    lda $397a               ; table index 0..18
    cmp #$03
    bcs .from_overlay
    asl a
    tay
    lda dir_ptrs.w,y
    sta $05
    lda dir_ptrs+1.w,y
    sta $06
    cly
.dloop:
    lda ($05),y
    sta $354e,y
    beq .done
    iny
    bra .dloop
.done:
    ldx savex.w
    cla
    rts

.from_overlay:
    asl a
    tay
    php
    sei
    tma #$20                ; save game's MPR5 ($A000-$BFFF)
    pha
    lda $792d               ; caller's saved MPR6 (battle overlay bank)
    tam #$20                ; map battle overlay at MPR5 ($A000-$BFFF)
    lda $a5b5,y             ; $C5B5 - $2000 = $A5B5
    sta $05
    lda $a5b6,y
    sec
    sbc #$20                ; rebase $C5xx/$C6xx -> $A5xx/$A6xx
    sta $06
    cly
.oloop:
    lda ($05),y
    sta $354e,y
    beq .odone
    iny
    cpy #$10                ; safety bound ($354E slot is 16 B; longest entry is 15 B incl. NUL)
    bcc .oloop
    cla
    sta $354e,y
.odone:
    pla
    tam #$20                ; restore game's MPR5
    plp
    ldx savex.w
    cla
    rts

dir_ptrs:
    .dw dir_front
    .dw dir_back
    .dw dir_side
dir_front:
    .db "the front", 0
dir_back:
    .db "the back", 0
dir_side:
    .db "the side", 0
