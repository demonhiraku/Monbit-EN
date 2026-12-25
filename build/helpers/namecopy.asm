; ASCII name copier for the string pump — bank $68 home (s59 LV3-CRASH-1).
;
; WHY IT MOVED: the copier used to live in bank $84 at $D400 (romaji_name.asm), on the claim that
; $D3FF-$DFFF of that bank is padding the game never uses. That is true on the DISC and false in
; BATTLE: the enemy-record cook writes records to $D400+ (notes/engine.md, LZSS chain), and across 561
; captured states every byte of $D400-$DFFF is written by some scene. The pump hook `jsr $D400` then
; ran enemy data; the first battle line that pumps a name is the spell-learn message ($CF16 copies the
; spell name from $38BC through service $3E -> $CFE4), so level 3 (first spell) crashed: a wild
; `tdd $D3D2,$4D4A,#$397E` overwrote WRAM $2000-$3978 and the I/O page (the audio screech). Traced in
; build/tr/s59_lv3/ from the maintainer's Beetle PCE saves (state3 pre-crash, state1 post-crash).
;
; NOW: the hook at bank $84 $CFE4 is `jsr $7919` (the page-1 trampoline). (site+2) & $0F = $CFE6 & $0F
; = 6, which is advstride's index, so advstride ($C960, romaji_stride.asm) checks the caller's PCH and
; hands a $CFxx caller to this routine. It runs with MPR6 = $68; ret2 restores MPR6 = $84 and returns to
; $CFE7 (`cmp #$FF`), so it must reproduce the displaced `cly / lda ($F8),y` exactly as before.
;
; Registers back to the pump: A (and flags, kept by ret2) as before; Y = 0 on the normal path (the
; displaced CLY); X restored from PRE's save ($DAB0), because the dispatcher's `tsx` clobbered it.
;
; Body: identical in behaviour to romaji_name.asm (see its header for the three name sources, the
; $1A -> space rule, the 6-letter cap and NAME-PAD-1's trailing-space trim).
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

.define savex $DAB0             ; PRE (name4x7.asm n4_savex) stores the game's X here before dispatch
.define spells $D000            ; s59 SPELL-NAMES-1: English spell names, 0-terminated, in id order
.define nspells 68              ;   (helpers/spells.bin from build/tr/spell_names.tsv; disc_only.SPELLS)
.define spellid $3860           ; the game's spell id ($CEF4 indexes bank $84 $D348 with it)

; name4x7.asm's party tables (bank $68; name4x7_sim checks that they are here)
.define n4_key   $DC72
.define n4_srclo $DC75
.define n4_srchi $DC78

.org $DF40
namecopy:
    ldy #$00             ; the displaced CLY
    lda $f9
    cmp #$38
    beq .spellchk
    cmp #$36
    bne .normal
    lda $f8
    ldx #$02             ; PARTY-NAMES-1 (s84): hero $36B0, Marble $36B5, dragon $36BA. The last two used to
.who:                    ; give an EMPTY name, which also wiped the first letter of battle slot 0 ("aoballoon
    cmp n4_key.w,x       ; can't do anything" = the dragon's turn). The letters come from name4x7's tables:
    beq .ascii           ; Marble is a constant, the dragon's six sit at $36B9-$36BE.
    dex
    bpl .who
.normal:
    ldx savex.w
    lda ($f8),y          ; the displaced LDA ($F8),Y  (last: A and flags go back through ret2)
    rts
.spellchk:
    ; SPELL-NAMES-1: $CF25 pumps the spell name from $38BC (kana grid code from the ADPCM spell table,
    ; which no extraction covers). Substitute the English name for id $3860 instead.
    lda $f8
    cmp #$bc
    bne .normal
    ldx spellid.w
    cpx #nspells
    bcs .normal          ; unknown id: the game's own bytes, as before
    lda $f8
    pha
    lda $f9
    pha
    lda #<spells
    sta $f8
    lda #>spells
    sta $f9
.skip:
    cpx #$00
    beq .found
.s1:
    lda ($f8)
    inc $f8
    bne .s2
    inc $f9
.s2:
    cmp #$00
    bne .s1
    dex
    bra .skip
.found:
    ldy #$00
.sc:
    cpy #$06             ; hard cap in code (writer audit s59): $38BC-$38C1 is the 6-byte name field
    bcs .send            ; ($CEF4 copies a 10-byte record to $38B8); $38C2+ is the $BC98 buffer
    lda ($f8),y
    beq .send
    sta ($fa),y
    sta $38bc,y          ; the menus ($7DB1: field magic list, status screen) draw $38BC one tile per
    iny                  ; byte, tile = byte + $80 = our 8x8 letter; kana codes hit tiles our font owns
    bra .sc
.send:
    lda #$00             ; EVEN-END (s59): $CF83 copies $35B5 to the message slot in byte PAIRS and looks
    sta ($fa),y          ; for the end byte at even offsets only (written for 2-byte SJIS), so an odd-length
    iny                  ; name ("Tas") left its $00 at an odd offset and the copy ran on into $35C0+.
    sta ($fa),y          ; Two $00s: whichever parity the check lands on, it sees an end. Max index 7 of
    dey                  ; the 11-byte $35B5 buffer. Y back to the length for .adv.
    tya                  ; pad the 6 menu cells with $FF (the drawer turns $FF into a space)
    tax
    lda #$ff
.pad:
    cpx #$06
    bcs .padded
    sta $38bc,x
    inx
    bra .pad
.padded:
    pla
    sta $f9
    pla
    sta $f8
    bra .adv
.ascii:
    lda n4_srclo.w,x
    sta.w nc_ld+1        ; our own card RAM, so the operand can be set here
    lda n4_srchi.w,x
    sta.w nc_ld+2
.copy:                   ; Y = 0 from the entry
nc_ld:
    lda $36b0,y
    cmp #$80             ; $FF end / $8F unused cell: not a letter, stop
    bcs .done
    cmp #$1a             ; untouched cell: a space
    bne .store
    lda #$20
.store:
    sta ($fa),y
    iny
    cpy #$06
    bne .copy
.done:
    cpy #$00             ; NAME-PAD-1: trim trailing pad cells
    beq .adv
    dey
    lda ($fa),y
    cmp #$20
    beq .done
    iny
.adv:
    tya
    clc
    adc $fa
    sta $fa
    lda $fb
    adc #$00
    sta $fb
    ldx savex.w
    lda #$ff             ; the pump's end path writes the $00 terminator
    rts

.org $DFFA
    .db "Marble"         ; the companion's name, exactly six letters (the JP stored it in the save block)
