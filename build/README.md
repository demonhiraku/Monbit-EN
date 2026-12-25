# `build/` — historical tool guide & ledger column semantics

> **Navigation note (2026-12-22):** For live commands and the complete current file list, use the generated,
> gated indexes **`build/TOOLS.md`** (`python build/tools.py`) and **`build/FILEMAP.md`**, plus
> **`build/notes/ops.md`** for the s83/s84 rewrite rebuild runbook. The tool tables below document the
> original Nov–Dec 2026 pipeline and remain useful for **`## Column semantics`** (still live) and tool context.

Index for the working directory. Durable facts live in `../AGENTS.md` + `build/notes/*.md`; state lives in `../NEXT.md` + git;
open tasks in `../TASKS.md`. Everything here is run from the repo root:
`python build/<tool>.py …` (the tools add their own directory to `sys.path`, so they import each
other by bare module name).

## Where things live

| path | what |
|---|---|
| `build/*.py` | the live tools (169 `.py`, 11 `.sh`). The index below is **selective**: every build gate, writer and anything a session actually runs is listed; one-off `probe_*`/`_`-prefixed scratch scripts are not. `ls build/*.py` is the authoritative list. |
| `build/dialogue_msg.tsv` | **the corpus** — 1,416 messages / 92,096 B (the unit of work) |
| `build/dialogue_msg_ext.tsv` | **the extended corpus** — 3,263 messages (adds 1,847 bodies from `messages_full.tsv`); candidate, not the release path |
| `build/messages_full.tsv` | structural scan of the track: 3,148 message bodies (`offset, src_bytes, in_corpus, ja`) |
| `build/mt.tsv` | machine-translation reference draft |
| `build/dialogue_{full,sel,msg_dropped,cdram}.tsv` | corpora at earlier selection stages |
| `build/card_vwf.pce` | the patched System Card (8x16 spleen font + VWF) |
| `build/card_dte_rec.pce` | the card + DTE decoder/table/trampoline — **release path** (v1 `card_dte.pce` is dead code, pruned 2026-11-28) |
| `build/card_dte_ext.pce` | the same card for the extended corpus build |
| `build/t2_vwf.bin` | the kept baseline Track 2 image (patched code), 60 MB, regenerable |
| `build/vwf/` | `font8x16.bin`, `fontwidth.bin` (96-byte advance table) — build inputs |
| `build/tr/` | translation ledger (`master.tsv`) + working files. `corpus.tsv` is the **frozen work set** (one row per offset, with `corpus.provenance.tsv` naming the draft that won); `archive_superseded_2026-12-01/` holds 81 draft files proven to contribute nothing (archived 2026-12-01, merge sha unchanged before/after). |
| `build/batches/` | the 36 batch definitions |
| `build/bench/` | free-model comparison results |
| `build/states_in/` | **the maintainer's** savestates (+ `README.md` on converting them) |
| `build/SKILLS.md` | **generated map of the project skills** (repo-local under `.agents/skills/`): per-skill version, every `references/<topic>.md` with the question it answers, and the load order. Regenerate with `python build/skills.py --write`; gate `skills_map` fails on a missing skill, an index row whose file is gone, or a reference nobody indexes. |
| `build/shots/` | screenshots, converted states, gate evidence (gitignored) |
| `build/archive/tools/` | 25 superseded one-off scripts, kept for reading, not maintained (gitignored dir, still tracked) |
| `build/vendor/` | third-party: dshadoff IPS+asm, spleen, edcre, **`curl/`** (see below), `sysdir/` (old 8x12 card), `carddir/` (**the VWF card to pass to the harness**), `carddir_dte/` + `carddir_dte_ext/` (**the DTE cards** — the ext image needs `carddir_dte_ext`), prior-art repos |
| `build/vendor/curl/curl.exe` | **HTTP client for this repo.** `curl` is NOT on this bash's PATH (`exit 127`) even though Windows ships it in `C:\Windows\System32`; this is that binary copied in (8.22.0, Schannel — no DLLs to install). Use `build/vendor/curl/curl.exe -sS -o file URL`; write to a FILE, not `/dev/null` (on Windows that path gives `curl: (23) client returned ERROR on write`), or use `-o NUL`. |
| `build/archive/docs/` | superseded notes (old HANDOFF, pre-rewrite docs) |

## Disc, corpus, reinsertion

*offset/byte level: patching, decoding, the corpus, putting text back*

