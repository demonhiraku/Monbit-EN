Verbatim split of the old SKILL.md's width/DTE material: VWF rendering, SJIS full-width runtime numbers, DTE holes in menu draw paths, cooked-row pitch.

## Variable-width (VWF) rendering: get these three right

- **A `jsr`+NOPs+`RTS` stub is only valid at a site that ENDS its routine.** A draw-string routine has
  a per-character step in its MIDDLE (`inc $7b` / set up the next advance / advance the text pointer /
  branch back). Replacing that step with `jsr helper` + `RTS` returns out of the routine after ONE
  glyph, and the stock advance+branch bytes sit right after it, unreachable — the screen draws a single
  character and every gate still passes. Write `jsr helper` + `NOP` there and have the helper leave the
  registers the displaced instructions expect (Monbit: `A = 2` for the `lda #$02` it replaced). Judge a
  site by its routine context — disassemble ±16 bytes and ask "must control continue after this?" — not
  by the shape of the bytes being replaced, and note that a patch written for one `jsr`-and-return site
  is easily copied by analogy into a mid-routine one.
- **Before believing a screen defect, list every caller of the routine you patched.** One truncating
  site broke all four callers of the string drawer at once; the two screens nobody measured looked
  healthy, so the break got blamed on the font, a shared buffer, the cursor and the source data across
  several sessions of pixel-shaped theories. Static call-site count is one `rg` over the disassembly.
- **A column/pen table from the original font is in the ORIGINAL unit.** Monbit's `$6DE9` table (indexed
  by `($3522)>>1`) holds cell indices for the stock 12x12 font, i.e. `x = k*12`; a VWF renderer whose
  pen accumulates pixels must scale the table or every record of a cooked stream draws at the first
  record's x (all menu labels on top of each other). Convert the TABLE, not the caller: it is 30 bytes in
  place, and `max*12` still fits a byte when the stock entries are small.
- **A full-width code's ADVANCE is part of its identity — never map it onto an ASCII glyph whose width
  differs.** Monbit's ideographic space `$81 $40` is a 12 px cell; mapping it to ASCII `0x20` gave it
  3 px, and every JP-layout string that pads with wide spaces silently re-laid-out. The shop price line
  is literally `"　　　　10G"` — four wide spaces are the entire right-alignment — so the price drew under
  the item name instead of at the panel edge, and it looked like a coordinate bug for a whole session.
  Fix: give the code a blank cell with the full advance (`$353D = 12`). Before blaming an X/Y argument,
  measure what the leading bytes of the string are and how far the pen moved for each.
- **A JP screen can be stacked and still be "wrong" in your head.** Compare against a native capture
  before redesigning: Monbit's shop list is name-then-price on the NEXT line in both JP and ours, so
  "prices should sit beside the names" was never true. One table/cell fix matched JP exactly.
- **The blit's `$02/$03` bytes are OWNERSHIP masks, and `$02 = $FF >> fineX`, not `$FF << fineX`.**
  The write clears `~mask` from the VRAM tile and ORs `glyph & mask`, so `$02` must name the pixels
  the shifted glyph actually occupies (`fineX..7`). Shipping the inverse erases exactly the
  columns just written and leaves 1-5 px slivers, which looks like a tile/BAT problem for hours.
  **Oracle: the stock routine's own odd-column values** (`$02 = $0F`, `$03 = $FF` for fineX 4).
- **A Python model that re-implements your own asm proves nothing** — it will reproduce the
  inversion and the test still passes. Always assert the helper against the stock values the
  original engine shipped.
- **The BAT is a fixed layout, not a per-game register: base word `$0000`, and the width is often
  `64` columns, not 32.** Verify by reconstructing the screen from VRAM through the live VCE
  palette (`color_table` is `uint16[512]`, PCE colour = `b0-2, r3-5, g6-8`; match on levels, not on
  the RGB the core prints) and scoring candidate (base, width, `BXR/BYR` scroll) combinations: the
  right one gives ~99 % pixel-exact 8x8 blocks, a wrong width gives ~29 %. Consequence: tile `T`
  is drawn at `x = 8*((T - bat_base_tile) - bxr/8)`.
- **The dispatcher's per-range biases are separate bytes — patch every range you will use.** A game
  has one bias per byte-range (`$20-$72`, `$73-$7F`, `$A0-$E6`, each a `lda #bias / sta $fe`), often
  as two copies of the same code shape split by a `cmp #$73 / bcc`. Zeroing only the first leaves
  `s t u v w x y z` adding the old base: `$CD + $73` wraps to `$40`, so a box literally reads
  `manF home@` for `many homes`. Acceptance tests written in UPPERCASE hide it — always test a
  lowercase pangram too.
