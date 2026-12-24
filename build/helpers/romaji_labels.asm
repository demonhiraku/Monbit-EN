; Romaji grid labels for the disc-only build: repaint the name-entry grid's label tiles as A-Z.
;
; Where it lives: bank $85, the *name-entry module's own bank* ($A255-$A4D8). MPR5 = $85 while that
; module runs, so a `jsr` into this bank needs no MPR games. $A4D9-$B00F of that bank is $FF padding
; (the $A425 per-cell word table ends at $A4D8), so this code and its table sit in unused space.
;
; Hooks ($A25E `lda $20AB` -> `jsr $A500`, $A2A5 `lda $389A` -> `jsr $A510`, written by
; build/romaji_name_patch.py). Each entry runs the body and then reproduces its displaced load, so
; the caller sees the A/flag state it would have seen. $A25E also needs Y = 0 (the clear loop that
; follows is Y-indexed).
;
; What the body does: for each of the 30 block-1 grid cells, write the 16 bytes of the game's own
; 8x8 glyph record (planes 0/1 of tile $C1+k = 'A'+k) into plane 2/3 of that cell's label tile
; (words tile*16+8 .. tile*16+15). The label tiles are planes 0/1 = $FF paper, plane 2 = the
; glyph, plane 3 = 0 - the rewrite proven by hand on hardware in build/name_buffer_notes.md
; ("R2' VERIFIED LIVE"). Cells 26-29 (after Z) are written as zeros.
;
; The label tile numbers were MEASURED out of a VRAM dump (plane 2 vs the 8x8 font page), not taken
; from the older note: rows are 21 tiles apart - $235, $24A, $25F, $276, $28D, $2A1.
;
; TWO PASSES, 15 cells each: the record offset is 18 bytes per cell, so a single loop would run Y
; past 255 at cell 15 and silently write the wrong tiles (measured: exactly that - the first three
; rows changed, the last three did not). Each pass indexes its own 270-byte half of the table.
;
; VDC ACCESS: every port store is a 3-byte ABSOLUTE store (`.db $8D, lo, hi`), never a zero-page
; `sta $0002`. Measured on the built disc: with zero-page stores nothing reaches VRAM while the
; routine demonstrably runs (RAM telltales), MPR0 = $FF, MPR7 = $00 and the BIOS $E0AE call sets
; MAWR/AR correctly ($F7 = $02 afterwards). The game's own drawer ($A2C6) and the BIOS both use
; absolute stores. MAWR is set through BIOS $E0AE (A = low, X = high), which also selects AR = VWR.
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

CELLS   = $A700          ; 30 x 18 bytes, written by build/romaji_name_patch.py
CELLS_a = CELLS          ; cells 0..14
CELLS_b = CELLS + 270    ; cells 15..29
CELL_SIZE = 18

.org $A500
ent_clear:
    jsr body
    ldy #$00             ; the hook site's CLY must still hold for the clear loop that follows
    lda $20ab            ; the displaced instruction: A and Z/N for `beq $A26B`
    rts

.org $A510
ent_cursor:
    jsr body
    lda $389a            ; the displaced instruction at $A2A5
    rts

.org $A520
body:
    php
    sei
    tma #$01             ; MPR0 must map the I/O bank for the VDC ports at $0000-$0003; the game
    pha                  ; swaps it for CD RAM at boot, so never assume it
    lda #$ff
    tam #$01
    phx
    phy
    ldx #$00             ; cell counter, 0..14
    ldy #$00             ; record offset (cell * 18; 15 cells = 270 B, fits in 8 bits)
.loop_a:
    phx
    phy
    lda CELLS_a+0,y
    ldx CELLS_a+1,y
    jsr $e0ae            ; MAWR = this label tile's plane-2 word address, AR = VWR
    ply
    plx
    lda CELLS_a+2,y
    .db $8D, $02, $00          ; sta $0002
    lda CELLS_a+3,y
    .db $8D, $03, $00          ; sta $0003
    lda CELLS_a+4,y
    .db $8D, $02, $00          ; sta $0002
    lda CELLS_a+5,y
    .db $8D, $03, $00          ; sta $0003
    lda CELLS_a+6,y
    .db $8D, $02, $00          ; sta $0002
    lda CELLS_a+7,y
    .db $8D, $03, $00          ; sta $0003
    lda CELLS_a+8,y
    .db $8D, $02, $00          ; sta $0002
    lda CELLS_a+9,y
    .db $8D, $03, $00          ; sta $0003
    lda CELLS_a+10,y
    .db $8D, $02, $00          ; sta $0002
    lda CELLS_a+11,y
    .db $8D, $03, $00          ; sta $0003
    lda CELLS_a+12,y
    .db $8D, $02, $00          ; sta $0002
    lda CELLS_a+13,y
    .db $8D, $03, $00          ; sta $0003
    lda CELLS_a+14,y
    .db $8D, $02, $00          ; sta $0002
    lda CELLS_a+15,y
    .db $8D, $03, $00          ; sta $0003
    lda CELLS_a+16,y
    .db $8D, $02, $00          ; sta $0002
    lda CELLS_a+17,y
    .db $8D, $03, $00          ; sta $0003
    tya
    clc
    adc #CELL_SIZE
    tay
    inx
    cpx #15
    bne .loop_a

    ldx #$00             ; cell counter, 0..14
    ldy #$00             ; record offset (cell * 18; 15 cells = 270 B, fits in 8 bits)
.loop_b:
    phx
    phy
    lda CELLS_b+0,y
    ldx CELLS_b+1,y
    jsr $e0ae            ; MAWR = this label tile's plane-2 word address, AR = VWR
    ply
    plx
    lda CELLS_b+2,y
    .db $8D, $02, $00          ; sta $0002
    lda CELLS_b+3,y
    .db $8D, $03, $00          ; sta $0003
    lda CELLS_b+4,y
    .db $8D, $02, $00          ; sta $0002
    lda CELLS_b+5,y
    .db $8D, $03, $00          ; sta $0003
    lda CELLS_b+6,y
    .db $8D, $02, $00          ; sta $0002
    lda CELLS_b+7,y
    .db $8D, $03, $00          ; sta $0003
    lda CELLS_b+8,y
    .db $8D, $02, $00          ; sta $0002
    lda CELLS_b+9,y
    .db $8D, $03, $00          ; sta $0003
    lda CELLS_b+10,y
    .db $8D, $02, $00          ; sta $0002
    lda CELLS_b+11,y
    .db $8D, $03, $00          ; sta $0003
    lda CELLS_b+12,y
    .db $8D, $02, $00          ; sta $0002
    lda CELLS_b+13,y
    .db $8D, $03, $00          ; sta $0003
    lda CELLS_b+14,y
    .db $8D, $02, $00          ; sta $0002
    lda CELLS_b+15,y
    .db $8D, $03, $00          ; sta $0003
    lda CELLS_b+16,y
    .db $8D, $02, $00          ; sta $0002
    lda CELLS_b+17,y
    .db $8D, $03, $00          ; sta $0003
    tya
    clc
    adc #CELL_SIZE
    tay
    inx
    cpx #15
    bne .loop_b
    ply
    plx
    pla                  ; the caller's MPR0
    tam #$01
    plp
    rts
