; Disc-only renderer dispatcher — runs from bank $68 at $CD00 with MPR6 = $68.
;
; Called by the page-1 bootstrap (build/helpers/tramp.asm). It is entered after the bootstrap has
; pushed [callerA][MPR6] and jmp'd here, so the stack at entry is:
;     MPR6, callerA, PCL(site+3), PCH
; The site is identified by PCL & $0F (unique across the five patched call sites), which selects the
; routine address from the two 16-entry tables below. It then rewrites the stack so that:
;     rts            -> the selected routine
;     routine's rts  -> ret2 in page 1 (restores MPR6, keeps result A + flags, rts to the caller)
;
; This removes the need for five 28-byte trampolines in work RAM, which does not exist (Monbit uses
; every byte of $2000-$3FFF).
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

.org $CD00
disp:
    tsx
    lda $2101,x             ; PCL of the site's return address (JSR pushes PC-1 => site+2)
    and #$0f
    asl a                   ; index * 2
    tay
    lda #$79                ; ret2 = $792A — pushed FIRST so the routine's rts lands there
    pha                     ; [ret2Hi]
    lda #$29                ; RTS adds 1, so push (ret2 - 1)
    pha                     ; [ret2Lo]
    lda tgtTbl+1,y          ; target high
    pha                     ; [tgtHi]
    lda tgtTbl,y            ; target low (top of stack)
    pha                     ; [tgtLo]        <- our own rts goes here
    lda #$00                ; $CD17 <- patched by the bootstrap with the caller's A
    rts                     ; -> selected routine; its rts -> ret2

disp_halt:                  ; any unmapped index parks here instead of jumping to $0000
    bra disp_halt

    ; index = PCL & $0F, where PCL is what JSR pushed: the site's return address MINUS ONE
    ; (6502 JSR pushes PC-1), i.e. site+2.
    ;   3 -> $7413 ($7411 pump hook)   decoder  $C710
    ;   6 -> $7446 ($7444 advance)     advstride $C960 (per-cell 1-byte stride during a name splice)
    ;   7 -> $7917 ($7915 shift)       shift    $C750
    ;   9 -> $7749 ($7747 advance)     advance  $C7B0
    ;   C -> $78AC ($78AA glyph)       glyph    $C800
    ;   D -> $75ED ($75EB name marker)  namestride $C950 (RETIRED: leaks into the message body)
    ;   E -> $771E ($771C advance2)    advance2 $C7C2
    .dsb 3, $EA             ; pad so the 32-byte table starts at $CD1E (measured in dispatch.bin, s59)
tgtTbl:                     ; (lo, hi) per index = PCL & $0F, each ENTRY-1 because RTS adds 1 ; park = disp_halt $CD19
    .db $5F, $CC            ; 0  enemyname ($CC60-1) -- enemy-name trampoline, 77 battle overlays (s86)
    .db $7F, $C6            ; 1  bdir ($C680-1) -- $354E battle direction trampoline, 77 battle overlays (s86g)
    .db $FF, $CD            ; 2 subs_start ($CE00-1) -- voice line, short clip  ($88C0, s56)
    .db $05, $CE            ; 3 subs_pre ($CE06-1) -> decoder $C710 (WAIT code in subtitle messages, s56)
    .db $BF, $C9            ; 4 item_start ($C9C0-1) -- narrow item names, bank $7F (s86d)
    .db $FF, $CD            ; 5 subs_start ($CE00-1) -- voice line, streamed clip ($88C3, s56)
    .db $5F, $C9            ; 6 advstride $C960-1
    .db $4F, $C7            ; 7 shift    $C750-1
    .db $7F, $DC            ; 8 name4x7 NAME ($DC80-1) -- the $FC name-row packer (s45)
    .db $AF, $C7            ; 9 advance  $C7B0-1
    .db $02, $CE            ; A subs_msg ($CE03-1) -- message start $7368 (s56)
    .db $89, $CD            ; B namepad ($CD8A-1) -- item/equip menu name row, bank $83 $AD59 (s59)
    .db $9F, $C9            ; C item_glyph_pre ($C9A0-1) -> disc_glyph $C800 or bank $7F $B800 (s86d)
    .db $4F, $C9            ; D namestride $C950-1
    .db $C1, $C7            ; E advance2 $C7C2-1
    .db $3F, $CD            ; F banner  ($CD40-1) -- NAME-BANNER-1 hook, bank $80 $5C9D

