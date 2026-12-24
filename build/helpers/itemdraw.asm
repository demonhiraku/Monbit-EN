; Narrow proportional item-name stub — bank $68 home at $C9A0 (s86d, ITEM-NAMES-NARROW-1).
;
; Dispatches into card-RAM bank $7F ($B800 b7f_glyph, $B803 b7f_start) so all four item menus
; (Items, Equip, Shop, Battle Items — every caller of $7AC0 -> $76FE) render full English item
; names in a narrow proportional 1bpp font with zero extra VRAM tiles.
;
; Bank-$68 persistent state (R-11, zero BaseRAM; ships 00):
;   $C672 = ITEM_MODE (1 while drawing a narrow item name, 0 otherwise)
;   $C673 = ITEM_PTR_LO
;   $C674 = ITEM_PTR_HI
;
; Entry points (dispatcher indices in build/helpers/dispatch.asm):
;   $C9A0 (index C) item_glyph_pre: if ITEM_MODE==0 jmp $C800 (stock disc_glyph, unmodified),
;                                   else swap MPR5=$7F and jsr $B800.
;   $C9C0 (index 4) item_start:     swap MPR5=$7F, jsr $B803, restore caller X/Y from $DAB0/$DAB1.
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

ITEM_MODE = $C672
SAVEX     = $DAB0
SAVEY     = $DAB1
GLYPH_STK = $C800
B7F_GLYPH = $B800
B7F_START = $B803

.org $C9A0
item_glyph_pre:
    lda ITEM_MODE
    bne .ig
    jmp GLYPH_STK
.ig:
    php
    sei
    tma #$20
    pha
    lda #$7f
    tam #$20
    jsr B7F_GLYPH
    pla
    tam #$20
    plp
    rts

.org $C9C0
item_start:
    php
    sei
    tma #$20
    pha
    lda #$7f
    tam #$20
    jsr B7F_START
    pla
    tam #$20
    plp
    ldx SAVEX
    ldy SAVEY
    rts