- **Find the real message terminator before building a corpus.** The scan that looks like the
  renderer's own path (`0x1E` … `0x1B`) can be a *page*: if the byte after a candidate terminator is
  not `0x00` the message continues, and the true record is `0x1E … 0x00` with `0x1B` an inline markup
  byte.  Diagnose by counting the byte after every candidate terminator; on Monbit 881 of 1,821 rows
  continued (74 % more text), and a nested `0x1E` inside a body is a page break, so nested rows must
  be dropped or two records will overwrite each other. Refined rule when recovering lost bodies: a
  body ends at the **first `0x00` that precedes the next `0x1E`**, and a `0x1E` inside a body is a page
  break only when **no `0x00` follows within 3 bytes** — a plain "first `0x00`" search runs over the
  next message and yields overlapping slots (331 of 2,105 candidates on Monbit). A page-wise corpus reinserts cleanly and
  still leaves half the dialogue in Japanese — check the terminator (`0x00`) and the overlap count
  (must be zero) before translating anything.
- Text bands live where the box descriptor says, not where the tiles "look" like they are: the
  pointer in zero page (`$77` on Monbit) points at a descriptor whose first word is the base
  **word address** (= tile `word>>4`) and whose byte 4 is the tile stride between the two 8-row
  halves of a line. A "glyph tiles are somewhere else" diagnosis is usually the panel font bank
  (ASCII+0x80 tiles) being mistaken for dialogue tiles.
- Markup bytes (`0x1E` box start, `0x1A` tag) take a dispatch path that **skips the glyph fetch**,
  so a "publish the advance" stub leaves the previous advance in place; each markup cell then
  costs whatever the last glyph used (usually the 3 px of a space). Deterministic, cosmetic, but
  it is why a line can start a few pixels in.

## Runtime numbers are SJIS full-width, and a 1-byte draw path splits them

`1P` / `2q` where a number belongs is not a broken marker. The engine formats the value to ASCII,
then **widens it to SJIS full-width digits** (`１` = `82 50`) into a 2-byte-per-cell buffer; the
pump draws one byte per glyph (the ASCII-font stride), so you get the `82` byte as a glyph plus the
ASCII letter (`P`) and a 3-digit value shows six glyphs.

- The widen loop is a straight `adc #$4F / sta cell_hi / lda #$82 / sta cell_lo` pattern, reached by
  fall-through from the decimal converter (Monbit: decimal at `$43BE` starting from `#$2F`, widen at
  `$4392`, ASCII in `$2660..`, cells at `$2667/$2668`, max 7 digits). Grep the code blob for `69 4f`
  (`adc #$4F`) and `a9 4f` to find it in another title — one hit each is normal.
- **The draw-side fix must read the SOURCE pair, never `$F9/$F8`.** By the time the advance helper runs,
  the pair has been **re-encoded and swapped** (`$74B6`; measured `$F9=$50, $F8=$82` for a source
  `82 50`, and `76 78` for an `A`). So a test of `$F9 == $82` can never fire, it falls through to the
  splice latch, and the second byte is drawn (`2Q`, `1P`). The pointer still addresses the lead byte at
  that call site, so test the stream: `lda ($79) / cmp #$82 / ldy #1 / lda ($79),y / cmp #$4f /
  cmp #$59 / lda #$02`. **Keep the name-splice latch (`$352D`) as the fallback** — an earlier 27-byte
  body that forced 2 unconditionally fixed the numbers and broke every spliced name.
- Two fix shapes, and the second is safer: patch the widen loop to emit 1 byte per cell with a `0x00`
  terminator (small diff, every consumer inherits it), or translate `82 4F..82 58` -> `30..39` at draw
  time (slots keep their 2-byte layout, nothing that writes them changes).
- Snatcher's shipped patch is the model for the draw-side version: `translation/font.py` in
  `vendor/_ref/snatcher-pce-english` has a `CHAR:` fetch that maps one-byte letters to `82 xx`
  (`adc #$28 / lda #$82`) and everything else as 2 bytes — byte-width conversion inside the fetch.
- The marker handler is usually NOT the bug. Decode it before writing a new one: Monbit's `$75DF`
  matches `81 97` + a 2-byte table entry (`$7668`), and otherwise does `byte3 - $10` -> slot index, i.e.
  `81 97 10/11/12` already select slots 0/1/2. If the handler handles the index, the defect is the
  slot's *content width*, not substitution.

