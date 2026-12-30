"""One read-only sweep of every text gate against the CURRENT artifacts.

Why: during session 23 the expensive `disc_only_assemble.sh` was the first place two text gates
(`untranslated_scan`, `subst_gate`) ever ran, so each fix cost a full 832-sector rebuild cycle.
Every gate below can run on the body image (`build/t2_en_dte_rec.bin`) without touching the disc.

  python build/gate_sweep.py            # all gates (engine_syntax is the slow one, ~2-3 min)
  python build/gate_sweep.py --quick    # skip engine_syntax
  python build/gate_sweep.py --list

Exit 0 only when every HARD gate passes. `fragment_gate` is a hard gate here because it also
measures the continuation JOIN; `prose_lint` runs in gate mode with the build's fail-on list.
"""
import argparse
import os
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
BODY = ROOT / 'build/t2_en_dte_rec.bin'


def gates(quick):
    g = [
        ('box_budget:work', ['build/box_budget.py', '--table', 'build/tr/en_all_rec.tsv', '--out', 'build/tr/_selftest_out']),
        ('box_budget:body', ['build/box_budget.py', '--table', 'build/tr/dte_out_rec.tsv', '--out', 'build/tr/_selftest_out']),
        # The CUMULATIVE model: a record that draws more than 5 lines reaches slot 6, and slot 6 is
        # flush against the sprite table (0x7D50 + 0x1B0 = 0x7F00 = DVSSR). It printed FAIL and
        # charged nothing; now it is a ratchet.
        # Measured on en_all_rec.tsv - the table rec_assemble step 0b actually uses (468 records).
        ('box_cumulative', ['build/box_budget.py', '--table', 'build/tr/en_all_rec.tsv',
                            '--out', 'build/tr/_selftest_out', '--total', '--ratchet',
                            'build/gate_baselines.json']),
        ('prose_lint', ['build/prose_lint.py', '--fail-on',
                        'orphan,dbl_space,curly,emdash,filler,ai_vocab,editorial']),
        ('fragment_gate', ['build/fragment_gate.py']),
        ('untranslated', ['build/untranslated_scan.py', '--bin', str(BODY), '--allow-pending']),
        # s72 GATE-REVIEW: `--allow-pending` above empties the pending classes (AGENTS rule 12). The disc
        # stage pairs it with this ratchet, which charges EVERY class against gate_baselines.json; the sweep
        # never ran it, so the sweep's `untranslated` PASS was the weak half alone. --out keeps the tracked
        # build/tr/jp_census.tsv untouched.
        ('jp_census', ['build/jp_census.py', '--ratchet', 'build/gate_baselines.json',
                       '--out', 'build/tr/_selftest_out/jp_census.tsv']),
        ('subst_gate', ['build/subst_gate.py', '--bin', str(BODY)]),
        # SCAN-S1: a body that crosses a sector wall has a continuation no 0x1E walk enumerates on
        # its own, and `untranslated` skips the residue test for a COVERED record - so a dropped row
        # leaves the tail drawing Japanese with every gate green. Reads PRISTINE + the DISC (what
        # ships): 104 of 5,901 records cross a wall today and all ship; floors stop a broken walk.
        ('sector_wall', ['build/sector_wall_gate.py', '--ratchet', 'build/gate_baselines.json']),
        # Code/tiles awareness: every gate above assumes its input is text. This one checks that claim
        # against the image, so a translation aimed at a bitmap or a font fails here, not on screen.
        ('box_geometry', ['build/box_geometry.py']),
        ('code_aware', ['build/code_aware_gate.py', '--bin', 'build/t2_vwf.bin',
                        '--ratchet', 'build/gate_baselines.json']),
        # Bank-switch safety: a `tam` in code we patched with IRQs enabled is an IRQ window whose handler
        # pushes into the swapped bank (engine.md §HARDENED 2, measured by oss-pce-cd-bios on this core).
        # System Card spec: re-derive the EX_ slot table from syscard3.pce and fail if our documented map drifts.
        ('bios_spec', ['build/bios_spec.py', '--ratchet']),
        ('tam_guard', ['build/tam_guard_gate.py', '--patched', 'build/card_dte_rec.pce',
                       '--base', 'build/card_noop.pce', '--ratchet', 'build/gate_baselines.json']),
        # The hook that actually SHIPS: card_dte_rec.pce stores $35B7 and never reaches the disc (0 hits);
        # the shipped one stores $792D and jmp $CD00 with MPR2=0x68. Scan the disc itself.
        ('tam_guard_shipped', ['build/tam_guard_gate.py', '--shipped', 'build/t2_en_disc.bin',
                               '--ratchet', 'build/gate_baselines.json']),
        # Written bytes vs the documented sensitive blocks: byte-diffs both shipped images against
        # pristine and charges any run inside the ADPCM / PSG / CD-SCSI / VDC / IRQ code in card RAM.
        ('patch_overlap', ['build/patch_overlap_gate.py']),
        # The INVERSE question, adopted from translate-retro-game/romdiff.py (PA-2): patch_overlap
        # asks "did we write into a sensitive block?" (blacklist). This asks "is every changed byte
        # inside a span some artifact DECLARED?" (whitelist). The declaration is derived, never hand
        # listed: reinsert.slot_spec() for each row claim, the short-record draft, the outside-class
        # slot table, the patchers' own OLD byte strings, and the 8 KB installer block located by
        # patches_gate's anchors. Measured: 17,202 claims -> 5,526 spans, 409,679 changed user-data
        # bytes, 0 stray. A stray byte is a writer that wrote where nothing declared.
        ('declared_range', ['build/declared_range_gate.py']),
        # Declared is not correct: a claim can declare a span that is not text at all. The L1 strip
        # (session 41) was corpus row 0XD06111 - the markerless scanner read a BG tile map (palette byte
        # $71) as kana and a "translation" was written over map row 1 at ud 0xB57261. This fails on any
        # claim whose pristine bytes have the tile-map shape, and pins that map (ud 0xB57220, 0x780 B)
        # to pristine in the shipped disc. `notes/archive/l1_strip_root_cause_s41.md`.
        ('map_claim', ['build/map_claim_gate.py']),
        # Same investigation, three more ways a claim lands on the wrong bytes (ratchets, only go down):
        # a refused opcode-head row re-admitted by another draft (14 via the orphans draft), any claim
        # on an E0 script head (42), and a message cut at a sector start by the per-sector scanner (122).
        ('claim_target', ['build/claim_target_gate.py']),
        # VRAM destination contract: a write is only addressed if BOTH bytes reached the VDC (A = low,
        # X = high for `jsr $E0AE`; `$0002`/`$0003` paired for the card's direct port writes). Static and
        # opcode-decoded; only sites our patch touched are judged hard, so data byte-coincidences and the
        # engine's own idioms cannot turn it red. The static half of the L1 strip investigation (row 55).
        ('vram_contract', ['build/vram_contract_gate.py']),
        # The push-and-RTS byte-shift class (`disc_only_install.md:64-68`): the dispatcher table stores
        # target-1 because RTS adds 1, and JSR pushes PC-1. Every one of the 16 entries (index mask is
        # `& $0F`) must resolve to a known routine entry that decodes as an instruction, and the disc
        # table must equal `build/helpers/dispatch.bin` — nobody compared the blob to the shipped table
        # before, and the off-by-one lands every routine one byte off.
        ('dispatch_targets', ['build/dispatch_targets_gate.py']),
        # The table above is a STATIC dispatch (push-and-RTS, target-1). This one is the RUNTIME half:
        # code entered through WRAM pointers (`JMP ($2005)`, `JMP ($20F8)`) that no `jsr` can reveal -
        # `jsr $A255` occurs 0 times in the image, yet the name screen reaches it. The map is harvested
        # by build/trace_xref.py from a real trace and pinned in build/tr/dispatch_runtime.tsv.
        ('dispatch_runtime', ['build/dispatch_runtime_gate.py']),
        # The seven text-hook call sites in bank $81 were pinned by NOTHING: a build could write the
        # right 8-byte hook into $7412 instead of $7411 and pass the whole sweep. Each site is checked
        # against its own expected bytes AND against the pristine anchors either side, so a move fails.
        ('call_sites', ['build/call_sites_gate.py']),
        # Coverage of the POINTER layer, not a byte check: census every JMP (abs)/(abs,X) whose operand is
        # in the engine's WRAM pointer window, and ratchet how many a trace has resolved (7 of 29 today).
        # The 22 unobserved ones are pinned as DECLARED sites so their opcode+operand cannot drift.
        ('dispatch_census', ['build/dispatch_census.py', '--check']),
        # The skills live outside the repo, so `build/SKILLS.md` is the only git-tracked record of them.
        # This gate fails when a skill is missing, when an index row points at a file that is gone, and
        # when a reference sits on disk with no index row (installed but undiscoverable).
        ('skills_map', ['build/skills.py', '--check']),
        # The tool index agents read before any emulator/render/trace/build step (AGENTS.md R-1):
        # build/TOOLS.md must be current and every script it names must exist.
        ('tools_map', ['build/tools.py', '--check']),
        # Encoded line budget: 26 bytes per 0x0D/0x1E-terminated line in the SHIPPED stream. Replaces the
        # line_chars gate, which counted source characters (markup included) against a limit that does not exist.
        ('enc_line', ['build/enc_line_gate.py', '--ratchet', 'build/gate_baselines.json']),
        # Audio: code_aware refuses CODE/GRAPHICS claims but allows "data", and ADPCM sample blocks
        # are high-entropy data. Measured: every fitted claim's pristine span is <= 6.15 bits/byte.
        ('audio_span', ['build/audio_span_gate.py', '--ratchet', 'build/gate_baselines.json']),
        # Token KIND vs the Japanese: a JP literal digit must be a bare [NN], a JP `＠·NN·` a `@[NN]`.
        # Session 29 shipped 252 rows of the wrong direction because nothing counted this.
        ('byte_class', ['build/tr/byte_class_audit.py', '--all', '--ratchet',
                        'build/gate_baselines.json']),
        # Page breaks: a JP page boundary the English lost merges two screens into one box, and wording
        # cannot put it back. The cause split (content missing vs restorable) is ONE implementation
        # (`tr/page_breaks_audit.py`), which `jp_en_audit` also calls for its own count. Ratcheted: only
        # rows whose English already carries the pages may be repaired by inserting `{1E}`.
        ('page_breaks', ['build/tr/page_breaks_audit.py', '--ratchet', 'build/gate_baselines.json']),
        # A drawn LINE is a line because the STREAM says so. `box_budget` splits the draft text on
        # `\n` and `reinsert.rows()` splits the body on `0x0D` *and* `0x1E`, so a page break with no
        # line break in front of it looks like a new line to every gate while the ENGINE keeps drawing
        # on the current row until the 192 px wrap fires - the next page's first words land off-box
        # and only the wrapped tail survives (0x2332B7 read `gs / and stop Gheel's / ambition.`).
        # 192 shipped rows had that shape. This gate reads the body image and requires `0x0D` before
        # every inner `0x1E`, then measures each line split on `0x0D` ONLY.
        ('page_sep', ['build/page_sep_gate.py', '--bin', str(BODY)]),
        # Page FILL: the engine pauses on `0x1E` where the text stops, so a page of 1-2 drawn lines
        # leaves the pause in the MIDDLE of the box (563 of 675 JP multi-page records: JP `[3,3]`, ours
        # `[2,2]` at 0x233A33). Reads the SHIPPED body + the JP cue and classifies every mismatch:
        # recut (break position only - HARD), merge (<= 3 lines total - HARD until decided), cost and
        # jp_odd (ratcheted; evidence per row in build/tr/page_fill_split.tsv).
        ('page_fill', ['build/page_fill_gate.py', '--bin', str(BODY),
                       '--ratchet', 'build/gate_baselines.json']),
        # Duplicate records: the SAME JP bytes ship at two offsets, the writer is offset-keyed, so a
        # row for one copy leaves the other Japanese and no gate saw it (the egg chest drew JP for
        # box 4 while every gate was green). Hashes the PRISTINE image, because a translated copy no
        # longer matches its twin - that is why this class survived every earlier pass.
        # mixed = some copies claimed, some not (HARD); orphan = no copy claimed (ratcheted).
        ('dup_record', ['build/dup_record_gate.py', '--ratchet', 'build/gate_baselines.json']),
        # The battle/script text lane has NO DTE ($FC -> tile per byte; $FB -> our $C800 patch maps
        # byte0<$80 to one ASCII glyph), so a DTE code there draws garbage or nothing. 322 of 17,210
        # rows are label/table strings and all 322 still ship a byte >= $80 - the battle box bug.
        # Also polices the one already-English ASCII table (0x250AF0) against any corpus row.
        ('ascii_lane', ['build/ascii_lane_gate.py', '--ratchet', 'build/gate_baselines.json']),
        # s59: each MODE-panel / seal-list `$FB` record must DRAW its label: pointer -> string -> 00 read off
        # the built disc. The byte-level patch checks passed while `Slow` drew "ow", Fast drew "Fast  Item"
        # and the seal header drew "Sigt" (the maintainer's label resizeevidence states).
        ('mode_panel', ['build/mode_panel_gate.py', '--bin', 'build/t2_en_disc.bin']),
        # s59: the spell names (ADPCM table, kana grid code, no extraction) are substituted by namecopy from
        # bank $68 $D000; the table must be on the built disc and its JP column must match the disc's table.
        ('spell_names', ['build/spell_names.py', '--gate', '--bin', 'build/t2_en_disc.bin']),
        ('name_entry_cells', ['build/name_entry_cells_gate.py', 'build/t2_en_disc.bin']),   # s59 NAME-ENTRY-1: Sp/blank/OK
        ('enemy_names', ['build/enemy_names_patch.py', '--gate']),   # s59: every real enemy name has English (unknown_names) and is on the disc
        ('enemyname_runtime', ['build/enemyname_test.py']),   # s86b: bank-$68 $CC60 -> bank-$69 $B000 enemy-name trampoline
        ('item_narrow', ['build/item_narrow_patch.py', '--gate']),   # s86d: bank-$7F narrow proportional item-name font + 177 full names
        ('itemdraw_runtime', ['build/itemdraw_test.py']),   # s86d: bank-$68 $C9A0/$C9C0 -> bank-$7F $B800/$B803 runtime test
        ('runtime_names', ['build/runtime_names_patch.py', '--gate']),   # s86g: $354E battle directions (bdir@$C680 x77) + $353E racetrack racers
        ('bdir_runtime', ['build/bdir_test.py']),   # s86g: emulator runtime proof of bdir@$C680 + all 11 C5/C7 items on built disc
        ('vm_operand', ['build/vm_operand_gate.py', 'build/t2_en_disc.bin']),   # s59 FIELD-CAST-1: no write over an E0 B0 pointer operand
        ('page_lines', ['build/page_lines_gate.py']),   # s61 PAGE-FIT-1: no page over 3 drawn lines (the box shows 3)
        ('ragged_breaks', ['build/ragged_gate.py']),   # s61: no mid-clause break where the next line fits (field dialogue)
        ('desc_names', ['build/desc_names_gate.py']),   # s61: item descriptions open with the full name, no @[10]
        ('name_row_pad', ['build/namerow_pad_patch.py', 'build/t2_en_disc.bin', '--gate']),
        # The party NAME has three widths in one game: entry 6 (ours), store 4 ($190C..$1910 with
# LV at $3911), panel 4 (declared by 79 menu rows `$FC -> $390C`; the drawer ignores the
# count and the FRAME clips). Recorded at today's numbers so it cannot grow; all must reach 0.
        ('name_field', ['build/name_field_gate.py', '--ratchet', 'build/gate_baselines.json']),
        # The name-entry labels: OUR painter ($A500) is called from a hook inside the clear routine
# at $A255, which runs AFTER the ~2 s fade wait - so the Latin column appears after the kana.
# ordering_invariant is reported, not gated: it becomes 1 when the call site moves, and
# --require-early is how that gets enforced from then on.
        ('name_labels', ['build/name_labels_gate.py', '--gate', '--bin', 'build/t2_en_disc.bin',
                         '--baseline', 'build/gate_baselines.json']),
        # A `tam` takes the REAL bank: $E8 is the IPL HEADER's $80-offset encoding of bank $68 and maps
        # nothing. The name-label painter shipped with `lda #$e8` for four sessions, so MPR6 selected an
        # unmapped bank, every table read came back $FF and the Latin grid never painted - residency and
        # disc-byte checks stayed green because nothing checked the VALUE. Runs on the asm sources.
        ('tam_bank', ['build/tam_bank_gate.py', '--gate']),
        # BUG-4: the panel's compass third row is drawn as literal record bytes `63 64 65`, which $6C50
        # maps onto the resident font page's lowercase slots (`c d e`). The fix moves the JP ART to the
        # blank page cells $EF-$F1 and repoints the record; this gate proves the art moved and that the
        # font cells still hold `c d e` (never the other way round).
        ('compass_slot', ['build/compass_slot_gate.py']),
        # The name4x7 blob's OWN bytes against the packer spec (build/tr/name4x7_sim.py). Two sessions
        # in a row shipped a blob that rendered blank - a pre-fix guard (s45) and a $4250 count given in
        # bytes instead of words (s46) - because nothing ran this file. It is a gate now.
        ('name4x7_sim', ['build/tr/name4x7_sim.py']),
        # The bank-$68 slots bounded by their NEXT OCCUPANT, and nothing crossing it (built image AND
        # disc), plus a negative control on the guard itself. The glyph deposit used to be checked
        # against $CD00 (1,280 B) with its real neighbour at $C950 (336 B): a 343 B blob passed every
        # gate and overwrote the name stride. s33 audit item, fixed s46c.
        ('layout_guard', ['build/layout_guard_gate.py']),
        # verify #39's freshness check without a rebuild: the body is stamped with the sha256 of every
        # module rec_assemble.sh invokes (derived from the script), so a stale body is caught by CONTENT
        # and a `git checkout` of a .py no longer turns the release gate permanently red.
        ('text_stamp', ['build/text_stage_stamp.py', '--check']),
        # HUD place-name banners: 12-byte fields drawn by the panel path, in no corpus row and no
        # ledger - every text gate was green while the box drew blank.
        ('banners', ['build/ui_banner_patch.py', '--gate']),
        # SCRIPT-CONNECT-1 (s83): the chain's draft + reloc.tsv are what final_en.tsv gives, and the built
        # disc carries that text at every registered spot (dialogue, labels, item tables, names, voice cues).
        ('final_en_draft', ['build/final_en_draft.py', '--gate']),
        ('script_gate', ['build/script_gate.py']),
        # VOICE-SUBS-1 (s56): timed subtitles for the 16 voiced lines with no text box. Reads the BUILT
        # disc: bank $69 records == bank69.bin (and the builder's --check), the installer's LBA cell, the
        # four site writes, the $7933 base byte, subs.bin at $CE00, dispatcher 2/3/5/A, and every cue
        # decoded through the engine's own wrap model back to voice_subs.json - no CR in any message.
        ('voice_subs', ['build/voice_subs_gate.py', '--selftest']),
        # REWRITE-PHASE1 (s69): content-deduped units + call-site instances + coverage + frozen tile-label
        # canon + per-scene context dossiers under build/tr/rewrite/. Verifies referential integrity,
        # every master ledger/corpus row disposed, table-copy counts, and required unresolved gap rows.
        ('instance_map', ['build/instance_map_gate.py']),
        # RELOC-FREE-SPACE-1 (s68): the relocation mechanism. Static: manifest rows are valid, the
        # built disc carries the 5-byte stubs at source, the bank payload sits at LBA 25200 and the
        # installer's cells name it. Runtime: reloc_test.py exercises subs_msg's redirect through the
        # real page-1 bootstrap/dispatcher in pceharness (stub -> new pointer + BASE $65; plain -> unchanged).
        ('reloc_disc', ['build/reloc_gate.py']),
        ('reloc_runtime', ['build/reloc_test.py']),
        # WRAP-PHASE-1 + JOIN-BREAK-1 (s56): auto-wrapped lines start at pen 3 like CR lines, and record
        # 0x233500 opens its own line - both read off the built disc and the frozen corpus.
        ('wrap_phase', ['build/wrap_phase_gate.py', '--selftest']),
        # AUDIO-1 (s56): every voice clip ships identical to JP and no corpus row sits in one - the
        # 'crackle' was row 0X17D3914, a 0x1E run inside ADPCM data, translated (tr/nontext_records.tsv).
        ('voice_pristine', ['build/voice_pristine_gate.py', '--selftest']),
        # END-MARK / WRAP-EDGE-1 (s56, Hermes): dte_fit trims '...' -> '..' on a 1-B overflow and its damage
        # report counts only lost words. Ratchet on rows whose fit lost punctuation.
        ('punct_trim', ['build/punct_trim_gate.py', '--selftest']),
        # The `つよさ` panel's eight labels: a composer block whose colon must be the game's own byte
        # $DE, not ASCII $3A (which lands on a blank page tile). Reads back all 8 and requires every
        # non-space cell to map to an inked page tile - the check the s50 hand edit needed.
        ('status_labels', ['build/status_labels_patch.py', '--gate']),
        # MENU-KANA-1 (s53): the field menu's ten rows. Two byte classes: the nine commands are packed
        # 4x7 art allocated out of the page's 27 untouched cells, and the seal line plus the item-menu
        # words are the page's own bold ASCII (3 cells hold exactly 3 letters). The gate decodes the
        # built image's page cells INDEPENDENTLY and compares PIXELS to the render - the s52 writer
        # encoded and checked with the same 4-bytes-per-row code, so its byte gate was green while the
        # art would have drawn garbage. It also re-derives the composer census and fails if an
        # allocated cell is still drawn by a row outside the ledger.
        ('menu_labels', ['build/menu_labels_patch.py', '--gate', '--allow-wide']),
        # ATTR-ORBS-1 (s53): the attribute screen's meters drew `a`/`b` where the Japanese game drew
        # round orbs, because codes $61/$62 are orb art in the page and our lowercase upload took
        # them. The gate reads the BUILT operand and regenerates the cell's pixels from the pristine
        # Japanese page - if it ever re-points at a letter, or the cell is not the orb, this goes red.
        ('attr_orbs', ['build/attr_orbs_patch.py', '--gate']),
        ('place_names', ['build/place_names_patch.py', '--gate']),
        ('ui_badges', ['build/ui_badges_patch.py', '--gate']),
        ('write_ledger', ['build/write_ledger.py', '--gate']),
        # s72 GATE-REVIEW: build-parity. disc_only_assemble.sh runs these on the built disc after edcre
        # (stages 7, 7c, 7d, 7e) but no sweep entry did, so a sweep could be green while the build's own
        # gate was red. All read-only against the current disc; reports go to _selftest_out.
        ('t1_disc', ['build/t1_gate.py', '--disc', 'build/t2_en_disc.bin']),
        ('patches_disc', ['build/patches_gate.py', '--disc', 'build/t2_en_disc.bin']),
        ('write_invariant', ['build/write_invariant.py', '--limit', '3']),
        ('coverage', ['build/coverage_gate.py', '--out', 'build/tr/_selftest_out/outside_raw.tsv', '--fail']),
        # STALE-REFS (s53): a gate registered for a renamed script, a writer that left the pipeline
        # with its gate still running, a baseline key no source names, or a doc quoting a count the
        # tools no longer produce. Reads the tree, not the disc: cheap, and it is what keeps every
        # other entry honest.
        ('stale_refs', ['build/stale_ref_audit.py', '--check']),
        # NAME-TAIL-1: the disc stage has called this with --gate for sessions, the sweep never did -
        # exactly the gap the stale-reference audit found, so it is registered here rather than
        # documented as a wart. Geometry + template bytes at 0A04FD and 0A0513.
        ('name_tail', ['build/name_tail_patch.py', '--gate']),
        # PARTY-NAMES-1 (s84): Marble's and the dragon's names - entry stays off the story flags, the panel
        # and the dialogue draw six bounded letters. BATTLE-WIDTH-1: battle lines fit the 160 px box.
        ('party_names', ['build/party_names_gate.py']),
        ('battle_box', ['build/battle_box.py', '--gate']),
        ('reloc_budget', ['build/reloc_budget_gate.py', '--ratchet', 'build/gate_baselines.json']),
        ('reloc_eligible', ['build/reloc_eligible_gate.py']),
        ('reloc_pump_only', ['build/reloc_pump_only_gate.py']),
        # NAME-FADE-1's early call site: `ea 20 19 79` at bank $80 $5C9C. It was opt-in behind
        # BANNER_HOOK=1, so a normal rebuild shipped the stock STZ pair and the name screen stayed
        # kana through the fade while all 42 gates stayed green.
        ('fade_hook', ['build/fade_hook_gate.py']),
        # The class behind fade_hook: a script the build runs changes shipped bytes because of an
        # environment variable (opt-in BANNER_HOOK dropped the hook; a PROBE_CALLER left set would ship a
        # probe). Every switch must be declared with its kind, and a shipped one must default ON.
        ('env_switch', ['build/env_switch_gate.py']),
        # Every row whose Japanese names a place must spell it the canon way - the banner fields ship
        # ONE spelling (6 cells), so a dialogue line that disagrees is a defect even if it is the more
        # common spelling. Ratcheted: 32 rows are pre-existing drift (country names + Tara/Beran/Banir).
        ('name_canon', ['build/tr/name_consistency.py', '--canon', '--ratchet',
                        'build/gate_baselines.json']),
        # Phase 2 rewrite gates: one canon board (build/tr/rewrite/canon_names.tsv) is the source of truth
        # for every name. Each reads the pristine JP from the unit registry and the English currently
        # shipping (legacy units.tsv) or, when present, the rewrite work TSV (final_en.tsv, --work); the
        # ratchet counts legacy drift so it only goes down. Board findings are hard (no ratchet).
        ('name_canon_all', ['build/name_canon_all_gate.py', '--ratchet', 'build/gate_baselines.json']),
        ('style_gate', ['build/style_gate.py', '--ratchet', 'build/gate_baselines.json']),
        ('name_presence', ['build/name_presence_gate.py', '--ratchet', 'build/gate_baselines.json']),
        # Phase 3 rewrite gates: run on the fresh translation work TSV (build/tr/rewrite/final_en.tsv),
        # never on the legacy units.tsv hint. rune-carrying markers must match the JP token inventory,
        # every JP glossary term must carry its canonical English, and every lane-translated unit
        # must have a non-stale judged OK review whose quoted EN matches final_en exactly.
        ('rewrite_markers', ['build/rewrite_markers_gate.py']),
        ('rewrite_terms', ['build/rewrite_terms_gate.py']),
        ('fidelity_gate', ['build/fidelity_gate.py']),
        # Phase 4 fit policy (s77): every overflow in build/tr/rewrite_fit.tsv must carry an explicit
        # disposition in build/tr/rewrite/fit_policy.tsv (reword target for the Phase 4 loop, or
        # relocated with a reloc.tsv proof row). Fails on unmarked/unmeasured overflows, stale
        # snapshots, and any menu-table overflow (menus cannot reflow or relocate).
        ('fit_policy', ['build/fit_policy_gate.py']),
        # MENU-KANA-2: a composer row that still draws the Japanese page. These rows live in the
        # resident 8x8 page (tile = byte + $80), not the dialogue encoding, so no text tool and no
        # census sees them - 30 of them shipped while every other gate was green. Two failure kinds
        # are counted: still byte-identical to JP with a non-ASCII code, and code $61-$7A, which our
        # lowercase page repainted (キック renders "wox", ガッツ renders "o" today).
        ('composer_jp', ['build/tr/composer_jp_rows_gate.py', '--ratchet',
                         'build/gate_baselines.json']),
        # Savestate inventory: `build/states*/` is git-ignored, so FILEMAP can only point at the
        # generated index. A state added, deleted or re-saved without a `--write` leaves the map
        # describing files that no longer match - and a state is selected by filename alone.
        ('state_map', ['build/state_map.py', '--check']),
    ]
    if not quick:
        g.append(('engine_syntax', ['build/engine_syntax.py', '--pristine', str(PRISTINE),
                                    '--built', str(BODY), '--claims', 'build/tr/dte_out_rec.tsv',
                                    '--allow', 'build/tr/engine_syntax_allow.tsv',
                                    '--max-short', '4500']))
    return g


