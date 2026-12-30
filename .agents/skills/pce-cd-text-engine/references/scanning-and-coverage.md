Verbatim split of the old SKILL.md's scanning material: coverage/scanning pitfalls, the marker-less `0x1E`-less row kind, and bulk-translating that class.

## Coverage and scanning pitfalls

- **Widening the DTE code range breaks every gate that hard-codes the old bound.** Each gate carries its
  own copy of "$A0-$F7 = 88 codes" / "table is 176 B", and it fails looking like a *content* regression.
  When the range went to 96 codes ($A0-$FF) in one session, four checks broke at once:
  `untranslated_scan.japanese_residue()` reported every $F8-$FF code as **Japanese residue** and failed the
  3d gate on 6 blocks that were already translated (their bytes were literally `48 65 79` = "Hey");
  `dte_gate.py` and `fix_line_starts.py` used `< 0xF8` for the line-start check; `disc_only.py` required
  `len(table) == 176`; and the bank-$68 table at `$C660` ran into the decoder at `$C710` once it grew to
  192 B (moved to `$DE00`, the free top of the bank). Before believing a failure, grep the tree:
  `grep -rn "0xF7\|0xF8\|176\|88 codes" build/*.py build/tr/*.py`, and derive the bound from the table:
  `code_hi = 0xA0 + len(table)//2 - 1`.

- **Never run a residue check on a record whose offset is inside a span you rewrote.** A gate that
  enumerates JP record offsets and then reads the *built* image at those same offsets is wrong the
  moment English is shorter than the Japanese: the old boundary lands anywhere in the new block — often
  mid name-marker, where stripping the assumed leading `0x1E` leaves a bare SJIS trail byte that reads
  as "leftover Japanese". Test coverage first (`any(s <= o+1 and o+1+n <= e for s,e in written_spans)`)
  and skip the residue test when covered; a covered row is already proven by the round-trip gate.

- **An SJIS trail byte is not a text byte.** Before claiming a byte value is free for a new code, walk the
  body the way the pump does: a lead of $81-$9F consumes the next byte via `lda ($79),y` and the decoder
  never sees it. A naive scan of $F8-$FF found 1,693 "hits" — all trail bytes inside kanji pairs; the
  decode walk found 0.

- **An English that is only markup encodes to ZERO bytes and opens a BLANK box.** `{1A}`/`{1B}`/`{0D}`
  cost nothing, so every size gate passes (`0 <= slot`), the writer pads the slot and the game sits in a
  box with no text — the exact shape of a softlock report. It happens for real: a model asked to
  "keep the markers" echoed `{1A}{1A}` for two UI texts and 31 records shipped empty (the fitter's hex
  column was literally `[]`). Three defences, all cheap: reject answers with <3 visible alphanumerics
  after stripping tags (in the translation lane), replace any row that still encodes to nothing with a
  VISIBLE placeholder (`(NO TEXT)`) plus a tracker TSV, and assert "no row encodes to an empty body" in
  the build gate. Also print the BAD count in gate messages — a check that reports the *good* count
  followed by "bad" reads like a mass failure and cost a rebuild cycle.
