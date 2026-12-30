; Disc-only installer — runs from bank $68 at $CA00, mapped at $C000-$DFFF by the IPL block
; (IPLMPR6 = raw $E8 -> $68). At this point the game program has NOT been loaded yet.
;
; It does exactly what the original IPL block used to do, then installs the renderer:
;   1. CD_READ the game's resident program (records 32..47 -> CD RAM $4000-$BFFF) through MPR2,
;      BIOS $E009, MPR mode (DH = 2), bank $80 -> the BIOS walks the banks across the 8 KB windows.
;   2. write the five patched call sites in the freshly loaded CD RAM. Each becomes
;      `jsr $7919` (the page-1 bootstrap, build/helpers/tramp.asm), which maps bank $68 and
;      dispatches to the right routine (build/helpers/dispatch.asm at $CD00).
;   3. jmp $4000 — the game boots as if nothing happened, but every text draw now goes through bank $68.
;
; No work RAM is touched any more. The old design copied five 28-byte trampolines to $39CA, but that
; arena ($2620-$3BFF) is live game RAM — the game's own init does `tai $4091,$2620,$15E0` at $4035
; (a zero-fill of that whole range) and it stores variables at $39C4/$39C9/$39CA/$39CB. The bootstrap
; instead lives in the 38 bytes at $7915 that the card build already replaces, and page 1
; ($6000-$7FFF, MPR3) is mapped at every one of the five call sites.
;
; BIOS CD_READ arguments are the _A/_B/_C/_D virtual registers in zero page:
;   _AL $F8 = record count, _BL $FA = bank number, _CL $FC / _CH $FD / _DL $FE = LBA, _DH $FF = mode.
;   (Hu7 CD BIOS manual p.12: "2-6: MPR NO." mode; "if the number of records is more than 4 the
;    specified bank number will be changed by incrementing one".)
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

NEW_SHIFT = $CC00          ; 38 B   patched $7915  (bootstrap + dispatcher call)
NEW_ADV   = $CC26          ;  6 B   patched $7747
NEW_ADV2  = $CC2C          ;  4 B   patched $771C
NEW_GLYPH = $CC30          ;  3 B   patched $78AA  (jsr $E060 -> jsr stub)
NEW_PUMP  = $CC33          ;  8 B   patched $7411
NEW_IND1  = $CC3B          ;  5 B   patched $7506  (box newline -> phase helper $7934)
NEW_IND2  = $CC40          ;  5 B   patched $7755  (auto-wrap   -> phase helper $7934)
GAME_LBA  = 32
GAME_RECS = 16
CD_READ   = $E009
SUBS_RECS = 4              ; bank $69 = 8 KB = 4 records
SUBS_BANK = $69
RELOC_BANK = $6A           ; first free card-RAM bank (banks $6A-$7E, 8 KB each; $7F = item_narrow)
ITEM_RECS  = 4             ; bank $7F = 8 KB = 4 records (narrow item-name font + table, s86d)
ITEM_BANK  = $7F
ITEM_LBA   = $CBF4         ; 3 B, hi/mid/lo, filled by disc_only_install.py (25300)
RELOC_LBA  = $CBF8         ; 3 B, hi/mid/lo, filled by disc_only_install.py from reloc_text.py
RELOC_BANKS = $CBFB        ; 1 B, number of 8 KB banks to load at $6A.. (0 = skip)
SUBS_LBA  = $CBFD           ; 3 B, hi/mid/lo, written by disc_only_install.py (the last bytes before $CC00)

.org $CA00
install:
    lda #GAME_RECS
    sta $f8                 ; _AL = record count
    lda #$80
    sta $fa                 ; _BL = bank $80 (CD RAM page 0)
    stz $fc                 ; _CL = LBA high
    stz $fd                 ; _CH = LBA mid
    lda #GAME_LBA
    sta $fe                 ; _DL = LBA low = 32
    lda #$02
    sta $ff                 ; _DH = 2 -> MPR2 is the access window
    jsr CD_READ
    cmp #$00
    beq patchsites
park:
    bra park                ; read failed: park rather than run half a game

patchsites:
    ldx #$00
ps1:
    lda NEW_SHIFT, x
    sta $7915, x
    inx
    cpx #38
    bne ps1

    ldx #$00
pa1:
    lda NEW_ADV, x
    sta $7747, x
    inx
    cpx #6
    bne pa1

    ldx #$00
pa2:
    lda NEW_ADV2, x
    sta $771C, x
    inx
    cpx #4
    bne pa2

    ldx #$00
pg1:
    lda NEW_GLYPH, x
    sta $78AA, x
    inx
    cpx #3
    bne pg1

    ldx #$00
pp1:
    lda NEW_PUMP, x
    sta $7411, x
    inx
    cpx #8
    bne pp1

    ldx #$00
pi1:
    lda NEW_IND1, x
    sta $7506, x
    inx
    cpx #5
    bne pi1

    ldx #$00
pi2:
    lda NEW_IND2, x
    sta $7755, x
    inx
    cpx #5
    bne pi2

    ; s56 voice subtitles: bank $69 (cue text) = 4 records appended after bank $68's. Read AFTER the
    ; game's own load and the seven copy loops, which keep their addresses (call_sites_gate pins them);
    ; MPR2 is saved and put back, so the game starts with exactly the MPRs the stock read left.
    ; The LBA is DATA at SUBS_LBA (3 bytes, hi/mid/lo, outside this code): build/disc_only_install.py
    ; writes it into the blob, so the code on the disc stays byte-identical to install.bin.
    ; 0 there = no subtitles on this disc: skip the read.
    lda SUBS_LBA
    ora SUBS_LBA+1
    ora SUBS_LBA+2
    beq subs_done
    tma #$04
    pha
    lda #SUBS_RECS
    sta $f8                 ; _AL = record count
    lda #SUBS_BANK
    sta $fa                 ; _BL = bank $69
    lda SUBS_LBA
    sta $fc                 ; _CL = LBA high
    lda SUBS_LBA+1
    sta $fd                 ; _CH = LBA mid
    lda SUBS_LBA+2
    sta $fe                 ; _DL = LBA low
    lda #$02
    sta $ff                 ; _DH = 2 -> MPR2 is the access window
    jsr CD_READ
    tax
    pla
    tam #$04                ; MPR2 as the game read left it
    txa
    beq subs_done
subs_park:
    bra subs_park           ; read failed: park, as the game read does
subs_done:

    ; Relocated message text banks $6A-$7F (build/reloc_text.py): loaded from the free Track-2
    ; zero block at RELOC_LBA (3-byte hi/mid/lo) as RELOC_BANKS * 4 records, starting at bank $6A.
    ; If RELOC_BANKS is 0 (or the LBA is zero) the read is skipped entirely, so a build with no
    ; relocated records behaves exactly like the old boot.  MPR2 is preserved as above.
    lda RELOC_BANKS
    beq reloc_done
    lda RELOC_LBA
    ora RELOC_LBA+1
    ora RELOC_LBA+2
    beq reloc_done
    lda RELOC_BANKS
    asl a
    asl a                   ; records = banks * 4 (max 22 banks -> 88 records)
    sta $f8                 ; _AL = record count
    lda #RELOC_BANK
    sta $fa                 ; _BL = bank $6A
    lda RELOC_LBA
    sta $fc                 ; _CL = LBA high
    lda RELOC_LBA+1
    sta $fd                 ; _CH = LBA mid
    lda RELOC_LBA+2
    sta $fe                 ; _DL = LBA low
    lda #$02
    sta $ff                 ; _DH = 2 -> MPR2 is the access window
    tma #$04
    pha
    jsr CD_READ
    tax
    pla
    tam #$04                ; MPR2 as the game read left it
    txa
    beq reloc_done
reloc_park:
    bra reloc_park          ; read failed: park, as the other boot reads do
reloc_done:

    ; s86d ITEM-NAMES-NARROW-1: bank $7F (narrow item-name font + 177 full names) = 4 records
    ; loaded from Track-2 LBA 25300 (data cell ITEM_LBA at $CBF4). IRQs stay enabled for CD_READ.
    lda ITEM_LBA
    ora ITEM_LBA+1
    ora ITEM_LBA+2
    beq item_done
    tma #$04
    pha
    lda #ITEM_RECS
    sta $f8                 ; _AL = record count
    lda #ITEM_BANK
    sta $fa                 ; _BL = bank $7F
    lda ITEM_LBA
    sta $fc                 ; _CL = LBA high
    lda ITEM_LBA+1
    sta $fd                 ; _CH = LBA mid
    lda ITEM_LBA+2
    sta $fe                 ; _DL = LBA low
    lda #$02
    sta $ff                 ; _DH = 2 -> MPR2 is the access window
    jsr CD_READ
    tax
    pla
    tam #$04                ; MPR2 as the game read left it
    txa
    beq item_done
item_park:
    bra item_park           ; read failed: park, as the other boot reads do
item_done:

    ; s56 voice subtitles: the message start, the two play jumps of the $59 handler, and the pump's
    ; text-bank base read. All four are `jsr $7919` (or an operand) into bank $68's subs.asm.
    lda #$20
    sta $7368               ; $7368 stz $353B -> jsr $7919 (returns to $736A: dispatcher index A)
    sta $88c0               ; $88C0 jmp $4CE7 -> jsr $7919 (returns to $88C2: index 2)
    sta $88c3               ; $88C3 jmp $4D05 -> jsr $7919 (returns to $88C5: index 5)
    lda #$19
    sta $7369
    sta $88c1
    sta $88c4
    lda #$79
    sta $736a
    sta $88c2
    sta $88c5
    lda #$33
    sta $73ff               ; $73FE lda $FFF5 -> lda $7933 (tramp.asm keeps $80 there)
    lda #$79
    sta $7400

    jmp $4000
