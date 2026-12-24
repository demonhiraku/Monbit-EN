# Rules — coverage policy, hard rules, failure modes, known negatives, gate semantics

> Split out of `AGENTS.md` / `NEXT.md` on 2026-12-04. Content is verbatim; nothing was
> rewritten. Refactor scope: `build/notes_reorg2.py`, audit: `build/tr/notes_reorg_audit.md`.
> Load on demand — `python build/notes.py show rules`.

## RAM we may use for our own bytes (hard rules — s56, after two wrong homes in a row)

- **Never park our storage in BaseRAM because it looked empty.** Twice in a row a "free" byte was stock
  state that no savestate happened to show: `$353E` (entry 0 of the marker-slot table at `$7658`, and on the
  JP disc the live `100 G` money string) and then `$35B5-$35BA` (destination of the `ldx #$05` copy from
  `$38BC` at `$CF14-$CF35`/`$CF47`; the loop exits at the FIRST `$FF`, so a string shorter than six is never
  wiped and is copied in full). **"Zero in N states" is not evidence** — a rarely-run writer leaves no trace,
  and pointer writers (`$FA/$FB := dest`) never appear in an address grep.
- **Our persistent bytes live in our own bank `$68`** (mapped at `$C000` while our code runs; stock never
  maps it, so it is unreachable *by construction*). Current: DTE flag `$C670`, glyph advance `$C671`, in the
  `$C660-$C70F` hole between the advance table (`$C600`+96) and the decoder (`$C710`). **Everything that
  touches them must run with MPR6 = `$68`** — a test program (or a handler) that seeds them while unmapped
  writes another bank and reads back 0.
- **`t1_gate` enforces both halves, and it is the rule, not a note:** the decoder's five flag operands must be
  the same address, that address must be `>= $C000` (a BaseRAM flag fails the build), and `$C670`/`$C671` must
  **ship as `00`** in `bank68.bin`, `bank68_install.bin` and the built image. That zero is the only thing
  "starts clear at power-on" rests on (the game's RAM clear never reaches bank `$68`; the installer writes the
  blob before `$4000` exists).
- **Never clear the DTE flag in the pump hook at `$7411`.** That hook is the decoder's call site; a `stz`
  there makes call 2 of every pair see 0, re-emit the first half and lock the pump. Every non-pair path
  already clears the flag, so a stale `FLAG=1` costs exactly one letter.
- **Do not claim X/Y survive the DTE decoder** (`asl a / tax`, `ldx #$01`, `ldy #$01`); `PRE` (`$DAC1`) is what
  saves them. And the shipped path needs no WRAM for MPR6 — `tramp.asm` stores it into `ret2`'s own `lda #imm`
  operand at `$792D`.

## Before blaming our patch for a display bug (s56)

- **Run the pristine JP disc at the same record first.** If JP shows the defect, it is stock behaviour and the
  finding is written down, not patched. (s56: JP drew the Great Priest box in three complete lines, twice, so
  PAGE-BREAK-1 is ours.)
- **Compare the unit, not just the value.** Stock keeps `$7B`/`$352C` in **characters** (live JP: `$10`/`$11`);
  our VWF makes `$7B` a **pixel** count (EN state `$AE` = 174, while `$352C` = 181 — and 181 is not a character
  count for a 17-column box, so **the EN side's unit is itself unmeasured**), and the stock test at `$74F9` is
  `beq` (exact). A number that "looks close" is a unit question until measured. `$353B` counts lines and resets
  at 3; whether a continuation box can inherit a stale count is the open hypothesis, not a finding — measure the
  three lines before rewriting the rule.

## Before quoting a trace (s56)

- **`set_trace_log` refuses to start until its output directory exists** — `mkdir` it, then start.
- **A trace is evidence only if the event class you need is in it.** `grep -c '\[SCSI\]' file.txt` (and the audio
  class) before analysing; the s56 capture produced 96 ADPCM register entries at the title screen and **zero SCSI
  reads**, so it proved nothing about the scene it was meant to cover. Arm the logger *before* entering the scene,
  and put the annotator in `build/` (`build/tr/annotate_cd_trace.py`) rather than in scratch.

## Known negatives — do not re-derive

- **A record whose text ends at byte 2064 of its sector is NOT truncated — that is EDC.** Mode-1 layout is
  `16 hdr + 2048 user + 4 EDC + 8 reserved + 276 ECC`, so a string cut at the user-area wall continues at the
  **next sector's user start**, and the four bytes after it are the *old* EDC (the JP track's value), not
  markup. Measured 2026-11-30 on all six `00`-headed item descriptions: `offset + len == 2064` in every case,
  and `edcre` rewrote `0x74BDB5`'s `F0 1B 90 20` to `CA 55 0B 8C`. **Do not build a string assembler for a
  "fragment" until the slot arithmetic says it really is cut mid-data.**
- **Substitution markers must be preserved token-for-token, and the name call is FOUR bytes.** The tokens are
  name `81 97 82 6C` (`＠Ｍ` = fullwidth `＠` + SJIS `Ｍ`) and entities `81 97 10/11/12` (`＠·10·..`).
  Counting `81 97` undercounts; flagging any byte in `81–9F` gives **228 false positives** (the `82 6C` of
  `＠Ｍ` looks like a stray lead byte). A bare `10–12` is **not automatically a defect**: bare `0x10–0x19`
  draw the digits `０..９` (`f8=$3F+c, f9=$82`) and the JP uses them for prices/counts. The rule that holds
  is relative — a bare byte is a defect only where the EN exceeds the JP's own count for that digit, i.e.
  the call's `81 97` prefix was dropped. Measured 2026-11-30 with `build/subst_gate.py`: of the 103 rows in
  `build/tr/subst_integrity.tsv`, **50 were false positives** (bare price/count digits the JP also has, and
  page records whose English was merged into page 1). The real surface is **20 units in the 0x1E/UI/short
  classes** (18 marker restorations, 2 wrong-content) **plus 43 distinct marker-less battle/system texts
  duplicated ~75× = 1,450 rows**, which the 0x1E-only triage never saw (`0x233A1F` lives there). Fixed in
  `build/tr/archive_superseded_2026-12-01/draft_subst_fix.tsv` (56 rows); gated by `subst_gate.py`. Detail:
  `build/scanner_notes.md` §9.5–9.6.
- **A marker-less row that starts inside a `ui_strings` span duplicates that class's write.** Measured
  2026-11-30: 4 of 11,232 marker-less rows overlap (all in the credits block), producing doubled credits text
  (`Chiba` + `Keiichi` written twice) and `VERIFY 0xC00EB1: body mismatch` (6 slot errors). Both
  `markerless_guard.py` (as verdict `ui-span`) and `markerless_expand.py` now refuse them.