- **Discovery keys are where recall dies: never key a scanner on a terminator PAIR.** A walk that finds a body by searching the literal bytes `1B 00` silently skips every body that ends at a bare `00` (no `1B` at all) or whose `1B` is followed by `0D` (a page break) — measured on Monbit: 2,695 `1B`+`0D` against 9,773 `1B`+`00`, and 338 distinct bodies / 867 copies in no ledger while the gate printed `0 unlisted`. Enumerate the run BETWEEN two `00` terminators, treat `1B` as optional, and keep the old walk as a separate PASS so the diff against the previous ledger is auditable (zero lost rows is the regression test). Precision then comes from a strong token (the pump's inline tag `0x1A` or the name marker `81 97`) plus a kana floor — a looser `0D`/`1A`/`1B` token test admitted 200+ tile rows at once.
- **Three more shapes hide from a terminator-pair walk, all worth checking explicitly:** a body that starts at a sector's FIRST user byte (the backward `rfind(0x00)` lands in the 16-byte sector header and the derived start is outside the user area); a body longer than the walk's length cap (a 200-byte cap left a real 351-byte speech with an EMPTY slot field, so it was listed but unwritable); and a page-led run inside a block whose first run is unbookable (a runs-2..N pass cannot reach it).
- **A packed block's `0D`/`1A` separator is not part of the slot, and booking it twice is a real defect.** One pass booked `0x2A208B` with a leading `1A`; the runs-2..N pass booked the same text at `0x2A208C`. Both are writable, and the translated row was the `1A`-led one — so the fix is to refuse the duplicate (a run whose body is already booked 1-3 bytes earlier), never to move the existing row: shifting a translated row moves its English by a byte.
- **A table-level precision gate that counts short entries as DIRTY deletes real name tables.** Monbit's `plausible_text` rejected 2-3 glyph kana (`ツノ`, `ツメ`, `パンチ`) so a monster-name table scored 4/7 clean and was thrown away with its four real labels. Count short-kana runs OUT of the denominator, require ≥ 2 clean entries plus min-run entries, and the name tables come back (30 tables, ~400 entries) while an all-fragments script table still fails.
- **A scanner's RECALL usually dies in its precision filter, not in its span walk.** Before believing
  "the walk steps over this record", dump what the walk actually returns for that offset. On Monbit the
  span was right for a year: a two-line NPC box with one `0x0D` and no trailing `1B` was dropped by the
  acceptance test (`body[-1] == 0x1B or (breaks >= 2 and kana >= 10)`), and the fix was a measured branch
  per shape — `>= 1` break **and** the body starts right after a `0x00` terminator (records are packed),
  plus single-line packed bodies. Requiring the packed position is what keeps ECC/graphics out: the
  one-break bodies that do NOT start after a terminator are data that decodes as kana and repeats a
  fixed shape across banks. Measured: 5,162 -> 5,817 records, none of the old set lost, 0 overlaps.
- **Markup is ONE byte; the byte after it is ordinary text.** A note that says `0x1A`/`0x1B` "charge
  their parameter byte" is wrong for this class of engine and silently corrupts decoding: 1,175 Monbit
  corpus rows end with a bare `0x1A` immediately before the terminator, and `1A 92 B7` is a tag plus the
  kanji 長 — charge it and every record loses a character and shifts. The renderer doc says the same
  thing from the other side ("the parameter byte is drawn as an ordinary character"). Verify by
  decoding: if charging makes clean Japanese read as kana nonsense, the model is wrong, not the data.
- **"No Japanese left" cannot be a byte test, and the proof is not a decode.** Kana codes and ASCII
  share `$21-$72`, so `M NGEa Ir?` *is* `村の外は…` — one body's bytes cannot answer "is this Japanese".
  Gate on what is decidable instead: (1) the record is spanned by a corpus row (never translated if
  not), (2) the body in the build differs from pristine (never touched if identical), (3) a rewritten
  body holds no SJIS lead / `$80-$9F` / JP-only glyph code, with the compression codes (`$A0-$F7`)
  expanded through the shipped table first. Mask bytes past a sector's 2,048-byte user area as EDC/ECC
  (the EDC tool rewrites them, so every sector-crossing record shows phantom changes), keep known
  failures in an allowlist with a reason, and exit 1 only for unlisted records so the build cannot
  regress while the list is worked down. Prove it discriminates: feed it the pristine image (it must
  flag every record) and a planted JP body (it must name that offset).
- **A marker-less "body" can be a SCRIPT, and the engine may point INTO it.** The `1E`-less class is
  not always a clean string: on Monbit a chest message is `E0 xx` VM opcodes followed by the printable
  string, and the drawer resolves its pointer from a work-RAM table (`$2834/$2864`) to **14 bytes past
  the block start**. Writing English over the whole block destroys the opcodes and leaves the engine's
  pointer in `0x20` padding → the box paints blank AND the script never completes, which reads exactly
  like a crash but is a wait: at the stall the CPU was alive in the BIOS `CMP $2241 / BEQ` vsync loop.
  Guard it by refusing to write any marker-less body whose first byte is an opcode byte; if one must be
  translated, write into the string part only. Same rule catches save/load-screen strings that were
  never seen drawn.
- **`$E000-$FFFF` on a CD system is the System Card ROM, not "unmapped memory".** `MPR7 = $00` is its
  bank 0, so a PC of `$E8xx`/`$E3xx` is a BIOS routine, not a runaway: `$E3C1` is wait-for-VSYNC and the
  `$E8xx` block is the EX_SETVEC interrupt trampolines (`BSR` + `JMP ($220x)` through user vectors in
  work RAM). Verify by comparing live `$E840..` bytes against the card ROM file — that alone overturns
  a "bank 0 unmapped, execution ran off" diagnosis.
- A corpus built from one table is not the game. Before claiming "all dialogue translated", scan the
  image for every `0x1E<body>0x00` that decodes and diff it against the corpus: on Monbit that found
  3,148 bodies against a 1,416-row corpus, and live shop savestates held only untranslated text. A
  checker that validates the corpus against itself (`coverage_check`) is circular.
- **A body is writable in exactly two shapes: `body 0x00` (whole run) or `body 0D 1E` (one page of a
  longer message, separator untouched).** Derive slots with THAT test, not with "first `0x00` in the
  sector". The two differ wherever a message's terminator lies in the next sector: the page itself is
  perfectly writable, bounded by the next record's `0x1E`, but a slot derivation that demands an
  `0x00` returns nothing and the whole message is silently dropped. On Monbit that was 59 of the 63
  remaining untranslated units — the coverage gap looked like a translation problem and was a slot
  model problem. Check a slot-derivation change by auditing the existing row set before/after and
  diffing the report: it must be byte-identical.
- **A merged multi-page row (one row for `1E p1 0D 1E p2 … 00`) is only valid while its whole span
  stays inside one sector's user area.** If it does not, write the pages separately. Otherwise the
  merged unit swallows its later pages and the slot derivation narrows it back to page 1: the text
  is written for the wrong length and the rest of the message vanishes with no error (9 records).
- **Freeze the DTE dictionary as a shipped artifact and pass it to the fitter.** Rebuilding it from
  whatever the corpus holds reshuffles which pairs win, which silently un-fits rows that were already
  accepted when the corpus grows (measured: +70 rows un-fitted 74 existing rows, shrunk 180 -> 250,
  with nothing visible in any diff). If the table was never tracked, recover it from a release: walk
  the fitted plaintext and the compressed bytes in lockstep, and every code byte names its 2-byte
  pair; verify by re-encoding. On Monbit 88/88 codes came back with no contradictions, and the card
  and table hashes returned to their released values — that return is the proof.
- **A budget check must measure the encoded body, not `len(text)`.** Zero-cost tokens (`{1A}`, `{1B}`,
  a page-break token the encoder drops) are echoed back by a translation model, and counting their
  characters makes every row read as over budget: 60 of 61 rows were rejected and the retry loop
  shredded them. Measure `enc_body(text)`, compressed, against the slot, and give the retry the exact
  shortfall ("cut 6") — a retry prompt that only says "tighter" converges to nothing.
- **Two encoders disagreeing is not a gate failure.** When one encoder is deliberately constrained
  (line-start-safe) and the other is greedy, byte equality between them is guaranteed to fail on
  exactly the rows the constraint applies to (3,876 of 4,021 here) and it proves nothing about
  correctness. The invariant is `decode(encode(x)) == x`.
- **`python … | tail -N || exit 1` tests `tail`, not `python`.** Any build script that pipes a step
  through `tail` needs `set -o pipefail`; without it a fitter exiting 2 leaves the PREVIOUS run's fit
  on disk and the rest of the build happily rebuilds from it. That is how a shredded body
  ("lost my clothes. found them...") survived a release with every gate green — the gates were
  checking the new image against the stale fit that produced it.

- **A bound no code enforces is often a data-driven operand, not a missing routine.** Monbit's 4-cell
  name-field clamp had zero `cmp`/`inc`/`dec` anywhere near `$389A` in CPU code, and no write hit at
  all once the cursor reached 3 — the screen is a **bytecode VM** and the limit was one byte of a
  program record: `push var / C3 / ed / b3 06 / inc var`, where the C-op family pushes its low nibble
  as a constant, so `C3` literally means "push 3". Two moves crack this class: write-breakpoint the
  variable to prove the writer (and prove it stops being called), then dump the interpreter and
  classify opcodes by dispatch range (PCE example: `00-9F` misc, `A0-AF` call, `B1` goto, `B3`/`B4`
  branch-if-nonzero/zero, `C0-CF` push constant, `D0-DB` variable ops, `E0-EF` compares that push
  1/0). A `b3 06` next to a variable op is a *branch distance*, not a width — reading it as the width
  costs a wrong turn.
- **A pen/column table's stride IS the cell pitch — change both or the cursor overshoots.** Monbit's
  field cursor read a 4-entry table of `$506C + $10*i` (a 16 px step) while the cells were still at
  the old 16 px pitch; when the cells moved to 8 px the letters packed correctly but the marker sat a
  full cell past the last one. Any table whose index is `cursor*2` (lo/hi halves read with
  `asl a / tay`) must stay interleaved when it grows. And check whether the routine writes a SHARED
  RAM pair before measuring it: `$3894/$3896` is written by both the grid cursor and the field
  cursor, so reading it after a D-pad move reports the grid's value, not the field's.
- **A cursor drawer that erases by DRAWING a blank string only clears the slot it is told to.**
  Monbit's `$76D8` is called twice per selection change: `A=0` + `X = sel^1` draws `$76F2` (`$81 $40`,
  blank) at the OTHER option, `A=1` + `X = sel` draws `$76F6` (`$81 AC`, the ▶) at the selected one — so
  `A` picks erase-vs-arrow and `X` is an option index into a per-option pen table. Consequence: change a
  pen in a RUNNING session to try it and the old arrow is never erased, so the screen shows TWO cursors
  and it reads as a renderer bug. Change pens in the image, reload, then look.