| tool | what it does |
|---|---|
| `cdpatch.py` | Robust CDRAM patching for savestates: locate sites by their bytes, never by address math. *(library)* |
| `decode.py` | Decode the Monbit hybrid-encoding script and dump it with byte offsets. |
| `discpatch.py` | Apply the English-font code patch to the Track 2 image (persistent, disc-side). |
| `make_table.py` | Export build/table.json from table.py and print a coverage summary. |
| `messages.py` | Extract message-structured dialogue from a RAM region (CDRAM) or the disc. |
| `reinsert.py` | Reinsert translated ASCII message bodies into the Track 2 image, in place. |
| `short_record_scan.py` | **The short-record class** — `1E` + body <=8 B + `00` lines (NPC barks, greetings, cries: `モーモー`, `はーい`). The corpus/`messages_strict.tsv` never booked them, so no writer could reach them. Writes `build/tr/short_records.tsv` (offset, bytes=BODY length, status, ja, raw_hex); `--work` emits the translation queue. Only records inside a sector's 2048-B user area are listed — a match in the EDC/ECC field is checksum (`0x3625046`), not text. |
| `short_record_apply.py` | **The short-record writer** — draft (`offset src_bytes en`) -> `dte_compress.enc_body` -> `0x20` pad to `src_bytes` -> body at `offset+1`. Asserts the `0x1E` frame, the `0x00` terminator, the budget, the sector wall and span ownership; dry run by default, `--write` to apply. Wired into `rec_assemble.sh` step 3b (with `edcre` after, and `dte_gate --short-draft`). |
| `protected.py` | **Ranges no writer may touch** — track LBA 0 (the Hudson copyright notice, which the System Card verifies: any byte of its first 1311 data bytes fails the boot with `LOAD ERROR!`) and LBA 1 (the IPL block). Import it, never re-derive the offsets. Enforced in `ui_string_scan.py`, `tr_merge_all.py`, `reinsert.py`, `untranslated_scan.py`. |
| `ram_text_inventory.py` | **Text the game holds in RAM, split from text that is on disc.** Parses a `.ggs` (MPR at `0x0D`, then wram, then `u32 cdram_size` + cdram — the doc's self-check `0x0D..0x14 == MPR` passes), decodes maximal text runs out of WRAM and CDRAM, and searches each run's raw bytes in the pristine track: found = disc-resident (already owned), absent = **composed at runtime**. Measured over the 20 banked states: 84 distinct composed strings, the real ones being names (`マーブル`, `ケララ`, `元気のコケ`). Their source is NOT plain SJIS on the track, so they cannot be rewritten until that table's storage form is found. |
| `markerless_runs.py` | **Runs 2..N inside a marker-less block.** A block holds several `...1B 00` messages and `markerless_enumerate` books only the first, so the rest drew as junk. `--work` lists them, `--append-ledger` makes the gate see them, `--draft ... --write` expands a draft per copy and refuses any span another writer owns. Measured: 552 distinct / 9,432 occurrences. |
| `coverage_inventory.py` | Every decodable text region in the track, checked against all known spans. **Not a gate**: on this disc ~85 % of byte values decode as kana, so it reports ~429k unowned regions that are mostly per-bank data (top repeats are tables, not text). Keep it for spot checks, never quote its headline as a coverage figure. |
| `scan_free.py` | Scan Track 2 for sectors that look unused (all-zero / all-$FF data areas). |
| `slot_audit.py` | Audit the message slot map of a Track 2 image against the corpus. |
| `state_from_disc.py` | Re-place disc-side message bodies into a savestate's CDRAM, exactly as the game would load them. |
| `table.py` | Monbit hybrid-encoding tables (single source of truth). *(library)* |
| `verify_edcecc.py` | Independent Mode-1 EDC/ECC verifier (stdlib only, per ECMA-130). |
| `huc6280_disasm.py` | HuC6280 disassembler: capstone (W65C02 superset) + hand-decoded HuC6280-only opcodes. |
| `png_measure.py` | Decode a PNG written by pceharness.write_png (RGB8, filter 0) and measure |
| `vram_dump.py` | Extract PCE VRAM (64 KB) from a mednafen_pce serialize blob. |
| `show.py` | Print address windows from build/cdram_disasm.txt. |
| `build_corpus.py` | Freeze the translatable corpus: real messages out of build/dialogue_full.tsv. |
| `build_corpus2.py` | Re-derive the corpus with the message unit the engine actually uses: `0x1E ... 0x00`. |

## Font, VWF, glyphs

*the System Card font, the VWF patch, reading a rendered line back*

| tool | what it does |
|---|---|
| `bat_find.py` | Find the BG BAT base by reconstructing the screen from VRAM + candidate BAT bases |
| `bat_map2.py` | Measure tile -> screen mapping: compare the screenshot against VRAM tiles as the |
| `bios_font.py` | Extract glyphs with the System Card's EX_GETFNT ($E060 -> $F124) addressing. |
| `blit_test.py` | Drive the game's own glyph blit ($7790) from an injected program and dump VRAM. |
| `box_rows.py` | Reconstruct the dialogue-box text rows straight from VRAM via the BAT, and |
| `boxscan.py` | Scan screenshots for a Japanese-style message box: a long horizontal border run. |
| `cardfont.py` | Install the spleen 8x16 VWF font, its advance table and the VWF helper routines |
| `fontbuild_vwf.py` | spleen 8x16 -> Monbit VWF font: 1bpp glyphs + 96-byte advance table. |
| `helper_test.py` | Unit-test the card-side VWF helpers in the emulator, without the game. |
| `line_decode.py` | Read a rendered text line off a screenshot by matching font bitmaps (no vision model). |
| `line_hamming.py` | Print line_decode.py's greedy decode with each accepted glyph's hamming distance. *(library)* |
| `live_nufont2.py` | Live English test: STOCK dshadoff IPS + five one-byte game patches. |
| `tile_explain.py` | Explain what each box tile actually contains: for every tile, which glyph and |
| `vwf_evidence.py` | Build a self-contained evidence bundle for analysing the VWF rendering mismatch. |
| `vwf_patch.py` | VWF renderer patches: font size / glyph buffer / variable advance / fine shift. |
| `vwf_proof.py` | Per-glyph proof of the VWF render: font bitmap vs screen pixels, hamming per glyph. |
| `vwf_trace.py` | Trace the pen sequence at draw time: log $1C for every call to the blit $7790. |
| `vwf_verify.py` | Verify a rendered Monbit line against the spleen VWF tables. |
| `width.py` | Width in pixels for ASCII text in the VWF font, and a budget check for a message. |
| `fullbox.py` | Fully English box: patch messages BEFORE the box opens, then press talk. |

## Translation (Task 4)

*draft -> fit -> audit -> fold in, plus the DTE compressor*

| tool | what it does |
|---|---|
| `accept.py` | Fold an audited batch into the master translation ledger. |
| `bench_models.py` | Benchmark free candidate models on the real Task-4 job, scored mechanically. |
| `make_batches.py` | Split build/dialogue_sel.tsv into translation batches for subagent lanes. |
| `mt_batch.py` | Machine-translate the corpus with a free web endpoint, as a *reference draft*. |
| `norm_tr.py` | Normalise a subagent's translation TSV before it enters the pipeline. |
| `tr_api.py` | Direct-API translation lane: one HTTP call per batch, no agent loop. `--provider local` talks to the maintainer's llama.cpp box through the Hermes router (URL/key read per call from `runtimes/llamacpp/server.json`, `enable_thinking=false`, 600 s timeout) and `--concurrency N` keeps N request chains in flight (the router serves 4 slots; single-chain is ~60 % GPU, four is 93-100 %). Leftovers are pooled and re-sliced across all chains each retry, so no slot sits idle on a 1-row re-ask. Rejects markup-only answers (`empty-after-tags`). |
| `tr_audit.py` | Independent audit of drafted lines, via direct API on a DIFFERENT model family than the drafter. |
| `tr_fix.py` | Extract the rows a draft got wrong, as a tiny work item for a second pass. |
| `tr_inline.py` | Lane fallback harness: the child's *answer* is the artifact, so nothing can be "never written". |
| `tr_merge.py` | Put a fix pass's rows back into a draft, then verify the result against the corpus. |
| `tr_queue.py` | Which batches still need work? Progress view for the Task 4 grind. |
| `tr_repair.py` | Repair the rows an audit rejected: FIX verdicts + their reasons -> new drafts -> fitted text. |
| `tr_shorten.py` | Fit a line into its byte slot by rule, not by asking a model to do arithmetic. |
| `tr_work.py` | Build a post-edit work item: Japanese + machine translation + the exact byte target, per row. |
| `verify_live.py` | One-command acceptance test for the English text pipeline. |
| `dte_compress.py` | DTE (digraph) compression for Monbit English text. |

## Column semantics — READ THIS BEFORE TRUSTING A LEDGER (2026-11-30)

Every ledger in `build/` and `build/tr/` carries a `ja` column, and it means the same thing in all of them:
**the PRISTINE JAPANESE SOURCE, decoded from the JP track — never the current bytes on the disc.**

```
markerless_enum.tsv     offset head kind string_bytes slot_bytes status why candidates ja
untranslated_report.tsv offset src_bytes kind term problems accepted_by ja
messages_strict.tsv     offset src_bytes kind term in_corpus ja
ui_strings.tsv          offset src_bytes copies status table ja
```

Consequences that have each cost a session pass:

- **`ja` looking Japanese does NOT mean the row is untranslated.** A translated row keeps its JP source in
  `ja`; only `status` (and the actual disc bytes) say whether it is done. Measured 2026-11-30: 9,535 `EN`
  rows contain kanji in `ja` — all of them are translated.
- **To judge a row, compare disc bytes against the JP track**, not labels:
  `cur[off:off+n] == jp[off:off+n]` → untouched (which may be text OR code); different → we wrote there.
  "Identical to pristine" proves *untouched*, never *untranslated text* — untouched code is identical too.
- **`status` is a SNAPSHOT, not live truth.** It is computed by whichever enumerator last wrote the file, so it
  goes stale the moment text is patched without re-running that tool. Measured 2026-11-30: `0x25042B`,
  `0x25044D`, `0x250456` were all labelled `status=JP` in `markerless_enum.tsv` while the disc already read
  `Which file / to load.`, `Loaded.`, `No load.` — three "untranslated" rows that were translated. Re-run
  `markerless_enumerate.py --scan-image` (or the class's own scanner) before quoting any count derived from
  `status`, and byte-compare against the JP track when it matters.
- **`status` values** are `EN` / `JP` / `mixed` / `quarantine`. `quarantine` means opcode-headed with the
  head unproven, deliberately not offered as work — see `markerless_notes.md` §6.
- Sizes are per row, not per string: `string_bytes` = body length, `slot_bytes` = the whole span including
  any pre-`0x1E` prefix (they differ where a slot carries segments).

## Corpus extension (2026-11-27)

*finding the other two thirds of the text, translating and fitting it in parallel to the release path*

| tool | what it does |
|---|---|
| `full_scan.py` | Structural scan of Track 2 for every `0x1E<body>0x00` that decodes and is message-shaped → `build/messages_full.tsv`. |
| `strict_scan.py` | **The record model — one home.** Token walk (`token_len`: 2 bytes only for an SJIS pair; markup is 1 byte), `body_end()`, `record_shape()` (an acceptance branch per measured case) and `scan_records()`, which the gate and the audit tools import. `--bin/--corpus` → `messages_strict.tsv` + `tr/recover.tsv`; reports the branch each record was accepted by. 5,817 records / 0 overlaps on `build/t2_vwf.bin`. |
| `untranslated_scan.py` | **Build gate, no emulator.** Every record from `scan_records()` must be corpus-covered, actually rewritten vs pristine, and free of SJIS/`$80-$9F`/`$1C`/`$1D` residue (DTE codes `$A0-$F7` excepted; EDC/ECC tails masked). Exits 1 for any record not in `build/tr/untranslated_allow.tsv`; `--write-allow` rebuilds that list from the CURRENT failures (so it shrinks as rows are translated), `--only-new` makes known failures fail too. Wired in as `disc_only_assemble.sh` step 3d. Report → `build/untranslated_report.tsv`. |
| `empty_guard.py` | **No body may encode to nothing.** An English that is only `{1A}`/`{1B}` costs 0 bytes, so every budget test passes and the game opens a BLANK box (the chest-softlock shape). Replaces such rows with a visible `(NO TEXT)`, logs them to `build/tr/empty_english.tsv`, exits 1 without `--fix`. Wired as `rec_assemble.sh` step 0b; `dte_gate` asserts the same thing independently. |
| `markerless_guard.py` | **No marker-less row may overwrite a VM script.** In the `1E`-less class a "body" can be `E0 xx` opcodes with the string on their tail, and the engine points INTO the block — writing English over the head kills the script and leaves the pointer in `0x20` padding (this WAS the chest softlock: `0x231AE7`, pointer `0x231AF5`). Fails on any row whose body starts with `0xE0`; `--quarantine` moves it to `build/tr/markerless_rejected.tsv` with a reason. `rec_assemble.sh` step 0c. |
| `markerless_enumerate.py` | **The enumerator for the `0x1E`-less class** (the pump can be handed a bare pointer). `--scan-image` walks the pristine track for `1B 00`-terminated bodies and emits `--out` (work list, one row per body) and `--ledger` (one row per OCCURRENCE: `offset head kind string_bytes slot_bytes status why candidates ja`). `kind` = `plain` (every byte is a token the pump draws, translatable as-is) / `script` (head MEASURED, writable in place) / `quarantine` (opcode bytes, head unproven, stays pending). Measured heads come from `build/tr/markerless_heads.tsv` (`--heads`); `--state <ggs>` enumerates a loaded scene instead. |
| `head_measure.py` | **The only authority for a script block's head.** Locates the block's bytes in CDRAM, reads the block's own `E0 hi lo` text pointer (BIG-endian: `e0 b0 d2` = `$B0D2`) and reports `head = operand - base`; the chest measures **14** at CDRAM `$85:$B0C4`. `--write-heads` appends to `build/tr/markerless_heads.tsv`; `--table-walk` prints why `$2834/$2864` is NOT the authority (at rest it holds `start+slot` = `$B0E2`, the terminating `00`; unused slots hold stale code). Needs a `.ggs` with the scene loaded, not a breakpoint. |
| `script_ptr_scan.py` | **Triage for the `E0 hi lo` pairings inside marker-less blocks** (1,241 operands in 322 bodies). Classifies each operand `SELF` (inside the block, a provable head) / `TEXT` (lands on a text run in a loaded bank, so the text is ELSEWHERE and that offset is what to translate) / `CODE` (a cue or jump, never write there) / `OUT` (not a CDRAM address). `--show TEXT\|CODE` lists a class; `--write-heads` feeds provable `SELF` heads to the measured-heads file. |
| `vm_head_scan.py` | **Classifies the 469 'quarantine' blocks by whether the text start marks ITSELF** — a `0x1E` box marker (an ordinary record; the opcode prefix is left untouched) or an `81 97` name call (marker-less text). No VM decode needed for those: measured **136 + 27 = 163 writable**, leaving **306 true unknowns** (no self-marking start in 64 B). `--self-test` reproduces the two MEASURED heads (14, 6). A VM opcode-width walk to a `B0` terminator was tried and rejected: `0xB0` is also a katakana glyph, so it ends inside text. Output: `build/tr/quarantine_textstart.tsv`. |
| `slab_measure.py` | **Measures loaded slabs** — contiguous disc ranges copied into CDRAM. Anchors come from each state's own CDRAM; grouped by constant `cdram − u(disc)` in **user-flat** space (the loader strips the 16+4+8-byte sector overhead, so raw-offset deltas break at every boundary), then every span is **byte-verified** against the user-data stream (this rejects packed text buffers, which satisfy the delta relation too — 9×107-member false slabs in one battle state). `--self-test` reproduces the hand-measured `0x12A1B3` slab (30 bodies at `$A953`); `--write-targets` rewrites `quarantine_targets.tsv` without `bank`, adding `slab`/`in_any_slab`. Measured: 307 spans / 23 states, coverage 5/337. |
| `pointer_crawl.py` | **Measured heads from a savestate** — the method that works: drawer pointers are 16-bit LE values in WRAM inside the loaded block (`head = ptr - base`). Locates each ledger body once, maps values by binary search; `--self-test` reproduces 23 heads on `battle_attack_drawn_jp` (incl. `0x135E4D` head 10). Never calls `image_bodies` (O(n^2) hang). Breakpoints do not fire on this emulator — this is the instrument. |
| `vm_isa.py` | **The script VM instruction set** recovered from the interpreter (bank `$82`, dispatch `$8065`, 3-byte descriptor table at `$85D5`; 182/256 opcodes). `--self-test` reproduces both measured heads (14, 6); `--scan` gives candidates only — a boundary still needs a pointer to be a head. Use it as a **validator**, not a finder. |
| `subst_gate.py` | **Build gate: the substitution STRUCTURE survived** (wired as step 3e). Tokenises the pristine JP body and the DTE-expanded build body: name `81 97 82 xx` (4 B), entities `81 97 10/11/12` (3 B), bare `10-12` (which DRAW digit glyphs ０..９, so a bare byte is a defect only where the EN exceeds the JP's own count), literal `@`. Fails on a per-type shortfall, a bare byte the JP does not carry, and a literal `@`; REPORTS extra calls. Units = corpus + `ui_strings` + `short_records` (3,000+ marker-less table rows are excluded: packed term tables bury the signal). `--work` mode gates a merged work TSV pre-build; `--self-test` proves the walk 9/9. Triage 2026-11-30: 20 units + 43 marker-less battle texts × ~75 copies, not the 103 the old byte test claimed. Fixes: `build/tr/archive_superseded_2026-12-01/draft_subst_fix.tsv` (56 rows; corpus rows also in `draft_manual_zzzzz_subst_fix.tsv`, copies expanded into `draft_markerless_rec.tsv`). Spec: `scanner_notes.md` §9.5-9.6. |
| `ui_string_scan.py` | **The THIRD record kind: `00`-terminated UI strings** (menus, commands, system labels) — a bare `00`-terminated string has no `1E` and no `1B`, so neither other walk sees it. Finds runs of 3+ consecutive pure-text strings inside one sector; skips entries ending in `1B` (those are the marker-less class); skips the boot sector (see `protected.py`). `plausible_text()` + a table-level cleanliness gate (`CLEAN_FRAC`) drop split-pair fragments — `狂ロ`, `う<73?>`, `{1B}ぼけイ`, `ミロミロ京ヲ` — while keeping two-glyph labels (`魔法`, `防御`); without them 402 junk rows sat in the work list and the class looked three times bigger than it is. Found the battle command table (`魔法/逃げる/道具/影の戦士/防御` @ `0x0A45B1`, loaded at CDRAM `$83:$A201`) and the system menu (`0x0B6C98`). `--out` = per-entry ledger for the gate, `--work` = translation work list, `--grep <text>` = locate one. Measured 2026-11-28: 910 tables / 30,183 entries / 373 distinct texts. |
| `markerless_expand.py` | **Expand one marker-less translation to EVERY copy, and put the terminator back.** Lanes answer with `{1B}`, which `enc_body` DROPS (fine for a `0x1E` record, fatal for a marker-less body where the `0x1B` ends the message) — this converts it to the raw `[1B]` and appends it when the slot ends in `0x1B`. Then emits one row per ledger occurrence (the battle families run 70-77 copies; a text-keyed draft leaves every other bank Japanese). Accumulates into `build/tr/draft_markerless_rec.tsv`. (`ext_expand.py` is the same idea for the retired ext pipeline — marked-record slots only — so it cannot run on this class.) |
| `tr/ui_expand.py` | **The same idea for the UI class, where the duplicates were the real gap.** One UI answer → one row per writable copy: byte-identical, `00 <body> 00`, wholly inside one sector's user area. Measured 2026-11-29: the name/stat table (`トモホン…攻撃力`) exists **77 times**, one per scene bank, and `攻撃力` has 152 byte-identical occurrences of which 77 are `00`-terminated — the other 75 are prefixes of longer text and writing them corrupts the host string. 23 answers → 480 write sites. |
| `tr/fix_kind_drafts.py` | **Re-shape drafts whose KIND disagrees with the image.** The kind comes from the disc (`pristine[off] == 0x1E` = a marked record), but a marker-less work list carries a leading `\n{1E}\n` page token and a `[1B]` terminator. On a marked record both are wrong: `0x1B` counts as a control byte, and the leading token splits off an EMPTY first page that `page_bad` rejects. Called from `rec_assemble.sh` **after the merge** — the offenders arrive from different files among the 133 drafts and the merge is first-wins. 438+10+244 rows so far. |
| `ask_lanes.py` | Ask one question of the free lanes (`gemini` `gemini-3.1-flash-lite`, `nous` `tencent/hy4-flash:free`) and save one file per lane under `build/model_reviews/<tag>_<lane>.md`. Used for second opinions on the fitter's rules (`model_reviews/q1*.md`); a lane's arithmetic is still checked against a measurement. |
| `tr/polish_collect.py` | **Monotone answer store for a polish pass.** Only answers that PASS `tr_api.problems()` are recorded, and nothing is ever removed, so a later/worse lane run cannot trade a good row away (measured: a third pass returned 0/7 twice). Also emits the residual chunk list, with the best answer so far as the draft. |
| `ext_run.sh` | Resumable 34-batch translation driver over the 1,294 distinct texts (`tr_api.py`). |
| `ext_expand.py` | Expand one translation to all its duplicate bodies; strips echoed `{1A}`/`{1B}` markers; writes `dialogue_msg_ext.tsv`. |
| `ext_assemble.sh` | The whole chain (merge → `dte_fit` → budget gate → insert → indent → DTE patch → `dte_gate`) to **parallel** artifacts, leaving the release path untouched. |
| `tr_merge_all.py` | Per-batch drafts → one TSV + coverage (manual overrides win); used for both corpora via `--corpus/--glob`. |
| `tr_damage.py` | Grade fitted rows against the draft: shrunk / fragment / stub / lost-line. Run it on the ext fit too. |

## Recovery build (2026-11-27, late)

*the last uncovered bodies — the release path since this run (`build/recovery_notes.md`)*

| tool | what it does |
|---|---|
| `rec_work.py` | Rescan with the var-aware `strict_scan.decode_body`, group records into runs, emit the write units (`tr/recover_work2.tsv`, `tr/recover_work2.map.tsv`, `batches_rec/`). Drops any unit whose live span is not a writable slot (sector boundary / dropped neighbour) to a fixpoint. |
| `rec_run.sh` | Resumable driver over the recovery batches → `tr/draft_rec_NNN.tsv`. |
| `rec_fold.py` | Answers + `tr/defect_fixes.tsv` → `dialogue_msg_rec.tsv` (3,951 rows) and `tr/draft_manual_rec.tsv` (highest precedence for `tr_merge_all.py`); re-pages merged units whose answer dropped `{1E}`. |
| `rec_assemble.sh` | The release build: merge → `dte_fit` → budget gate → insert → indent → DTE patch → `dte_gate` → `t2_en_dte_rec.bin`, `dte_table_rec.bin`, `card_dte_rec.pce`. `dte_assemble.sh` delegates here. |
| `rec_en_memory.tsv` | `ja<TAB>en` for every translated unit, so a re-scan that moves or retires a representative offset cannot lose a translation. |

## Title-menu labels (2026-11-28, diagnosis)

*the `START` / `CONTINUE` labels — mechanism and root cause in `build/title_labels_notes.md`*

| tool | what it does |
|---|---|
| `labels_patch.py` | Translates the code-bank UI strings the `$76FE` drawer renders, in place: the two menu labels (`82 72`(`Ｓ`) → `53 82`(`S`), per character) and the YES/NO prompt (`はい　　　いいえ` → `YES` + 2×`$81 $40` + `NO` + space, still 8 glyphs / 16 B, which also moves `NO` 125 → 139). It also owns `PROMPT_CURSOR_PX` — the `$76FA` per-option pen table, currently `30 02 60 02` (pens 80/128, both fineX 0) — and the prompt's column immediate (`$767B`: `ldx #$05` → `#$3C`). Length-neutral, asserts `len(out)==len(src)`; `--check` reports offsets and writes nothing. Runs in `disc_only_assemble.sh` step 3b, so edit the constants here, never the image. |
| `extra_records_patch.py` | **Superseded stopgap** (2026-11-28: the walk now models `0x22C0FB`, so it is ordinary corpus work). Writes English into a known record in place, keyed by the JP body bytes; asserts `len(out)==len(src)`, refuses a slot that crosses a sector boundary, pads with `$20`, keeps `1A` tags. One entry (`0x22C0FB`), `--check`-validated, never applied. Use the corpus path, not this. |
| `item_names_patch.py` | Translates the item/equipment name table — **all 156 copies** of the packed block at `0xABC1E` (one per scene bank, `0x12600` stride) — into length-preserving ASCII, space-padded so every following entry keeps its offset. 93 names × 156 copies = 14,508 slots, 0 over budget. Entries are keyed by JP BYTES (one bank's entry 78 is a variant), `--check` reports only, `--pair` writes the legacy 2-byte-per-glyph form (and overflows, which is why the drawer's narrow mode exists). Runs in `disc_only_assemble.sh` step 3c. |
| `price_row_patch.py` | **DISABLED — do not enable without reading this.** Finds the unique `82 C2 20 FE 76` site (`0xA1B55`, context-checked against the `$3868` pointer + `$3539 = 2`) and rewrites `clx`/`cly` as `ldy $70` to put a price on its item's row. Measured truth: that site is the **equipment/status** draw, not the shop list — patching it changed nothing in a shop and would have moved the equipment screen. The shop list's price was never a layout bug (`$81 $40` cell advance — see `disc_glyph.asm`). Kept as a gated, pattern-located tool; commented out of `disc_only_assemble.sh` step 3c. |
| `column_table.py` | Scales the 30-byte `$6DE9` column table (file `0x99B09`) from 12 px CELL indices to PIXELS, because the VWF pen `$7B` is pixels — without it every `$FB` record of a cooked stream draws at the first record's x. Length-neutral, `--check` reports; runs in step 3b next to `labels_patch.py`. Detail: `title_labels_notes.md` §seventh session. |
| `plain_label_patch.py` | Writes **11 short menu labels as plain ASCII** (battle commands `0x0A45B1`, MODE panel `0x0B6C98`) because the cooked `$FB` drawer (`$6DCE`) does not expand DTE codes and renders them as holes (`Mag`→`M`, `Message`→`Mse`). Also translates four untouched MODE rows (`WorldMap`/`Slow`/`Normal`/`Fast`). Refuses a slot that is too small or lost its `0x00`. **Runs in `disc_only_assemble.sh` step 3b/6a, BEFORE `edcre`** so EDC/ECC cover the final bytes. Plain bytes are what the drawer's narrow mode needs — that mode now exists (computed in `disc_glyph.asm`, see `dte_draw_paths_notes.md` CORRECTION 3), and these labels draw whole words (MODE panel confirmed on screen 2026-11-29). |
| `battle_fight_patch.py` | Battle command slot 1 (`戦う`) is the one grid label still raw SJIS (>= `$80` blanks under our font). Its 5-byte slot cannot hold `Fight\0`, so it packs the adjacent `Mag ` slot together with it — `90 ED 82 A4 00 | 4D 61 67 20 00` → `Fight\0Mag\0`, 10 B in / 10 B out — and repoints the **6** copies of the battle-row stream from `$A201` to `$A202`. Length-neutral, asserts the copy count, idempotent, `--check`; runs in step 3b **before `edcre`**. Measured: `Fight` 36 px in a 48 px column. Detail: `junk_and_pitch_notes.md` §4-5. |
| `pitch_measure.py` | **Measurement, not a patcher.** Enumerates every cooked `$FB` stream in an image and judges each record's column width: `arg` is the JP cell count + 1 (validated against the **JP** track — our slots are patched, so validating against ours rejects every stream), a record owns `12*arg` px and the next column starts `12*(arg+1)` px along, and a label "overflows" only past that span. Auto-fits the per-bank text base from NUL-terminated runs in the code region, dedupes suffix and duplicate-page copies, and measures with `reinsert.line_width` (the 192 px gate's own function). `--tsv` for the report. Detail: `battle_menu_notes.md` + `junk_and_pitch_notes.md` §5. |
| `mode_item_patch.py` | MODE panel row 0 (`道具`) is drawn as **text from the tile row's own bytes** at `0x0B6C93`, so it cannot be rewritten in place (those bytes are also the field menu's どうぐ tiles). This repoints the single `$FB` record at `0x0B6C70` (`21 FB E3 DA 03` → `21 FB 57 DB 03`) at `Item\0` written into the zero fill at `0x0B6D07`. One copy in the image; idempotent; `--check` reports; runs in step 3b **before `edcre`**. Detail: `dte_draw_paths_notes.md` CORRECTION 3. |

## Harness, states, emulator

*headless mednafen host, savestate conversion, the state-side code patch*

| tool | what it does |
|---|---|
| `pceharness.py` | Minimal headless libretro host for PC Engine CD QA. |
| `rzip.py` | Unwrap a RetroArch RZIP savestate into the raw libretro serialize blob. |
| `transplant.py` | Transplant a savestate from a different core build into our known-good layout. |
| `gate_state_code.py` | Apply vwf_patch's state-mode code patch to an already-converted savestate. *(library)* |
| `vram_tiles.py` | PCE VRAM tile decoder and contact sheet generator. |
| `ram_text_banks.py` | Scan a `.ggs` state's WRAM/CDRAM for SJIS text banks — player/enemy/item name buffers, with the measured Monbit offsets labelled. |
| `live_english2.py` | Live English test on a real mid-typewriter savestate. |
| `fontpatch_test2.py` | Plan A prototype v2: let EX_GETFNT fill the buffer, then overwrite it with our glyph. |

## Rebuild from scratch — verified 2026-11-28

Three commands reproduce the shipped artifacts from `t2_vwf.bin` with nothing else present; run after
pruning `build/` and every intermediate is recreated:

```bash
bash build/rec_assemble.sh          # fit -> compress -> insert -> patch -> gate (4121 rows, 0 failed)
python build/disc_only.py           # bank68.bin, bank68_install.bin, baseram.bin (IPL installer)
bash build/disc_only_assemble.sh    # -> t2_en_disc.bin + monbit_disc.cue; cold-boots on the stock card
```

Expected hashes (all four reproduced byte-for-byte on 2026-11-28):

| artifact | hash |
|---|---|
| `dte_table_rec.bin` | sha1 `1c83f951c917bfc8a20a0644888945f58eefd438` |
| `t2_en_dte_rec.bin` | sha256 `dc60dd10521fef02…` |
| `card_dte_rec.pce` | sha256 `2fb0293f9d9166d8…` (sha1 `7a1fe1d8…`) |
| `t2_en_disc.bin` | sha256 `3c44433f5b4ec909…` (was `10b156c0…` before the 2026-11-28 label fixes) |
| `release/monbit_disc_only_3c44433f.bps` | 302,928 B, sha256 `bdf83f37…` — the current release patch |
| `release/monbit_disc_only.bps` | 302,421 B, sha256 `cd3e0623…` — the earlier shipped patch (pre-label-fixes) |
| `column_table.py` | `--check` reports the `$6DE9` table state; cell-index form vs pixel form |
| `item_names_patch.py` | `--check` reports the 156 copies / 14,508 slots / over-budget count without writing |
| `price_row_patch.py` | `--check` prints the `82 C2 20 FE 76` site it would patch — which is the EQUIPMENT draw; the tool is disabled on purpose |
| `measure_capture.py` | measure a **RetroArch/PCE window capture or F8 screenshot** in native pixels: finds the game image inside window padding, prints white-ink runs per band — how the JP-vs-ours label/cursor comparisons were made |
| `grab_window.ps1` | PowerShell: capture a live window's client area to PNG (`-ProcName retroarch`), so an emulator running on the desktop can be measured without touching its state |

`disc_only_assemble.sh` applies the code patches itself (steps 2–3), so it needs no separate patch pass.
`disc_only_patch.py` is a standalone image-side site patcher; against an already-patched image it prints
`shift site: pattern not found` and changes nothing — that message is not a build failure.

## Rules that live here

- **Only three full-size images belong here** (`t2_vwf.bin`, `t2_en_dte_rec.bin`, `t2_en_disc.bin`);
  every other image is a regenerable experiment output — delete it when the experiment ends. The
  2026-11-28 sweep removed 112 of them (1.62 GiB) plus the two dead-path artifacts `t2_en_dte.bin` and
  `card_dte.pce`, recording name/size/sha256 for each in `archive/artifacts_removed_2026-11-28.md`.
- **Doc history is generated**: `python tools/history.py` (repo root) writes `CHANGELOG.md` and the
  revision block at the end of each core doc from `git log --follow`. Never hand-edit inside the markers.

- **`src_bytes` comes from the image**, never from a TSV column: `slot_audit.py` / `reinsert.py --recheck-n`.
- A savestate restores the game **code** as well as the script: `gate_state_code.py` re-applies the patch.
- Harness card: `--sysdir build/vendor/carddir`. `vendor/sysdir` is the old 8x12 card and freezes the VWF pump.
- **A DTE image needs its matching DTE card**: `--sysdir build/vendor/carddir_dte` (release) or
  `carddir_dte_ext` (extended). A stale card renders a correct image as real glyphs in nonsense words.
- `@[nn]` / `@M` in an English cell is the raw 2-byte name marker (`0x40 <index>`), not literal text — check
  the image bytes before "repairing" it.
- Proofs that must keep passing: `slot_audit.py` (1416 rows / 92,096 B / 0 mismatch / 0 overlap / 450 nested)
  and `reinsert.py --tsv build/tr_proof12.tsv … --recheck-n --fix-edc --verify` (12/12, edcre PASS, verify PASS).

<!-- history:begin -->

## Revision history

Created `2026-11-27` in `5711b95`. Every later change is listed below;
the commit subject states what changed and why. Generated by
`python tools/history.py` from `git log --follow` — do not hand-edit.

| date | commit | change |
|---|---|---|
| 2026-12-22 | `c7266a9` | s84+s85: party names/battle width/menu rows + repo reorg/gate cleanup + ATTR-PAGE-1 fix |
| 2026-12-06 | `3ddfc7a` | housekeeping: correct the $A700 'free space' rule, table addresses, gate premises |
| 2026-12-06 | `340e871` | docs: session 39 - name-entry Latin grid facts, rules, address map |
| 2026-12-06 | `e951e9f` | s38: declared-range gate (PA-2 body stage) + handoff |
| 2026-12-06 | `6810552` | s37 handoff + docs audit (dead paths, closed rows, wrong counts) |
| 2026-12-06 | `0d35641` | skills: git-tracked map (build/SKILLS.md) + gate; index the 14 orphaned geargrafx references |
| 2026-12-06 | `84ea2cb` | s37 handoff: entry docs point at every new note and tool, FILEMAP current |
| 2026-12-06 | `a0efcda` | docs+tooling: one page-break cost, un-stale the notes, guard the stage edge |
| 2026-12-01 | `76ee698` | translate: 1,458-row word-loss queue down to 21 (6 unmerged), fragment gate derives its pairs, 0x7D7538 slice bug |
| 2026-12-01 | `70e9adb` | agents: six durable rules from session 17, and patch the bypass line that is no longer true |
| 2026-12-01 | `a409e2a` | handoff: session 18 procedure + a 12-check build-tool self-test |
| 2026-12-01 | `22a7185` | docs: apply the gemini doc audit (AGENTS ui_msg_patch + hash claims, doc map, snapshot markers) |
| 2026-12-01 | `257a1f0` | build: consolidate the working set into one frozen corpus.tsv (+ provenance), archive 81 dead drafts |
| 2026-12-01 | `ef04b66` | docs: reconcile every live doc against the code; index the gates that were invisible |
| 2026-12-01 | `e218227` | docs: regenerate CHANGELOG + per-doc revision histories and the KG index after session 17; keep the CHANGELOG preamble |
| 2026-12-01 | `fc60e57` | docs: session-17 handoff, state, notes and durable facts; kickoff banner; README index |
| 2026-11-30 | `75d48ab` | session closeout: handoff 15, NEXT/AGENTS/TASKS updated, tool inventory audited, skills patched |
| 2026-11-30 | `05dacf7` | slab_measure: user-flat spans, byte-verified (307 spans / 23 states, coverage 5/337) |
| 2026-11-30 | `43bb327` | vm_head_scan: 163 of the 469 quarantine blocks need no VM head at all |
| 2026-11-30 | `cf82e25` | docs: correct the substitution-integrity framing in the docs a session reads first |
| 2026-11-30 | `de7ebd5` | Session 13: short-record class gated+written, 00-headed class closed, substitution-integrity defect found, slab model measured, build frozen |
| 2026-11-29 | `82405fb` | docs: session-10 state everywhere it is read (AGENTS, handoff_prompt, README index, fit plan) |
| 2026-11-29 | `bf87a3c` | review pack: rough local-MT draft for every untranslated string, with the polish pass wired |
| 2026-11-29 | `d12ecc5` | docs: regenerate revision histories and CHANGELOG (16 docs) |
| 2026-11-29 | `c9b6374` | notes: knowledge graph + local FTS index + fresh kickoff |
| 2026-11-29 | `a1766af` | docs: handoff audit - live sections rewritten to build 88de89a9 (intro, NEXT TASK, pins, verification); name-buffer static negative recorded |
| 2026-11-29 | `cd467b1` | docs: coverage snapshot (build 88de89a9) + prior-art tools for the last steps; regenerate histories |
| 2026-11-29 | `9b498a8` | fix: runtime marker is 81 97 (full-width ＠), not ASCII @ — elder speech verified on screen |
| 2026-11-29 | `8b41b2b` | docs: index build/junk_and_pitch_notes.md everywhere (AGENTS map, README rows, TASKS 0', dte CORRECTION 4, battle notes, kickoff) + kickoff pins d2bb7659 |
| 2026-11-29 | `b09dc47` | battle: measure the cooked-row pitch (no overflow), land 戦う->Fight, trace the junk box |
| 2026-11-29 | `b37986a` | docs: field menu is a 5x2 tile grid with a spanning bottom cell (user-confirmed); pitch job is the cooked-text screens only |
| 2026-11-29 | `89ac442` | docs: regenerate revision histories |
| 2026-11-29 | `8f9fe8c` | docs: handoff sweep for the sixteenth session - pins, kickoff prompt, README row, verification numbers, BPS request |
| 2026-11-29 | `93ba7bb` | docs: propagate the 2-byte-advance correction to every doc that carried the old claim |
| 2026-11-29 | `b8c0c09` | handoff: heavy notes for the three workstreams; elder marked UNCONFIRMED |
| 2026-11-29 | `c0fdf42` | ram: inventory text the game composes at runtime (the 'Magura' class) |
| 2026-11-28 | `ba7a3fa` | boot: track LBA 0 is System Card-verified - never write it (4fd78483 shipped LOAD ERROR) |
| 2026-11-28 | `1100445` | handoff: next task is FINISH THE UI-STRING CLASS (writer exists, 498 shipped) |
| 2026-11-28 | `27f6d7e` | ui strings: 498 written through the build (27236 -> 27803 rewritten, 2975 JP left) |
| 2026-11-28 | `0b7ce54` | local lane: size the split to max_tokens (rows/request <= ~60), not to slot count |
| 2026-11-28 | `dba2897` | local lane: use the Q4 build and name the model (Q8 halves throughput for no gain) |
| 2026-11-28 | `463e571` | ui strings: tiles are a later phase (not out of scope); wire draft_ui_rec.tsv into the build |
| 2026-11-28 | `b5f4315` | tasks: JP A/B action for the filler-slot boxes + untranslated registry from the live pass |
| 2026-11-28 | `52ebd23` | junk probe #2: X=07 -> $B6D5 lands on 0xFF filler; the real record 28 bytes later is translated |
| 2026-11-28 | `2c134c4` | notes: the $2834/$2864 table has non-message slots; junk box is not a text bug |
| 2026-11-28 | `a45e79d` | in-game proof PASSED on fb3b8c88; name marker @M recorded as open |
| 2026-11-28 | `e05f28f` | clean rebuild PROVEN: dirty tree -> same pins, and the body-vs-disc gate trap |
| 2026-11-28 | `27bd31e` | handoff: ready for a clean three-kind rebuild on a fresh session |
| 2026-11-28 | `2f597cf` | battle text: 9094 marker-less copies translated via the local lane; UI strings become the third record kind |
| 2026-11-28 | `27e4efe` | docs: regenerate revision histories for the marker-less measurement work |
| 2026-11-28 | `b3fb0b4` | marker-less: head split is a MEASUREMENT, and the class is gated |
| 2026-11-28 | `1dbd731` | docs: true pins for the played disc + BPS request refreshed (handoff-ready) |
| 2026-11-28 | `58713e0` | docs: full marker-less handoff - the script-block trap, why scanner+gate cannot see the class, the fix order, and the local-model route |
| 2026-11-28 | `db73237` | chest softlock SOLVED: a marker-less row overwrote a VM script (opcodes + string tail) |
| 2026-11-28 | `0cf25ea` | docs: regenerate revision histories for the local-lane translation pass |
| 2026-11-28 | `58d829f` | translate the 618 surfaced records on the local lane; guard empty English; corpus 4,021 -> 4,639 |
| 2026-11-28 | `336c389` | docs: regenerate revision histories for the scanner/gate work |
| 2026-11-28 | `4c9ff6f` | scanner: one record model (5,162 -> 5,817 records, 0 overlaps) + untranslated_scan.py as a build gate |
| 2026-11-28 | `d3a7804` | handoff: the coverage claim in the intro now says the denominator is wrong (1A-tag records are unmodelled) |
| 2026-11-28 | `ab9de44` | docs: scanner_notes.md (the 1A-tag scanner gap, the gate to add, the stopgap) + handoff refresh - pins unchanged, 0f scanner-first and 0g chest softlock logged, README tool index updated |
| 2026-11-28 | `ea4ce57` | tasks: SCANNER FIRST - strict_scan misses records carrying 1A tags (village-exit NPC at 0x22C0FB is absent from the corpus and draws JP junk); add the stopgap extra_records_patch keyed by JP bytes |
| 2026-11-28 | `233a30d` | docs: new NEXT TASK - whole-script cleanup plus a mechanical junk hunter (ui_string_census + junk_hunt); record the pump's MPR5 swap fact and the junk-vs-blank distinction |
| 2026-11-28 | `0238633` | release: cut monbit_disc_only_3fa4799b.bps (696,389 B) from the pristine Track 02 and verify it with apply+cmp - the current disc, approval logged |
| 2026-11-28 | `58acc60` | docs: final consistency pass - AGENTS status line, TASKS header, build/README labels_patch entry (owns PROMPT_YESNO + PROMPT_CURSOR_PX); regenerate histories |
| 2026-11-28 | `a293b70` | docs: pre-handoff sweep - tenth-session verification results, pin lineage, stale-pin and dangling-ref scans, 3 new rules, AGENTS historical-path annotations, coverage re-verified 5145/5162 |
| 2026-11-28 | `d80dd25` | prompt: final cursor pens 80/128 (30 02 60 02) - fineX 0 kills the sliver and matches JP's 5-6 px lead; disc 3fa4799b, measured 80-85/92-114/140-154 with one cursor |
| 2026-11-28 | `5e51b80` | prompt: put both cursor pens on fineX 4 (44/92) - a pen at fineX 6 (46 -> 78) drew the arrow as a 3 px sliver on alternate blink frames; disc a1268379, gates green |
| 2026-11-28 | `63a8ef4` | handoff: tenth-session pins and the closed cursor item - 7d927856 is CURRENT, 0e-a carries the measured caller, H.5/H.6 refreshed, release request re-cut for this pin |
| 2026-11-28 | `c014768` | docs: regenerate revision histories and CHANGELOG after the YES/NO prompt fix |
| 2026-11-28 | `fad3382` | handoff: ready for a fresh thread - intro says the names are DONE and verified, the live queue is 0e, and section 8 tells a no-local-models session to drop every llamacpp lane |
| 2026-11-28 | `3085d32` | docs: regenerate revision histories and CHANGELOG for the ninth session |
| 2026-11-28 | `ec56f5e` | docs: ninth-session sweep - $8140 full-cell fact + panel draw map in AGENTS/NEXT/TASKS/audit/renderer/README/handoff, current pins 6566877 with no release (approval pending), price_row_patch marked disabled, column_table --check needs the image arg |
| 2026-11-28 | `8c1f86a` | docs(renderer): the $76D8 cursor drawer spec (table is per-OPTION, erase string $76F2 vs arrow $76F6) and the shop price path ($DD9E builds full-width digits at $3870, drawn with Y=0 and $3539=2) - both remaining placement defects recorded with their open questions |
| 2026-11-28 | `a7a95d2` | item names: all THREE per-bank tables (consumables 58 + worn 24 + equipment 94 = 176 names x 156 copies); per-copy walk for the shorter variants; prior-art comparison recorded |
| 2026-11-28 | `9925794` | advance2: narrow mode also requires two ASCII bytes ahead - the game keeps raw SJIS at $38A5 too (measured: 元気のコケ), and drawing it 1 byte at a time leaked trailer bytes as the item panel's 'C   R P' first row |
| 2026-11-28 | `963fe3b` | docs: regenerate the per-doc revision history after the item-name work |
| 2026-11-28 | `cad876b` | item names: translate all 156 copies of the 0xABC1E table; advance2 goes 1-byte in the $38A5 name buffers |
| 2026-11-28 | `635037e` | handoff: finish it - four text paths, H (UI-string class answered), retract the $4F cook conclusion, 4 new rules, open work reordered, current BPS verify, reconciled the 'no free space' non-conflict |
| 2026-11-28 | `83da436` | docs: the ccc6f97d BPS note no longer says 'cut a fresh patch from af8963d6' (both superseded) |
| 2026-11-28 | `c8e0955` | docs: full sweep after the label work - new $76FE spec, current pins, history banners, 3 new rules |
| 2026-11-28 | `ff7f12f` | labels: fit the YES/NO cursor columns ($76FA) to our layout, and cut the release patch |
| 2026-11-28 | `6cf327a` | labels: move the YES/NO prompt off the row marker (caller immediate $767B: ldx #$05 -> #$3C) |
| 2026-11-28 | `4199f24` | audit: code-bank UI text class (item/equipment name table at 0xABC1E draws blank in shops) |
| 2026-11-28 | `e4075fb` | labels: translate the YES/NO confirmation prompt too (はい　　　いいえ at $7689) |
| 2026-11-28 | `217de50` | release: build monbit_disc_only_ccc6f97d.bps (302,842 B) and re-verify it by apply+cmp |
| 2026-11-28 | `39c1109` | build/README: index column_table.py and note both label steps run in the assemble step |
| 2026-11-28 | `e7b73cf` | title labels: fix the $6DE9 column-table unit and ship the ASCII labels; document why the RTS got there |
| 2026-11-28 | `1380dcf` | title labels: root cause is a mid-routine RTS - $771C site patch cut the $76FE string loop after one glyph |
| 2026-11-28 | `e198bad` | docs: regenerate the per-doc history tables after the handoff refresh (tools/history.py) |
| 2026-11-28 | `6085da2` | docs: regenerate history for the dead-path cleanup |
| 2026-11-28 | `e2cce68` | chore(build): drop the v1 card-path artifacts and record a verified rebuild chain |
| 2026-11-28 | `793126c` | docs: regenerate history now that the cleanup commits exist |
| 2026-11-28 | `cdde181` | docs: dated revision history for every core doc, plus artifact-retention rules |
| 2026-11-28 | `119f709` | handoff: label root cause in NEXT/TASKS/AGENTS/handoff; mark the cursor, sprite and 16px-blit leads dead in every doc |
| 2026-11-27 | `7413eaf` | Recovery build green: sector-boundary fix, 3,951 rows, release package rebuilt and hash-verified |
| 2026-11-27 | `7254852` | docs: resync to the extended build; ignore RAM dumps and run fragments |
| 2026-11-27 | `5711b95` | build/: prune output, archive 25 dead tools, add the index; tool + rule fixes |

<!-- history:end -->

## Session-9 tools (bulk translation + local runtime)

| tool | what it does |
|---|---|
| `build/tr/m9_make_work.py` | builds the marker-less work list from the ledger (`status==JP`, budget = smallest slot across copies) plus the junk allowlist and the unreadable-glyph review list |
| `build/tr/m9_run.sh` / `m9_redo_run.sh` | lane drivers: one process per chunk, 4 at a time, resumable |
| `build/tr/m9_merge.py` | re-validates every answer, keeps a MONOTONE store (`m9_answers.tsv`), emits the redo list chunked by character budget |
| `build/tr/m9_repair.py` | deterministic placeholder repair (only where the mismatch is exactly explainable) |
| `build/tr/m9_review_pack.py` | **the handoff artifact**: `build/review/mt_rough_{m9,ui}.tsv` + the work order README |
| `build/tr/m9_polish_make.py` | turns the review pack into `--polish` work files (MT draft in column 5, chunked) |
| `build/mt_local.py` | local NLLB-200 int8 JA→EN via CTranslate2 — no torch, 8 rows / 2.5 s CPU. Rough drafts only |
| `build/hermes_presets_replan.py` | regenerates `runtimes/llamacpp/presets.ini` with the app's own planner (run with the Hermes venv python) + how to register a new local gguf |

Every `build/tr/m9_*.py` and `mt_local.py` refuses to write anything into the image; they produce TSVs.

## Session-17 additions (2026-12-01 — the pack/nested-`0x1E` class)

| tool | what it does |
|---|---|
| `fragment_gate.py` | **Build gate, no emulator** (wired as `disc_only_assemble.sh` **step 3c.5**). Some outside-record strings run past their sector's user wall (`offset + len == 2064`, then EDC/ECC) and continue at the NEXT sector's user start, where a *different* row writes them. Half a translation draws mixed English/Japanese and no byte gate sees it. The pair set is **DERIVED from the pristine image** (`fragment_map.tsv` + `offset + len == wall`, continuation length measured to its `0x00`) - never read from a hand table - and each half is judged by **decoding** the built image (`dte_compress.expand` vs `build/dte_table_rec.bin`) and comparing with the English we own measured by `dte_compress.encode_body_min`. Verdicts `paired` / `fragment-only` / `pair-only` / `untouched-accepted` plus `half-mismatch` (English that is not ours); writes `build/tr/fragment_pairs.tsv` as an **output** and **fails** on a one-sided write. **14 wall-cut slots, 13 live pairs: 6 `paired`, 5 `pair-only` (fragment half still JP: 0x3A101C, 0x3EDF4A, 0xC65A23, 0x9BAE2E, 0x8BA364), 3 `untouched-accepted` - FAIL, by design** (2026-12-01). |
| `outside_class_apply.py` | Writes the `00`-headed outside-record item descriptions (name + kana reading + effect line) whose text is CUT at the sector wall. Refuses the whole run on any structural/fit failure; now also writes **`build/tr/outside_refusals.tsv`** — slot, continuation span, that span's owner, the bytes there, the English — and honours waivers in **`build/tr/outside_refusals_allow.tsv`** (one `offset <TAB> reason` per line, only continuation-ownership refusals). |
| `ui_msg_patch.py` | **RETIRED to `--verify-only`** (`0fabc01`; wired that way at `disc_only_assemble.sh` step 3c/6c). It owned the three file-select message rows (`0x25042B` `Which file|to load.`, `0x25044D` `Loaded.`, `0x250456` `No load.`), but the corpus now writes them, so its JP anchor no longer exists and it aborted the disc build. It now reads each offset and reports `English (corpus-owned)` or `pristine JP (REGRESSION)`, never writes, and fails only on a regression. Do not restore the write path: it re-found the JP anchor to test idempotence, so it could never see its own work (the byte evidence is in `tr/session17_notes.md` §6). |

`reinsert.py --verify` also gained an **abort reporter**: `build/tr/verify_report.tsv` lists every failing
slot with reason, byte found / wanted, the row's first bytes and **every other row whose span covers that
offset**, plus a reason histogram on stdout. Read it before the build log's tail.

## Build gates, release and the word-loss queue (indexed 2026-12-01)

These were live but unindexed — the reason a reader could not tell which tool was the release gate.
Step numbers are `rec_assemble.sh` unless marked disc.

| tool | what it does |
|---|---|
| `verify_outputs.py` | **The release gate.** **39 checks** that the on-disk artifacts are CURRENT and CORRECT: hashes and sizes of the body image / disc / card, that the fitted work set is the one in the image, the DTE table round-trip, and that no pristine slot is claimed. **#39 is the STAGE EDGE**: the body image must be newer than every text-stage `.py` — without it a text edit followed by only `disc_only_assemble.sh` ships the OLD body and every other check still passes (that cost session 33 three build cycles). Run it before quoting any pin |
| `placeholder_scan.py` | **Gate, `rec_assemble` step 0d**, before the fit so the fitter never budgets a placeholder. Whole-cell / bracketed-segment / dash-clause match on the work TSV's `en` column only (`no machine draft`, `machine draft`, `todo`, `fixme`, `tbd`, `???`); malformed rows fail closed. |
| `selftest_build_tools.py` | **Run before and after any change to an assembler, the merge, the fitter, `reinsert` or a gate.** 12 checks, ~13 s: first-party `pycompile`, bash syntax, work-set shape (header/rows/empty), `corpus_snapshot check` + `fresh`, `pin_artifact check`, `placeholder_scan`, ledger atomicity, the bypass/snapshot/provenance guards, `verify_outputs` 39/39, `fit-compare` (snapshot fits byte-identically), and a dry run that must fail **only** on word loss. Exit 0 = OK to build; a FAIL means do not. `--quick` skips the two slow checks. |
| `pin_artifact.py` | `record` / `check` against `build/PINS.tsv` — sha256 + size + **that artifact's own mtime** + git HEAD for `build/tr/en_all_rec.tsv`, `build/t2_en_dte_rec.bin`, `build/t2_en_disc.bin`. `record` **refuses** to pin a disc older than its body; `check` compares **disk** mtimes, exits 1 on a moved/missing artifact or a stale disc, and `--strict-corpus` additionally requires the corpus pin to match the work set. `record` only after `verify_outputs.py` passes. |
| `page_sep_gate.py` | **Gate `page_sep` (gate 19).** Asserts on the **shipped body**, not on the TSV: every inner `0x1E` has a `0x0D` in front (a break directly after another break is a deliberate empty page and is allowed), and every line split on `0x0D` **only** fits 192 px. The engine does not reset the pen on `0x1E`, so a bare break drew page 2's first words past the box edge (192 rows). `--selftest` poisons a row and asserts it fires; its width count is informational until it agrees with `box_budget`. |
| `coverage_gate.py` | Report-only (assemble stage 7): proves every user-data byte of Track 2 is accounted for by some class, and lists prose that no record model books. |
| `tr/fit_repair.py` | Turns the fitter's damage queue (`en_all_rec.cfit.damage.tsv`, which now also carries the word-loss rows) into an auto-fixable set plus a lane work file. |
| `tr/corpus_snapshot.py` | **The work set, frozen into one file.** `snapshot` replays the exact step-0 chain (`tr_merge_all` -> `fix_kind_drafts` -> `empty_guard`, with the `--extra` list read out of `rec_assemble.sh`) into `build/tr/corpus.tsv` + `corpus.meta.json` (sha256, rows, git head) + `corpus.provenance.tsv` (which draft supplied each offset). `check` proves it equals `en_all_rec.tsv`; `fit-compare` proves it fits byte-identically; `fresh` refuses a stale snapshot. `rec_assemble.sh` uses it by default (`USE_SNAPSHOT=0` forces a full merge). |
| `tr/wordloss_queue.py` | Regenerates the word-loss queue from the CURRENT work set and fit — use it instead of trusting a stale sidecar. |
| `tr/wordloss_filter.py` | Drops word-loss repairs that are no longer needed (they rank last, so a stale repair silently ships a shortened line). A filter, not a fixer: it never shortens anything. |
| `use_state.py` | One command: a capture in `build/states_in/` → a state `pceharness --state` will load (the harness wants 418,951 B; a RetroArch `.ggs` is not one). |
| `scene_ab.py` | Multi-scene A/B: every captured state through the disc-only build (stock card) and the card build. |

Two files this session added that are **not** tools but are read as if they were:
`build/tr/en_all_rec.cfit.damage.wordloss.tsv` (`offset<TAB>lost`, informational sidecar) and
`build/tr/wordloss_queue_analysis.tsv` (the queue collapsed to one row per distinct English string —
1,458 rows are 175 strings, 1,290 of them ~12 templates ×75). The ledger's `.stamp`
(`build/tr/markerless_enum.stamp`) is a runtime sidecar written with the atomic ledger commit
(time, pristine sha256, row count); it is regenerated, not authoritative.

**Handoff (historical, s18):** `build/archive/sessions/handoff_session18.md` (live handoffs are `build/tr/handoff_s*.md`).

**New docs from the 2026-12-01 audit pass:** `build/build_speed_plan.md` (the deferred loop-speed plan of
record), `build/tr/dte_audit_2026-12-01.md` (why `--strict-damage` could not fail, with the measurements),
`build/tr/dte_hardening_proposal.md` (the proposer's plan + REVIEW block; the *proposal*, not the state),
`build/tr/handoff_docs_pass_2026-12-01.md` (the reconciliation list this index follows).

## Session-36/37 additions (2026-12-06) — the ones that change how you measure

| tool | what it does |
|---|---|
| `cpu_sim.py` | subset HuC6280 interpreter (no MPR/VDC/IRQ); an unknown opcode **raises** — extend `OPS`, never catch it. Used by `sim_decoder_check.py`. |
| `sim_decoder_check.py` | takes the **57-byte DTE decoder out of the built disc**, executes it, and requires the stream to equal `dte_compress.expand` (512 per-byte cases + 17,202 bodies). `--poison` proves it can fail. |
| `state_map.py` → `STATE_MAP.md` | the inventory of the git-ignored savestates: `content_crc` + `master_clock_cycles` per file, grouped into disc families. `load_state_file` **refuses** a crc mismatch, so pick a state from here, never by filename. Gate `state_map`. |
| `trace_xref.py` | harvests the **runtime** dispatch map from an MCP trace (`JMP (...)`'s successor in the trace is its target); `--tsv` pins it into `build/tr/dispatch_runtime.tsv`. Gate `dispatch_runtime` holds the image to it. |
| `dispatch_runtime_gate.py` | static half of the above: sites decode, targets are non-padding, and no written byte covers a dispatch entry. 5 banks anchored on measured bytes (the CD load map is not a formula). **`MAP_FLOOR = 9 sites / 35 pairs`**: the map is the UNION of the warm and cold traces, because regenerating from one trace alone silently dropped 13 pairs while the gate still said PASS. |
| `dispatch_census.py` | coverage of the **pointer layer**: every `JMP (abs)`/`JMP (abs,X)` in an anchored bank whose operand is in the engine's WRAM window, each checked for an instruction boundary. Reports what the trace map resolves (**7 of 29 = 24 %**) and writes the unresolved ones to `build/tr/dispatch_declared.tsv`, which the gate pins by opcode+operand with **no invented targets**. Gate `dispatch_census` ratchets the coverage floor. |
| `bat_crawl.py` | decodes the **BAT the VDC is actually displaying** (VRAM word 0, width from MWR bits 4-6): per-cell tile/palette, page summary, top tiles, `--cls` content classification, `--find`, `--diff A B` (cell-level screen diff), `--dump-bat`, `--json`. Says where the cells are, **not who wrote them** (`build/notes/archive/s37_bat_crawl.md`). |
| `call_sites_gate.py` | pins the **seven text-hook call sites** in bank `$81` (bytes + pristine anchors either side) **and** the 69-byte boot-install blob at Track-2 ud `0x31E2400` — the hooks are installed twice, and the runtime copy is the one that runs. |
| `name_stress.py` | rewrites the WRAM name buffers inside a `.ggs` (`$16B0` raw, `$1695` expanded, `$190C` 4-cell record) to make worst-case names without re-driving name entry. `--verify` reads one back. |
| `sheet.py` | stdlib PNG contact sheets (`.png` or `.ggs` inputs, crop/zoom/pair, built-in 5×7 label font, deterministic). A visual proof costs one image per batch. |
| `vramfind.py` | VRAM tile provenance: given a VRAM dump (or a `.ggs`) and sources, reports runs of consecutive tiles found at consecutive offsets, and what is found **nowhere** (runtime-built). |
| `trace_scan.py` | streaming queries over a large `cpu.instructions` trace: address/mnemonic histogram, direct `JSR`/`JMP` targets, backward loops, `--mem` operand lookups with the two following lines, `--seek/--after` windows. `--selftest` 22 checks. A 500 MB trace is flat executed- instruction lines — this is the extractor, not a grep per question (`build/notes/archive/s37_trace_findings.md`). |
| `name_buffer_xref.py` | static xref of the six WRAM name buffers (`$36B0` raw, `$3695` expanded, `$190C` record, `$390C` mirror, `$154E` slot, `$16B0` raw mirror): every absolute-operand hit re-checked as an instruction boundary. **A zero result is not proof of absence** — indirect operands and the `+0x2000` mirrors are invisible (`build/notes/archive/s37_name_buffer_xref.md` §CANNOT SEE). |

## Session-38 addition — the declared-range gate (PA-2)

| tool | what it does |
|---|---|
| `declared_range_gate.py` | the **inverse** of `patch_overlap_gate`: every changed user-data byte in `t2_en_dte_rec.bin` must lie inside a span some artifact DECLARED — `reinsert.slot_spec()` per row claim (17,202), `draft_short_records.tsv`, `outside_class_slots.tsv` (slot + recorded continuation) and the patchers' own OLD byte strings (`vwf_patch`/`indent_patch`/`dte_patch`). Today **5,526 merged spans, 409,679/409,679 changed bytes covered, 0 stray**; floors on spans/claims/coverage so an emptied table fails instead of passing vacuously. `--selftest` + a real-image poison in `selftest_build_tools` prove it fires. **`--disc-report`** prints the not-yet-gated disc-stage residual (**251,418 B in 27,928 runs**): the appended 8 KB installer block, banner records, item/title/name label tables and free-run code stubs — PA-2b. Evidence: `build/tr/declared_range.md`. |


## Session-39 addition — the name-entry Latin grid (mock approved, no disc change)

The grid, banner and action labels are Latin on the live screen and the patcher bakes them. **STATUS 2026-12-06: DO NOT SHIP THIS BUILD.** Bank `$85 $A700` turned out to be read by the engine's
own tile uploader (`$80 $5B1C`), so the record table is rasterised into the last column of every grid
row; the tables must move to a bank that uploader does not read.

| artifact | what it is |
|---|---|
| `tr/s38_name_grid_map.tsv` | **the record map** — 103 rows: 81 grid cells (30 caps / 30 lowercase / 20 digits+punct / `Sp`), 13 banner cells, 9 action cells, plus a `bat` row for the one blanked cell. Columns: group, row, col, BAT tile, plane-2 tile, ASCII code, note. |
| `vwf/grid8x8.bin` | 96 glyphs, ASCII `$20-$7F`, 8 B each, MSB-left, shifted so **max ink row = 7**. From public-domain `font8x8_basic.h`. Manifest: `tr/grid8x8_map.tsv`. |
| `romaji_name_patch.py` | now writes **112 records** at `$A700` (2016 B), a **31-entry word table** at `$AEE0` (BAT retargets + the underline words), a **16-tile paper table** at `$AF70`, and the 8x8 page for the field; code table extended to 3 blocks; pen table moved `$A91C` → `$AFA0`. `--check` green against `t2_en_disc.bin`. |
| `helpers/romaji_labels_v2.asm` | the widened painter (6×15 grid + banner + actions + both tables), absolute,Y, **no zero page**. |
| `notes/archive/vram_edits.md` | tile = 16 words in two halves, colour = OR of planes, the `PAPER` rule, the underline write, the address map. |

Geometry of record: banner cols **10-22**; `OK` row 21 cols 23-24; `END` row 23 cols 18-20; `BACK` row 23
cols 21-24; field underline one continuous 56 px at row 9 cols 13-19. Design + measurements:
`build/tr/s38_lower_grid_design.md`.