- **Scene blocks load as CONTIGUOUS SLABS, and slab bodies carry no internal pointer.** Measured 2026-11-30
  from 8 live captures: 25 bodies at `base = $A953 + (off − 0x12A1B3)`, **0 mismatches**, 613 B. Inside a slab
  the disc↔CDRAM mapping is exact; across slabs it is not. `0 of 28` loaded bodies carry an `E0` self-pointer —
  the drawer supplies the text pointer (pump `$F8/$FA`), so `head_measure.py`'s `N/337 heads` cannot rise by
  playing. Heads 14 and 6 came from self-pointer blocks (chest states). Detail: `build/scanner_notes.md` §8.
- **Static scanning cannot find text embedded in code regions — but that cost exactly ONE string, and it is
  now enumerated.** Measured 2026-11-30 with `build/code_embedded_scan.py` (keys on consecutive kanji): the
  disc yields **276,205** runs with >= 2 kanji, **275,751 unowned** — graphics/font data hits the kanji range
  by chance, so a kanji heuristic is useless. **However the specific region is fully readable**: the run at
  `0x25036E` is preceded by opcode operands (`0x250377` is `0xB9`, an operand — which is exactly why every
  scanner misses it), and the text actually starts at **`0x250378`**. That block (`0x250378..0x2504F0`) is 9
  variable-length `00`-terminated strings — **8 already English, 1 still Japanese** — enumerated in
  `build/tr/warning_table.tsv`. The single Japanese entry is the backup-RAM-not-initialised warning. **There
  is no static reference to it**: the only `78 03 25` in the image is coincidental data (neighbouring
  3-byte words are nonsense addresses, not a pointer table). So the correct next step is a *runtime* check,
  not more scanning: boot with cleared BRAM and see whether that screen draws. Do not overwrite
  `0x250378` until that is proven — the bytes around it may be executing code.
  **Proven 2026-12-19, statically:** the text runs at CPU `$B918` (narration `$BA00` = `0x250460`), and the operand
  right before it is `E0 B0 18 B9`, a pointer to `$B918`. Text = `0x250378..0x2503D6`, its `00` at `0x2503D7`;
  95 B may be written there, nothing before it.
- **`leftover-japanese` on an EN row is a real JP *prefix*, not a decoder artifact.** Measured 2026-11-30:
  of the 90 rows the gate flags as EN-with-residue, **85 have the exact shape `<JP bytes> 1E <English body>`**
  (5 more have the same parts, marker not adjacent) — the body is translated, the bytes *before* the `1E`
  are untouched Japanese. Do **not** explain these away as our DTE codes: the shipped dictionary occupies
  **`0xA0–0xFF`** (`CODE_LO = 0xA0`, 96 codes), so a byte in `0x81–0x9F` is genuinely SJIS, not our text.
  Whether the pre-`1E` prefix is ever drawn is unproven — one battle-state screenshot decides it. Until
  then treat these 90 rows as **partially translated**, not as noise.
- **"It decodes to kana" is not evidence of text in this game.** The encoding turns *arbitrary* byte pairs into
  kana, so kana is the default rendering of data. Measured 2026-11-30 on the short-record class: a
  "contains a kana run of 2+" rule called **359 of 487** texts real, and translating them produced invented
  English (`はヘこナ` → "Hey!", `ギヅ` → "Hi"). A substring test against known interjections called **6**
  real — and those are the ones actually visible in play (animal cries, a greeting). When a class looks
  suspiciously large, test for *words*, never for script.
- **`status` in a ledger is a SNAPSHOT, and it goes stale silently.** Measured 2026-11-30: `0x25042B`,
  `0x25044D`, `0x250456` read `status=JP` in `markerless_enum.tsv` while the disc already said
  `Which file / to load.`, `Loaded.`, `No load.` — three "untranslated" rows that were in fact translated.
  Re-run the class's enumerator before quoting any count built on `status`, or byte-compare against the JP
  track. This is the `ja`-column trap one level over: the label is history, the disc is truth.
- **Marker-less script blocks do NOT come from story cutscenes.** Measured 2026-11-30 on
  `build/states_in/cutscene1_jp.ggs` (crc `1B764E84`, captured mid-cutscene): only 3 bodies were loaded and
  all three were file-select UI strings, none a quarantine block — 0 heads measurable. Cutscene dialogue
  lives in the `0x1E` record class. The 337 quarantine bodies therefore need **town / NPC interaction
  states**, not story scenes; that is where to point a capture session.
- **`ja` in every ledger is the PRISTINE JP SOURCE, never the current disc bytes.** `markerless_enum.tsv`,
  `untranslated_report.tsv`, `messages_strict.tsv`, `ui_strings.tsv` all carry it with that one meaning, so a
  row whose `ja` looks Japanese may already be translated — 9,535 `EN` rows do. Judge a row by
  `status` plus a byte compare against the JP track (`Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4)
  (Track 2).bin`). And remember "identical to pristine" proves only *untouched* — untouched code is identical
  too, which is how a 110-row "untranslated" bucket turned out to hold one real string. Full table of columns:
  `build/README.md` → "Column semantics".
- **The marker-less `plain` bucket is junk-dominated — do not treat its row count as work.** Measured
  2026-11-30: of the 110 rows that are still byte-identical to the JP track, **20 begin with an `0xE0` VM
  opcode head** (writing English over them destroys the instruction) and **13 are ≤12-byte fragments**
  (`·10··10·{1A}`, `·10·マ{1A}`) — every single row falls into one of those two classes, and only **one**
  (`0x80A0AB` `{1E}おーう` → `Ooh`) was genuine translatable text. A large `markerless-plain` count is
  therefore *not* evidence of missing translation; check the first byte and the length before planning work
  from it.
- **A record can be TRUNCATED IN THE SOURCE, not just in the slot.** Measured 2026-11-30 on the
  outside-record prose: `0x74BDB5` runs 31 bytes, ends with a genuine `00` terminator, and its Japanese
  stops mid-word at `装備す`. **Use `build/string_assembler.py` before translating any suspicious string** —
  it searches the track for every copy (multi-key), keeps the longest, and writes `build/tr/fragment_map.tsv`.
  First run: 6 of 22 rows recovered from a longer sibling copy (`0x12E87D` 51 B → 100 B), ~7 were already
  complete, ~9 are genuine fragments with no longer copy (`0x8BA364` = `満月の盾（ま`) and are pointer-level
  problems. Translating a fragment produces text like `Star Hair Orn / Equip`: correct and useless.