- **A pen on fineX 6 can lose half a glyph.** A 6 px arrow at pen 78 (fineX 6) rendered complete on some
  frames and as its 3 px left edge on others; pens on multiples of 8 (fineX 0) and the engine's own
  odd-column case (fineX 4, `$02=$0F`/`$03=$FF`) were complete in every capture. When a tiny sprite
  glyph looks clipped, move the pen to fineX 0/4 before blaming the glyph data.
- **A row with no room for its cursor is a LAYOUT bug, not a table bug.** Match the JP row's pixel extent
  first: `YES   NO` with 3 px ASCII spaces spanned 92–139 against JP's 92–176, so no pen value could put
  the NO cursor beside its word without inking the S of YES. Restoring the wide `$81 $40` spaces (same
  2-byte cost as an ASCII pair in a 2-byte-per-glyph row) fixed the spacing and the cursor at once.
- **A patcher that runs on every build owns its sites — edit the constant, not the image.** A hand-edited
  table in the built image is silently replaced by the next `assemble.sh`, which reads as "the drawer
  ignores the table" and costs a session.
- Validate every scan candidate against the image before inserting: `slot_end(img, off)` must be
  non-None, the body must end with the markup byte or be multi-line, and `[off, off+1+n)` must
  overlap neither a corpus row nor another candidate. Two overlapping writes corrupt each other and
  surface as "body does not decode back to the fitted text" — 331 of 2,105 candidates were overlaps.
