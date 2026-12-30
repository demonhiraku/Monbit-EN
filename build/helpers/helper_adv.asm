; Advance helpers for the disc-only build (WLA DX HuC6280), byte-identical to cardfont.py.
; advance   at $C7B0 (18 B): x += advance, wrap at 192 px, then the engine's newline/page handler
; advance2  at $C7C2 (11 B): x += advance and leave A = 2 for the displaced instruction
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

STRIDE_HINT = $C67A          ; written by the page-1 bootstrap in the CALLER's bank (see tramp.asm)
ADV = $C671                  ; glyph advance in px, in our own bank $68 (mapped at $C000) at a byte
                             ; the bank-$68 layout never uses: stock never maps bank $68. NOT $35B8
                             ; ($35B5-$35BA is a stock string buffer copied from $38BC), NOT $353D
                             ; (one byte below name slot 0; nothing stock reads it). See disc_glyph.asm.

.org $C7B0
advance:
    lda $7b
    clc
    adc ADV
    sta $7b
    cmp #$c0
    bcc nowrap
    jsr $7934               ; WRAP-PHASE-1 (s56): tramp.asm `indent` = pen 3, then $775B - the phase
    nop                     ; every CR line starts at. `stz $7b` put wrapped lines 3 px left of them
    nop                     ; ("bad indent.state"). Two nops keep advance2 at $C7C2.
nowrap:
    rts

.org $C7C2
advance2:
    lda $7b
    clc
    adc ADV
    sta $7b
    ; The displaced `lda #$02` at $771E is the TEXT-POINTER stride for this drawer. Stock reads a
    ; 2-byte SJIS pair per glyph; our ASCII strings were therefore encoded as (char, $82) pairs,
    ; which halves the character budget of a fixed-length slot (the item/equipment name table is
    ; packed, so a 6-byte entry could hold a 3-letter name and no more).
    ;
    ; NARROW MODE (2026-11-29, fifteenth session). The stride is 1 byte per glyph for plain ASCII and 2
    ; for a pair-encoded cell ((char,$82)) or raw SJIS - and it CANNOT be decided here: this routine runs
    ; with MPR6 = $68, so `lda ($79),y` reads bank $68, not the string's bank (that bug narrowed every
    ; string and drew the title menu as `S5T A3R5T`). The glyph routine runs earlier in the same
    ; iteration with $F9/$F8 = the drawer's two bytes, so IT computes the stride and stashes it at
    ; $C67A; this routine only publishes it as the pointer advance.
    lda STRIDE_HINT
    rts