def last_line(out):
    lines = [l.strip() for l in out.strip().splitlines() if l.strip()]
    return lines[-1][:110] if lines else ''


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--quick', action='store_true', help='skip engine_syntax (slow)')
    ap.add_argument('--list', action='store_true')
    a = ap.parse_args()
    gs = gates(a.quick)
    if a.list:
        for name, cmd in gs:
            print(name)
        return 0
    # KNOWN-RED: gates that are red BY DESIGN and must not fail the sweep, because their redness IS the
    # tracker for outstanding work. `name_field` reports entry 6 / store 4 / field 4 - the three widths
    # of one name. It goes green when the display path is reconciled (kickoff_session36 Task 2), and
    # removing it from this set is how that gets closed - never by relaxing its baseline.
    KNOWN_RED = set()   # s45: name_field now measures entry 6 / store 6 / field 6 and passes
    # GATE-ENC-1 (s72): every gate runs in Python UTF-8 mode and its output is decoded as UTF-8, so a
    # plain `python build/gate_sweep.py` behaves exactly like the documented `PYTHONUTF8=1` run. Without
    # it a cp1252 console made name_labels fail on gate_baselines.json and could kill the reader thread
    # on a child's Japanese output. Under PYTHONUTF8=1 this environment is unchanged.
    env = dict(os.environ, PYTHONUTF8='1')
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='replace')
    bad, rows = 0, []
    t0 = time.time()
    print(f'gate sweep — {time.strftime("%Y-%m-%d %H:%M:%S")}  ({"quick" if a.quick else "full"})')
    for name, cmd in gs:
        ts = time.time()
        r = subprocess.run([PY] + cmd, cwd=str(ROOT), capture_output=True, text=True,
                           encoding='utf-8', errors='replace', env=env, timeout=1800)
        out = (r.stdout or '') + (r.stderr or '')
        ok = r.returncode == 0
        known_red = (not ok) and name in KNOWN_RED
        bad += 0 if (ok or known_red) else 1
        rows.append((name, ok, last_line(out), time.time() - ts))
        tag = 'PASS' if ok else ('KNOWN-RED' if known_red else 'FAIL')
        print(f'{tag:9s} {name:16s} {rows[-1][2]} ({rows[-1][3]:.1f}s)')
    nred = sum(1 for n, ok, _l, _t in rows if (not ok) and n in KNOWN_RED)
    print(f'\n{len(rows) - bad - nred} passed, {nred} known-red, {bad} failed — {time.time() - t0:.1f}s')
    if bad:
        print('DO NOT BUILD: a text gate is red against the current body.')
    return 0 if not bad else 1


if __name__ == '__main__':
    sys.exit(main())
