; Dialogue name stride: force ONE byte per glyph while a player name is being spliced.
;
; Hook: bank $81 (page 1) $75EB, 3 bytes `ee 2d 35` (inc $352D) -> `jsr $7919`. The dispatcher routes
; by (site+2) & $0F = $D to this routine, which reproduces the displaced `inc` and additionally sets
; the string pump's per-cell stride ($352E) to 1. $75EB is only reached when the $81 97 name marker
; has just been recognised (build/name_buffer_notes.md "Session 7", the $75DF handler).
;
; WHY: the pump ($740B) draws one cell per call and advances the active pointer by $352E, which
; $7405 sets from `jsr $02a9` - the stock value is the SJIS pair width (2). Our names are one ASCII
; byte per character, so with 2 every other letter would draw ("SCOT" -> "SO"). $352E is recomputed
; at the top of every pump call, so it does not need restoring when the name ends ($744C restores the
; message pointer and returns; the next call reloads the stride).
;
; Runs with MPR6 = bank $68 (mapped by the bootstrap); $352D/$352E are RAM in the MPR1 window, so
; they are reachable from any bank. X and Y are preserved: the pump leaves Y = 1 there.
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

.org $C950
namestride:
    phx
    phy
    inc $352d            ; the displaced instruction
    lda #$01
    sta $352e            ; one byte per glyph while the name is being spliced
    ply
    plx
    rts

; --- ADVANCE-SITE STRIDE ($C960, dispatcher index $6) ----------------------------------------------
; Hook: bank $81 (page 1) $7444, 3 bytes `20 98 75` (`jsr $7598`, the pointer advance) -> `jsr $7919`.
; Index is (site+2) & $0F = $7446 & $0F = 6.
;
; WHY THIS SITE AND NOT THE MARKER: $75EB (the `inc $352D` the marker handler runs) can only set the
; stride for the WHOLE message, because $7405 computes $352E once per pump call - forcing 1 there
; desynchronises the rest of the message body (measured: "nbthll L'Aor noin 8or tle ... bel used
; telepathy"). $7444 runs once per CELL, right where the stride is consumed, so the decision can be
; per-cell: $352D is non-zero exactly while the name buffer is being spliced ($75DF sets it, $744C
; clears it when the buffer's $00 is reached and the message pointer is restored).
;
; A is the only register the displaced `lda $352E` contributed; X is clobbered by $7598 anyway
; (`ldx $3A`), Y is preserved. The tail jmp means $7598's rts goes to ret2 in page 1, which restores
; MPR6 and returns to the pump at $7447 - exactly the stock flow.
.org $C960
advstride:
    ; s59 LV3-CRASH-1: index 6 is shared. The string pump's entry hook (bank $84 $CFE4 -> jsr $7919)
    ; also lands here ((site+2) & $0F = $CFE6 & $0F = 6). Its caller's PCH is $CF; ours is $74
    ; ($7444). Stack here: [ret2-1 lo, hi][site PCL, PCH], so PCH = $2104,X after tsx. X is free:
    ; the dispatcher already clobbered it, and namecopy restores the pump's X from PRE's save.
    tsx
    lda $2104,x
    cmp #$cf
    bne adv_own
    jmp $df40            ; namecopy.asm - the ASCII name copier, moved out of bank $84 $D400
adv_own:
    ; A FULL-WIDTH DIGIT PAIR IS ONE CELL, splice latch or not. The digits are drawn AFTER the name
    ; splice has finished, so $352D is back to 0 by the time they arrive (measured live, session 27:
    ; slot 2 holds $82 $51 while $352D = 00 at the damage draw) - the old latch-first order sent the
    ; pair to the stock stride and printed `2Q`. The latch is now only the FALLBACK decision, so the
    ; spliced-name path is byte-identical to before.
    lda ($79)            ; THE SOURCE BYTE at the pump pointer - NOT $f9
    cmp #$82
    bne adv_splice
    ldy #1
    lda ($79),y          ; the pair's second byte, straight from the stream
    cmp #$4f             ; wide-digit block start
    bcc adv_splice
    cmp #$59             ; one past the block end ($58)
    bcs adv_splice
    lda #$02             ; a full-width digit: two source bytes, one cell
    bra adv_go
adv_splice:
    lda $352d            ; non-zero only while the name buffer is being spliced
    beq adv_msg          ; not splicing -> the stock per-cell stride (tail below)
    lda #$01             ; one ASCII byte per glyph (the name case)
adv_go:
    jmp $7598            ; advance, then ret2 restores MPR6 and returns to $7447
adv_msg:
    lda $352e            ; the stock per-cell stride (2 = a SJIS pair)
    jmp $7598