- Batch translation lanes echo the source's runtime markers (`{1A}`, `{1B}`). Strip them before the
  budget check or every row reads as over budget.
- **A multi-page message is `1E <page1> 0D 1E <page2> 0D 1E ... 00`.** Whether an inner `0x1E` is a
  *separate record* (the game addresses that page on its own) or a *page break inside one merged
  record* is decided by the **record set**, not the bytes — both look like `… 0D 1E …`. The rule:
  a record ends at its `0x00` UNLESS the next record's `0x1E` starts inside that span, in which case
  it is page-bounded and its body ends at the `0x0D` just before that `0x1E`. Taking every record's
  slot from its first `0x00` makes page 1 span the following pages and overlap the rows that cover
  them (Monbit: 242 dropped candidates were exactly this). When writing a page-bounded record, keep
  the trailing `0x0D 0x1E` separator intact — it is the next record's lead-in, not padding.
- **"This body is in RAM" does not prove the game addresses it separately** — every substring of a
  live run is in RAM. To tell whether the game jumps to a page on its own you need the pointer/
  dispatch, not content matching.
- **A TSV that shows `@[10]` / `@M` is usually displaying a raw 2-byte name marker (`0x40 <index>`),
  not literal damage.** On Monbit 215 rows carried `@[10]`-style text in the English column while the
  image bytes were `40 10` — the marker survived correctly. Diff the *image bytes* at the offset
  before diagnosing "marker replaced by a literal"; a TSV column is a rendering, not the data.