; ----------------------------------------------------------------------------------------------
; banner (index F): the NAME-BANNER-1 / NAME-FADE-1 hook, entered from bank $80 $5C9D.
; The site is the instruction pair AFTER the stock `jsr $4436` at $5C99, and that placement is the
; whole point: this routine runs with MPR6 = $68 (the dispatcher mapped it), and the stock copy
; reads its 32x30 screen map through ($05) = $C044 - i.e. out of the MPR6 window. Calling the copy
; from here read OUR card RAM instead of bank $86 and broke the screen build (s50 stall).
; So the copy stays in the game: only the two STZs it precedes are replaced, and they run first,
; unconditionally, because every scene reaches this site.
.org $CD40
banner:
    stz $12                 ; the two instructions replaced at $5C9C (STZ $12 / STZ $13)
    stz $13                 ; - unconditional, every scene
    ; --- screen guard: read back what the copy just wrote -------------------------------
    ; A bank or pointer test cannot separate the screens: $5C83 sets up $21/$22 = $C044
    ; and MPR5 = $85 for the title as well (measured, en_title.ggs / en_name_lit.ggs).
    ; BAT word $0108 (row 4 col 8, the ribbon's left fold) is $0198 on the name screen and
    ; $F0A0 on the title, and the painter never writes cols 8-10, so it stays the marker.
    ; Interrupts off: the VDC register select is shared with the IRQ handler.
    php
    sei
    lda #$01
    sta.w $0000             ; VDC AR = MARR (absolute: ZP addressing hits RAM here)
    lda #$08
    sta.w $0002             ; MARR = $0108
    lda #$01
    sta.w $0003
    lda #$02
    sta.w $0000             ; VDC AR = VRR
    lda.w $0002             ; word $0108, low byte
    cmp #$98
    bne .out                ; $F0A0 on the title -> not this screen
    lda.w $0003             ; high byte (advances MARR by the CR increment)
    cmp #$01
    bne .out
    lda $f7                 ; BIOS shadow of the selected register: the IRQ handler
    sta $0000               ; re-selects from it, so put it back before plp
    plp
    ; --- paint, with the painter's own bank mapped rather than assumed ------------------
    tma #$20
    pha
    lda #$85
    tam #$20
    lda $a257               ; name module present in bank $85?
    cmp #$b0
    bne .skip
    ; ent_clear ends `cly / lda $20AB` because that is what the $A25E site replaced. The
    ; continuation ($5CA0) reloads A, but not Y, so Y must survive the paint.
    phy
    jsr $a500               ; = ent_clear: the painter (idempotent)
    ply
.skip:
    pla
    tam #$20
    rts
.out:
    lda $f7
    sta $0000
    plp
    rts

; ----------------------------------------------------------------------------------------------
; namepad (index B): the menu NAME ROW, entered from bank $83 $AD59 (s59). Replaces the stock copy
; at $AD56-$AD66, which moves the party name into the row template two bytes per pass and tests
; only the FIRST byte of each pair for the end marker:
;     $AD3D  tai -> $3868..$3873 = 81 40 x6 (six 12-px fullwidth spaces = 72 px = the canvas)
;     $AD57  lda ($FE),y / beq / sta $386A,y / iny / lda ($FE),y / sta $386A,y / iny / bra
; An odd-length ASCII name ("the user") lands its 00 in the row, the drawer stops there and the
; highlight bar ends after the name (JP: all 72 px; ours: 50 - build/tr/ui_label_s59/verify_claude_s59.md).
;
; Here: copy the name ONE byte at a time (a byte >= $80 leads a 2-byte SJIS cell: both copied, 12 px), sum the
; advances from our width table ($C600, index = char - $20), then pad with 12-px fullwidth spaces
; and 3-px ASCII spaces until the row is as close to 72 px as the 3-px step allows (lead 81 40 = 12,
; so the name + pad budget is 60). Never writes past $3875 (the stock terminator).
; Starts right after the banner hook (the free run $CD8A-$CDFF; SUBS begins at $CE00).
; In: MPR6 =.org $CD8A
namepad:
    lda #60
    sta np_rem.w
    cly
    clx
np_name:
    cpx #10                 ; room for a 2-byte cell + terminator (names are <= 8 bytes)
    bcs np_term
    lda ($fe),y
    cmp #$20
    bcc np_pad              ; 00 (end) or a control byte: the name is over
    sta $386a,x
    iny
    inx
    cmp #$80
    bcc np_asc
    lda ($fe),y             ; SJIS lead: copy the trail byte too; the cell is 12 px
    sta $386a,x
    iny
    inx
    lda #12
    bra np_sub
np_asc:
    phy
    sbc #$1f                ; carry is clear here (bcc taken): A - $20 = width index
    tay
    lda $c600,y
    ply
np_sub:                     ; A = advance; rem -= A, floored at 0
    eor #$ff
    sec
    adc np_rem.w
    bcs np_keep
    lda #0
np_keep:
    sta np_rem.w
    bra np_name
np_pad:                     ; A = rem from here on; Y is free
    lda np_rem.w
np_fw:
    cpx #10                 ; a fullwidth space needs 2 bytes plus the terminator
    bcs np_sp
    cmp #12
    bcc np_sp
    sbc #12                 ; carry set by the cmp
    tay
    lda #$81
    sta $386a,x
    inx
    lda #$40
    sta $386a,x
    inx
    tya
    bra np_fw
np_sp:
    cpx #11
    bcs np_term
    cmp #3
    bcc np_term
    sbc #3
    tay
    lda #$20
    sta $386a,x
    inx
    tya
    bra np_sp
np_term:
    stz $386a,x             ; x <= 11: at most $3875, the stock terminator
    rts
np_rem:
    .db $00
