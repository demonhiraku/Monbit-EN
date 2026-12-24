# Operations — tooling, prior art, delegation, doc map, the rebuild runbook

> Split out of `AGENTS.md` / `NEXT.md` on 2026-12-04. Content is verbatim; nothing was
> rewritten. Refactor scope: `build/notes_reorg2.py`, audit: `build/tr/notes_reorg_audit.md`.
> Load on demand — `python build/notes.py show ops`.

## Tooling index (`build/`, plain `python`)

**Harness / states**: `pceharness.py` (headless libretro host: `--state --content --sysdir --shots
--save-state --press --mem`), `rzip.py`, `transplant.py`, `gate_state_code.py` (re-apply the code patch
to a state — `unserialize` restores the game code; it applies the **vwf stage only**, so a DTE run
also needs `indent_patch.py --state` and `dte_patch.py --state`; a **raw** state is REJECTED by the
core — `rzip` + `transplant --template build/orig.raw` first; a DTE image needs the DTE card as the
sysdir card, `build/vendor/carddir_dte/syscard3.pce` — and that copy must be refreshed from
`build/card_dte_rec.pce` whenever the table changes, or the image renders valid glyphs as nonsense;
`dte_assemble.sh` syncs and `cmp`s it), `line_hamming.py` (per-glyph hamming on a decoded
line), `cdpatch.py` (pattern patch), `vram_dump.py`,
`verify_live.py` (end-to-end sanity → PASS).