- **A body CAN cross a sector — the EDC rule limits where you may WRITE, not where a message ends.**
  On a raw MODE1 track (2352 B = 16 header + 2048 data + 288 EDC/ECC) the loader hands the game user data
  **contiguously**, so a message, a tile map or a table can continue into the next sector's data. Measured:
  a 30x64 B BG map at ud `0xB57220` crosses the boundary at `0xB57800` and all 30 rows match the live JP
  BAT. Treating the sector edge as a message boundary invents terminator records AND leaves real text
  unclaimed: on Monbit 56 records end at the edge, **55 continue in the next sector**, 30 of those
  continuations are booked as separate rows (the message is translated in halves) and 25 have no claim at
  all — **229 B of Japanese ship mid-message** and no gate sees them, because a `covered` record skips the
  residue test. Bytes past the data area ARE EDC/ECC, and English written there is destroyed when the
  checksum is recomputed (measured earlier: 9 garbage tails, 31-48 verify errors, 3 failed gates, every
  one looking like a decoder bug). So the fix is two-sided: walk the **de-framed** stream in the scanner,
  and teach the writer to split one message across the 304-byte gap (and the declared-span gate to know
  the split). Clamping the terminator search at offset 2064 is correct only for a writer that cannot split
  yet — say so in the docstring and count the tails as Japanese until it can.

  **Once the walk is linear, GATE the consequence (measured 2026-12-07).** A linear walk fixes the slot,
  but nothing then checks what shipped: the continuation of a crossing body is not a record of its own and
  a `covered` record skips the residue test, so a dropped row leaves the tail Japanese with every gate
  green. Add a gate that compares PRISTINE against the SHIPPED image per crossing record: charge (1) a
  crossing record whose shipped span is still byte-identical, and (2) a slot that ends exactly ON a wall
  and whose next linear byte is neither `0x00` nor `0x1E` (cut by the frame, not by its terminator).
  Monbit: 104 of 5,901 records cross, exactly 1 ends on a wall (legitimately, next byte `0x00`), 0 charged;
  floors (5,000 records / 100 crossing) stop a broken walk passing by finding nothing, and the selftest is
  a whole-image poison (pristine-as-shipped must charge all 104).

  **Do not test "is this kana" on the shipped image.** Shipped bodies are DTE, and the JP table maps
  `$A0-$FF` to katakana, so a byte-range heuristic reports hundreds of English records as Japanese
  (570 on Monbit). Decode with the game's table on the PRISTINE side and compare spans.
- **A record's length is a function of the ROW SET, not of the bytes.** Page-bounded records are only
  page-bounded while a row exists at the next page's marker: drop one page and its predecessor's span
  grows to the whole run, and the next one grows too. Any filter that removes rows must re-derive the
  survivors against the surviving set until stable, or the fitter and the writer disagree about the
  slot and the English lands against a budget it was never fitted to.
