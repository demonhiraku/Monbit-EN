; Voice subtitles (s56) - bank $68 at $CE00, reached through the page-1 bootstrap ($7919) and the
; dispatcher ($CD00, index = PCL & $0F of the site's return address).
;
; Three call sites (written by install.asm):
;   $88C0 `jmp $4CE7` (short clip)    -> `jsr $7919`, returns to $88C2 -> index 2 -> subs_start
;   $88C3 `jmp $4D05` (streamed clip) -> `jsr $7919`, returns to $88C5 -> index 5 -> subs_start
;   $7368 `stz $353B` (message start) -> `jsr $7919`, returns to $736A -> index A -> subs_msg
; and one operand: the pump's `lda $FFF5` at $73FE reads `lda $7933` instead (tramp.asm keeps $80 there,
; so the pump maps bank $85 exactly as stock until a subtitle message runs).
;
; subs_start runs at the moment a voice clip is about to play ($3678-$367A = its script sector, set by
; the $59 handler $888B). It never calls game code from bank $68 (the IRQ handler lives at $Cxxx in
; the game's MPR6 bank): it rewrites its own return chain instead, so that AFTER ret2 has put the game's
; MPR6 back, the CPU runs, in the game's own context,
;     $72C4 (wipe the canvas, map the box)  ->  $8449 (lda $364B / ldx $364C / jmp $7368)  ->  the play
; target ($4CE7 or $4D05), exactly as the stock `jmp` would have. A clip without a cue chains straight
; to the play target, so 0 bytes of behaviour change for every other line.
;
; subs_msg runs at every message start. For our message (s_pend set by subs_start) it maps the pump to
; bank $69 ($7933 := $64) and types at SPEED frames per tick; for any game message it restores bank $85
; ($7933 := $80) and the game's own speed. So a game message can never read subtitle text.
;
; Registers: the dispatcher clobbers X/Y (tsx/tay); PRE saved the game's in $DAB0/$DAB1, and subs_msg
; hands them back because $7368 uses X (the text pointer's high byte). The routine's A is returned.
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

.define BASE     $7933       ; pump base byte (tramp.asm): $80 stock, $64 -> MPR5 = $69
.define SAVEX    $DAB0       ; PRE's copy of the game's X
.define SAVEY    $DAB1       ; PRE's copy of the game's Y
.define SPEED    1           ; frames per pump tick for subtitle messages (the game's default is 3)
; variables: the $C660 hole after FLAG ($C670) and ADV ($C671); zero at every boot (installer)
.define s_pend   $C672       ; 1 = the next message start is ours
.define s_spdf   $C673       ; 1 = s_spdv holds the game's speed, to restore
.define s_spdv   $C674
.define s_a      $C675
.define s_r2lo   $C676
.define s_r2hi   $C677
.define s_site   $C678
.define s_wait   $C679       ; 1 = the last tick was a WAIT; the next byte restores SPEED
.define FLAG     $C670       ; the DTE half-pair flag (dte_patch.FLAG_B68)
.define DECODER  $C710       ; the DTE decoder (dispatcher index 3 used to point straight at it)
; scratch for the relocation stub reader (zero-filled at boot by the installer; $C660-$C66F hole)
.define r_base   $C660
.define r_lo     $C661
.define r_hi     $C662
.include "subs_ncues.inc"    ; .define N_CUES n (build/voice_subs_build.py)

.org $CE00
    jmp subs_start          ; $CE00  dispatcher indices 2 and 5 (table entry $CDFF)
    jmp subs_msg            ; $CE03  index A ($CE02)
    jmp subs_pre            ; $CE06  index 3 ($CE05), in front of the decoder

subs_start:
    pla                     ; ret2-1, low   (the dispatcher's own frame, top of stack)
    sta s_r2lo
    pla
    sta s_r2hi
    pla                     ; the site's return address, low: $C2 = $88C0 (short), $C5 = $88C3 (stream)
    sta s_site
    pla                     ; ... high (dropped: the chain below replaces it)
    lda s_site
    cmp #$c2
    bne @stream
    lda #$4c                ; play target $4CE7 (pushed as target-1, RTS adds 1)
    pha
    lda #$e6
    pha
    bra @look
@stream:
    lda #$4d                ; play target $4D05
    pha
    lda #$04
    pha
@look:
    ldx #N_CUES
    beq @out
    ldy #$00
@loop:
    lda cues,y
    cmp $3678
    bne @next
    lda cues+1,y
    cmp $3679
    bne @next
    lda cues+2,y
    cmp $367a
    bne @next
    lda cues+3,y            ; the subtitle message, in bank $69 at $A000-$BFFF
    sta $364b
    lda cues+4,y
    sta $364c
    lda #$01
    sta s_pend
    lda #$84                ; then $8449: lda $364B / ldx $364C / jmp $7368
    pha
    lda #$48
    pha
    lda #$72                ; first $72C4: wipe + map the box (as the A4 event does)
    pha
    lda #$c3
    pha
    bra @out
@next:
    tya
    clc
    adc #$05
    tay
    dex
    bne @loop
@out:
    lda s_r2hi              ; ret2 back on top: it restores MPR6, then its RTS starts the chain
    pha
    lda s_r2lo
    pha
    rts

subs_msg:
    sta s_a                 ; the text pointer's low byte, for $7368
    stz $353b               ; the replaced instruction
    stz s_wait              ; a new message never inherits a pending WAIT restore
    lda s_pend
    beq @game
    stz s_pend
    lda s_spdf
    bne +
    lda $3851               ; remember the game's speed once
    sta s_spdv
    lda #$01
    sta s_spdf
+   lda #SPEED
    sta $3851
    lda #$64
    sta BASE
    bra @done
@game:
    lda s_spdf
    beq +
    lda s_spdv
    sta $3851
    stz s_spdf
+   lda #$80
    sta BASE
    jsr chk_redir
@done:
    ldx SAVEX
    ldy SAVEY
    lda s_a
    rts

; Relocation redirect (build/reloc_text.py). At message start, after BASE has been reset to $80
; (bank $85), the original record pointer is in s_a (low) / SAVEX (high). Look for the 5-byte stub
;   1E 02 base ptr_lo ptr_hi
; The stub and its slot fill must hold no 00: the game finds message N of a scene by counting 00
; terminators (measured 2026-12-18), so an extra 00 shifts every later message of that scene.
; in the source record's own card-RAM bank. If found and valid (base $65-$7A, ptr $A000-$BFFF),
; return the new pointer with BASE=$65..$7A and SAVEX = ptr_hi; the pump then reads the relocated
; text from the free card-RAM bank $6A-$7F. Supported source windows (s84):
;   $60-$7F  bank $81 at MPR3 (page 1, always mapped; read directly)
;   $A0-$BF  bank $85 (stock dialogue bank; map MPR5 = $85)
;   $C0-$DF  bank $84 at MPR6 (tramp boot saved the game's MPR6 in $792D; map it at MPR5 and
;            read the record at $A000 + (addr - $C000))
; A record outside these windows, or whose first five bytes are not a valid stub, is left
; completely untouched. MPR5 is switched only around the five reads and restored before returning;
; interrupts are off while it is mapped.
redir_out:
    rts
chk_redir:
    lda SAVEX
    cmp #$60
    bcc redir_out          ; below page 1
    cmp #$80
    bcc @in_range          ; $60-$7F: bank $81 at MPR3
    cmp #$a0
    bcc redir_out          ; $80-$9F: unsupported window
    cmp #$e0
    bcs redir_out          ; $E0-$FF: unsupported window
@in_range:
    php
    sei
    lda $79
    pha
    lda $7a
    pha
    tma #$20
    pha
    lda #$85
    ldx SAVEX
    cpx #$c0
    bcc @map
    lda $792d              ; the game's MPR6 (saved by tramp boot) = bank $84 at $C000
@map:
    tam #$20
    lda s_a
    sta $79
    lda SAVEX
    cpx #$c0
    bcc @ptr
    sec
    sbc #$20               ; $C0-$DF -> $A0-$BF when bank $84 is mapped at MPR5
@ptr:
    sta $7a
    ldy #$00
    lda ($79),y
    cmp #$1e
    bne redir_restore
    iny
    lda ($79),y
    cmp #$02
    bne redir_restore
    iny
    lda ($79),y
    sta r_base
    iny
    lda ($79),y
    sta r_lo
    iny
    lda ($79),y
    sta r_hi
    lda r_base
    cmp #$65
    bcc redir_restore
    cmp #$7b
    bcs redir_restore
    lda r_hi
    cmp #$a0
    bcc redir_restore
    cmp #$c0
    bcs redir_restore
    lda r_base
    sta BASE
    lda r_lo
    sta s_a
    lda r_hi
    sta SAVEX
redir_restore:
    pla
    tam #$20
    pla
    sta $7a
    pla
    sta $79
    plp
    rts

; NEWLINE `0C` (subtitle messages only) wraps the line in one tick instead of typing spaces to 192 px.
; subs_pre: dispatcher index 3 (the pump's byte hook at $7411) now lands here, then the DTE decoder.
; In a subtitle message (BASE = $64) the byte pair `0E nn` is a WAIT: the pump's next sleep ($3535,
; read at $73F0 after this returns) becomes nn frames, and the pointer skips both bytes ($352E = 2,
; carry clear -> $746B -> not CR -> $7441 advance). The next byte puts SPEED back. Any other byte, and
; every byte of a game message, goes to the decoder exactly as before.
subs_pre:
    ldx $7b                 ; LINE1-PHASE-1 (s56): lock every line start at pen 3. CR, auto-wrap and
    bne +                   ; NEWLINE already set 3 (tramp `indent`). A MARKED record's 1E opener is an
    cmp #$1e                ; alias glyph ($750C slot 4), 3 px blank in our font, so it moves pen 0 -> 3
    beq +                   ; itself - skip it (setting 3 first drew line 1 at pen 6: diagnoseme.state
    ldx #$03                ; x=38/35/35). A subtitle or MARKER-LESS record opens with text at the stock
    stx $7b                 ; pen 0 (stz $7B, $7386/$7587) and gets 3 here. Pen 0 occurs only there.
+   ldx BASE
    cpx #$64
    bne @dec                ; a game message: straight to the decoder
    cmp #$0c
    bne @wait
    jsr $7934               ; NEWLINE: exactly helper_adv's auto-wrap (tramp `indent`: pen := 3, the
                            ; phase of every CR line, then $775B scrolls when the box is full). It
                            ; never touches $353B, so no press-A wait is armed.
    lda #$0c                ; then the decoder's literal path: advance 1, nothing drawn ($746B -> $7441)
    bra @dec
@wait:
    cmp #$0e
    bne @dec
    ldy #$01
    lda ($79),y             ; nn (the pump mapped bank $69 at MPR5 before reading the code)
    sta $3535
    lda #$01
    sta s_wait
    lda #$02
    sta $352e
    stz FLAG                ; never inside a DTE pair, but keep the phase clean
    lda #$0e
    clc
    rts
@dec:
    ldx s_wait
    beq +
    stz s_wait
    ldx #SPEED
    stx $3535
+   jmp DECODER

cues:
.include "subs_cues.inc"
