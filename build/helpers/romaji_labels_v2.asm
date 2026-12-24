; Romaji grid labels v2: 112 records (90 grid in 7 passes of 14/14/14/14/14/14/6, 13 banner,
; 9 actions), BAT_TABLE 39 entries, PAPER 16 entries.
;
; SESSION 44: the tables live in CARD RAM bank $68 at $D200 (installed with the bank image by the
; IPL, so there is no boot copy), and the painter maps MPR6 = bank $68 for the duration of the copy.
; ($E8 was wrong: that is the IPL HEADER's encoding, offset by $80; a `tam` must take the real bank.
; $E8 selects nothing and every read came back $FF — see tr/s44_painter_ff_answer.md.)
; They used to sit at bank $85 $A700 - that page is the scene's text staging area and is written by
; the shop and battle scenes at runtime (measured: $A700+504, $A8B6+1233 in savestates), so it is
; not a home. The code stays in bank $85 at $A500-$A6FF, which the name scene reloads.
;
; TWO MEASURED TRAPS, both cost a build:
;  * the record offset must stay in Y (zeroing Y for the byte loop made every cell show the pass's
;    first glyph: AAAAA / FFFFF / KKKKK);
;  * `lda base,y` is absolute,Y and Y is EIGHT bits - it cannot leave base+0..base+255. A 15-record
;    pass put record 15 at off $FC, its glyph at $FE..$10D, and the lost carry made it read the NEXT
;    pass's first record instead (screen: the last column of every row repeated the row's first
;    letter). Passes of 14 fix it by construction: 13*18+2+15 = 251 <= $FF. Before adding a record,
;    check `last_off + 2 + 16 <= $100`.
;
; No zero-page use. All VDC stores absolute (3-byte .db $8D,lo,hi).
;
; SIZE: the 7th pass makes this blob 502 B, $A500-$A6F5 (10 B spare before the hard end at $A700,
; where the scene's text staging page starts). The per-pass block is 42 B as written; every Y load
; is `cly` (1 B) instead of `ldy #$00` (2 B), which is what makes the 7th pass fit without moving
; into $A700. If a byte is ever needed, fold the seven passes into one loop over a pass table.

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
CELLS_a   = $D200
CELLS_b   = $D2FC
CELLS_c   = $D3F8
CELLS_d   = $D4F4
CELLS_e   = $D5F0
CELLS_f   = $D6EC
CELLS_g   = $D7E8          ; = CELLS_f + 14*18 (the 7th pass)
BANNER    = $D854          ; = CELLS + 90*18 (11 records x 10 B)
ACTIONS   = $D8C2          ; = BANNER + 11*10
BAT_TABLE = $D964          ; = ACTIONS + 9*18
PAPER     = $D9CC          ; = BAT_TABLE + 26*4

.org $A500
ent_clear:
    jsr body
    cly
    lda $20ab
    rts

.org $A510
ent_cursor:
    jsr body
    lda $389a
    rts

.org $A520
body:
    php
    sei
    tma #$01
    pha
    lda #$ff
    tam #$01
    tma #$40
    pha
    lda #$68        ; card RAM bank $68 (NOT $E8: that is the IPL header's $80-offset encoding)
    tam #$40
    phx
    phy

; ---- cells_a (14 records; last glyph ends $FB) ----
    ldx #14
    cly
.loop_cells_a:
    phx
    lda CELLS_a+0,y
    ldx CELLS_a+1,y
    jsr $e0ae
    iny
    iny
    ldx #$08
.bytes_cells_a:
    lda CELLS_a,y
    .db $8D, $02, $00
    iny
    lda CELLS_a,y
    .db $8D, $03, $00
    iny
    dex
    bne .bytes_cells_a
    plx
    dex
    bne .loop_cells_a

; ---- cells_b (14 records; last glyph ends $FB) ----
    ldx #14
    cly
.loop_cells_b:
    phx
    lda CELLS_b+0,y
    ldx CELLS_b+1,y
    jsr $e0ae
    iny
    iny
    ldx #$08
.bytes_cells_b:
    lda CELLS_b,y
    .db $8D, $02, $00
    iny
    lda CELLS_b,y
    .db $8D, $03, $00
    iny
    dex
    bne .bytes_cells_b
    plx
    dex
    bne .loop_cells_b

; ---- cells_c (14 records; last glyph ends $FB) ----
    ldx #14
    cly
.loop_cells_c:
    phx
    lda CELLS_c+0,y
    ldx CELLS_c+1,y
    jsr $e0ae
    iny
    iny
    ldx #$08
.bytes_cells_c:
    lda CELLS_c,y
    .db $8D, $02, $00
    iny
    lda CELLS_c,y
    .db $8D, $03, $00
    iny
    dex
    bne .bytes_cells_c
    plx
    dex
    bne .loop_cells_c

; ---- cells_d (14 records; last glyph ends $FB) ----
    ldx #14
    cly
.loop_cells_d:
    phx
    lda CELLS_d+0,y
    ldx CELLS_d+1,y
    jsr $e0ae
    iny
    iny
    ldx #$08
.bytes_cells_d:
    lda CELLS_d,y
    .db $8D, $02, $00
    iny
    lda CELLS_d,y
    .db $8D, $03, $00
    iny
    dex
    bne .bytes_cells_d
    plx
    dex
    bne .loop_cells_d

; ---- cells_e (14 records; last glyph ends $FB) ----
    ldx #14
    cly
.loop_cells_e:
    phx
    lda CELLS_e+0,y
    ldx CELLS_e+1,y
    jsr $e0ae
    iny
    iny
    ldx #$08
.bytes_cells_e:
    lda CELLS_e,y
    .db $8D, $02, $00
    iny
    lda CELLS_e,y
    .db $8D, $03, $00
    iny
    dex
    bne .bytes_cells_e
    plx
    dex
    bne .loop_cells_e

; ---- cells_f (14 records; last glyph ends $FB) ----
    ldx #14
    cly
.loop_cells_f:
    phx
    lda CELLS_f+0,y
    ldx CELLS_f+1,y
    jsr $e0ae
    iny
    iny
    ldx #$08
.bytes_cells_f:
    lda CELLS_f,y
    .db $8D, $02, $00
    iny
    lda CELLS_f,y
    .db $8D, $03, $00
    iny
    dex
    bne .bytes_cells_f
    plx
    dex
    bne .loop_cells_f

; ---- cells_g (6 records; last glyph ends $6B) ----
    ldx #6
    cly
.loop_cells_g:
    phx
    lda CELLS_g+0,y
    ldx CELLS_g+1,y
    jsr $e0ae
    iny
    iny
    ldx #$08
.bytes_cells_g:
    lda CELLS_g,y
    .db $8D, $02, $00
    iny
    lda CELLS_g,y
    .db $8D, $03, $00
    iny
    dex
    bne .bytes_cells_g
    plx
    dex
    bne .loop_cells_g

; ---- banner (11 records, 10 B each: 2-byte MAWR + 8 glyph rows) ----
; ONE MAWR covers the whole tile because the VDC address auto-increments: the first 8 words are
; (glyph,$FF) -> planes 0/1, the next 8 are (glyph,$00) -> planes 2/3, so p0==p2, p1=$FF, p3=0 and
; every pixel is index 2 (ribbon) or 7 (ink) - the JP's own rule (tr/jp_banner_ref.json). That is
; why the record carries only the 8 glyph bytes, not 16.
    ldx #11
    cly
.loop_banner:
    phx
    lda BANNER+0,y
    ldx BANNER+1,y
    jsr $e0ae
    iny
    iny
    ldx #$08
.bytes_banner_a:
    lda BANNER,y
    .db $8D, $02, $00
    iny
    lda #$ff
    .db $8D, $03, $00
    dex
    bne .bytes_banner_a
    ; back to the glyph bytes; the VDC is now at tile*16+8 (planes 2/3)
    tya
    sec
    sbc #$08
    tay
    ldx #$08
.bytes_banner_b:
    lda BANNER,y
    .db $8D, $02, $00
    iny
    lda #$00
    .db $8D, $03, $00
    dex
    bne .bytes_banner_b
    plx
    dex
    bne .loop_banner

; ---- actions (9 records) ----
    ldx #9
    cly
.loop_actions:
    phx
    lda ACTIONS+0,y
    ldx ACTIONS+1,y
    jsr $e0ae
    iny
    iny
    ldx #$08
.bytes_actions:
    lda ACTIONS,y
    .db $8D, $02, $00
    iny
    lda ACTIONS,y
    .db $8D, $03, $00
    iny
    dex
    bne .bytes_actions
    plx
    dex
    bne .loop_actions

; ---- BAT_TABLE (26 entries) ----
    ldx #26
    cly
.loop_bat:
    phx
    lda BAT_TABLE+0,y
    ldx BAT_TABLE+1,y
    jsr $e0ae
    iny
    iny
    lda BAT_TABLE,y
    .db $8D, $02, $00
    iny
    lda BAT_TABLE,y
    .db $8D, $03, $00
    iny
    plx
    dex
    bne .loop_bat

; ---- PAPER (2 tiles: 8 words of $FFFF into planes 0/1) ----
    ldx #2
    cly
.loop_paper:
    phx
    lda PAPER+0,y
    ldx PAPER+1,y
    jsr $e0ae
    plx
    phx
    lda #$ff            ; colour 3 = (182,145,36). MEASURED against the JP ribbon: the JP's own
    ldx #$08            ; banner row is (180,145,32), the same palette entry - so the band's colour
.bytes_paper:           ; is right and must not be darkened (s44: palette 2 was tried and reverts)
    .db $8D, $02, $00
    .db $8D, $03, $00
    dex
    bne .bytes_paper
    plx
    iny
    iny
    dex
    bne .loop_paper

    ply
    plx
    pla
    tam #$40
    pla
    tam #$01
    plp
    rts