- **A decoder that rejects unknown bytes hides whole bodies.** Runtime-variable bytes (`0x10-0x19`,
  `0x1F` — names, prices, counts the game substitutes) are not kana and not markup; a scan that drops
  a record containing one silently loses every shop line, price and level message. Decode them as
  `·XX·` and the record count on Monbit went 4,402 → 5,162 with 783 (not 298) untranslated.
- **Translate the marker, not the name.** `＠·10·` in a brief comes back as a name ("M") or as glued
  digits ("151010 gold" for `·15·`+`·10·`), which silently breaks the substitution. Feed the model
  `@[10]`, forbid translating or merging markers, and map `[10]` back to raw `0x10` on encode.

- **A green byte-fit/decode-back gate cannot see a wrong answer.** It proves the built body decodes to
  the fitted English and fits the slot — not that the English matches this body's Japanese. One row
  (`0x610BFF`, a 121-byte slot) held "Dragon egg is in shrine." against a five-line villager speech
  and passed every check. Add a semantic spot check: flag rows where the English is far shorter than
  the slot's capacity or unrelated to the Japanese, and read those rows by hand.

## A second row kind: marker-less bodies (no `0x1E`)

Not every string goes through the `1E … 00` record. Some code paths hand the pump a **bare pointer**
and it draws from the first byte: a `0x00`-terminated string with **no `0x1E` anywhere**. A corpus built
on `0x1E` records cannot see them, and under an ASCII font every one of them draws as junk — that is a
gap in the ROW MODEL, not in the translation.

- **Marker-less messages are DUPLICATED per scene bank — translate every copy.** The same body sits in
  every bank that can print it: one 9-byte message (`ＭＰがたりない`) occurred **76 times** in the
  image, and a 15-message set had **92** occurrences. Writing one offset leaves every other scene
  drawing junk while all gates stay green (16/16, 0 stray bytes) — the gate checks the offsets you
  wrote, not the copies you did not. Procedure: translate the unique body once, `find` every
  occurrence in the pristine track, keep those inside one sector's user area and preceded by `0x00`
  and followed by `0x00`/`1B 00`, then emit one row per copy.
- **A runtime offset found by searching a bank for the string's bytes can name the WRONG copy.**
  `pris.find(body)` returns the first match, which may be a different duplicate than the one the
  scene loaded. Attribute by searching several windows and preferring the one whose surrounding bytes
  match the bank, or (safer) translate every structurally-writable copy and re-verify that none of
  them is still original.

- **Make the kind derive from the image, not from a TSV column.** `src_bytes` is already a measurement
  of the disc; a parallel "kind" field can disagree with it. Branch inside `slot_spec`
  (`data[off] != 0x1E` -> body starts AT `off`, ends at the first `0x00` inside the same sector's user
  area), and add ONE `body_start(img, off)` helper that the writer, verifier and gate all call —
  otherwise half the pipeline keeps the old `off+1` assumption.
- **`0x1B` is the marker-less terminator: keep it.** "Strip `0x1B` from English" is a rule about
  *marked* records, where the `0x1E` supplies the structure. Drop it from a marker-less body and the
  message never completes — the box stays up, the pump never returns, and input is dead. Make the
  forbidden-byte set per row kind (`0x00` only, for marker-less) in every gate that checks it. `0x1B`
  costs 1 body byte; budget for it.
- **A page must not exceed the fitter's `PAGE_LINES`.** A page longer than that gets re-chunked and a
  `0x1E` box break is inserted mid-message, then the shrinker truncates the tail. Cut the prose to the
  limit instead of raising the constant (raising it re-fits every other row).
- **Gate it as byte-neutral before translating anything**: with the new code and NO new rows, rebuild
  and compare to the shipped artifact hash. If the hash moves, the row model changed a budget it had
  no business touching. Keep a `dump`/`check` pair that re-derives every row from the image and diffs.
- **Byte shape cannot enumerate this class.** With ~85 % of byte values decoding as kana, a scan finds
  tens of thousands of well-formed "messages" against a few thousand real records. The authority is the
  scene's **pointer table in the assembled bank** (`bank+0x1000`), read from the emulator while the
  scene is loaded, then located in the pristine image with `bytes.find()`.
