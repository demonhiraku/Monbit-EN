# FILEMAP — where everything is

Generated from `git ls-files` by `python build/filemap.py`; every line under a file name is
that file's own first description, not a summary. Regenerate after adding files.

`824` tracked files: `4` at the root, `14` in `.agents/`, `0` in `docs/`, `1` in `tools/`, `805` in `build/` (`272` flat, `8` subdirectories).

## Start here

| question | open |
|---|---|
| what are the rules / what must I never do | `BOOT.md` -> `AGENTS.md` -> `build/notes/rules.md` |
| what is true about the engine (measured) | `build/notes/engine.md` section `HARDENED` |
| what state is the work in | `NEXT.md` (live block) + `TASKS.md` + newest `build/tr/handoff_s*.md` |
| which tool/command does this job | `python build/tools.py` (`build/TOOLS.md`) |
| where is the canonical rewritten script & style guide | `build/tr/rewrite/final_en.tsv`, `style_guide.md`, `canon_names.tsv`, `build/tr/rewrite_plan.md` |
| how do I run the build | `build/notes/ops.md` + `build/disc_only_assemble.sh` |
| is the shipped disc correct | `python build/verify_outputs.py` (39 checks) |
| do all gates pass | `python build/gate_sweep.py --quick` |
| is the toolchain sane | `python build/selftest_build_tools.py` |
| where does our code and data live (card bank `$68`, name-entry pages, hooks) | `build/notes/bank_layouts.md` |
| how do I test something in the emulator (automated, no fumbling) | `python build/gg_harness.py run build/gg_scenarios/<x>.json` — skill `geargrafx-harness`; ops in `build/gg_scenarios/README.md` |
| which savestates exist, and which disc each one loads on | `build/STATE_MAP.md` — **514** states scanned from the git-ignored `build/states*/` dirs, grouped by `content_crc`; states are not tracked, so this map cannot list them. Refresh with `python build/state_map.py --write` |

## The evidence you actually open

| file | rows | what it decides |
|---|---|---|
| `build/tr/corpus.tsv` | 18,057 | the release corpus (derived - never edit; fix the draft) |
| `build/tr/en_all_rec.tsv` | 18,057 | the merged work set the fitter reads |
| `build/tr/dte_out_rec.tsv` | 18,057 | the fitted/encoded bodies that get written |
| `build/tr/markerless_enum.tsv` | 11,129 | per-occurrence marker-less ledger (regenerated each build) |
| `build/tr/markerless_pending.tsv` | 154 | marker-less bodies deliberately not written, with reasons |
| `build/tr/markerless_heads.tsv` | 19 | the MEASURED text heads (14 and 6) and their state evidence |
| `build/tr/ui_strings.tsv` | 2,053 | UI/table entries + `region` kind (text/fragment/ascii/devtool) |
| `build/tr/ui_work.tsv` | 6 | the UI work list - 0 rows means no UI label is untranslated |
| `build/tr/glued_tag_blocked.tsv` | 35 | the +1 B word-loss queue (ratcheted, needs wording) |
| `build/tr/jp_census.tsv` | 10 | still-Japanese count by class (the ratchet the build reads) |
| `build/untranslated_report.tsv` | 41 | what the gates report as left, per class |
| `build/tr/region_class.tsv` | 275,751 | text/code/data verdict per unowned region |
| `build/tr/outside_prose_baseline.tsv` | 24 | prose outside every class (22 triaged) |
| `build/gate_baselines.json` | 84 | every ratchet value, with the reason for each |
| `build/PINS.tsv` | 8 | pinned artifact hashes (the release contract) |
| `build/CHAIN.json` | 55 | layer hashes: disc -> body -> code -> card |

## Root
- `.gitattributes`
- `.gitignore`
- `README.md` — Seiryuu Densetsu Monbit — English Translation (PC Engine CD-ROM²)
- `TASKS.md` — TASKS — open work

## .agents/ (repo-local portable skills, 14 files; indexed in `build/SKILLS.md`)
- `.agents/skills/geargrafx-harness/SKILL.md` — Geargrafx harness — one scenario, one command, one verdict
- `.agents/skills/pce-cd-text-engine/SKILL.md` — PC Engine CD text engines

## tools/ (standalone, not part of the build)
- `tools/history.py` — Derive dated history from git for every project doc.

## docs/ (proposal + audit; the ACTIVE one is v3)

## Prior art — cloned references (29, in `build/vendor/_ref/`, git-ignored)

Read `build/prior_art_notes.md` before touching one; never import from here in shipped code.
Ask this list BEFORE writing a tool - the BPS encoder already had three copies when one was written.

- `Alshark-PCECD-En/` — Python PCE Super CD toolchain; `tools/reinsert.py` writes in COOKED 2048-B sector space, `cdecc.py` is a pure-Python EDC/ECC fixer, `huc6280dis.py` + JSON ops
- `Atlas/` — script insertion with pointer relocation - EVALUATED, NOT A FIT (Monbit uses custom card-bank $6A-$7F relocation via build/reloc_text.py)
- `AuroraQuest-English/` — Aurora Quest: Otaku no Seiza in Another World — English Translation
- `benkei-gaiden-pce-en/` — stdlib PCE extract/fit/.tbl tooling + tests; `tools/fit.py` is the per-ENTRY budget model (different shape from our per-body fitter)
- `bssmpcetools/` — Sailor Moon PCE-CD toolchain, assets-heavy (same blackt family)
- `dis6280/` — small HuC6280 disassembler (a second opinion for our decoder)
- `emdrtools/` — Emerald Dragon FULL-SOURCE rebuild: discaster/libpce/blackt - the rebuild pipeline reference
- `Etripator/` — PCE disassembler with `--cd` mode + JSON section config; the reference CD-track disassembly
- `ezrominject-main/` — SJIS injector + the BIOS font->Latin hack (`patch_kanji2latin_letters_only.py`, offsets 0x138A2 / 0x31FDA) - measured as NOT what Monbit's intro uses
- `hexstring/` — trigraph/pair-selection study - the variable-length lever if 96 DTE codes stop being enough
- `huc6280disasm/` — small HuC6280 disassembler (cross-check)
- `linda3pce-english/` — Linda³ (PC Engine Super CD-ROM²) English translation v1.1
- `mcp-crawl4ai-rag/` — crawl4ai RAG MCP server - doc retrieval, not PCE
- `PCE-Disasm/` — PCE disassembler (cross-check)
- `pceconv/` — shell script that rips/converts PCE (Super)CD data
- `pidoltools/` — Private Eye Dol toolchain (same author/family as tenmatools)
- `redumper/` — low-level CD dumper - validate the built cue/bin from an independent rip
- `romtranslate-studio/` — Rust extractor/inserter with PCE-CD support + EDC/ECC (its tools are GBA/NDS TELA)
- `snatcher/` — Snatcher PCE disassembly/reassembly
- `snatcher-pce-english/` — AI-assisted translation toolchain: `translation/dte.py`, `asm6280.py`, `cpu6280.py`, `font.py` - a second DTE/asm implementation
- `snatcher-reassembly/` — byte-identical reassembly: `lint_pceas.py` (pceas byte-traps), `dump_to_pceas.py` (independent disassembler), `REASSEMBLY.md` IPL map, hardware constants
- `snatcher-translated/` — THE closest analogue (same hardware, same box model); `pce/tools/pcedict.py` is a per-module CELL dictionary, `pce_words.py` shows a relocatable design
- `SYSCARD_Translatefont/` — stock BIOS glyph sets (`font8x12.bin`, `font8x16.bin`) - compare before/after a font patch
- `tengai-makyou-2-pce-cd-main/` — Ziria VWF + `tools/map_sectors.py` (derive a block head from sector structure), `extract_iso.py`/`hudson_vm.py`
- `tenmatools/` — Tengai Makyou Ziria full rebuild toolchain (ODS/CSV script -> ISO)
- `translate-retro-game/` — the playbook: `boxes.py` box gate, `jp_left.py` leftover-JP scan, `qa_gate.py` screenshot manifest, `bps.py`, record/replay input tapes
- `TurboRip/` — disc ripper (ISO/WAV/CUE)
- `xak-i-ii-pce-english-main/` — Xak I&II EN patch; `DEVELOPMENT.md` = the subtitle failure modes to design against
- `yunatools/` — Yuna PCE-CD toolchain (blackt/discaster/libpce family)

