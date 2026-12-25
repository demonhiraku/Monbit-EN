# Page breaks: PAUSE, CAPACITY, and who owns "draws a row"

Measured on Seiryuu Densetsu Monbit, 2026-12-06 (session 34). Load this with `skill_view` when a box
pauses in the wrong place, when a page never turns, or when a text-level line count disagrees with the
bytes.

## Capacity is not pagination

The box holds **5** content lines (slot 6 is the 邪帝ギール mask band) but the JP pauses after **3**:
1190 of its 1203 non-final pages draw 3 lines, 662 of 675 multi-page records. A page that stops short
leaves the `0x1E` mid-box, the engine does not reset the pen there, draws straight through it and prints
the break as a blank cell — a visible ~8 px gap, and the next page's first words sharing the box.
Measure the JP's own page line counts before choosing a target.

## Where the fix belongs

* In the **fitter's pagination** (it owns the page constants), applied **after the fit converges**.
* **Page breaks only.** No word crosses a line, so a canon place name cannot be split and no line changes
  width. Re-paging inside the rewrap pass instead reflowed 550 rows and drifted the name-canon ratchet.
* A record whose lines fit ONE page should LOSE its `{1E}`: with nothing to pause on, the box shows all of
  it. Never invent a pause on a record the JP did not page.
* Pay only what the slot can afford, and MEASURE it by encoding the candidate body (never model it): in
  Monbit's corpus 639 of 729 multi-page rows were free, 2 needed a byte the slot did not have, and 8 more
  would have spent the byte that keeps the pristine end run. Those 10 are wording jobs, not licence to
  trim.
* Re-cutting is priced with the encoder's own rule: a break at a line start costs 1 B, mid-line 2 B.
  Canonical TSV spelling is `\n{1E}\n`, never inline (`now.{1E}I know`) — inline never splits, so the
  whole message is fitted as ONE page and the shrinker destroys the row.

## "Does this line draw a row?" — one rule, owned by the writer

A text-level line count must equal what the writer emits, and three variants of getting this wrong each
looked like a gate failure in one session:

1. a line holding only `{1A}` draws NO row — a line-head `{1A}` run is deleted by the writer
   (`strip_line_leads`; it is the JP printer's ideographic-space indent). 8 records were counted short.
2. a line holding only `[1B]` (the string-end BYTE) draws NO row either — 42 records end that way.
3. but `[1B]` must NOT truncate a line that still has text after it (`[1B]But I cannot enter.`): remove
   the token, do not cut the string. Truncating made 3 records read one row short of the bytes.

Ship a per-record assertion that the page line counts measured from the TEXT equal those measured from
the BYTES. It catches the whole family in one check, and it is cheap.

## Pricing a text class (digits, symbols) — lowering a price never moves a break

* Price a glyph class from the **drawn advance** (render ink columns, or the width table the renderer's
  glyph routine publishes), never from the encoding's cell size. In Monbit the digit bytes `0x10..0x19`
  are single bytes but draw through `.fw_digit` as ASCII `'0'..'9'`: 8 px advance (`'1'` 7), not the 12 px
  SJIS cell the shared width model charged.
* Put the rule in every width site that does not delegate (`rewrap_corpus.px_of`/`raw_px`,
  `reinsert.line_width`, `page_sep_gate.px_of`) — gates and fitter must agree or the fitter's rows fail
  the gate that measures them.
* `reflow` is minimal-edit and keeps any layout that fits, so **lowering a price moves 0 existing rows**;
  re-wrapping happens only where the chain re-lays text from the raw drafts (a snapshot re-freeze replays
  merge + rewrap) or where a join pass (`ragged_scan.joinable`-style) touches the row. Measure the actual
  churn before trusting an estimate; most 'early wrap' pairs turn out to be deliberate utterance breaks.

## Reading `@[10]..@[17]` slot strings from a save (no emulator run)

* Beetle (RetroArch) states: `build/rzip.py:unwrap` the file, `beetle_to_ggs.beetle_vars(raw)['BaseRAM']`,
  then slot address `$353E` (+0x10 per slot, then $3695/$369E/$36A7) is `BaseRAM[addr - 0x2000]`.
  `build/tr/s63_equip/measure_slots.py STATE` prints all eight. the maintainer's saves live in
  `D:/Roms/RetroArch/states/Beetle PCE/` (newest `monbit_disc.state*` = latest screen).
* A template row's slots are filled per screen: e.g. the shop/equip description templates
  `@[10](@[12])` with `@[11]`... hold menu name / full item name (space-padded) / stat delta as SJIS
  full-width digits - the same address means different things in other screens (item list slot 2 held a digit),
  so read the slot in the state where the row is actually drawn.
* "Missing word" cards: decode the JP with `rec_work.tolerant_decode`, price the new wording with
  `review_fit.check(new, src_bytes, orig=old_en, jp=jp)` (budget = src_bytes; DTE bytes are tight, phrase
  with the existing sibling rows' verb), and keep the JP `？` glyph as the literal `?` the old EN used.

## Duplicated text copies (shop blocks vs the UI table)

* The JP disc often stores an item description twice: the UI table row (line 1 = slot `＠·10·（reading）`)
  and a per-shop/scene copy (line 1 = the name spelled out + `（reading）`). Before 'syncing' copies, prove
  it is the same item: read the JP reading in `（…）` and the body for each copy against the canon row
  (0 mismatches = same item; the game itself repeats the text, not a translation paste).
* Read JP through `build/linear_view.linear(data, off, n)` (loader's user-area view), never `data[off:z]`:
  a record sitting at a sector wall continues in the next sector's user area and a raw scan misses it
  (Monbit: 2 of 86 copies, `0X4FF49A` and `0X3DAFF6`).
* JP bodies can have a *variant* of the same item (Monbit Napple: `敵に投げつけると…` vs `投げつけると…`):
  bring the canon NAME over, keep the copy's own body that matches its JP.
* Copies' budgets are usually >= the canon row's bytes (older, looser wraps), so the canon text fits as-is;
  check with `review_fit.check(new, src_bytes, orig=old, jp=jp)` per copy anyway.

## Gate and selftest hygiene (learned the same session)

* A `--selftest` poison must **overwrite** a byte, never delete one: deleting shifts every later record in
  a flat image and "proves" the detector fired on records it never touched (465 → 468 hits).
* Derive gate and selftest lists by **reading the tools or the build script**. A hardcoded list of four
  left the two page-model gates and a `t2_fix` selftest unrun; when finally run, `t2_fix` had been red for
  a session because its mini-interpreter still modelled the old register pair (`$F9/$F8`) while the
  shipped routine reads the cell through a `($79)` pointer (`b2 79`).
* Which gates see which artifact: the DTE decode check runs in the TEXT stage only, so a body edited
  after the build, or a card that drifted from the dictionary, is invisible to every sweep gate. Give it
  a standing check that decodes the image through the card's table.

## Verifying a REBUILT disc

A `.ggs` savestate carries the code and RAM of the build that saved it, and a running emulator keeps the
image it read when the media was loaded. So after a rebuild:

* `load_state_file` on a state from the previous build shows the OLD body — it is not evidence about the
  new disc, and it looks exactly like a pass.
* re-load the cue (`load_media`) so the tray re-reads the new image; that resets the machine.
* navigate with a person at the pad where possible; breakpoints on the box drawer give the same facts
  without driving. Re-freeze savestates per build if you want them as fixtures.