- **Only write marker-less text you have SEEN drawn.** A string can sit in a tidy `0x00`-terminated
  table, pass every gate and still be part of a bytecode stream the VM executes — writing ASCII there
  breaks a screen with no gate catching it. One proven instance beats thirty plausible ones.
- **Before reversing a script VM for "head" lengths, test whether the text start is SELF-MARKING:**
  a `0x1E` box marker or an `81 97` name call *is* the body start, so no VM decode is needed — the
  prefix is left untouched and the ordinary record writer applies. Measured on Monbit's 469
  quarantined blocks: **136 start their text at a `0x1E`** (ordinary records mis-classified as
  marker-less) and **27 at `81 97`**; only 306 had no self-marking start in the first 64 B. An
  opcode-width walk to a `B0` terminator is seductive — both measured controls (heads 14 and 6)
  decode exactly under the known instruction set — but **`0xB0` is also a katakana glyph code**, so
  the walk terminates inside text: 87/469 "resolved" heads were mostly junk-prefixed. Validate a head
  by the text that follows it (decodes, ends `1B`, real words), never by the terminator alone.

- **The window matters as much as the rule, and a `?`-free decode is the discriminator.** Monbit's
  self-marking starts sat 66-169 B into the block; a 64-byte window missed 41 of them. Widening to 200
  recovered 41 - but the *42nd* (`0x6B5596`) had a 7-byte tail that passed `text_run` and decoded as
  `<885C?>んお<E4?>`, i.e. data with a coincidental `0x1E`. Requiring the decode to contain no `?`
  separated the 41 real heads from that false positive. Also pass the window through *every* caller:
  the outer `split_head(limit=64)` overrode the inner default and the first fix did nothing.

- **The loader strips the sector overhead — verify slabs in USER-FLAT space.** CDRAM is contiguous in
  `u(off) = (off//2352)*2048 + (off%2352-16)` (16 <= off%2352 < 2064), not in raw image offsets; at a
  raw 2352 boundary the image shows `00 FF...` while CDRAM continues with user data. And delta
  consistency alone proves nothing: a packed message buffer satisfies `Δcdram == Δu` too (measured:
  nine 107-member false "slabs" in one state). Byte-verify the whole span.

- **A loader slab's base is linear in the disc offset, so ONE saved state heads a whole slab.** On
  Monbit's story page, `base = $A90D + (disc - 0x13592D)` held on all three measured blocks
  (0 / +0xA0 / +0x520). For any body inside a page you have measured once, derive its expected CDRAM
  address from the formula and use it to cross-check a candidate head — no extra capture per body.
  (Blocks outside the page need their own state; a different slab has a different base.)

- **Book code/data out of the translation queue.** Of 129 head-less bodies, 116 had no `1E`/`81 97`
  and no 8+ glyph decode from ANY offset - code, not strings. Emit them as a separate `data` bucket so
  the queue counts only real text, and keep the one body with an 8-glyph garbage stub as `suspect` so
  the relabel cannot hide a string.

- **Where the live pointer lives:** WRAM 16-bit little-endian values pointing inside the loaded block
  (`head = ptr - base`). The WRAM crawl is the instrument for **heads**; it is not a substitute for the
  debugger (see "Breakpoints DO fire" above — the 2026-11-30 "BPs never fire" reading was an
  addressing bug: logical `cpu_addr` is a bank lottery, single-address RAM hits stay silent, a bank
  copy or a RANGE fires).
  **This is the one place a savestate measurement enters the SHIPPING path:** `markerless_heads.tsv` is
  produced by `head_measure.py <state.ggs> --write-heads`, is checked in, and every `script`-kind row
  is written at `offset + head`. No build step loads a state into the emulator (the assemblers only
  cold-boot for QA), so a wrong or stale head ships silently — re-measure it whenever the block's JP
  bytes change, and never write a head inferred from byte shape. Only two heads are measured (14 and
  6); the `$2834`/`$2864` drawer table is not the authority.