- **A message box can be a PIXEL CANVAS, not text rows.** Monbit's battle box owns 120 private tiles
  (`$74E-$7C5`, VRAM `$74E0-$7C5F`) with a BAT that never changes while a message draws: the text is
  written as pixels INTO those tile patterns. Consequences: BAT crawls and flush logs are blind to an
  overdraw, the only instrument is a VRAM-pattern write breakpoint over that range, and "two strings
  overlapping" shows up as two glyph STYLES in one canvas (kana-shaped 8x8 blobs beside an 8x16 VWF).
  Group the writers of that range by PC before theorising.

## Two classes that cost a session each (measured s45)

- **A box flush length is in WORDS, an index into the staging buffer is in BYTES.** Monbit's `$4250`
  does `dec $09` once per VRAM word and `$6A79` hands it `$33DA`, so `$33DA = 8` means eight CELLS
  (16 bytes of `$311E`). A guard written `X + 8 <= $33DA` compares a byte offset with a word count and
  silently sends every row to the fallback path — it looks exactly like "the hook never fired".
  Convert first: `X/2 + cells <= $33DA`.
- **A glyph drawn as a literal record byte COLLIDES with the resident font page.** `$6C50` maps
  `byte + $80` to a tile index, so stock art drawn as literal bytes `$00-$EF` occupies the same tile
  slots as the font's ASCII codes. Once a patch fills the page with Latin glyphs, the art becomes
  letters (`63 64 65` → tiles `$E3-$E5` → `c d e` where a compass row used to be). When stray letters
  appear where art belongs, read the cell's tile index: if `tile - $80` is printable ASCII it is a slot
  collision, not stale VRAM and not the painter. The fix is data-only: move the art to free tiles and
  repoint those bytes, avoiding the opcode bytes (`$F2 $F4 $F9 $FB $FC $FD $21`) and `$FE/$FF`, which
  cannot appear as literals at all.

## Not every draw path expands the dictionary (DTE holes in menus)
A compressed translation can be **byte-perfect and still invisible**: if one draw path expands the
DTE/MTE codes and another does not, every code byte paints nothing on the second one. On Monbit the
message pump expands them while the cooked-row menu drawer (`$6DCE` / the `$FB` handler) paints the
literal byte, so `Mag` (`4D BB 20 20`, `BB`=`ag`) drew as `M`, `Message` (`4D C5 73 BB 65`) as `Mse`,
and `Flee` as `Fe` — all of which read like a two-cell **clip** and sent two sessions chasing the
column table instead.

Rules:
- **Check the bytes before believing a width theory.** Read the label out of CD-RAM at the drawer's
  text pointer (or find it on disc), expand it with the shipped table, and compare that string to what
  the screenshot shows. A missing digraph and a clipped column are indistinguishable at 256x224.
- **Check the UNIT before the bytes.** A second, separate defect lives in the same place: the pump's
  advance may have a *narrow mode* (1 byte per glyph when the next two bytes are ASCII) while a menu /
  cooked-stream drawer has none and consumes **2 bytes per glyph unconditionally**. Then even correct
  plain text draws every OTHER character (`Mag` -> `Mg`, `Message` -> `Msae`). So plain bytes are
  necessary but not sufficient: if labels drop every second character, the fix is a draw-side narrowing
  that mirrors the pump's rule (narrow only when the next two bytes are both `< 0x80`, keep the 2-byte
  path for `0x81+` so untranslated rows in the same table still render).
- **Decide that stride where the bytes are still READABLE.** A patched helper that runs from a bank the
  trampoline swaps over the string's own window cannot read the string: `lda ($79),y` there hits the
  swapped bank, sees zeros (`< $80`), and returns "narrow" for EVERY string — the title menu's
  pair-encoded `S 82 T 82 ...` then paints its `82` bytes as glyphs (`START` -> `S5T A3R5T`). Monbit's
  fix: compute `stride = (byte0|byte1) & $80 ? 2 : 1` in the **glyph fetch routine**, which the drawer
  calls with `$F9`/`$F8` already loaded (bytes in zero page survive the bank swap), stash it in work RAM,
  and let the advance helper just publish it. Control codes branch out before the fetch, so every fetch
  is followed by exactly one advance call — the stash is always fresh. Assert both directions in the
  dispatcher test (ASCII -> 1, raw SJIS -> 2) rather than only eyeballing a title screen.
- **Short labels should be stored PLAIN.** A literal ASCII byte is correct in *both* paths, and menu
  labels are short enough to fit (`Message` 7 bytes in a 10-byte slot). Compress prose, not labels.
