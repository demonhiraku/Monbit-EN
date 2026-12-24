; Bank-$7F narrow proportional item-name renderer — home at $B800 (s86d, ITEM-NAMES-NARROW-1).
;
; Layout of card-RAM bank $7F (mapped at MPR5 $A000-$BFFF by itemdraw.asm):
;   $A000-$A0FF  item_ptr_lo[0..255]  (direct indexed by item ID $385E = 1..177)
;   $A100-$A1FF  item_ptr_hi[0..255]
;   $A200-$ADFF  NUL-terminated ASCII item names
;   $AE00-$AE5F  narrow proportional font advance widths (96 B, ASCII $20..$7F)
;   $B000-$B5FF  narrow proportional 1bpp font bitmaps (96 glyphs x 16 rows = 1,536 B)
;   $B800        jump table: $B800 jmp b7f_glyph, $B803 jmp b7f_start
;
; Shared bank-$68 state (MPR6 = $68 is mapped on entry):
;   $C671 ADV         glyph advance in px
;   $C672 ITEM_MODE   1 while drawing a narrow item name, 0 otherwise
;   $C673 ITEM_PTR_LO current char pointer low byte (in $A200-$ADFF)
;   $C674 ITEM_PTR_HI current char pointer high byte
;   $C67A STRIDE_HINT text-pointer stride returned by advance2 ($C7C2):
;                     0 keeps $76FE on dummy byte $7ACE while more chars remain;
;                     1 advances $76FE to NUL at $7ACF after the final char.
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

ITEM_ID     = $385E
PTR_LO_TBL  = $A000
PTR_HI_TBL  = $A100
NARROW_WID  = $AE00
NARROW_FONT = $B000
ADV         = $C671
ITEM_MODE   = $C672
ITEM_PTR_LO = $C673
ITEM_PTR_HI = $C674
STRIDE_HINT = $C67A
MAX_ITEM_ID = 178               ; valid IDs are 1..177

.org $B800
    jmp b7f_glyph
    jmp b7f_start

b7f_start:
    ldx ITEM_ID
    beq .fallback
    cpx #MAX_ITEM_ID
    bcs .fallback
    lda PTR_LO_TBL,x
    sta ITEM_PTR_LO
    lda PTR_HI_TBL,x
    sta ITEM_PTR_HI
    beq .fallback               ; null/unmapped pointer safety
    lda #$01
    sta ITEM_MODE
    lda #$ce                    ; dummy byte at $7ACE (20 00) inside patched $7AC0
    sta $79
    lda #$7a
    sta $7a
    rts
.fallback:
    stz ITEM_MODE
    lda #$a5                    ; stock $38A5 buffer
    sta $79
    lda #$38
    sta $7a
    rts

b7f_glyph:
    lda $79
    pha
    lda $7a
    pha
    lda ITEM_PTR_LO
    sta $79
    lda ITEM_PTR_HI
    sta $7a
    lda ($79)
    beq .empty
    ; Save current char on stack, advance pointer, peek next char for STRIDE_HINT.
    pha
    inc ITEM_PTR_LO
    bne .no_hi
    inc ITEM_PTR_HI
.no_hi:
    ldy #$01
    lda ($79),y
    beq .last
    stz STRIDE_HINT             ; more chars remain -> stay on $7ACE
    bra .draw
.last:
    stz ITEM_MODE               ; final char -> return to stock disc_glyph next call
    lda #$01
    sta STRIDE_HINT             ; advance $76FE to $7ACF (NUL) -> exit cleanly
.draw:
    pla                         ; current ASCII char
    sec
    sbc #$20
    cmp #$60                    ; outside $20..$7F -> map to space (index 0)
    bcc .idx_ok
    lda #$00
.idx_ok:
    tax
    lda NARROW_WID,x
    sta ADV
    ; Compute bitmap address = NARROW_FONT + idx * 16 ($B000..$B5F0)
    txa
    lsr a
    lsr a
    lsr a
    lsr a
    clc
    adc #>NARROW_FONT
    sta $7a
    txa
    asl a
    asl a
    asl a
    asl a
    sta $79
    ldy #$00
    ldx #$00
.copy:
    lda ($79),y
    sta $2620,x
    inx
    stz $2620,x
    inx
    iny
    cpx #$20
    bne .copy
    bra .done
.empty:
    stz ITEM_MODE
    lda #$01
    sta STRIDE_HINT
    stz ADV
    ldx #$00
.clr:
    stz $2620,x
    inx
    cpx #$20
    bne .clr
.done:
    pla
    sta $7a
    pla
    sta $79
    stz $ee                     ; RET_CODE = 0
    rts
