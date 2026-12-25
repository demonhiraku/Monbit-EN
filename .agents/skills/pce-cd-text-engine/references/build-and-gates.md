Verbatim split of the old SKILL.md's build material: the English recipe, free space in bytes, the 0x1E page break, and gates that lie.

## Practical recipe for English

- Keep the 12 px advance (16 chars/line). A "just change the advance" patch fragments glyphs: the
  4-tile write and its mask assume 16 px cells, so a real 8 px mode needs the mask/tiling reworked.
- **Assume there is no free space in the game.** Measure before designing: the mapped window
  (CPU `$4000-$BFFF`, i.e. CDRAM `0x0000-$7FFF` on a Super CD) usually holds the whole engine with
  no fill runs, and CDRAM offsets outside that window are never addressable. Runs of `0x00`/`0xFF`
  are frequently live data (a "15-byte hole" turned out to be a table read with `lda abs,x`) or
  runtime scratch the game rewrites.
- **The text pump swaps an MPR bank while drawing** (`pla` / `tam #$20` in Monbit = MPR5). Code
  parked in the bank that is being swapped out is unreachable exactly when you need it. Check the
  pump's `TAM/TMA` before placing a stub.
- Preferred solution when space is tight: **put the font in a patched System Card** (dshadoff's
  `SYSCARD_Translatefont` IPS gives `$FF=2/3` for 8x16/8x12 ASCII) and change only immediates in
  the game. Shipping a patched BIOS is established practice (the Might & Magic PCE-CD patch does).
- Cheapest game-side trick that keeps text 1 byte/char: the dispatcher usually computes
  `code + bias` into one zero-page byte and a constant into the other. Set the bias to `$00` and
  swap which byte receives each value so the *ASCII code itself* lands in the byte `EX_GETFNT`
  reads (`$F9`). Then the script is literal ASCII - no encoding layer at all.
- A patched System Card's 8x12 glyph starts at `[$FA]+0`, the stock 12x12 font at `[$FA]+2`; if you
  change the font size you must also move the buffer pointer the game passes, or every glyph
  shifts one row.
- Intercepting the fetch call (`jsr $e060` → your routine) also works, but call it with `jsr`:
  `EX_GETFNT` ends in `RTS`, so a `jmp` into it returns to whatever was on the stack and crashes.
  NOP-fill is `0xEA`; `0x00` is `BRK`.
- Once every glyph goes through an ASCII font, **untranslated text becomes garbage** (hiragana
  codes print as ASCII, katakana is rejected and blanks). Translation must be 100% before shipping.

## Free space is measured in bytes, not kilobytes

Before designing a hook, prove the run exists: a usable free run must be `$FF` (or unused) in the
image **and** in every captured state (a state's CDRAM shows what the game actually uses at run time).
On Monbit the entire budget was **11 bytes** (`$8FF5..$8FFF`) — enough for one `stx/cpy/bcc/ldy/sty/rts`
clamp, not for a 6-byte thunk plus a jump table. Grepping the image alone overstates the space; grep
`build/mem_render/CDRAM_*.bin` from a few states too, and pick a site on the *choke point* of the
computation you are bounding rather than a handler that fires on every line.

## The 0x1E page break may already reset state - check before patching it

If a box overflows on a page break, do not assume the handler is the bug. On Monbit the handler at
`$7506` is the *glyph table* for codes `$1A-$1F` (a `stz` there collapses the box onto row 0), and the
page break already reloads the line counter `$7C` from a stored row. The unclamped writer was
`$76FE stx $7b / sty $7c`. Trace who *writes* the counter and who clamps it before choosing a site.

## Fit/build gates that lie — four rules learned the hard way (Monbit session 10)

- **Two encoders means two patches.** A fitter that writes a hex/byte stream and a writer that re-encodes
  must agree byte-for-byte; patching `reinsert.enc_body` alone changed NOTHING because the image bytes come
  from `dte_compress.enc_body` (the same 5 rows failed twice). After any encoder change, assert
  `A.enc_body(t) == B.enc_body(t)` on every offender row and on a synthetic case (`A\n{1E}\n{1A}\nB`).
- **Markup must cost 0 px everywhere, not just 0 bytes.** `line_width` charged `{1A}`/`{1B}` as four
  glyphs while the encoder drops them: a credits line measured 471 px instead of 123 and was rejected as
  "too wide" for a year-shaped reason. Invariant to assert: `line_width(x) == line_width(x without
  markup)`.
- **A shrinking fitter deletes prose unless you forbid it.** Shrink rules that run out lead to a
  force-trim path, which produced "Hey, you! If you buy ticket...Sometimes I'm not ." — a dropped article
  and a truncated word, with every byte gate green (measured: 345 rows touched, 323 lost words). Emit the
  damage list (`was` vs `now` per row) on every run and make text loss a FAILURE; the fix for an
  unshrinkable row is a shorter English written by hand or a lane, never a machine trim.
- **The row KIND comes from the image, so re-derive it there — a draft's shape can be the wrong kind.**
  A marker-less work list hands you `\n{1E}\n` page tokens and `[1B]` terminators; on a `0x1E` record both
  are defects (`0x1B` is a control byte; the leading token splits off an EMPTY first page that the page
  gate rejects). Normalise after the merge, not per draft file: with 133 draft files and first-wins
  merging, the offending rows arrive from wherever.
- **A pending/allowlist file keyed by BYTES covers every copy.** Pruning 22 keys unlisted 450 UI entries,
  because each key matched ~20 byte-identical occurrences. Prune a key only when its bytes are absent
  from the built image at every offset; and when one answer must land at N copies, generate N rows
  (`ui_expand`/`markerless_expand`), never one.