**Font / VWF**: `fontbuild_vwf.py`, `cardfont.py`, `vwf_patch.py`, `indent_patch.py` (line-break phase:
continuation lines start at the first line's x — a 7-byte helper at card `$FF5A`, idempotent),
`helper_test.py`, `blit_test.py`,
`vwf_proof.py` (acceptance test), `vwf_verify.py`, `vwf_evidence.py`, `bat_map2.py`, `box_rows.py`,
`width.py`, `line_decode.py` (read a rendered line back by glyph hamming), `boxscan.py`.

**Disc / text**: `discpatch.py`, `messages.py`, `decode.py`, `make_table.py`, `table.py`,
`build_corpus.py`, `build_corpus2.py`, `make_batches.py`, `reinsert.py` (in-place body writer —
`--recheck-n` re-derives `src_bytes` from the image, overlapping/nested rows are refused; `--dte-table`
expands a `[hex]` compressed body so width/line gates measure text, not hex), `dte_fit.py` (fit natural
English to the **compressed** budget: dictionary ↔ fit to a fixpoint, gating compressed bytes, 188 px (s56; was 192),
6 lines and empty lines — `dte_assemble.sh` runs the lot), `dte_gate.py` (card table == encoder table,
hook present, built bodies re-decode with the card's table, write scope by sector region),
`slot_audit.py` (re-derive the whole slot map from an image: mismatches, overlaps, nested page
breaks), `lzss.py` (the game's own LZSS codec, `--selftest`; s58b), `enemy_names_patch.py` (English enemy names in the 670 compressed battle records, exact-length re-encode; `tr/enemy_names.tsv`), `tr/enemy_records.py` (track scan for them), `tr/term_coherence.py` (terminology report), `state_from_disc.py`, `dte_compress.py` (offline DTE: `--work` TSV → 88-code table + compressed
TSV, `--verify` round-trips), `dte_patch.py` (write decoder `$D94F` + table `$DA00` + trampoline `$FFB0`
into the card, 8-byte pump hook into the image or a state), `coverage_check.py` (is any slot still
holding the pristine bytes i.e. untranslated — a kana byte scan cannot answer that here),
`png_measure.py`, `huc6280_disasm.py`, `show.py`, `scan_free.py`, `verify_edcecc.py`.

**Gates / release / queue (2026-12-06)**: `verify_outputs.py` (**the release gate**, 39 checks: 32 machine
+ 7 text-chain; #39 is the STAGE EDGE - the body must be newer than every text-stage `.py`; artifacts
current, fitted set == image, table round-trip, no pristine slot claimed), `placeholder_scan.py` (step 0d —
refuses a placeholder cell before the fit), `pin_artifact.py` (`record|check` → `build/PINS.tsv`; per-artifact
mtimes, refuses to pin a disc older than its body, `--strict-corpus` also pins the work set), `page_sep_gate.py`
(**gate `page_sep`**: `0x0D` before every inner `0x1E` in the shipped body, lines split on `0x0D` only fit
192 px - the gate allows the engine edge, the layout tools budget 188; `--selftest`), `coverage_gate.py` (report-only, stage 7), `fragment_gate.py` (step 3c.5),
`subst_gate.py` (step 3e), `untranslated_scan.py` (step 3d),
`tr/fit_repair.py` (damage queue → auto + lane work), `tr/wordloss_queue.py` / `tr/wordloss_filter.py`
(regenerate / prune word-loss repairs — a filter, never a fixer), `tr_merge_all.py` (draft merge; rank
`draft_manual*` > `draft_rewrite*` > rest, and an `--extra` file for every marker-less row).

**Translation (Task 4)**: `mt_batch.py` (free MT reference draft → `build/mt.tsv`), `tr_work.py`
(post-edit work item: `offset, target, ja, mt_en`), `tr_inline.py` (lane fallback: rows inline in the
brief, answer in the summary, tolerant parser), `tr_api.py` (direct-API translate: one call per batch,
shortfall-driven retry), `tr_audit.py` (direct-API audit on a different model), `tr_repair.py`
(FIX verdicts + reasons -> new drafts -> fit -> re-audit), `bench_models.py`
(free-model comparison on real rows), `tr_shorten.py` (deterministic fit: rules in
least-damage order until the row meets `src_bytes`), `tr_fix.py`
(extract only the rows outside a limit, or every row for an audit item, with their byte target), `tr_merge.py` (put a fix pass back and
print `all rows within budget`), `norm_tr.py` (repair a lane TSV, report coverage), `accept.py` (fold
draft + per-line verdicts into `build/tr/master.tsv`), `tr_queue.py` (progress).
The corpus run (2026-11-27) added: `tr_run_all.sh` (resumable 36-batch driver, one instance only —
two sharing a log fill it with NULs), `tr_merge_all.py` (per-batch drafts → one TSV + coverage, manual
overrides win), `tr_damage.py` (grade fitted rows: shrunk/fragment/stub/lost-line), `tr_rewrite.py`
(second pass on damaged rows, asks for 85 % of budget because models overshoot), `tr_fix_rows.py`
(re-request individual rows: `--missing`, `--damage`, `--offsets`), `tr_assemble.sh` (merge → fit →
budget gate → image → coverage, stops before writing if a row is over).

**Corpus extension (2026-11-27)** — the scan that found the missing third of the game: `full_scan.py`
(structural scan of the track for every `0x1E<body>0x00` that decodes and is message-shaped →
`build/messages_full.tsv`, 3,148 bodies with an `in_corpus` column), `ext_run.sh` (34-batch driver over
the 1,294 distinct texts), `ext_expand.py` (one translation → all its duplicate bodies, strips echoed
`{1A}`/`{1B}` markers, writes `dialogue_msg_ext.tsv`), `ext_assemble.sh` (fit → insert → card → gate to
**parallel** artifacts `t2_en_dte_ext.bin` / `dte_table_ext.bin` / `card_dte_ext.pce`, leaving the
release path untouched). `tr_damage.py` runs on it too
(`--draft tr/en_all_ext.tsv --fit tr/en_all_ext.cfit.tsv --corpus dialogue_msg_ext.tsv`).
Dropped candidates: 89 non-slots (a `full_scan.py` resume bug — `end+1` is an arbitrary byte, not a
marker), 242 overlaps (a page-1 `0x1E` boundary ignored, so its `0x00` slot swallowed the next
record), 16 the gate cannot reproduce (`tr/ext_bad.txt`). The corrected record model is
`strict_scan.py` → `build/messages_strict.tsv` (4,402 records, 0 overlaps); see TASKS.md top.

**Vendored**: `vendor/dshadoff/` (stock IPS + asm + fonts), `vendor/sysdir/syscard3.pce` (**older 8x12**
card, sha `f0a427ab` — it freezes the VWF pump), `vendor/carddir/syscard3.pce` (**the VWF card**, a copy of
`build/card_vwf.pce`; pass `--sysdir build/vendor/carddir`). **Do not pin that card by sha**: it is a build
output, and `indent_patch.py` rewrites two line-break sites in it, so its hash changes whenever the
renderer is patched — compare it to `build/card_vwf.pce` instead,
`vendor/carddir/` (the VWF card under the name the core expects), `vendor/edcre/`, `vendor/spleen/`,
`vendor/_ref/` (prior-art repos), `vendor/carddir_dte/` and `vendor/carddir_dte_ext/` (the DTE cards
under the name the core expects — the ext build's harness run needs `--sysdir build/vendor/carddir_dte_ext`,
which must equal `build/card_dte_ext.pce`).


## Prior art (checked — do not re-search)

**Cloned references live in `build/vendor/_ref/` and are documented one-by-one in
`build/prior_art_notes.md`** — what each file does and what to take from it: `snatcher-translated/`
(closest analogue: `pcedict.py` is a per-module **cell** dictionary with its decoder stub,
`README.md` lists zero-cell control codes), `translate-retro-game/`
(`boxes.py` box gate, `jp_left.py` leftover-Japanese scan, `qa_gate.py`
screenshot manifest), `emdrtools/` (a full-source rebuild of another PCE CD game).

**DTE code space is `0xA0–0xFF` (96 codes), never `0x80`**: `$7411` sends `0x80–0x9F` down the
two-byte SJIS kanji path. `$A0–$F7` was the original 88-code space; `$F8–$FF` were added later and are
proven empty in real text (a naive scan's 1,693 "hits" were all SJIS trail bytes the pump eats; the
decode walk finds 0). Decoder,
table, trampoline and hook are written by `build/dte_patch.py` (card `$D94F`/`$DA00`/`$FFB0`, game
`$7411`); measured 33.2 % saving on the natural drafts. **DONE 2026-11-27**: the first-half loss was
the hook's `bcc $7464` landing on `sta $352e` (advance=1) and clobbering the decoder's hold — fix is
`bcc $746B` plus the decoder owning `$352E`; verified byte-identical with WLA DX and on screen
("Many tribes live in…"). The three byte-level traps that cost cycles — TAM/TMA for card bank 1 is
operand `#$40`, `STZ` at `$35xx` is `$9C` absolute not `$64`, and the card bank-0 CPU→file mapping —
are in `build/compression_notes.md` §Decoder bring-up.

**The decoder's CARRY is the pair-path switch — a decoder that returns it clear deletes features**
(2026-11-29): the pump hook is `jsr decode / bcc $746B / jmp $7419`, so the decoder MUST return
**C=1 for `$80–$9F`** (`sec` in the kanji-lead branch, `$C746` = `9C 3E 35 38 60`). Returning it
clear sent every SJIS lead to the single-byte path, which made `$75DF` — the `81 97` marker
substitution, the `Ｍ/Ｑ/Ｄ/Ｓ` table at `$7668` and the name fetch through `$3695` — unreachable dead
code, and drew the marker as the full-width-lower fallback `'b'` (`bb used telepathy.`). Both the
page-1 trampoline and the BaseRAM stubs preserve flags on purpose so this branch works; check that
contract before theorising about handlers that "do not fire".

- **`second-save/tengai-makyou-2-pce-cd`** — closest: Hudson CD RPG given a VWF for dialogue. Its
  `tenma/asm/main.s` has width lookup, coarseX×8+fineX advance, word wrap, box paging and trampoline
  bank switching; `fontbuild.cpp` builds 1bpp glyphs + a 96-byte width table (the scheme used here).
- **`eadmaster/ezrominject`** — Shift-JIS injector (no pointer rewrite; unusable here) and a
  BIOS-font ASCII hack of the same family as dshadoff's.
- **`randomprojectsfactory/xak-i-ii-pce-english`** — dictionary-compressed text in a spare bank,
  message pagination, self-contained xdelta applier.
- **`consolesplayingconsoles/virtua-tennis-decomp`** — stdlib EDC+parity (`verify_edcecc.py` derives
  from it). **`Fabiano-Gelain/YsRecomp`** (`ys_bios.md` upstream only, **not vendored here**) — BIOS entry-point catalogue.
- **Patch format**: `xdelta` per data track is the community standard (all the above ship it); BPS is
  equally valid. No patch tool is on PATH — get `xdelta3` for Task 5.

### Prior-art rules (2026-12-06) — method, so they live here, not in `rules.md` (600-line cap)

Two records answer the rest: **`build/prior_art_name_entry.md`** (the player-name problem: vendored-vs-
prose, the 4-stage checklist, the open debts) and **`build/prior_art_technique_adoption.md`** (nine
techniques, adopt/reject with our own evidence).

1. **A prior-art claim is prose until it is vendored.** Cite the path. Anything not under
   `build/vendor/_ref/` (28 clones) is a *claim*: all five external name-length cases are, and none can be
   re-checked. The one inspectable statement that judges our name work is
   `translate-retro-game/…/references/cases.md:40`.
2. **Adopt a technique only against a bug class we have already paid for**, with the number attached.
   Rejected on measurement: snatcher's `dte.py _greedy()` (361,574 B vs our 359,936 B), the per-scene cell
   dictionary (rewrite of a shipped codec for no ratio gain), `jp_left --orig`, an independent disc
   builder (EDC/ECC + boot + acceptance already cover it; real hardware is the actual gap).
3. **Verify by running the code that ships, not a model of it.** `t2_fix` modelled the pump as reading
   `$F9/$F8` when the routine reads `($79)` — it shipped a body that never fired while every check stayed
   green. Where a runner is impossible, compare against bytes in the shipping artifact.
4. **A decoder audit compares BYTES, not rendered text.** The `$999D` line in `cdram_disasm.txt` was a
   *correct* decode of *pre-patch* bytes; a text-only diff calls a good decoder broken. Regeneration needs
   a 64 KB CD-RAM image, not the 60 MB disc (`huc6280_disasm.py --base 0x4000`). **Deframe before any
   arithmetic:** image offsets in older notes are raw 2352-byte offsets — `raw 0x12F565` is user-data
   `0x108255`, and `0x12F565 - 0x255 + 0x99D` lands on unrelated bytes (`ac 63 3a b1`). Four vendored
   decoders agree with ours on both byte strings (`build/tr/disasm_crosscheck.md`).
5. **One widget's geometry is not every widget's.** `box_geometry` proves the message box is 27 cells /
   188 px of text (192 px engine wrap) / 5 lines and says nothing about anything else; the `$85D5` banner is a 13-byte panel with a
   ~6.5–7 cell interior that clipped its 7th glyph across 43 sites. Declare width per widget.
6. **A patched UI field is not done until it is checked at four stages: grid, editing, confirm, later
   redisplay.** Our name passes confirm and message boxes and still prints **4 of 6** in the status panel
   — measured in session 19, still unfixed.
7. **A note must be tracked before the map can see it.** `filemap.py` maps `git ls-files`, so an untracked
   `.md` is invisible in `FILEMAP.md` and reddens no gate. `git add` it, then `python build/filemap.py`
   (`--check` runs inside `selftest` as `filemap-current`).

### Code-aware gates (2026-12-06, extended session 37; `declared_range` added session 38) — nine, and what each cannot see

Added in one pass because the gate set was blind to instructions; three more added the same day once the
trace showed how much of this engine is entered through **runtime pointers**. Each is read-only and fast;
all but the two marked `(selftest)` run inside `gate_sweep` (those two are `selftest_build_tools` checks):

| gate | asserts | cannot see |
|---|---|---|
| `patch_overlap` | **every byte written** into card/disc (measured by byte-diffing the shipped image against pristine, union of two card baselines) lies outside the documented sensitive blocks (ADPCM, PSG/music, CD-SCSI, VDC/renderer, IRQ) — today **55,004 runs, 0 overlaps** | a *sensible* write inside a declared-free range that is nonetheless wrong |
| `vram_contract` | every VRAM-write site sets **both** destination bytes (`jsr $E0AE` A=low/X=high; `$0002`/`$0003` paired) — today **551 sites, 0 patch-site violations**, 81 stock notes | descriptor *contents* (`$7D60`→`$0060` is well-formed and wrong), `TIA`/`TII` destinations (implicit in MAWR), DMA, computed `jsr` targets |
| `dispatch_targets` | the dispatcher's **16** entries are `target-1` (RTS adds 1) and each resolves to a known entry that decodes as an instruction; the disc table equals `helpers/dispatch.bin` | whether the table *should* map a site to a different routine |
| `sim_decoder` (selftest) | the shipped 57-byte DTE decoder **executed** agrees with `dte_compress.expand` (512 per-byte cases + 17,202 bodies) | anything outside that routine |
| `opcode-census` (selftest) | a routine marked `simulated` cannot need an opcode `cpu_sim` lacks | whether a *non*-simulated routine is correct |
| `dispatch_runtime` | the **runtime** half of dispatch: every *pinned* indirect-jump site (`JMP ($20F8)`, `JMP ($2038)`, `JMP ($2023)`, `JMP ($2208/$220A)`) still holds its opcode **and pointer operand**, every recorded target starts on a non-padding byte, and **no written byte covers a target's first byte** — map harvested by `trace_xref.py` from a real trace, pinned in `build/tr/dispatch_runtime.tsv` (today **21 sites**: 20 harvested + 1 `DECLARED_SITES`, 20 targets, 5 banks). `82:8888 JMP ($2005)` — the site that reaches `$A255` and the one the gate is named for — was **missing from the harvest** (the traced route never executed it) and is now pinned as a declared site: opcode + operand checked, no target list, because a target inferred statically would be a guess | targets no trace has exercised yet (grows only when a route is recorded), indexed dispatches whose table lives in RAM, direct `JSR`/`JMP`, and every site a route never reached |
| `call_sites` | the **seven text-hook call sites** in bank `$81` hold their expected bytes *and* the pristine anchors either side, so a hook moved by one byte fails even when the blob is right; plus the **69-byte boot-install blob** at Track-2 ud `0x31E2400` equals the pinned one | whether a stub *behaves*; a hook that exists but was never declared here |
| `declared_range` | the **inverse** of `patch_overlap`: every changed user-data byte lies inside a span some artifact DECLARED — derived from `reinsert.slot_spec()` per row claim, the short-record draft, the outside-class slot table and the patchers' own OLD byte strings (today **17,202 claims → 5,526 spans, 409,679/409,679 changed bytes covered, 0 stray**); floors ratchet spans/claims/coverage; poison proven | the **disc stage** (PA-2b: ~251 KB / 27,928 runs of banner, name-label, installer-block and code-stub writes, measured by `--disc-report`, not gated yet), EDC/ECC (edcre-derived), and *what* was written (only *where*) |
| `state_map` | `build/STATE_MAP.md` still describes the git-ignored savestates (signature `path|size|crc|cycles`; live counts in `build/STATE_MAP.md`). A state loads only on media whose crc matches, so picking one by filename reproduces the wrong build | labels for families nobody has established (`unlabelled` + hint, never a guess) |

**Session-37 facts these produced, all measured:**
- **Code is entered through WRAM pointers.** `jsr $A255` occurs **0 times** in the image, yet the name
  screen reaches it via `82:8888 JMP ($2005)` with the pointer staged from the screen record. Any
  "the routine is dead / the hook never fires" conclusion from a static search is wrong.
- **The text hooks are installed twice.** The image (bank `$81`) ships the card-era `$FFxx` stub family
  (what `vwf_patch.py` writes); CD-RAM at runtime holds the `jsr $7919` dispatcher form instead
  (`disc_only.new_bytes()`, measured in `states_in/s37_nameentry_pre.ggs`). Pinning static bytes alone
  pins code that never executes — `call_sites` pins both layers. `$78AA` is deliberately stock
  (`jsr $E060`) in the image; the runtime copy is what redirects.
- **Our plane-2 name labels persist across repaints** (the JP grid paint rewrites planes 0/1 only), so
  the "~2 s late" English column is a **cold-entry** effect, not a per-draw delay.
- **Bank→image offsets are placed by the CD load map, not computed:** `$80→0x83000`, `$81→0x85000`,
  `$82→0x87000`, `$84→0x90800`, `$85→0x108000` in the user-data stream. Every gate anchors each entry
  on bytes it re-verifies, so a load-map change reddens instead of silently reading the wrong place.

Two facts these produced that were not known before: `card_noop.pce` is **not pristine** (it carries the
harness hook and a misplaced trampoline at `0x5FB0`, so anything diffing against it as a baseline
inherits a 320-byte offset — `tam_guard` does), and the published sensitive map **nests** (CD/SCSI
`0x1795` inside the ADPCM block; IRQ `0x9450` inside VDC), so a write there would be charged twice.


## Doc map — which file is authoritative for what (updated 2026-12-22, s84)

| question | authoritative file / command |
|---|---|
| mandatory boot rules (<40 lines) | `BOOT.md` |
| operating rules (`R-1..R-13`) & topic index | `AGENTS.md` |
| current build state, disc sha1, active hazards | `NEXT.md` (live block only) |
| open work checkboxes | `TASKS.md` (completed work: `build/notes/tasks_history.md`) |
| latest session handoff & verification | newest `build/tr/handoff_s*.md` (`handoff_s84.md`, `handoff_s83.md`) |
| exact command for any emulator/render/gate/build job | `python build/tools.py` (`build/TOOLS.md`) |
| where every tracked file lives | `build/FILEMAP.md` (`python build/filemap.py --check`) |
| which savestates exist & which disc each loads on | `build/STATE_MAP.md` (`python build/state_map.py --check`) |
| external Hermes skills & reference index | `build/SKILLS.md` (`python build/skills.py --check`) |
| canonical rewritten script, names, glossary, style | `build/tr/rewrite/final_en.tsv`, `split_lines.tsv`, `canon_names.tsv`, `glossary.tsv`, `style_guide.md` |
| bank `$68` / `$6A+` / `$85` memory layouts | `build/notes/bank_layouts.md` |
| recurring pitfalls ranked by cost | `build/notes/archive/s37_audit.md` |
| actions requiring the user's sign-off | `build/needs_approval.md` |
| do all gates & build tools still work | `python build/gate_sweep.py --quick` · `python build/verify_outputs.py` · `python build/selftest_build_tools.py` |
| search across all notes offline (FTS5 / KG) | `python build/notes_kg/notes_index.py query "<terms>"` · `python build/kg/kg_query.py "<entity>"` |

- **History is generated, not written.** `CHANGELOG.md` comes from `git log` via `python tools/history.py`.
- **Only three full-size images live in `build/`**: `t2_vwf.bin` (baseline), `t2_en_dte_rec.bin` (pinned body),
  `t2_en_disc.bin` (pinned disc). Delete probe images when experiments end.
- **The v1 card path is dead code** (`dte_assemble.sh` delegates to `rec_assemble.sh`; live table is `build/dte_table_rec.bin`).
- **Evidence stays; outputs regenerate:** `build/shots/`, `build/reports/`, `build/states_in/` are never mass-deleted without approval (`build/needs_approval.md`).

## Delegation & routing (summary; historical Nov 2026 fleet log in `build/notes/local_models_archive.md`)

- **Use a subagent only for agentic work.** For bounded, checkable row jobs, call the provider directly via script (`build/rewrite_lane.py`, `build/recheck_two.py`, `build/tr_api.py`).
- **A child's summary is a claim, not a result.** Verify the served model, check `git status`, inspect the output file, and re-run the decisive gate yourself.
- **Never let a delegated child overwrite an existing file in place** — require a new versioned path (see `build/notes/rules.md`).
- **Reasoning models on bounded tasks** need thinking disabled (`reasoning_effort: "none"` / `enable_thinking=false`) or output lands in `reasoning_content` with empty `content`.
- **Forward-slash paths** for Windows subagents/MSYS scripts (`C:/AIProject/...`).

## First hour of a new session

1. Read `BOOT.md`, `NEXT.md`, `TASKS.md`, and the newest `build/tr/handoff_s*.md`.
2. Run `python build/tools.py` and `python build/verify_outputs.py` (39 checks).
3. Load only the topic note(s) your card touches (`python build/notes.py show <topic>`). Do not re-derive VERIFIED facts.
4. Before any emulator step, check `build/STATE_MAP.md` and use `python build/gg_harness.py` (never raw MCP unless unavoidable).
5. When done: write evidence in `build/tr/`, update `TASKS.md` + `NEXT.md`, write `build/tr/handoff_sNN.md`, run gates + cold boot (if disc changed).


## Emulator control (MCP) — capture sessions

- **Handing the pad to the user:** `debug_step_frame` (even `mode sync`) leaves the core **paused**.
  Always `debug_continue`, then confirm `debug_get_status` → `"paused": false`, *before* saying "go".
  A user on a paused core reports "the pad does nothing" and the frame they were asked for is lost.
- Same for any breakpoint run: `remove_breakpoint` → `debug_continue` → confirm unpaused → hand over.
- **A logical BP is a bank lottery.** `set_breakpoint(address="C960", memory_area="cpu_addr")` fires on
  **whatever bank is mapped at `$C000-$DFFF`** at that moment — it caught a source-pointer walker, not the
  renderer. For banked code, BP the bank's own copy: `card_ram` offset `(bank-$68)*0x2000 + (cpu & $1FFF)`
  (bank `$68` `$C960` ⇒ `0x0960` — measured 2026-12-05; the older `(bank-$60)… ⇒ 0x10960` is 64 KB high
  and reads `00`); for CDRAM, `(bank-$80)*0x2000 + (cpu & $1FFF)`.
- **Physical address arithmetic:** `physical = bank<<13 | (cpu & 0x1FFF)`. `bank<<13` alone is right only
  for the `$80-$9F` range; `$68` is `0x0D0000`, and writing `0x10A000` by hand reads bank `$85` instead.
  Before trusting a read, confirm the bytes look like code (or data you expect), not filler.
- `debug_pause` (or the user's pause key) is the **capture trigger**: freeze the frame they want,
  then `save_state_file` → `build/scratch/qa_s26_*.ggs`, and render it (`ggs_render.py`) for the visual.
- Never `load_state_file` into the running emulator (frozen core). Cold boot is
  `load_bios` (syscard3) → `load_media` (`.cue`) → `controller_macro` → `save_state_file`.
- **Visual evidence comes from a state render, never the framebuffer.** `AGENTS.md` rule 4 and the
  session card both say it (`get_screenshot` can lag the core arbitrarily — it showed the title while
  VRAM held another screen). The recipe is one line: `save_state_file` → `ggs_render.py` → view the PNG.
  `get_screenshot` is a convenience for "did my click land", never evidence in a report.
  **Why this gets violated:** the loaded `geargrafx-debugging` skill permits screenshots for "is this
  screen up?", which is looser than the project rule; and when `ggs_render.py` renders noise it is far
  easier to take a screenshot than to fix the tool. A verification tool that fails silently *trains you
  to stop using it* — fix the tool, do not route around it.
- **`ggs_render.py` needs four things right, and each was wrong at least once** (measured 2026-12-05
  against a user screenshot, `_probe_calibrate_render.py` scores candidates):
  1. VRAM at `0x048C67` (word-addressed reads: `read_memory(area 4, offset "0800")` is byte `0x1000`).
  2. **Palette at `VRAM-1024-24`**, not `-1024` — the huc6260 block keeps a 24-byte register tail.
     Reading 24 bytes early still passes the 9-bit check and ships rainbow noise (`--verify-pal`).
  3. **BAT is at VRAM word 0** — the hardware doc has *no* BAT-base field; MWR (reg 9) bits 4-6 are
     SCREEN size and bit 7 is CM. `MWR=$0010` ⇒ SCREEN=1 ⇒ the virtual screen is **64 columns**
     (not 32), and BXR/BYR (regs 7/8) are **scroll in pixels**. The old "BAT base 0x5C0" note is not
     a hardware concept and should not be trusted for a new screen.
  4. **CG tile layout** (`--layout`): planes 0/1 are bytes `2r`, `2r+1` of the 32-byte tile and
     planes 2/3 are bytes `16+2r`, `16+2r+1`. Reading 4 bytes/row instead puts garbage in plane 3,
     which renders as the `$3F` magenta fill — it looks like a wrong BAT base and is not one.
     Score on the same state: 83.8% correct pixels with the right layout vs 14.8% with the wrong one.
  Sprites ARE drawn now (session 30): registers read from the state, SAT at DVSSR, palette from SAT word3
  bits 0-3, multi-cell sprites row-major consecutive. See `notes/renderer.md` SS Sprite layer. A sprite-off
  state renders byte-identical to the old background-only tool.



## Where to read what (one fact, one home)

- **`AGENTS.md`** — rule index (`R-1..R-13`) + topic table (`python build/notes.py list`).
- **`NEXT.md` / `TASKS.md` / newest `build/tr/handoff_s*.md`** — live state, open work, and latest verification.
- Subsystem notes, opened only when the task touches them: `build/scanner_notes.md` (record model),
  `build/tr/battle_text_bugs.md` (defect classes B1-B5), `build/renderer_notes.md` (text pump, drawer
  spec §10), `build/font_vwf_notes.md` (font/VWF), `build/compression_notes.md` (DTE),
  `build/dte_draw_paths_notes.md` (1-vs-2-byte stride), `build/name_buffer_notes.md` (name entry),
  `build/prior_art_name_entry.md` (name-length prior art + the 4-stage UI checklist),
  `build/prior_art_technique_adoption.md` (prior-art techniques: adopt/reject),
  `build/notes/opcodes.md` (opcode census: what the shipped helper code uses vs what `cpu_sim` runs),
  `build/title_labels_notes.md`, `build/junk_and_pitch_notes.md`, `build/canary_results.md`.
  `build/README.md` indexes the tools.
- **`build/FILEMAP.md`** — generated from `git ls-files`. **It cannot list a git-ignored artifact**, so
  every savestate, vendor clone and build output is invisible to it. Its "which savestates exist" row
  points at **`build/STATE_MAP.md`** (generated by `build/state_map.py --write`, gated as `state_map`; see
  that file for live counts), each row carrying the crc and
  `master_clock_cycles` that decide whether it loads and what it is comparable to. Rule: **a document
  that describes git-ignored files must be generated and gated**, never hand-maintained — a stale
  hand-written table is how `states_in/README.md` came to name two states out of hundreds.
  `load_state_file` refuses a crc mismatch, so pick a state from the map, not from a filename.
- **`build/notes/archive/s37_hooks_and_dispatch.md`** — the session-37 measured engine facts in one place: the
  two-layer hook install (installer `$CA00`, blob `$CC00`, live-confirmed), the nine runtime dispatch
  sites, the BAT/clear/CR writers, the name-buffer map (`$390C` = 4-cell party record), and the
  bank→user-data anchors. Read it before touching a text hook or believing a `jsr` search.
- **History:** the superseded status blocks and the retired card-era sections are verbatim in
  `build/archive/docs_2026-11-30/NEXT_history.md`; old handoffs and executed plans are in the same
  directory, explained by its `INDEX.md`.


## Verify and rebuild (disc-only, s83/s84 rewrite pipeline — the card path is dead)

Close RetroArch before rebuilding (`build/t2_en_disc.bin` is the live file it plays). Write why you are
rebuilding into `build/ALLOW_BUILD.reason` first (`build/BUILD_FREEZE` blocks silent rebuilds).

```bash
cd C:/AIProject
# 1. Only when build/tr/rewrite/final_en.tsv or split_lines.tsv changed:
python build/final_en_draft.py --write
python build/tr/corpus_snapshot.py snapshot
python build/corpus_guard.py make
cp build/tr/corpus.tsv build/tr/en_all_rec.tsv
ALLOW_BUILD=1 bash build/rec_assemble.sh

# 2. Disc stage (code/asm/patcher changes, or after step 1):
ALLOW_BUILD=1 bash build/disc_only_assemble.sh

# 3. Verify & re-pin:
python build/script_gate.py
python build/gate_sweep.py --quick
python build/verify_outputs.py          # 39 checks; exit 1 = do not ship
python build/pin_artifact.py record && python build/pin_artifact.py check
```

Release: `make_release.sh` is the **deprecated card pipeline** — do not use it. Cutting a new BPS in
`build/release/` (`python build/release/bps.py make "<pristine T2>" build/t2_en_disc.bin out.bps`) is
approval-gated by `build/needs_approval.md`. Never delete or overwrite `Games/*.zip` (pristine backup).

## History index

| era | where it lives |
|---|---|
| sessions 59–84 (rewrite + relocation + party names) | `build/tr/handoff_s59.md` .. `build/tr/handoff_s84.md`, `build/notes/next_history.md` |
| sessions 12–57 | `build/archive/sessions/handoff_session12.md` .. `build/archive/sessions/handoff_session57_claude.md`, `build/notes/history.md` |
| pre-session 12 / card-era archives | `build/archive/docs_2026-11-30/INDEX.md` |