- **No free space in the executable window.** The one 15-byte fill run (`$51BB`) is a live table,
  `$6EC6` is runtime scratch, and `$BFBC` (68 B) is **unmapped while text draws** (`pla`/`tam #$20`
  at `$7447-48` swaps MPR5). The "420 B / 440 B holes" at `$9E5C`/`$DE48` are in pages never mapped.
- **No ASCII path in the engine.** Code `0x41` becomes SJIS `$82C0` (a kana); katakana codes are
  rejected by `EX_GETFNT` in ASCII mode and render blank. So under the ASCII build, **untranslated
  text is visible garbage** — the corpus must reach 100 %.
- **A text byte carries no language marker (measured 2026-11-28).** The 12-byte dispatcher patch leaves
  `$F9` = the raw text byte and `$F8 = $82` for *every* code `$20-$7F`, so an English letter and a
  hiragana character are byte-identical at the glyph stub `$78AA`; JP katakana `$A0-$E6` is expanded by
  the DTE hook (`$7411`) one stage earlier. **No per-character kana fallback can exist** — write-up and
  the per-body alternative: `build/kana_fallback_plan.md` §11. Related: the engine sets `$FF = 1`
  (12x12) at `$78A6`; the `$FF = 2` in our image is *our* VWF patch, and the stock card's `$F124` uses
  only bit 0 of `$FF` for geometry (`$F188` also folds it into the glyph bank).
- **The menu/`draw-string` text path is `$76FE`, reached from `$6B32`→cook `$6B5C`→draw `$6C08`→`$FB`
  handler `$6DA3` (measured 2026-11-28).** `$76FE` reads two text bytes per glyph (`LDA ($79)` → `$F9`,
  `LDA ($79),Y` → `$F8`), fetches at `$7712` (patched to `jsr $7919`, dispatch index `C` → glyph
  `$C800`), advances/blits at `$7790`/`$7719`. Its glyph destination `$FA/$FB` is **`$2620`, which is
  work RAM (`$2000-$3FFF`, bank `$F8`)** — so any replacement buffer must be work RAM too; bank `$68`
  is **not mapped** at draw time (`MPR6 = $87`). Source strings are raw 2-byte SJIS; the title labels are
  `ＳＴＡＲＴ` / `ＣＯＮＴＩＮＵＥ` at **`0x9DC45` / `0x9DC50`** (bank `$87`, physical `$10FED5`). The
  fifth session's "shared buffer with the BAT row" story was retracted — it was measured on the body
  image, which has no renderer. Details: `build/title_labels_notes.md`.
- **`$76FE` reads TWO bytes per glyph, except in the work-RAM name buffers (measured 2026-11-28).**
  The stride is the `A` our `advance2` helper leaves for the displaced `lda #$02` at `$771E`: **1**
  when the text pointer is `$38A5..$38FF`, **2** everywhere else. `$38A5` is the shop/inventory name
  buffer (measured live in a shop: `旅人の服` at `$38A5` with the next name packed right behind it),
  so the three already-verified consumers — cooked-stream labels, the `$767F` YES/NO prompt, and
  `$3868` — keep the 2-byte form and were re-verified by cold boot after the change. Why it matters:
  the item/equipment name table is packed and fixed-length, so a PAIR-encoded name can use only half
  its slot (a 6-byte entry holds 3 characters — `build/item_names_patch.py --pair` demonstrates the
  80+ overflows); a 1-byte stream lets every entry hold its full JP byte count. `tramp_test.py`
  covers the narrow mode; wide mode is what the labels exercise at runtime.
  **The address test alone is not enough** — the game ALSO keeps raw SJIS in that buffer (measured
  2026-11-28 on the shop item screen: `$38A5` held `元気のコケ` when `$7AC0` drew it), and drawing an
  SJIS pair one byte at a time leaks the trailer bytes as ASCII: the item panel's first row read
  `C   R P`. So narrow mode also requires the TWO bytes ahead to be `< $80` (our streams are pure
  ASCII; an SJIS pair always has a lead `>= $80` in the first byte). Anything else stays 2-byte and
  draws blank exactly as before. Probe recipe: execute-break at `$7AC0` (the name wrapper) and read
  `$38A5` at entry; a write breakpoint over `$38A5-$38FF` catches the BIOS glyph deposit instead
  (`STA ($FA)` at `$F425`, called from ~`$415A`) — the game stages 12x12 glyph bitmaps in the same
  buffer.
- **The item/equipment name table is 156 COPIES, not one.** `0xABC1E` is only the first; the same
  block repeats at `0x12600`-byte stride in every scene bank (a few banks off by ±2 B), exactly like
  the marker-less messages. Patch them all (`build/item_names_patch.py`, which finds each copy by its
  own bytes — `星の髪飾り` walked back 6 B — so it never trusts the stride). One bank carries a VARIANT
  name (entry 78 = `魔法の玉` there, `幸運の玉` in the other 155), so map entries by JP BYTES, never by
  index. Entry 0 is 5 non-SJIS bytes and entry 60 is empty; both are deliberately left alone.
- **Never debug the renderer on the body image.** `build/t2_en_dte_rec.bin` (60,067,728 B) has no
  disc-only renderer — it is installed at boot by the IPL block — so `$78AA` there is stock `jsr $E060`
  and bank `$68` is empty. Renderer measurements must run on `build/t2_en_disc.bin` (60,077,136 B) or an
  assembled disc. This single mistake cost the fifth session its root cause.
- **The half-width A-Z/0-9 tiles (VRAM 176-185 / 193-218, `tile = ASCII + 0x80`; T2 `0xA9330`
  digits / `0xA9682` letters, stride 32 B, 2bpp MSB-first) are the game's PANEL font.** Dialogue
  never reaches them.
- **The 12x12 card font** is byte-exact matchable at 18 B/glyph anchored `あ = 0x30C06`, but outside
  kana its order is not SJIS, so pointing ASCII at full-width Latin does not work (measured).
- **An 8 px advance is not a 2-byte patch**: `$78E5`+`$7915` alone fragment glyphs — the 4-tile write
  and its mask assume 16 px cells.
- **Dialogue text is composited into VRAM** (read-modify-write), so static tile-bank matching fails
  on text rows (`build/bat_find.py`: best 30 %). The text pump `$73FB` draws one character per call
  and is **dormant once a message is complete** (0 calls in 60-90 frames, instrumented) — editing
  CDRAM cannot redraw a finished box.
