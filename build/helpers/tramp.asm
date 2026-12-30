; Disc-only renderer entry bootstrap — lives in the 38 bytes the card build already replaces at $7915
; (the original VWF shift routine). Page 1 ($6000-$7FFF, MPR3) is mapped at every one of the five
; patched call sites, and these bytes are ours, so this is the only RAM-safe home for the bootstrap.
;
; Why not work RAM: the five 28-byte trampolines used to sit at $39CA, but that arena ($2620-$3BFF) is
; live game RAM — the game's init (`tai $4091,$2620,$15E0` at $4035) zero-fills it and it stores real
; variables at $39C4/$39C9/$39CA/$39CB (`sta $39CA` at $5CD2, `lda/ora $39CB` at $5F02/$8CC9/$8D59).
; No 96-byte window of work RAM is even zero across 43 live dumps, so there is no home there.
;
; Design (nothing is passed on the stack except the return address the JSR already made):
;   site  $7915  jsr boot / rts   <- every patched call site does this
;   boot  $7919  stash the game's MPR6 and the caller's A into the two immediates below, map bank $68,
;                jmp the dispatcher
;   ret2  $792A  restore MPR6, keep the routine's result A and flags, rts to the site's caller
;
; NOTHING about the string's bytes is read here: this block runs before `tam`, but it has no spare
; bytes, and advance2's 1-vs-2-byte stride is decided INSIDE the glyph routine from $F9/$F8 (the two
; bytes the drawer just read) and stashed at $3A8E. See disc_glyph.asm and helper_adv.asm.
;
; Both values are stashed by self-modifying stores (the same idiom yunatools uses for save/restore):
; it costs 3 bytes per value and no stack arithmetic, which is what makes this fit in 38 bytes.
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

DISPATCH = $CD00
PRE = $DAC1                 ; name4x7's 9-byte X/Y save stub in bank $68 (s45)
DISP_IMM = $CD17            ; the dispatcher's "lda #callerA" operand

.org $7915
site:
    jsr boot                ; $7915
    rts                     ; $7918  (after boot returns here)
boot:                       ; $7919
    pha                     ; [callerA]
    tma #$40                ; A = MPR6
    sta $792D               ; stash it in ret2's immediate
    lda #$68                ; bank $68 = SysCardRAM
    tam #$40
    pla                     ; A = callerA
    sta DISP_IMM            ; hand it to the dispatcher (it runs from bank $68)
    jmp PRE                     ; PRE saves X/Y for NAME, then jmps DISPATCH

ret2:                       ; $792A
    pha                     ; [result A]
    php                     ; [flags]
    lda #$00                ; $792D <- patched by boot with the game's MPR6
    tam #$40                ; restore the game's mapping
    plp                     ; routine's flags (carry etc.)
    pla                     ; routine's result A
    rts                     ; back to the site's caller

base:                       ; $7933 — the pump's text-bank base (s56 voice subtitles). Never executed.
    .db $80                 ; the pump reads `lda $7933` (was `lda $FFF5` = $80): MPR5 = base + 5 = $85.
                            ; subs_msg (bank $68) sets $64 for a subtitle message (-> bank $69), $80 for
                            ; every game message.

indent:                     ; $7934 — continuation lines start at the box origin, not at x=0
    lda #$03                ; line 1's phase too: a marked record's 1E opener is a 3-px blank alias glyph that
                            ; moves the stock pen 0 -> 3; subs.asm subs_pre sets 3 for any other message (s56)
    sta $7b
    jmp $775b