- **Patch such bytes BEFORE the checksum tool** (`edcre`), or the sectors keep stale EDC/ECC.
- **Find the rest of the class statically:** any `00`-terminated run whose bytes contain dictionary
  codes (Monbit: `0xA0-0xF7`) and that is drawn on a menu rather than in a box is a candidate. No
  emulator needed.
- A row that looks short can also be a **tile graphic** (Monbit's `道具` menu row is 5 tile indices) —
  no text writer can fix that; it belongs to the graphics pass.

## The resident page is a fixed budget: measure it, and never trust vision on it

The page is 256 cells, `tile = literal byte + $80`, so **every** art cell a translation wants comes
out of the same 256 slots the stock kana live in. Before writing any packed art:

- **One codec, or you will invent the layout wrong.** A cell is 16 words: rows 0-7 are bytes
  `2y, 2y+1` (planes 0/1) and the second 16 bytes are planes 2/3 for the same rows. A "4 bytes per
  row" encoder (row-major) passes its own byte-round-trip gate and draws garbage. Import the shared
  codec (`build/tr/page_font.py` on Monbit) instead of re-deriving it.
- **A writer's `--gate` that decodes with the same encoder proves nothing.** Decode the built image
  independently and compare PIXELS to the render; also print the plan as ASCII art so a human reads
  `Yourland` directly. That is the only cheap oracle for 5-px fonts.
- **`vision_analyze` fabricates text on these fonts** — three separate calls returned confident,
  completely invented sentences ("HAPPY NEW YEAR 2025", "The World Ends With You") from pixel art of
  menu labels. Never cite vision for glyph legibility; cite the ASCII dump.
- **Ink index is copied from the stock cell you replace**, not guessed: the same page draws through
  several palettes (menu F, gold box D), and only the stock index is known good in all of them.
- **Blank in the JP page does not mean free** — our own build may have already repainted it (moved
  compass art), and `$21` is the composer's pen cell while `$F2 $F4 $F9 $FB $FC $FD $FE $FF` are
  opcodes. Compute the pool from `untouched by the build AND not drawn`.
- **Measure what draws the page, not what looks unused.** Parse the `FE 21` composer rows out of the
  image (field menu, item menu, shop, save list) and treat all of `$20-$7E` as live because item
  names reach the page as ASCII. Monbit: 62 art cells wanted (place names 30 + menu labels 32) versus
  **27** that nothing draws. The gap is the finding, so report it before building art.
- **Pay the budget down in the right order:** translate the short UI words to 3-letter bold ASCII
  first (`つかう` -> `Use`, `すてる` -> `Drop`) — 3 cells hold exactly 3 bold letters, needs no new
  tiles, and frees every kana code it used. Then spend those codes on the multi-letter labels and
  place names that cannot be ASCII.

## Cooked-row column pitch: measure it before "widening" anything

A menu row drawn from a cooked opcode stream is **self-describing**: each record carries its own
advance, so the pitch is arithmetic, not a guess. Monbit's `$FB` handler (`$6DA3`, drawing via
`$76FE`) reads `21 FB <ptr lo> <ptr hi> <arg>` and does `X = TABLE[$3522>>1]`, then `$3522 += 3*arg`;
each `$21` position marker adds 3. With the table in **pixels** (12 px cells scaled) that means `arg`
is the JP cell count + 1, a record owns `12*arg` px, and the next column starts `12*(arg+1)` px later.
Measured live (breakpoint on the `jsr $76FE` INSIDE the handler, not on the dispatch): columns
12 / 60 / 108 px for `$3522` 3 / 15 / 27.

Rules:
- **Judge overflow against `12*(arg+1)`, not `12*(arg-1)`.** The strict test flags labels that merely
  use the gap and sends you hunting a layout defect that is not there.
- **Validate `arg` against the PRISTINE track.** Once slots are patched, `arg == glyphs(our text)+1`
  rejects every real stream, so a stream scanner silently finds nothing.
- **The final record's `arg` is stale** (nothing follows it) — exempt it or you reject real streams.
- **Pointer→file base is per bank; auto-fit it,** don't hard-code: candidates are
  `run_start - ptr` for NUL-terminated runs of exactly `arg-1` glyphs, built by walking backwards from
  each `0x00` (a leftmost regex over-merges and loses the true run start).
- **"Free space in the same bank" is not free space:** the file→CD-RAM relation holds within one
  sector's user area, and one 8 KB MPR page is four sectors. If the word does not fit its slot,
  **repack two adjacent slots** (equal bytes in and out) and repoint every record copy — a stream often
  exists as several byte-identical copies.
- **`>= $80` draws blank, `< $80` draws junk Latin.** Byte-compare the offending record against the
  pristine track: identical means "untranslated / filler", not "our writer corrupted it".