- **RetroArch states need `build/rzip.py` + `build/transplant.py`** (418,976 vs 418,951 B, else
  `unserialize` REJECTS). A rejected state silently boots the disc — check the load line. A state also
  restores the **game code** into CDRAM, so a disc-side code patch (`discpatch`, `vwf_patch`) is
  invisible in a state run: re-apply it with `build/gate_state_code.py` (74 bytes differ).
- **Never patch CDRAM by `addr - 0x4000`** — the CPU↔CDRAM mapping differs per 8 KB page. Use
  `build/cdpatch.py` (byte pattern).
- **Tile layout** `p0=b[2r], p1=b[2r+1], p2=b[16+2r], p3=b[16+2r+1]`, MSB-first (bit 7 = leftmost);
  framebuffer 256x243 with a 3-row offset (`y_bg = y_png - 3`).


## Agent operations — failure modes to avoid

- **READ THE NOTES BEFORE YOU TOUCH ANYTHING.** Every session starts from: `BOOT.md`, `NEXT.md`,
  `TASKS.md`, the newest `build/tr/handoff_s*.md`, `AGENTS.md`, and the ONE topic/subsystem note for the area
  you are about to change (`python build/notes.py list`). Facts marked VERIFIED are not re-derived. If a note
  contradicts your measurement, update that note in the SAME commit.