### vendored assets and directories (15, in `build/vendor/`, git-ignored)
- `carddir/` — the card directory the core reads by default
- `carddir_dte/` — the DTE card build (dte_patch output under the core's expected name)
- `carddir_dte_ext/` — the EXT build's card - the harness needs `--sysdir build/vendor/carddir_dte_ext`, which must equal `build/card_dte_ext.pce`
- `carddir_dte_rec/` — the REC build's card - the one the shipped disc installs
- `curl/` — a vendored curl binary
- `dshadoff/` — the BIOS font->Latin hack lineage (`xlateFont.asm`, `font8x12.bin`)
- `dtedir/` — a `syscard3.pce` copy under another directory name (harness variants)
- `edcre/` — Mode-1 EDC/ECC fixer - THE one the build runs (`edcre -k -s 230`)
- `manuals/` — official Hu7 manuals (BIOS, PSG driver, software) - schema truth, but OCR'd
- `mt/` — NLLB/CTranslate model weights (~GB, gitignored) for the local translation lane
- `oss-pce-cd-bios/` — a real BIOS reimplementation on the same core - where the `tam`+IRQ finding was measured
- `pcedev/` — OCR of the same manuals (`bios_ocr.txt`) - faster to grep than the PDF
- `spleen/` — the 8x16 spleen font our VWF glyphs are built from (`.bdf`/`.psfu`)
- `stocksys/` — the System Card 3.0 image the QA harness boots (`--sysdir build/vendor/stocksys`)
- `sysdir/` — the same card under the harness's default directory name

## build/ — flat (272 files)

### BUILD CHAIN (6)
- `disc_only_assemble.sh` — One command: rebuild the disc-only image (renderer + bootstrap + dispatcher + installer), patch the
- `dte_assemble.sh` — DTE path: fit natural English to the COMPRESSED budget -> compress -> insert -> patch -> gate.
- `ext_assemble.sh` — Extended-corpus build: the same chain as dte_assemble.sh, but over the corpus EXTENSION, and it
- `ext_run.sh` — Translate the corpus extension (build/messages_full.tsv rows with in_corpus=no) in batches.
- `rec_assemble.sh` — Recovery build: the same chain as ext_assemble.sh, over the extended corpus PLUS the 763 recovered
- `rec_run.sh` — Translate the recovery work units (build/batches_rec/batch_NNN.tsv) in batches.

### GATE (63)
- `ascii_lane_gate.py` — Gate: text the game draws WITHOUT DTE must ship as literal ASCII, never a DTE code.
- `audio_span_gate.py` — No text write may land on an audio-shaped span (ADPCM/sample/compressed data) in Track 2.
- `banner_gate.py` — NAME-BANNER-1 gate: does a name-entry state carry the English banner, drawn the JP way?
- `box_budget.py` — GATE-1 — the box budget, as a blocking gate over a fitted corpus TSV.
- `call_sites_gate.py` — Pin the patched text-hook call sites: right bytes, right place, or fail.
- `claim_target_gate.py` — Gate `claim_target`: a corpus claim must start where its message starts, and never on a refused head.
- `code_aware_gate.py` — Gate adapter: stop the text layer from being aimed at code, tiles or font bitmaps.
- `compass_slot_gate.py` — Gate: the status panel's compass must not be drawn from the resident font page's letter slots.
- `coverage_gate.py` — Coverage gate: prove that every user-data byte of Track 2 is accounted for.
- `declared_range_gate.py` — Every byte the build CHANGES in Track 2 must lie inside a DECLARED write span.
- `desc_names_gate.py` — desc_names gate (s61 DESC-NAME-1, the maintainer: "Full name alone"): every item description row in
- `dispatch_runtime_gate.py` — Gate the runtime dispatch map: indirect-jump sites, their real targets, and patches that touch them.
- `dispatch_targets_gate.py` — Gate: the renderer dispatcher's target table stores **target-1**, and every entry must resolve.
- `dte_gate.py` — End-to-end gate for the DTE-compressed insertion.
- `dup_record_gate.py` — Gate: a JP record that exists at TWO offsets must be translated at BOTH of them.
- `enc_line_gate.py` — Gate: every encoded line fits the 26-byte line budget in the shipped stream.
- `env_switch_gate.py` — Gate: no build step may change what ships because of an environment variable nobody set.
- `fade_hook_gate.py` — Gate: the NAME-FADE-1 call site at bank $80 $5C9C must hold our hook.
- `fidelity_gate.py` — Fidelity-review gate for Phase 3 (final_en.tsv).
- `fit_policy_gate.py` — Phase 4 `fit_policy` gate: every fit-report overflow must have an explicit, current disposition.
- `fragment_gate.py` — Fragment/pair gate: a string that runs past its sector WALL continues at the next sector's user
- `gate_baselines.json`
- `gate_sweep.py` — One read-only sweep of every text gate against the CURRENT artifacts.
- `instance_map_gate.py` — Gate for Phase 1 rewrite registry artifacts under build/tr/rewrite/.
- `l1_gate.py` — L1 gate — the message box may never ask for a sixth line.
- `layout_guard_gate.py` — layout_guard — the bank-$68 slots are bounded by their NEXT OCCUPANT, and nothing crosses it.
- `map_claim_gate.py` — Gate `map_claim`: no text claim may sit on a BG tile map, and the elder-scene map must ship pristine.
- `markup_only_audit.py` — Gate hole: an English body made only of markup is not a translation, and no gate sees it.
- `mode_panel_gate.py` — MODE panel + seal list + name presets: every `21 FB lo hi` record must DRAW exactly its intended label (s59).
- `name_canon_all_gate.py` — name_canon_all gate (rewrite Phase 2): every JP entity mention renders the exact canon English
- `name_field_gate.py` — Gate: every field that DRAWS the player name must be as wide as the name the game STORES.
- `name_labels_gate.py` — Verify the name-entry label hook and painter residence.
- `name_presence_gate.py` — name_presence gate (rewrite Phase 2): every JP name mention has its canon English in the row.
- `page_fill_gate.py` — Gate: a non-final page must FILL the box before the engine pauses on it.
- `page_lines_gate.py` — page_lines gate (PAGE-FIT-1, s61): no shipped page may draw more than 3 lines.
- `page_sep_gate.py` — Gate: a drawn LINE is a line because the stream says so, not because the text looked short.
- `party_names_gate.py` — party_names_gate - the three party names on the BUILT disc (PARTY-NAMES-1, s84).
- `patch_overlap_gate.py` — Every byte the build WRITES into the card or the disc must lie outside documented sensitive code.
- `patches_gate.py` — Shipped-patch gate — the built IMAGE carries T2 (digit stride) and R1 (item columns), and the
- `punct_trim_gate.py` — punct_trim_gate.py - ratchet: the fitter may not silently trim punctuation from more rows than it does now.
- `ragged_gate.py` — ragged_breaks gate (s61, the maintainer): no field-dialogue line breaks mid-clause when the whole next line fits on it.
- `reloc_budget_gate.py` — Gate: relocated text fits inside card-RAM banks $6A-$7F without overlap (RELOC-HARDEN-2).
- `reloc_eligible_gate.py` — Gate: independent eligibility verification of every relocated record (RELOC-HARDEN-2 / F5).
- `reloc_gate.py` — Gate: the relocated-text mechanism is consistent in the built disc (RELOC-FREE-SPACE-1).
- `reloc_pump_only_gate.py` — Gate: relocated rows are pump-only dialogue records and subs_msg redirects (RELOC-HARDEN-2).
- `rewrite_markers_gate.py` — rewrite_markers gate: Phase 3 marker integrity for the rewrite work TSV.
- `rewrite_terms_gate.py` — Term-coherence gate for the Phase 3 work TSV (final_en.tsv).
- `script_gate.py` — Does the BUILT disc carry the whole rewritten script? (feature gate of SCRIPT-CONNECT-1, s83)
- `sector_wall_gate.py` — sector_wall_gate — a message that crosses a sector wall must SHIP translated, both halves.
- `stale_ref_audit.py` — Stale-reference audit: gates, the pipeline, the baselines, and the docs that describe them.
- `state_gate.py` — State gate — assert on machine states, so visual/runtime bugs can regress-proof.
- `style_gate.py` — style_gate (rewrite Phase 2): style rules from rewrite_plan.md Phase 2, rule 6, plus the
- `subst_gate.py` — Substitution-integrity gate: a translated body must keep every runtime call the JP makes.
- `t1_gate.py` — T1 gate — the DTE decoder's half-pair flag must not share an address with name slot 0.
- `tam_bank_gate.py` — tam_bank_gate — an immediate loaded into A and handed to `tam` must be a REAL bank number.
- `tam_guard_gate.py` — Gate: no unprotected `tam` in code we patched.
- `title_gate.py` — TITLE-1 gate: the title screen must not change when the banner hook is enabled.
- `untranslated_scan.py` — Build gate: no Japanese left in the `0x1E`-record space. Needs no emulator, runs every build.
- `vm_operand_gate.py` — vm_operand gate (OPERAND-GUARD-1): no writer may change a UI-VM pointer operand or the script bytes in front of
- `voice_pristine_gate.py` — voice_pristine_gate.py - every voice clip ships byte-identical to the JP track, and no text claim sits in one.
- `voice_subs_gate.py` — Gate: the s56 voice subtitles, read back from the BUILT disc (build/t2_en_disc.bin).
- `vram_contract_gate.py` — The VRAM destination contract, checked statically and opcode-aware on the SHIPPED images.
- `wrap_phase_gate.py` — wrap_phase_gate.py - two s56 box-layout fixes, read off the BUILT disc so neither can quietly revert.

### WRITER (47)
- `attr_orbs_patch.py` — ATTR-ORBS-1: the attribute screen's pip meters drew `a` and `b` instead of round orbs.
- `battle_fight_patch.py` — Battle command slot 1 (`戦う` / Fight): the one label in the grid that was still Japanese.
- `cdpatch.py` — Robust CDRAM patching for savestates: locate sites by their bytes, never by address math.
- `compass_slot_patch.py` — compass_slot_patch — BUG-4: give the status panel's compass back its third row.
- `disc_only_install.py` — Assemble the disc-only install: append the blob, patch the IPL block, fix EDC/ECC.
- `discpatch.py` — Apply the English-font code patch to the Track 2 image (persistent, disc-side).
- `dispatch_census.py` — Census of indirect jumps in the anchored banks: what the runtime map covers, and what it misses.
- `dte_patch.py` — DTE decoder for the patched System Card: expand codes 0xA0-0xF7 into two ASCII chars.
- `enemy_names_patch.py` — BUG-5 part 2: English enemy names inside the LZSS-compressed battle records.
- `ext_expand.py` — Expand the extension translations to every duplicate body and build the extended corpus.
- `final_en_draft.py` — Connect the rewritten script (tr/rewrite/final_en.tsv) to the disc's text chain.
- `fontpatch_str.py` — Draw a whole ASCII string through the game's own text engine (plan A, step 2).
- `fontpatch_test2.py` — Plan A prototype v2: let EX_GETFNT fill the buffer, then overwrite it with our glyph.
- `indent_patch.py` — Make continuation lines start at the same x as the first line of the box.
- `item_names_patch.py` — Translate the item / equipment name tables in place — ALL of them, in all 156 copies.
- `item_narrow_patch.py` — Narrow proportional item-name font + card-RAM bank $7F table (s86d, ITEM-NAMES-NARROW-1).
- `l1_fix.py` — L1 — keep the message writer's glyph destination inside the box's 162-tile pool.
- `label_ascii_apply.py` — Rewrite label/table rows as literal ASCII: the battle/menu lane has no DTE.
- `labels_patch.py` — Translate the code-bank UI strings drawn by the $76FE string drawer, in place.
- `markerless_expand.py` — Expand a marker-less draft to EVERY copy, and put the terminator back where the engine needs it.
- `menu_labels_patch.py` — Field-menu / save-list labels: draw English words where the JP composer drew kana.
- `mode_item_patch.py` — MODE panel: the first list row (`道具`) is TEXT drawn from the tile row's own bytes.
- `name4x7_patch.py` — name4x7_patch — the $FC name-row hook at $6D86-$6DA2 (bank $81). RENDER-1, s45.
- `name_buffer_xref.py` — Static xref: who reads and who writes the WRAM name buffers in build/t2_en_disc.bin.
- `name_list_patch.py` — NAME-LIST-1: the 8-entry "…-chan" name list — entry 0 is still Japanese kana.
- `name_tail_patch.py` — Give the player name six characters in the SAVE PAYLOAD, by moving one TII's tail.
- `namerow_pad_patch.py` — Menu NAME ROW: send the stock two-bytes-per-pass name copy to `namepad` (bank $68, dispatcher index B).
- `outside_class_apply.py` — Write the `00`-headed OUTSIDE-CLASS: item-description records whose head byte is `00`.
- `phase05_overflow.py` — Phase 0.5 overflow measurement (rewrite_plan.md "Phase 0.5"): how far does natural, freshly
- `place_names_patch.py` — Write the six place names (field menu + save-slot list + gold box) as English art.
- `plain_label_patch.py` — Short menu labels must be PLAIN ASCII, not DTE-compressed.
- `png_measure.py` — Decode a PNG written by pceharness.write_png (RGB8, filter 0) and measure
- `price_row_patch.py` — Put the shop PRICE on its item's row instead of one line below it.
- `r1_fix.py` — R1 — restore the item menu's two columns (position table $90A5) in a Track-02 image.
- `reinsert.py` — Reinsert translated ASCII message bodies into the Track 2 image, in place.
- `rewrite_registry.py` — Phase 1 of the rewrite program: canonical text + instance registry.
- `romaji_name_patch.py` — Romaji name entry for the disc-only build — the three writes that make the name grid read A-Z.
- `runtime_names_patch.py` — RUNTIME-NAMES-1 (s86g): $354E battle directions (x77) + $353E racetrack monster racers.
- `short_record_apply.py` — Write the SHORT-RECORD class: `1E <body <= 8 B> 00` lines (NPC barks, greetings, cries).
- `status_labels_patch.py` — Translate the status panel's (`つよさ`) label block, in place, from the disc.
- `t2_fix.py` — T2 — make a full-width digit pair draw as ONE cell in the message pump (draw-side).
- `ui_badges_patch.py` — UI status badges (PSN/CRS), battle Shadow label (SHD), and 9F-BLOCK-1 Fly town names.
- `ui_banner_patch.py` — Translate the place-name banners the HUD draws, which no text writer can reach.
- `ui_msg_patch.py` — Translate the file-select message rows that were still Japanese (junk on screen).
- `vwf_patch.py` — VWF renderer patches: font size / glyph buffer / variable advance / fine shift.
- `write_invariant.py` — The write invariant: every claimed byte range fits inside ONE pristine record body.
- `write_ledger.py` — write_ledger - every byte of Track 2 we patch away from the pristine disc, attributed to its writer.

### SCANNER (24)
- `audit_leftover_ja2.py` — Leftover-Japanese audit, per kana SEGMENT (not per unchanged run).
- `audit_leftover_ja3.py` — Triage the outside-record hits from audit_leftover_ja2: which decode as real prose?
- `code_embedded_scan.py` — Find Japanese text embedded in code regions - the class the scanners cannot see.
- `coverage_check.py` — Is any dialogue slot still Japanese?
- `coverage_inventory.py` — Inventory EVERY decodable text region in Track 02 and check it against the known spans.
- `en_len.py` — Measure the SHIPPED encoded size of an English draft.
- `full_scan.py` — Inventory EVERY message body in the track-2 image, not just the ones the corpus knows.
- `head_measure.py` — MEASURE a marker-less script block's head length from a running scene. Measurement, not inference.
- `jp_census.py` — Census of every Japanese remaining on the disc, by STRUCTURE, with one exit code.
- `jp_pristine_fullscan.py` — Comprehensive pristine-disc untranslated-Japanese scanner.
- `jp_string_census.py` — JP-baseline string census: every Japanese string on the PRISTINE Track 2, and whether we still ship it.
- `markerless_enumerate.py` — Enumerate MARKER-LESS text (no `0x1E`): from a live `.ggs`, or the whole class off the pristine track (`--scan-image`).
- `markerless_scan.py` — Scope the MARKER-LESS text class: `0x00`-terminated strings with no `0x1E` box marker.
- `opcode_census.py` — Opcode census — which HuC6280 opcodes does the shipped helper code actually use, and which of
- `pitch_measure.py` — Enumerate every cooked-stream `$FB` record and judge its column width (the pitch job).
- `placeholder_scan.py` — Refuse to fit English that is a PLACEHOLDER rather than a translation.
- `region_classify.py` — Classify an image region as TEXT / CODE / DATA / GRAPHICS from evidence, not from a guess.
- `scan_free.py` — Scan Track 2 for sectors that look unused (all-zero / all-$FF data areas).
- `short_record_scan.py` — The SHORT-RECORD class: `1E <body<=8 B> 00` lines that no ledger covers.
- `slab_measure.py` — Measure LOADED SLABS: contiguous disc ranges copied verbatim into CDRAM by the scene loader.
- `strict_scan.py` — Strict message scanner: the image's real record boundaries, not just the first 0x00.
- `tool_audit.py` — Audit the build tooling for the failure classes that have actually bitten this project.
- `ui_string_scan.py` — Enumerate `00`-TERMINATED text tables - the UI string class (menus, commands, system labels).
- `vm_head_scan.py` — Classify a marker-less 'quarantine' block by whether its TEXT START is self-marking.

### ENCODER (15)
- `accept.py` — Fold an audited batch into the master translation ledger.
- `build_corpus.py` — Freeze the translatable corpus: real messages out of build/dialogue_full.tsv.
- `cardfont.py` — Install the spleen 8x16 VWF font, its advance table and the VWF helper routines
- `corpus_guard.py` — Corpus safety: a hash manifest of every file a translated row can come from.
- `decode.py` — Decode the Monbit hybrid-encoding script and dump it with byte offsets.
- `dte_compress.py` — DTE (digraph) compression for Monbit English text.
- `dte_fit.py` — Fit natural English to the *compressed* slot budget (DTE), with the box's paging as part of the
- `dte_row_budget.py` — Per-page compressed budget for chosen rows, so a hand rewrite can be measured exactly.
- `fontbuild_vwf.py` — spleen 8x16 -> Monbit VWF font: 1bpp glyphs + 96-byte advance table.
- `live_nufont2.py` — Live English test: STOCK dshadoff IPS + five one-byte game patches.
- `mt_batch.py` — Machine-translate the corpus with a free web endpoint, as a *reference draft*.
- `rewrap_corpus.py` — REWRAP-1 — word-boundary reflow of the drawn text: <=192 px per line, <=5 lines per box.
- `rewrite_fit.py` — Global fit measurement for the Phase 3 fresh corpus (Phase 4, step 2) - READ-ONLY.
- `sim_decoder_check.py` — sim_decoder — run the SHIPPED DTE decoder and compare it with the model the fitter trusts.
- `t2_en_dte_rec.stamp.json`

### EMULATOR / RENDER (18)
- `bat_crawl.py` — WHAT: Crawl the HuCard6270 background attribute table (BAT) in Geargrafx .ggs savestates and report every cell's tile, palette and flips, with tile-co
- `box_rows.py` — Reconstruct the dialogue-box text rows straight from VRAM via the BAT, and
- `ggs_frame.py` — Render a Geargrafx `.ggs` state EXACTLY: let Geargrafx's own core draw the frame (libretro core via ctypes).
- `ggs_probe.py` — Geargrafx `.ggs` probe — what was the game doing when the state was saved?
- `ggs_render.py` — APPROXIMATE render of a `.ggs` from its stored VDC registers (one scroll band); for the exact frame use ggs_frame.py.
- `ggs_state.py` — Read regions out of a Geargrafx `.ggs` savestate.
- `state_diff.py` — Diff two Mednafen savestates and answer the questions this project keeps asking.
- `state_dump_lib.py` — Core extraction library for Geargrafx `.ggs` savestate dumps (Monbit PC Engine CD, Rev 4).
- `state_from_disc.py` — Re-place disc-side message bodies into a savestate's CDRAM, exactly as the game would load them.
- `state_map.py` — Map every savestate in the tree -> the disc family it can load on, as a tracked file.
- `tr_probe_indent.tsv`
- `tr_probe_indent2.tsv`
- `tr_probe_indent3.tsv`
- `tr_probe_pad.tsv`
- `tr_probe_pad2.tsv`
- `tr_probe_pad3.tsv`
- `vram_dump.py` — Extract PCE VRAM (64 KB) from a mednafen_pce serialize blob.
- `vram_tiles.py` — PCE VRAM tile decoder and contact sheet generator.

### RELEASE / PIN (8)
- `FILEMAP.md` — FILEMAP — where everything is
- `chain_provenance.py` — Provenance of the layered Track-2 artifacts — the chain that ends in build/t2_en_disc.bin.
- `empty_guard.py` — Refuse to ship a body with NO VISIBLE ENGLISH, and log every one it replaces.
- `filemap.py` — Generate build/FILEMAP.md — a readable, always-current map of the repository.
- `markerless_guard.py` — Refuse marker-less rows whose "body" is really VM script with a string on its tail.
- `pin_artifact.py` — Pin what is shippable, and prove it has not moved.
- `selftest_build_tools.py` — Prove the build TOOLS still work against the consolidated work set, before any text is committed.
- `verify_outputs.py` — Prove the on-disk build artifacts are CURRENT and CORRECT before anything ships.

### DOC TOOLING (1)
- `notes.py` — Project notes: list, show, and budget-check the split note files.

### DATA / LEDGER (21)
- `ALLOW_BUILD.reason`
- `CHAIN.json`
- `PINS.tsv`
- `dialogue_block.tsv`
- `dialogue_cdram.tsv`
- `dialogue_dropped.tsv`
- `dialogue_full.tsv`
- `dialogue_msg.tsv`
- `dialogue_msg_dropped.tsv`
- `dialogue_msg_ext.tsv`
- `dialogue_msg_rec.tsv`
- `dialogue_sel.tsv`
- `ext_messages.tsv`
- `facing_msgs.tsv`
- `gg_tools.json`
- `messages_full.tsv`
- `messages_strict.tsv`
- `mt.tsv`
- `table.json`
- `tr_proof12.tsv`
- `translated_block.tsv`

### OTHER (69)
- `BUILD_FREEZE`
- `README.md` — `build/` — historical tool guide & ledger column semantics
- `SKILLS.md` — Skills this project depends on (generated — do not hand-edit)
- `TOOLS.md` — TOOLS.md - which tool does this job (generated by `python build/tools.py --write`; gate `tools_map`)
- `battle_box.py` — battle_box - which script rows are drawn in the battle box, and a check that they fit it (BATTLE-WIDTH-1, s84).
- `bdir_test.py` — Prove the $354E battle-direction trampoline (bank $68 $C680, index 1) + all 11 s86g items.
- `bios_spec.py` — System Card BIOS spec: derive the EX_ slot table from the card, and assert our documented map.
- `blit_test.py` — Drive the game's own glyph blit ($7790) from an injected program and dump VRAM.
- `box_geometry.py` — Bind every on-screen widget's box geometry to ONE place: measured descriptor/record -> WANT.
- `cdram_map.py` — Build a pointer map of the PC Engine CD RAM image dumped out of the debugger.
- `column_table.py` — Scale the $6DE9 cooked-stream column table from CELL indices to PIXELS, in place.
- `cpu_sim.py` — Subset HuC6280 interpreter — run the code that SHIPS, not a model of it.
- `disc_only.py` — Assemble the disc-only (System Card free) renderer image and its BaseRAM entry stubs.
- `disc_only_state.py` — Prove the disc-only renderer BEFORE solving the boot install: inject it into a savestate.
- `enemyname_test.py` — Prove the enemy-name card-RAM trampoline (bank $68 $CC60, index 0) in the emulator.
- `engine_syntax.py` — The text engine's own syntax, in one place, as executable gates.
- `fix_line_starts.py` — Keep a DTE code out of the first byte of a line.
- `fullbox.py` — Fully English box: patch messages BEFORE the box opens, then press talk.
- `gg_extract_schemas.py` — Regenerate build/gg_tools.json from a Geargrafx checkout: python build/gg_extract_schemas.py <geargrafx>/platforms/shared/desktop/mcp/mcp_server.cpp b
- `gg_fake_server.py` — Stand-in for `geargrafx --headless --mcp-stdio`: lets `gg_harness.py --selftest` run without the emulator.
- `gg_harness.py` — Agent-friendly Geargrafx harness: one command runs a whole emulator test in a PRIVATE headless instance.
- `huc6280_disasm.py` — HuC6280 disassembler: capstone (W65C02 superset) + hand-decoded HuC6280-only opcodes.
- `itemdraw_test.py` — Prove the narrow proportional item-name stub + bank $7F renderer in the emulator (s86d).
- `jp_left.tbl`
- `linear_view.py` — The loader's view of a MODE1/2352 track: user areas concatenated, sector overhead skipped.
- `live_english2.py` — Live English test on a real mid-typewriter savestate.
- `lzss.py` — The game's own LZSS codec (bank $80 `$5D09-$5DA0`), for data the engine decompresses at run time.
- `make_table.py` — Export build/table.json from table.py and print a coverage summary.
- `markerless_runs.py` — Enumerate the runs AFTER the first inside each marker-less block, and write them.
- `messages.py` — Extract message-structured dialogue from a RAM region (CDRAM) or the disc.
- `norm_tr.py` — Normalise a subagent's translation TSV before it enters the pipeline.
- `outside_record_work.py` — Turn the `outside-record` blind spot into a work list.
- `pceharness.py` — Minimal headless libretro host for PC Engine CD QA.
- `pointer_crawl.py` — pointer_crawl.py — measured heads from a savestate, offline.
- `preflight.py` — Preflight: static TSV checks before any image I/O.
- `pristine_structure.py` — Independent record structure, derived from the PRISTINE track only.
- `prose_lint.py` — Prose lint for the translated corpus — the writing pass as a measurable gate.
- `protected.py` — Ranges of Track 02 that must NEVER be written: the System Card verifies them at BOOT.
- `rec_fold.py` — Fold the recovery translations into the extended corpus.
- `rec_work.py` — Build the recovery work set: every message record no corpus row covers, as write units.
- `recheck_local.py` — Ask a local model, a few rows at a time, whether each English line still says what the Japanese says.
- `recheck_score.py` — Score a line-check pass against its planted errors and list the real flags by unit (build/tr/recheck_for_hermes.md).
- `recheck_two.py` — Check lines in two steps: one model translates the Japanese without seeing our English, a second compares the two.
- `reloc_select.py` — Choose the dialogue lines whose shortening cut the wording, and relocate their full text.
- `reloc_test.py` — Prove the relocated-text redirect in subs_msg (bank $68) in the emulator, without the game.
- `reloc_text.py` — Relocate message-pump text records into the free card-RAM banks ($6A-$7F).
- `reword_local.py` — Ask a local model to reword the lines that do not fit their slot, measuring every version with the shipped encoder.
- `rewrite_canon.py` — Phase 2 canon board: one entity, one English name, one source of truth.
- `rewrite_triage.py` — Build/refresh the Phase 4 fit-policy tracker from build/tr/rewrite_fit.tsv.
- `rzip.py` — Unwrap a RetroArch RZIP savestate into the raw libretro serialize blob.
- `sheet.py` — Contact sheets for QA images and Geargrafx savestates: crop, zoom and JP-vs-EN pairs in one file.
- `show.py` — Print address windows from build/cdram_disasm.txt.
- `skills.py` — Generate `build/SKILLS.md`: the git-tracked map of the Hermes skills this project depends on.
- `spell_names.py` — English spell names for the string pump (s59 SPELL-NAMES-1).
- `t1_soak.py` — T1 soak — is `$35B5` a safe home for the DTE decoder's half-pair flag?
- `table.py` — Monbit hybrid-encoding tables (single source of truth).
- `text_stage_stamp.py` — text_stage_stamp — bind the text body to the CONTENT of the modules that produced it.
- `tools.py` — Which tool does this job, and what is the exact command? Prints the project's tool index.
- `tr_api.py` — Direct-API translation lane: one HTTP call per batch, no agent loop.
- `tr_damage.py` — Which fitted rows did the byte fitter damage?
- `tr_merge_all.py` — Merge every per-batch draft into one corpus-wide TSV, with coverage.
- `tr_shorten.py` — Fit a line into its byte slot by rule, not by asking a model to do arithmetic.
- `trace_xref.py` — Harvest the indirect dispatches in an emulator trace into a static xref map (site -> targets).
- `tramp_test.py` — Prove the page-1 bootstrap + bank-$68 dispatcher in the emulator, without the game.
- `transplant.py` — Transplant a savestate from a different core build into our known-good layout.
- `use_state.py` — One command: a savestate from build/states_in -> a state the harness can load.
- `vm_isa.py` — Script-VM instruction set for Seiryuu Densetsu Monbit (PC Engine CD), recovered statically.
- `voice_subs_build.py` — Build the voice-subtitle data: bank $69 (one timed message per voiced line) + the cue table.
- `width.py` — Width in pixels for ASCII text in the VWF font, and a budget check for a message.

## build/ subdirectories (8)

### build/tr/ (470)
- `draft*` — 115 file(s)
- `_elder_block.json`
- `_merge_orphans.py` — Build ONE consolidated draft from the orphaned files - filling only rows that are not already good.
- `_t_table.bin`
- `apply_lane.py` — Verify and apply a lane's dialogue revisions into the DRAFTS that own each row.
- `banner_overlap_check.py` — Refuse-overlap check for the 31 place-name banner fields.
- `byte_class_audit.py` — Classify the audit's `vars` rows by BYTE CLASS, and emit a fix only where the fix is mechanical.
- `chain_idempotency.py` — Acceptance test: the corpus replay chain must be IDEMPOTENT.
- `composer_jp_rows_gate.py` — MENU-KANA-2 gate: a composer row that still draws Japanese, and the cells we repainted under it.
- `corpus.meta.json`
- `corpus.sha256`
- `corpus_qa.py` — Corpus QA sweep: every row, JP vs the English that ships, three kinds of defect.
- `corpus_snapshot.py` — Materialise the work set into ONE file, with provenance, so the build stops depending on
- `draft_overlap_lint.py` — The orphan draft must be a GAP-FILLER, not a silent override.
- `dte_dict_rec.bin`
- `dte_dict_rec96.bin`
- `dte_table.bin`
- `enemy_records.py` — Find every LZSS-compressed enemy record (79 B, name at +$41) on the pristine track.
- `fact_check.py` — Deterministic fact check for the whole corpus: numbers, established names, glossary terms.
- `fade_paint_check.py` — Does any VISIBLE frame of the name-entry fade show the Japanese banner? (NAME-FADE-1 check)
- `fit_repair.py` — Repair the rows the DTE fitter had to shrink. Two outputs, no judgement calls.
- `fix_kind_drafts.py` — Fix drafts whose SHAPE disagrees with the image's row kind.
- `hygiene_fix.py` — Apply the SAFE mechanical text fixes (the ones no rewrite can improve on).
- `jp_banner_ref.json`
- `jp_en_audit.py` — Audit the whole corpus against its Japanese: facts and structure, every row, deterministically.
- `jp_ref.sha256`
- `kana_tile_census.py` — Which savestates still SHOW stock kana from the 8x8 menu font (and where).
- `m9_make_work.py` — Build the marker-less translation work list from the CURRENT ledger (session 9).
- `marker_repair.py` — Restore runtime markers that an earlier MT pass flattened to a bare '@'.
- `markerless_enum.stamp`
- `markerless_ledgers.py` — The TWO marker-less ledgers: which one is authoritative for what, and how to tell if one is stale.
- `name4x7_sim.py` — name4x7_sim — run the ASSEMBLED panel packer (build/helpers/name4x7.bin) and compare its output.
- `name_banner_gen.py` — NAME-BANNER-1 data-half proof: build the 11 banner tiles for "Enter your name" and stamp them
- `name_consistency.py` — Objective audit of translated names: one Japanese name must have one English spelling.
- `name_fix.py` — Fix name drift row by row: replace a drifting English spelling with the established one.
- `name_font4x7.py` — The glyph for `ch`: 5-px m/w, 3-px i/l/t, else the shared 4x7 cell.
- `name_normalize.py` — Normalise one Japanese name to ONE English spelling across the corpus (majority wins).
- `name_pack4.py` — name_pack4 — pack a 6-letter name into the four 8-px tiles of the status panel.
- `name_presence_audit.py` — NAME-PRESENCE (s57): every row whose Japanese names a NAMES entry must carry that entry's canon spelling.
- `page_breaks_audit.py` — Why a row lost a page break, and what to insert - one implementation, called by jp_en_audit.
- `page_fit.py` — PAGE-FIT-1 (s61): re-wrap rows whose page has more than 3 drawn lines, without changing a word.
- `page_font.py` — The resident 8x8 page: one codec, so no writer invents the byte layout again.
- `qa_cleanup.py` — s58c QA cleanup: fix what corpus_qa still flags after CORPUS-REVIEW-1. Each fix is a rule with evidence.
- `qa_states.sha256`
- `ragged_scan.py` — Ragged-break scan (s61): field dialogue lines broken mid-clause although the WHOLE next line fits on them.
- `recheck_key_pass1.json`
- `recheck_key_pass2.json`
- `recheck_key_pass3.json`
- `refactor_dangling_fix_plan_2026-12-01.json`
- `review_final.py` — CORPUS-REVIEW-1 final pass (s58c): decide every one of the 3,929 review pairs, then assemble one merge file.
- `review_fit.py` — Fit check for review-lane rewrites: does new English fit the slot it replaces?
- `review_merge.py` — Merge review-lane output into the corpus override draft.
- `review_wrap.py` — Wrap prose into the message box, keeping the structure a writer asked for, and check that it fits.
- `rewrite/canon_review.md` — Canon board review — decisions for the maintainer (Phase 2)
- `rewrite/free_bank_sweep.md` — Free-bank / free-region sweep across all mapped states (Monbit PCE-CD)
- `rewrite/instance_map_report.md` — Instance map report — Phase 1 registry (Monbit rewrite)
- `rewrite/style_guide.md` — Monbit rewrite style guide (Phase 2, s74)
- `s64_shopdesc/shop_descs.py` — s64 SHOP-DESC-1: the shop description copies (Look panel) match the DESC-NAME-1 item-menu rows.
- `term_coherence.py` — Terminology coherence report: one JP phrase should read one way in English.
- `translations.json`
- `validate_fidelity.py` — Validate a fidelity lane's proposed replacements before a single byte is written.
- `vdc_write_attr.py` — VRAM write attribution from a Geargrafx trace: WHO wrote each VRAM word, in what order.
- `voice_bare_asr.json`
- `voice_subs.json`
- `wall_heads_s57d.py` — s57d WALL-HEADS: one row per string that crosses a sector wall, from its TRUE start.
- `wordloss_queue.py` — Regenerate the word-loss queue from the CURRENT work set and fit.
- `wrap_edge_fit.py` — wrap_edge_fit.py - WRAP-EDGE-1 (s56): re-lay rows the 188-px re-flow pushed over their byte slot.
- `m9*` — 14 file(s)
- `recover*` — 14 file(s)
- `*` — 11 file(s)
- `en*` — 11 file(s)
- `markerless*` — 11 file(s)
- `ui*` — 11 file(s)
- `outside*` — 9 file(s)
- `jp*` — 8 file(s)
- `dte*` — 7 file(s)
- `work*` — 7 file(s)
- `wordloss*` — 6 file(s)
- `box*` — 5 file(s)
- `damage*` — 5 file(s)
- `fit*` — 5 file(s)
- `fitfix*` — 5 file(s)
- `name*` — 5 file(s)
- `plain*` — 5 file(s)
- `page*` — 4 file(s)
- `recheck*` — 4 file(s)
- `s17*` — 4 file(s)
- `wl916*` — 4 file(s)
- `audit*` — 3 file(s)
- `facts*` — 3 file(s)
- `fragment*` — 3 file(s)
- `markup*` — 3 file(s)
- `mixed*` — 3 file(s)
- `quarantine*` — 3 file(s)
- `rewrite*` — 3 file(s)
- `s44*` — 3 file(s)
- `voice*` — 3 file(s)
- `a001.raw*` — 2 file(s)
- `byte*` — 2 file(s)
- `composer*` — 2 file(s)
- `corpus*` — 2 file(s)
- `dispatch*` — 2 file(s)
- `enemy*` — 2 file(s)
- `glued*` — 2 file(s)
- `menu*` — 2 file(s)
- `mt*` — 2 file(s)
- `nontext*` — 2 file(s)
- `orphan*` — 2 file(s)
- `phase05*` — 2 file(s)
- `repair2*` — 2 file(s)
- `repair*` — 2 file(s)
- `review*` — 2 file(s)
- `fidelity*` — 2 file(s)
- `style*` — 2 file(s)
- `s1*` — 2 file(s)
- `short*` — 2 file(s)
- `subst*` — 2 file(s)
- `untranslated*` — 2 file(s)
- `a001.fit*` — 1 file(s)
- `a*` — 1 file(s)
- `a001b*` — 1 file(s)
- `a001c*` — 1 file(s)
- `ascii*` — 1 file(s)
- `aud001.fit*` — 1 file(s)
- `aud*` — 1 file(s)
- `aud001.tsv.raw*` — 1 file(s)
- `aud001b*` — 1 file(s)
- `b001.audit*` — 1 file(s)
- `b001.fit*` — 1 file(s)
- `b001.fix*` — 1 file(s)
- `b001.short*` — 1 file(s)
- `b*` — 1 file(s)
- `changed*` — 1 file(s)
- `claim*` — 1 file(s)
- `corpus.provenance*` — 1 file(s)
- `corrupt*` — 1 file(s)
- `defect*` — 1 file(s)
- `dup*` — 1 file(s)
- `empty*` — 1 file(s)
- `engine*` — 1 file(s)
- `extra*` — 1 file(s)
- `fact*` — 1 file(s)
- `grid8x8*` — 1 file(s)
- `hygiene*` — 1 file(s)
- `kana*` — 1 file(s)
- `marker*` — 1 file(s)
- `master*` — 1 file(s)
- `observed*` — 1 file(s)
- `padding*` — 1 file(s)
- `pitch*` — 1 file(s)
- `prose*` — 1 file(s)
- `q129*` — 1 file(s)
- `ram*` — 1 file(s)
- `rec*` — 1 file(s)
- `region*` — 1 file(s)
- `registry*` — 1 file(s)
- `rep001.fit*` — 1 file(s)
- `rep*` — 1 file(s)
- `repair3*` — 1 file(s)
- `canon*` — 1 file(s)
- `coverage*` — 1 file(s)
- `faithful*` — 1 file(s)
- `final*` — 1 file(s)
- `glossary*` — 1 file(s)
- `instances*` — 1 file(s)
- `reloc*` — 1 file(s)
- `split*` — 1 file(s)
- `tile*` — 1 file(s)
- `units*` — 1 file(s)
- `unresolved*` — 1 file(s)
- `s38*` — 1 file(s)
- `s57d*` — 1 file(s)
- `slabs*` — 1 file(s)
- `slot*` — 1 file(s)
- `spell*` — 1 file(s)
- `state*` — 1 file(s)
- `t1*` — 1 file(s)
- `tag*` — 1 file(s)
- `term*` — 1 file(s)
- `verify*` — 1 file(s)
- `warning*` — 1 file(s)
- `word*` — 1 file(s)
- `write*` — 1 file(s)

### build/helpers/ (40)
- `.gitignore`
- `bdir.asm`
- `bdir.bin`
- `build.sh` — Assemble the three disc-only routines with WLA DX (both binaries are vendored) and byte-check them.
- `disc_glyph.asm`
- `disc_glyph.bin`
- `dispatch.asm`
- `dispatch.bin`
- `enemyname.asm`
- `enemyname.bin`
- `helper_adv.asm`
- `helper_adv.bin`
- `helper_shift.asm`
- `helper_shift.bin`
- `install.asm`
- `install.bin`
- `itembank.asm`
- `itembank.bin`
- `itemdraw.asm`
- `itemdraw.bin`
- `name4x7.asm`
- `name4x7.bin`
- `name4x7_font.inc`
- `namecopy.asm`
- `namecopy.bin`
- `romaji_labels.asm`
- `romaji_labels.bin`
- `romaji_labels_v2.asm`
- `romaji_labels_v2.bin`
- `romaji_name.asm`
- `romaji_name.bin`
- `romaji_stride.asm`
- `romaji_stride.bin`
- `spells.bin`
- `subs.asm`
- `subs.bin`
- `subs_cues.inc`
- `subs_ncues.inc`
- `tramp.asm`
- `tramp.bin`

### build/notes/ (8)
- `bank_layouts.md` — Bank layouts — card bank `$68` and the name-entry pages (measured 2026-12-06, s41/s42)
- `engine.md` — Engine facts — layout, disc, encoding, patch sites, panel, invariants, record kinds
- `opcodes.md` — Opcodes — what the shipped helper code uses, and what `cpu_sim` can run
- `ops.md` — Operations — tooling, prior art, delegation, doc map, the rebuild runbook
- `pipeline_and_pages.md` — The two stages, the page pause, and why a gate must import the writer
- `renderer.md` — Renderer & display facts — the box writer, panel layout, palette, bank `$68` map
- `rules.md` — Rules — coverage policy, hard rules, failure modes, known negatives, gate semantics
- `text_byte_classes.md` — Text byte classes — what each byte in a string means  [measured 2026-12-05]

### build/audit/ (7)
- `.gitignore`
- `classify.py` — AUDIT-1 M1 — reachability classifier over a 64 KB CPU space.
- `cli.py` — AUDIT-1 CLI — read-only static audit of a PC Engine CD image.
- `load.py` — Load an image + regions into a 64 KB CPU address space (AUDIT-1 M1).
- `monbit.toml`
- `textaudit.py` — AUDIT-1 M2 — A4 text audit: observed draws vs corpus.tsv.
- `xref.py` — AUDIT-1 M2 — xref index, routine map and call graph over a classified code map.

### build/vwf/ (3)
- `font8x16.bin`
- `fontwidth.bin`
- `grid8x8.bin`

### build/kg/ (2)
- `kg_build.py` — Build a knowledge graph over the project notes. Stdlib only, deterministic.
- `kg_query.py` — Query the notes knowledge graph built by kg_build.py.

### build/release/ (2)
- `CREDITS_AND_LICENSE.txt`
- `monbit_disc_only_04e3d745.bps`

### build/notes_kg/ (1)
- `notes_index.py` — Local notes index: header-aware chunks + SQLite FTS5 (BM25), no external services.