- **"Is this string drawn?" has two cheap negatives** — no pointer reference (compare the hit count to
  the `N/65536` chance rate) and no slab coverage (a region in 0 of `build/tr/slabs.tsv` never reaches
  CDRAM). They settle it without a capture; a lone text row inside a compiled blob is a scan artifact.
  Full procedure + the `0x08E1F7` case: `references/is-it-drawn.md`.
- **A per-occurrence ledger's `offset` is the BLOCK start; the writable string starts at `offset + head`.**
  Two tools got this wrong at once and both failures were silent. (a) The writer/expander wrote at the
  ledger offset, which for a `script` body lands on the VM opcode prologue — the chest-softlock class;
  the tell was that the existing rows for the two proven script blocks sat at `body+head` (`0x231AF5`,
  `0x231C1C`), not at `body`. (b) The status pass compared `built[offset : offset+n]` against
  `b[head:]`, i.e. the PROLOGUE against the STRING, so every still-Japanese script body scored `EN` and
  the expander (which only expands `status == JP`) skipped it forever. The gate was honest throughout
  because it derives `bs = offset + head` itself — so a green gate plus an empty work queue is exactly
  the shape this bug makes. When adding a measured head, re-read the tool that CONSUMES the ledger and
  check the `+head` in both the write offset and the byte comparison.

## Bulk-translating a marker-less class: the validator decides the yield

A free or local lane is fine for the drafting; what caps a pass is the validator and the SPELLING of the
source you show it. Measured on one 40-row set across five lanes (46% -> 97% acceptance from these fixes
alone), all of them cheap:

- **Show the lane the placeholder the way the answer must spell it.** `＠·10·` in the source produces a
  bare `@` in 229 of 305 rejects: the model reads it as punctuation and drops the code. Pre-render it as
  `@[10]` / `@M` before the request. Do NOT reuse the encoder's normaliser for this - it strips
  non-ASCII, which eats the full-width letter and leaves the bare `@` you were trying to avoid.
- **A bare variable byte is NOT a number.** A `·15·` shown as `[15]` is answered as the digit `15` or
  dropped; shown as `{V15}` and converted back after parsing, it survives. Keep named markers (`81 97 nn`)
  and bare variable bytes (`nn`) as separate kinds in every count and in the encoder.
- **Reject a stray `@`, don't count them.** A local model answers `@@[10]`, which a "count the markers"
  test passes because `@[10]` matches inside it - and the encoder then writes a literal `@` before the
  substituted name. The rule that catches it: after removing every valid marker, any `@` left is a defect.
- **`[NN]`/`[XX]` style placeholders must be refused**, not measured: they encode as four literal
  characters and draw as `[NN]`, and they pass every size gate.
- **Line limits are PER PAGE, and a marker-less body's budget is the JP body's own line count.** A flat
  6-line cap rejected every correct answer for 240-byte ending/credits slots that hold 20+ JP lines; the
  engine already draws that many, so the JP count is the measurement.
- **Chunk a request by CHARACTER budget, not row count.** 40 long ending rows in one call is HTTP 413,
  and a lost chunk is 40 rows of nothing.
- **Keep a monotone answer store, because chunk files overwrite each other.** A retry pass that re-runs a
  batch replaces its output file; without a store that only ever records a VALIDATED answer, the next
  merge silently trades 35 good rows for 9 worse ones. The store is tried first, so a row can only improve.
- **Repair placeholders deterministically, but only where the mismatch is exactly explainable**: i-th
  bare `@` = i-th source marker when the deficit matches the leftover count, strip `@` from markers the
  source does not have, fill fake placeholders positionally, and insert the space a marker needs
  (`@[10]needs` draws as `SCOTneeds` - the substitution has no implicit space). Anything else stays
  untranslated: a misplaced marker writes the wrong name or price, which is worse than Japanese.
- **A one-glyph decode hole is not a broken boundary.** `<D3?>`/`<73?>` inside coherent prose
  (`皮の<D3?>チ` = 皮のムチ, `フ<73?>イル` = ファイル) is ONE unreadable character; translate the row and
  read it by hand. Allowlisting every run with an unknown byte leaves whole item tables untranslated.