- **Standing skills — load these, do not rely on recollection.** `skill_view('hermes-agent')` whenever the
  work touches Hermes itself (config, tools, delegation, skills, local models) - it is the operating guide
  and the docs index; `skill_view('verify-subagent-claims')` BEFORE acting on any delegated report (a
  child's summary is a self-report); `skill_view('systematic-debugging')` before a fix that is not yet
  root-caused. A skill is procedural memory: if this session teaches a procedure, a pitfall or the user's
  preference for a recurring task, patch the skill that owns that task instead of writing a note nobody
  will open. Project skills live repo-locally under `.agents/skills/` (indexed in `build/SKILLS.md`,
  portable across Claude, Antigravity, and Hermes; in Hermes run `hermes skills trust <repo>`).
- **A delegated agent must NEVER rewrite an existing file in place — deliver a NEW versioned path.**
  Measured cost, 2026-12-01: a delegated pass regenerated `build/tr/draft_manual_zzzzzzz_s18_wordloss.tsv`,
  silently replacing 895 measured rows with 564. The word-loss queue went 563 → 916 and ~330 finished
  rows had to be re-derived. Same class: `sed -i` on a repo file, `--write` onto a path the child did not
  create, writing into `build/tr/archive_*`. Rule: a child writes `<name>.sNN.tsv` (or any unused name),
  reports the exact path, and the parent adopts it with an explicit `[ -f ]` `--extra`/glob line. Every
  `delegate_task` brief carries this sentence verbatim: *"Do not overwrite an existing file: write a new
  versioned path and report its name; never `sed -i` a repo file."* Check `git status` for a modified
  file you expected a child to leave alone before you trust its report.
- **`build/coverage_gate.py` proves the COMPLEMENT of the no-Japanese gate** (added 2026-11-30, report-only
  at assemble stage 7). The old gate only asked "is any *listed* record still Japanese", so text outside
  every class (a save-screen line, item descriptions) passed green. The coverage gate asks the inverse:
  every user-data byte must be inside a record/marker-less/UI span, inside `protected.py`'s ranges, or
  listed as OUTSIDE; OUTSIDE runs are scored for prose. Current numbers on a green build: 8.23 M B covered,
  51.8 M B outside (code/graphics/audio, counted not failed), **22 prose runs** listed in
  `build/tr/outside_prose.tsv`. Do not promote it to `--fail` until that noise bucket's false-positive
  rate is characterised — a gate that cries wolf gets ignored, which is how the old one failed.
- **Before shipping or trusting any build result, run `python build/verify_outputs.py [ -v ]`.** It is the
  staleness gate added 2026-11-30 after a 4 KB blob from an abandoned design shipped and blanked all
  compressed text. It proves 39 things, cheapest first: 32 about the machine code + 7 text-chain (inputs exist and are non-empty; `bank68.bin` and
  `bank68_install.bin` are 8192 B and both carry the 192-byte table at `$DE00` (compared against
  `build/tr/dte_dict_rec96.bin` byte for byte); the disc's IPL block says `IPLBLN = 4` and its last four
  sectors really contain the table; no derived artifact predates its own input; and every `FILE` in
  `monbit_disc.cue` exists. Exit 1 means **do not ship** — rebuild with `bash build/disc_only_assemble.sh`.
  Verified in both directions (missing `install.bin` fails it; restored tree passes 39/39), so a red gate
  is real, not decoration.
- **`disc_only.py` and `disc_only_install.py` fail closed** on missing `build/helpers/install.bin` or missing/failing
  `edcre` (and `disc_only.py` deletes any stale `bank68_install.bin` first so an older 4 KB blob cannot ship and blank
  DTE pairs). After every rebuild, `verify_outputs.py` proves `bank68_install.bin == 8192 B` and carries the 192-B DTE table.
- **`debug_reset` (and state loads) ZERO the whole 192 KB card RAM — an INTACT/TOUCHED canary verdict is
  only valid within one continuous run.** Proven live 2026-11-30: banks `$7B-$7F` stayed `0xA5` through
  boot, cutscenes, a shop and a whole battle, but read all-zero immediately after a reset *on the BIOS
  screen, before any game code ran* (196,608 bytes differ = the entire card, instantly). Re-filling the
  card is the only way to continue a canary across a reset. Never compare a state from one run against
  a baseline from another and call it a regression. See `build/canary_results.md`.
- **ANY debugger interaction leaves the emulator PAUSED — check `debug_get_status` and `debug_continue`
  after every `debug_reset`, `load_state`, `save_state`, `get_*_status`, breakpoint edit, etc.**
  (user, 2026-11-30: "your messing with it pauses it. its a quirk of the debugger always check").
  Symptom of forgetting: input macros run, nothing on screen changes, screenshots repeat the same
  frame, and it looks exactly like a text-render bug or a wrong button. It cost this session multiple
  misdiagnoses (I blamed the buttons, then the game, then the translation). Verify `paused:false`
  *before* concluding anything about input, and re-check after each inspection call.
- **Monbit's face buttons are NOT the usual PCE mapping — check both before writing a macro.** Measured
  live 2026-11-30 (user correction): in the battle command grid **`I` confirms** (pressing it consumed
  the turn and the enemy acted, HP 15→13), while `II` advanced the post-battle dialogue box but did
  **not** confirm a menu entry, and `RUN` does nothing in-game at all (`RUN` is only the BIOS boot
  button on the title). Do not assume "I = confirm, II = cancel"; verify per context by watching for a
  state change (HP, cursor, screen), because a wrong button looks exactly like a frozen game.
- **Verify the model in the completion, not the `option` you requested.** An `option` pin is not
  honoured reliably: four children landed on `groq/qwen/qwen3.8-27b` and died at `api_calls=1` in
  under a second with "conversation has grown too large", while the child actually on
  `nous/tencent-hy4-flash:free` ran 30 calls to completion — check the completion's `Model:` line
  (or `manifest.json`'s `model`) before trusting a route.
- **Start edits with `patch`; `write_file` only a file you have read in full.** Edits start as targeted
  hunks against text you have seen — that fails loudly instead of guessing. `write_file` is for a new
  file or one you read whole; overwriting a file you merely paged through silently truncates the rest.
  The stale-write guard refuses a partial read: on a refusal, re-read the entire file, merge, then
  write — never force it.
- **Anchor `patch` on one short unique line, never on multi-line prose.** Blocks containing CRLF and
  em/en dashes fail to match; a single distinctive line matches immediately.
- **Run `--help` before calling a tool.** Flags are not guessable — `tr_api.py` has no `--batch` and
  printed usage when given one.
- **Run background jobs as one resumable instance, and keep the two PID namespaces apart.** Never
  launch a second copy while the first lives: two batch drivers sharing `build/tr/run_log*.txt`
  filled it with ~45k NULs. `kill`/`pkill` do not stop the MSYS bash launcher — use
  `taskkill //F //PID` on the native python child; `ps -W` reports MSYS pids, `tasklist` Windows
  pids, and they are not interchangeable.
- **Grep for references before deleting anything.** A prune removed `build/state_auto.raw`, which is
  `transplant.py`'s `DEFAULT TEMPLATE` — an input, not regenerable output; `git ls-files` says what
  is tracked, a grep for the filename says whether code needs it.
- **A marker-less "body" can be a SCRIPT, not a string.** The `1E`-less class is `E0 xx` VM opcodes with
  the printable string on their **tail**; the engine points *into* the block (Monbit's chest message:
  `0x231AE7` = 14 opcode bytes + `＠Ｍは\n念波を使った`, engine points at `0x231AF5`). Writing English over
  the whole block destroys the opcodes AND leaves the engine's pointer in `0x20` padding: the box paints
  blank and the script never completes (measured as a softlock that looked like a crash — the CPU was
  actually alive in the BIOS vsync wait). Rule: never write a marker-less body whose first byte is an
  opcode (`build/markerless_guard.py`, `rec_assemble.sh` step 0c); translate the string part only, and
  only after seeing it drawn.
- **A script block's head length is MEASURED, never inferred from bytes.** Two measured reasons byte
  shape cannot decide it: opcode bytes decode as kana (`0xE0` is `ロ`, `0x31` a hiragana code), and
  *every* byte inside the string also starts a "pure text run", so the earliest text-run boundary is a
  lower bound only (chest: 13 against a true 14 — writing from 13 clobbers `e0 b0 d2`). The authority is
  the block's own `E0 hi lo`, a **big-endian** CDRAM address (`e0 b0 d2` = `$B0D2`): locate the block in
  CDRAM, `head = operand - base` (`build/head_measure.py`), and record it in
  `build/tr/markerless_heads.tsv`. The documented `$2834`/`$2864` "drawer table" is NOT the authority —
  at rest it holds `start + slot` (`$B0E2` = the terminating `00`) and unused slots hold stale code.
- **`E0` carries more than text pointers.** The same `E0 hi lo` shape is a jump/cue and appears with
  operands outside CDRAM entirely (`build/script_ptr_scan.py` classifies `SELF`/`TEXT`/`CODE`/`OUT`): a
  `TEXT` block's message lives at ANOTHER offset, so translating its own tail would be wrong even with
  the right head; a `CODE`-only block has no text at all.
- **Gate the DISC image, never the body image, for the UI-string class.** `item_names_patch.py` and
  `labels_patch.py` run at disc stage 3b/3c, so `t2_en_dte_rec.bin` still holds Japanese at ~27,300
  `00`-terminated entries where the disc is English (measured: 5 vs 27,305 "rewritten"). A body-image run
  under-reports the class by two orders of magnitude and makes a finished class look untouched.
- **A `1B 00`-terminated body that STARTS with `0x1E` is not marker-less** — it is a marked record the
  corpus already owns, caught only because the walk begins after the previous `0x00` (816 of 1,610 such
  bodies in this image). Excluding them is what keeps the marker-less ledger from double-booking the
  corpus and listing translated text as pending.
- **`$E000-$FFFF` is the System Card ROM, `MPR7=$00` is its bank 0 — not "unmapped".** A PC there is not
  evidence of a crash: `$E3C1` (`CMP $2241 / BEQ`) is the BIOS wait-for-VSYNC and `$E8D8`/`$E867`
  (`BSR` / `JMP ($220A)`) are the EX_SETVEC interrupt trampolines. Read the BIOS manual's function list
  (`archive.org/PCEDev`, the `_hocr_searchtext.txt.gz` derivative) before diagnosing a stall by PC.
- **Never ask a model to count characters or do arithmetic.** "At most N characters" produced
  clauses cut mid-clause ("Like a big") because models cannot count — translate fully and fit
  deterministically in Python (`tr_shorten.py`).
- **Use the working git binary.** `git` resolves to a broken `/ucrt64/bin/git` (Permission denied) —
  call `~/AppData/Local/hermes/git/cmd/git.exe` explicitly.
- **Give native Windows programs real files, not pseudo-files or MSYS paths.** They reject `/dev/null`
  and `/tmp`-style paths — write scratch under `$TMPDIR` or another real file.
- **`curl` is not on this bash's PATH** (`exit 127`) even though Windows ships it — use the copy at
  `build/vendor/curl/curl.exe` (8.22.0, Schannel). Write to a real file: `-o /dev/null` fails with
  `curl: (23) client returned ERROR on write`; use `-o NUL` or a temp file.


## Hard rules

- **The user's coverage policy (standing, 2026-11-29): every Japanese string becomes English.**
  The ONLY exemptions are (a) a row where writing English breaks the engine — a cooked-record header,
  a fixed-stride data table, or a body whose script head is ambiguous after measurement; (b) BIOS /
  System Card text, which is not ours (the build ships the stock `syscard3.pce`, no card patch); and
  (c) a slot physically too small for English (the measured floor is 2 B for one character plus a bare
  marker). "Hard / truncated / uncovered / quarantined / allowlisted" are NOT exemptions — they are
  work items: measure the head, cover the record, or widen the model, then translate.
  A gate that passes because 66 allowlist rows and 469 quarantined blocks still hold Japanese is not
  coverage; the number reported to the user must always be `rows still JP` from
  `build/untranslated_report.tsv`, never `0 unlisted`.
  **Dev/GREP tool screens** (`0x0906xx`, `0x091Exx` — the built-in text/grep tool the player never
  sees): the user's call is that untranslated is acceptable and translated is equally fine. Leave whatever
  is already applied; do not spend a pass reworking them either way.

- **Ask before anything on the approval list** — `build/needs_approval.md`: pristine `Games/` input,
  `build/release/` artifacts, history rewrites/`git push`, paid lanes, system-wide installs, the other
  Hermes profile, deletions of evidence, anything published off-machine. That file also lists what is
  pre-approved (read-only probing, new files under `build/`, commits, emulator state) so nothing waits
  on an obvious yes; append every blocked request to its **Requests** log.

- **A machine-translation draft is never final.** Local MT (NLLB, `build/mt_local.py`) is fluent but
  register-blind — it rendered polite 「くじけず旅をお続けくだされ」 as "You're going to keep going, you
  idiot." — and invents katakana readings (`オーラ` -> "Oh, my God."). Every MT row in `build/review/`
  must pass through a FREE lane (`tr_api.py --polish`, which marks the draft as text to REWRITE) before
  it can reach `markerless_expand`/`draft_ui_rec`. MT straight into the image is a defect, not a shortcut.

- **A rewrite may replace a runtime marker with a literal.** `@·10·`/`＠Ｍ` came back as "Tokos",
  "10" and "Lord M" from `tr_rewrite.py`; always diff a rewrite against the Japanese for `[10]`/`@M`
  before accepting it, because a hardcoded name kills the substitution when the variable differs.

- **Never derive a live `PHYSICAL` address from a disassembly address by guessing the MPR.** A site is
  only at `bank<<13 | (cpu & $1FFF)` for the bank that is *mapped there at that moment*; guessing it
  wrote two stray bytes into unrelated RAM code (`0x103D95` for a `$DD95` that actually lives in
  `$83`), and the only clean recovery is a media reload. Locate code by its BYTE PATTERN in the image
  and patch the image; use `memory_find` to prove a patch is live, not address arithmetic.

- **Arm an emulator breakpoint BEFORE the screen draws, not after.** A static panel never re-draws:
  `$76FE` breakpoints set while the shop list is on screen never fire (measured, twice). Set the BP,
  *then* open the menu/list, and read the caller's return address from the stack plus `$79/$7A`.

- **A blob-size gate must test the SLOT, not a pinned byte count.** `disc_only.py` asserted `glyph ==
  280` bytes and blocked a legitimate 14-byte fix; the real constraint is `$C750→$C7B0`, `$C7B0→$C800`,
  `$C800→$CD00` (the dispatcher). Exact-size assertions turn a working build into a false failure.

- **A patcher that runs on every build OWNS its sites — edit the constant, never the image.** Step 3b of
  `disc_only_assemble.sh` re-applies `labels_patch.py` (`PROMPT_YESNO`, `PROMPT_CURSOR_PX`, …), so a
  hand-edited table in `t2_en_disc.bin` is silently replaced by the next build. The earlier "easing the
  cursor table by hand moved nothing" observation was this, not evidence about the drawer.

- **In a 2-byte-per-glyph row, a `$81 $40` wide space costs exactly what an ASCII pair costs.** Use it
  whenever JP spacing carries meaning: the prompt stayed 8 glyphs / 16 bytes while its row went from
  92–139 to 92–155, and there is no budget to trade against.

- **After editing a `build/*.py` module, clear `build/__pycache__`** (or run the tool as a process).
  Windows mtimes are second-granular, so two edits inside one second leave a stale `.pyc` that Python
  keeps importing: a patched `enc_body` "proved" the wrong behaviour for three runs.

- **Three byte measures exist and only the fitter's `comp()` judges.** `reinsert.enc_body` is the greedy
  encoder used for width checks and does **not** reproduce the shipped bytes — **13,558 of 17,197 rows
  encode differently** from `dte_fit`'s `encode_body_min` — and `tr_rewrite.enc_len` is a cheap estimate
  that **under-measures by 1–2 B** on tight rows, so a row showing "delta 0" still lost its first line to
  the fitter. Shorten against the fitter, or against `expand()` of what is already in the image; never
  against `enc_len`. This is why a patcher must verify bytes by reading them back, not by predicting them.

- **A corpus row and a marker-less row travel different roads, and only one of them is the glob.** Corpus
  rows arrive through `tr_merge_all`'s `draft*.tsv` glob with **later rank winning** (`draft_manual*` >
  `draft_rewrite*` > rest, then filename). A marker-less row (no `0x1E`) reaches the work set **only**
  through a file named in `rec_assemble.sh`'s `EXTRA` chain, where **the first listed file wins** — so
  "must win" means prepend, and a new file needs its own `[ -f … ] && EXTRA=…` line. Modelling only the
  glob role archived a file that mattered and moved the merge sha (`343b3feb` → `b6892263`).

- **A self-marking body's string begins at its own `0x1E`.** `find(0x1E, head)` then returns `head`,
  `nstr` becomes 0, and the row reads `JP` forever with an empty `ja` (measured: ~448 rows, every one a
  phantom "untranslated body"). Both consumers search from `head + 1`, and a marker-less run that
  *starts* with `0x1E` is a **record the corpus owns** — `markerless_runs` refuses to book it.

- **A gate that cannot fail is not a gate.** `--strict-damage` keyed on `grade()` and flagged **0 of the
  1,458** rows that actually lost a word, so two sessions of "green" builds shipped dropped clauses. When
  a gate reports 0 findings, add a negative test that proves it discriminates (feed it a known-bad row),
  and never accept "0 unlisted" as coverage — report `rows still JP` from `untranslated_report.tsv`.


## Hard rules — agent operations

- **The build is FROZEN — do not rebuild until the corpus is complete.** `build/BUILD_FREEZE` exists and both
  `build/rec_assemble.sh` and `build/disc_only_assemble.sh` exit 2 while it does. This is a standing user
  instruction (2026-11-30): the build is green, and every rebuild churns ~832 sectors of EDC/ECC so a corpus
  change becomes indistinguishable from a code change. Bypass once with `ALLOW_BUILD=1 bash …`, which now **requires a non-empty
  `build/ALLOW_BUILD.reason`** (else exit 2) and logs `time · script · git HEAD · reason` to
  `build/_build_bypass.log` with a banner; lift entirely with `rm build/BUILD_FREEZE`. Never lift it
  to "see if it still works".

- **Never commit a model, a disc image or a download.** Measured 2026-11-30: history carried a **1.19 GB
  GGUF** (`Qwen3.5-…Q8_0.gguf` at the repo root) and a 15.9 MB `Unconfirmed *.crdownload`, which made
  `.git` 1.2 GB; `git filter-repo` took it to 12 MB and changed every commit hash (map:
  `build/git_commit_map_2026-11-30.tsv`). `*.gguf`, `*.crdownload`, `*.iso`, `build/scratch/` are ignored
  now — a local model belongs in `%LOCALAPPDATA%/hermes/models`, never in the repo. Before `git add -A`,
  check `git status --short` for something that does not belong in a source tree.
- **A child's summary is a claim, not a result — and children drift.** Measured 2026-11-30: one child wrote 22
  rows with the `en` column empty and reported "22 translated"; one classified 359 junk rows as real and
  invented English for them; one reported "337 target rows" for a 336-row file; one spent 26 minutes
  rebuilding an unrelated ledger, then claimed the build failure it caused had "pre-dated the work" — the
  offending rows were in the file it had just regenerated. For every child: read the artifact, compare it to
  the disc with `expand()`, and check any "pre-existing" claim against the actual file before accepting it.

- **A doc that states a replacement byte must be assertable.** `build/font_vwf_notes.md` §4 specified
  `$771C: jsr $FF8A + NOP` from the start; the patchers emitted `jsr + RTS` for two sessions and every
  gate still passed, because nothing compared the emitted bytes against the documented ones. When a doc
  names exact bytes, either add a check that asserts them or mark the doc "intent, unverified" — a
  correct doc next to wrong code reads exactly like a correct doc next to correct code.

- **`$7B` is a PIXEL column; every `$76FE` caller passes CELLS.** The drawer's consumers and their
  conversions are listed in `build/renderer_notes.md` §10 — a new text screen needs its X converted or
  its text lands 5-12 px from the box edge, usually on top of the cursor/marker.

- **A `jsr`+NOPs+`RTS` stub is only valid at a site that ENDS its routine.** Mid-routine, the stub must
  fall through into the displaced instructions and reproduce the state they expect (here `A = 2`), so
  the stub is `jsr` + NOPs and the stock tail keeps running. Judge a site by its routine context —
  disassemble ±16 bytes and ask "must control continue after this?" — and when a screen breaks, check
  **every** caller of the routine you patched (`$76FE` has four). This one was added pre-VCS by analogy
  with the correct `$7915` site, propagated into three patchers, and cost two sessions of pixel-shaped
  theories; `build/title_labels_notes.md` §archaeology.

- No build is "done" until it boots and renders correctly in an emulator.
- Never delete or overwrite `Games/*.zip`; write new images under `build/`.
- MesenCE is SNES — for PC Engine use Geargrafx or mednafen (`syscard3.pce` from
  `D:/ROMS/RetroArch/system/`). RetroArch exits 0 even on failure; assert on the log.
- Never judge glyphs by eye or with a vision model: decode pixels, match bitmaps by hamming.

- **The work set is frozen in `build/tr/corpus.tsv` — edit a draft, then re-snapshot.** `rec_assemble.sh`
  reads the frozen file by default (`USE_SNAPSHOT=0` forces a full merge, ~60 s) and
  `corpus_snapshot.py fresh` **stops the build** if any draft, the corpus or an assembler changed after
  the freeze, so a forgotten re-snapshot cannot silently ship stale text. After editing any draft:
  `python build/tr/corpus_snapshot.py snapshot`, then `check`, and record the sha change. `snapshot` never
  re-implements the merge — it replays `tr_merge_all` -> `fix_kind_drafts` -> `empty_guard` with the
  `EXTRA` list read out of the assembler, and `fit-compare` proves the frozen file fits byte-identically.

- **A hash in prose is a claim, not a pin.** Artifacts move on every corpus edit: quote `build/PINS.tsv`
  (`python build/pin_artifact.py check`) for identity and `python build/verify_outputs.py` (39 checks) for
  the release verdict. On 2026-12-01 the pins caught exactly this — both artifacts had moved past the
  `ddf74df0…` that three docs still called current.

- **`python build/selftest_build_tools.py` before a build, and after any change to an assembler, the
  merge, the fitter, `reinsert` or a gate.** Check count comes from `--list` (not prose): covers first-party
  `pycompile`, bash syntax, work-set shape, `corpus_snapshot check` + `fresh`, pins, placeholders, ledger
  atomicity, bypass/snapshot/provenance guards, `verify_outputs` 39/39, `fit-compare`, and dry run.
  `--quick` skips the slow checks and prints `NOT A FULL PASS`. Exit 0 (full run) = OK to build.


## What green does and does not prove

A green gate proves **byte fit and decode-back**, not that the English is right: a mispaired answer
(`0x610BFF`) passes every check. Spot-check semantics separately, and report coverage as **rows still
JP** from `build/untranslated_report.tsv`, never as "0 unlisted". The quality counter that matters is
word loss (`tr_damage.lost_words()`), and `dte_fit`'s `damage.tsv` is only the *severe* grade — it can
be empty while 2,593 rows lose a word.


## Traps that keep costing sessions (additional pipeline & corpus traps)

*(Emulator pause, PCE face buttons `I`/`II`/`RUN`, disc-vs-body gating, patcher ownership, and LBA 0 `protected.py`
are covered in the sections above — do not re-derive.)*
- **The DTE dictionary is a frozen, shipped input** (`build/tr/dte_dict_rec96.bin`, 96 codes). Rebuilding
  it from a larger corpus reshuffles pairs and un-fits accepted rows; refit against the frozen file (`dte_fit --fixed-dict`).
- **Two drafts can claim the same row and the one that sorts LAST wins, silently.** Since s83,
  `build/final_en_draft.py --write` generates the final winning draft (`draft_manual_zzzzzzzzzzzzzzzzzzzzzzzzzz_final_en.tsv`)
  and `reloc.tsv` from `build/tr/rewrite/final_en.tsv` — edit `final_en.tsv` or `split_lines.tsv`, never the generated draft.
  Legacy draft overlaps are ratcheted by `build/tr/draft_overlap_lint.py` (selftest `orphan-overlap`).
- **Any `build/tr/draft*.tsv` is a corpus INPUT, not an artefact.** `corpus_snapshot.chain_inputs()` globs that pattern,
  so naming a report `draft_*.tsv` makes `snapshot-fresh` fail. Name reports `orphan_overlap.tsv`, etc.
- **`corpus.tsv` is DERIVED — never edit it in place.** Replay via `python build/tr/corpus_snapshot.py snapshot` after
  regenerating drafts (`final_en_draft.py --write`). Never use `freeze-from-file` to hide draft/corpus drift.
- **Drafts carry `{1B}` where the frozen corpus does not** (`Oh my{1B}{1A}Welcome.` vs `Oh my{1A}Welcome.`): step-0 strips it;
  keep the `\n{1A}` indent guard on any draft transform.
- **English inherits JP line breaks (~50% box width):** do not run a blanket re-wrap; separate exclamations are deliberate
  (`build/tr/text_wrap_tuck_finding.md`).
- **A +1-byte text fix can trip word-loss or END PUNCT ratchets:** re-run fit/gates and check both before declaring it landed.
- **Page breaks, two build stages, and writer parity:** detail in `build/notes/pipeline_and_pages.md`.
- **A CPU address is not a routine until you name its bank** — locate code by byte pattern and verify MPR; never guess physical addresses.
- **Derive an enumeration; never hand-keep one.** Print counts/lists from tools (`--list`), never from prose.

## When a subagent pays for reading (2026-12-04, measured)

Read the boot surface (`BOOT.md` + `AGENTS.md` + `NEXT.md` + `TASKS.md`) **yourself** (~200 lines total): a
second-hand digest loses exact addresses, hashes, and rules. Delegate reading only for breadth (multiple long
reports), independence (adversarial audit), or volume (savestate sweeps, 18k-row TSVs, disassemblies). Never
delegate writes to shipping artifacts; give subagents scratch/versioned output paths and require `file:line`
plus command output.

## Verify the gate's target, not just its verdict

Before trusting a green gate, ask *what file it opened* and *what flags it passed*:
- Gate the **shipping artifact** (`t2_en_disc.bin` / `dte_out_rec.tsv`), not an intermediate or non-shipping card
  (`card_dte_rec.pce` `$3540` hook occurs 0 times in the disc).
- When two terminators exist (`0x0D` and `0x1E`), split on both.
- `--allow-pending` hides pending JP rows — pair `untranslated_scan` with `jp_census --ratchet`.

## Source order for hardware and BIOS facts

1. **System Card manuals** (`build/vendor/manuals/Hu7 CD System - BIOS Manual.pdf`, `Software Manual.pdf`, HuC62x0 manuals). OCR is mangled (`[$3BJ`, `E()SPON`) — confirm load-bearing digits against the card.
2. **Pinned card** (`build/vendor/stocksys/syscard3.pce`) — executable truth (`build/bios_spec.py`).
3. **`build/vendor/oss-pce-cd-bios/`** — useful commentary, not authority. Never infer slot numbers from address spacing.

## Debugging on the emulator — lessons that cost a session (2026-12-05)

- **A VRAM-cell breakpoint tells you WHERE, never WHO.** It fires on every writer, and a scene clears and
  redraws the row constantly. Break on the thing that *decides* the write — a WRAM variable, a VDC register,
  or an entry point — and read the value at each hit.
- **Pick the breakpoint target from the measured corruption.** Breaking on word `0x7F` (col 63) of a row whose
  corrupt cells are cols 35-52 produces zero hits while the artifact sits on screen. Read the actual span first.
- **Never disable a breakpoint "to let the scene finish".** The write lands in that gap, every time.
- **`build/cdram_disasm.txt` is a linear sweep.** It decodes data as code in places (its `st0 #00` sites at
  `$4412`/`$51DA` are `brk`/`rmb2`/`sxy`). Do not enumerate writers from it; disassemble the live bytes.
- **VDC destinations: the body calls the BIOS entry `JSR $E0AE` (176 sites); the card image does not** — it
  writes `STA $0002`/`STA $0003` directly (123 pairs). Operands are **A = low byte, X = high byte**, read off the
  `$3A` routine at `$E446` (`PHA / LDA #$00 / STA $F7 / STA $0000 / PLA / STA $0002 / STX $0003`). Never write
  "every VRAM write" — it is true of the body only.
- **The `vdc.registers` trace filter records register and value but NOT the writing PC.** Useful for what and
  when, useless for attribution.
- **Savestate loads re-apply the audio snapshot.** Diagnosing audio on a machine that has had several state
  loads across two discs is not a measurement — it is a comparison of snapshots. Use a clean boot first.
- **A single VRAM-cell clear can destroy the evidence you just captured.** Save the state before touching
  anything; the `.ggs` is immune to later writes.

## Text relocation (RELOC-FREE-SPACE-1, s68)

- **A relocated record is 5 bytes at source: `1E 02 <base> <lo> <hi>`** (`base=$65..$7A` → card-RAM bank
  `base+5`; pointer `$A000+offset`, high `$A0..$BF`), with the rest of `slot_bytes` filled with `20`. **Never a `00` in the slot** (s80): the game finds
  message N by counting `00` bytes, so the old `00 FE` stub shifted every later message of the scene. Whole messages only. Ordinary records
  are untouched; `chk_redir` validates base/high before switching `BASE` (`$7933`) and ZP pointer; it saves/restores
  MPR5 and ZP.
- **Payload lives at LBA 25200 (pre-existing all-zero Track-2 block)**, packed in contiguous 8 KB banks; the boot
  loader in `helpers/install.asm` CD_READs `RELOC_BANKS*4` sectors into banks `$6A..`. Installer cells `RELOC_LBA`
  `$CBF8-$CBFA` (3 B BE), `RELOC_BANKS` `$CBFB` (1 B; 0=skip); `disc_only_install.py` fills them after refusing a
  non-zero pre-install blob. Never hand-edit these cells.
- **Capacity:** 22 banks `$6A-$7F` = 180,224 B; one row must fit in one 8 KB bank; zero block ends at LBA 25308
  before appended bank `$68`/`$69`; no LBA shift. Manifest `build/tr/rewrite/reloc.tsv`; validate with
  `python build/reloc_text.py --check`, `build/reloc_gate.py`, `build/reloc_test.py`.
- **Geargrafx media crc can stay the same after a track content change** (`516B5639` unchanged while track sha1
  changed): savestate crc gate passes old states carrying old bank code. Use cold boot/new states for proof.
- **Card RAM reads zero at the BIOS boot screen** before pressing RUN; loader runs on disc boot. A boot probe must
  press `run` and wait before reading `card_ram` (see `reloc_boot_check2.json`).
