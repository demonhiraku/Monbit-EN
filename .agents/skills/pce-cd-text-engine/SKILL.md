---
name: pce-cd-text-engine
version: 1.1.0
description: "Use when reversing PCE-CD text or translating a title."
platforms: [windows, linux, macos]
author: Hiraku
license: MIT
metadata:
  hermes:
    tags: [pc-engine, turbografx, romhacking, translation, huc6280]
---

# PC Engine CD text engines

How Japanese PC Engine / TurboGrafx CD games draw text, and how to get Latin on screen. Written
from reversing Seiryuu Densetsu Monbit, but the mechanism is shared by most Hudson-era CD titles.

## When to Use

- **If the title is Seiryuu Densetsu Monbit, the live brief is `BOOT.md` -> `NEXT.md` -> `TASKS.md` -> newest
  `build/tr/handoff_s*.md`** (disc sha1, open work, and recent verification), plus `AGENTS.md` (operating rules +
  topic index) and `python build/tools.py` (`build/TOOLS.md`). Read those before the notes in this file: they
  supersede them where they disagree. Reading this skill without the live brief means re-deriving a solved project.

- A PCE / TurboGrafx CD (or HuCard) game needs its dialogue or menus translated.
- Text renders as kana where ASCII was expected, or a font patch "does nothing".
- You need a HuC6280 disassembly and `r2`/Ghidra give garbage.
- A RetroArch savestate must be loaded by a libretro harness (size/RZIP problems).
- You are about to write your own font/text tooling for a PC Engine CD title (read the first
  section instead — dshadoff's 8x12 ASCII font and the second-save Mesen scripts usually suffice).

**How this skill is laid out (since v1.1.0).** This body is the always-on part: repo map, hardened
facts, the text path, and the index below. Topic depth lives in `references/` and is loaded on demand
with `skill_view('pce-cd-text-engine', 'references/<topic>.md')` — a section that used to be here is now
one of those files, so search the index before concluding the skill does not cover something.

**Companion skills (do not re-derive what they own).** `geargrafx-debugging` owns the emulator MCP —
breakpoints, trace filters, memory areas and their quirks; `geargrafx-romhacking` owns disc/sector
conventions, EDC/ECC and slot arithmetic. Load them rather than rebuilding a harness, and put a BP or
tooling lesson in the skill that owns the task, not in a project note.

## Monbit repo map: docs, files, BIOS (C:\AIProject)

Read in this order; one fact has one home and the others link to it.

| file | role |
|---|---|
| `BOOT.md` | mandatory boot rules & layout (<40 lines). |
| `NEXT.md` | current live build state (<40 lines); older sessions live in `build/notes/next_history.md`. |
| `AGENTS.md` | rule index (`R-1..R-13`, cap 120 lines) + topic table (`python build/notes.py list` / `show <topic>`). Budgets enforced by `notes.py check`. |
| `TASKS.md` | open work checkboxes (cap 80 lines); completed items live in `build/notes/tasks_history.md`. |
| `build/tr/handoff_s*.md` | latest session handoff (disc sha1, verification, open items). Older s12–s57 handoffs live in `build/archive/sessions/`. |
| `build/TOOLS.md` · `build/FILEMAP.md` | generated, gated indexes of exact commands (`python build/tools.py`) and all tracked files (`build/filemap.py`). |
| `build/<topic>_notes.md` | subsystem detail (`disc_only_install.md`, `renderer_notes.md`, `compression_notes.md`, `markerless_notes.md`, `title_labels_notes.md`, `kana_fallback_plan.md`, `audit_leftover_ja.md`, `tile_tools_catalog.md`, `prior_art_notes.md`). |
| `build/vendor/_ref/` | cloned prior-art repos (check `build/prior_art_notes.md` before writing a tool). |

**Delegation rule for reading (supersedes the old "summarise the docs first" ritual):** read the boot
surface YOURSELF — `BOOT.md`, `AGENTS.md`, `NEXT.md`, `TASKS.md`, and the newest `build/tr/handoff_s*.md`.
After the 2026-12-04 rework that is ~150 lines total, so a subagent digest costs more than the read and
introduces a lossy second-hand copy of exactly the numbers that matter (this project's recurring bug was
stale copies of truth, not slow reading).

Delegate reading only when one of these is true:
1. **Breadth** — several long artifacts (`build/tr/*.md` plans run 300-400 lines each) and you need 2-5
   measured facts. Child reads 3,000 lines, you read 300.
2. **Independence** — you want your own claim checked. A fresh reader caught 21 errors in a doc split
   that its author's own integrity check had passed.
3. **Volume you must not carry** — 171 savestates, a 17k-row TSV, a 60 MB image, a disassembly.

Never delegate: the boot surface, anything whose result you need verbatim (addresses, bytes, hashes), or
anything that writes shipping artifacts. Both subagent incidents on this project came from the last one:
a child ran a full self-test that rebuilt and re-pinned, and another reverted the shipping disc during a
"poison" test. Give a child a scratch copy or no write access at all, and require `file:line` plus the
command output for every claim — a child's summary is a self-report, not a measurement.

Inputs and BIOS:

* pristine tracks `Games/*.bin` — **never modify**; the release is one BPS patch against pristine Track 02.
* **stock System Card = `build/vendor/stocksys/syscard3.pce`** (Super CD-ROM System 3.0 (J), 262,144 B).
  `build/vendor/sysdir`/`carddir` are copies of it, `carddir` = the VWF card the harness used.
* Geargrafx MCP boot order: `load_bios(type: syscard)` FIRST, then `load_media(.cue)` — a bare
  "Failed to load media file" on a good image means no BIOS is set. `load_media` clears breakpoints.
* Disc image for in-emulator work: `build/monbit_disc.cue` (points at `build/t2_en_disc.bin`).

## HARDENED facts — measured 2026-12-05, do not re-derive or contradict

Each is gated by a build tool in `build/`; a note or memory that disagrees with these is the stale one.

- **Breakpoints DO fire — aimed at the right ADDRESS SPACE.** The old "breakpoints don't work on this
  emulator" note was an addressing bug, corrected 2026-12-05. What fails is a *logical* address:
  `cpu_addr` is a bank lottery (whatever bank is mapped at `$C000-$DFFF` at that moment), and a
  single-address `system_ram`/CDRAM watch can stay silent while the byte demonstrably changes. What
  works, measured on Geargrafx 1.8.9:
  - a **bank's own copy** — card RAM `offset = (bank-$68)*0x2000 + (cpu & 0x1FFF)` (bank `$68` `$C960`
    => `0x0960`, physical `0x0D0960`); CD-RAM `(bank-$80)*0x2000 + (cpu & 0x1FFF)` (bank `$81` `$7915`
    => `0x3915`). The older `(bank-$60)*0x2000` form is 64 KB high and reads `00` forever.
  - a **RANGE** for RAM — `set_breakpoint_range(1690..16A0)` fires where a single `1695` write does not.
  - **VRAM in WORD addresses**, and a large VRAM write range fires hundreds of times during boot while
    the game fills VRAM through the data port.
  Still true: a VRAM-cell breakpoint says WHERE, never WHO (it fires for every writer); choose the cell
  from the measured corruption, never disarm it "to let the scene finish", and prefer breaking on the
  decider — `$E0AE` for VRAM destinations, `$40AA` for line-slot copies.
- **BIOS `EX_` slot table, derived from the card itself** (`syscard3.pce` is bank-shifted: CPU `$E000`
  = file offset `0`, slot N = the 3-byte `JMP` at `$E000+3N`): `$39 $E0AB EX_SETRED` (VDC `$01`),
  `$3A $E0AE EX_SETWRT` (MAWR `$00`), `$3B $E0B1 EX_SETDMA` (`$10`), `$3C $E0B4 EX_BINBCD`. Operands are
  **A = low byte, X = high byte** (`$E446: PHA / LDA #$00 / STA $F7 / STA $0000 / PLA / STA $0002 /
  STX $0003`). There is no `$E0A7 EX_SETRED` — that entry was invented from entry-address spacing. The
  vendored reimplementation was right; the OCR'd manual table is one slot high.
- **Scope is partial: 176 `JSR $E0AE` in the Track-2 body, 0 in the card image** (card code writes
  `STA $0002`/`STA $0003` directly, 123 pairs). Never write "every VRAM write goes through BIOS".
  Instrument: breakpoint `$E0AE` and you log every VRAM destination the body computes, from any routine.
- **`tam` with IRQs enabled is a corruption window on this core** (measured by `oss-pce-cd-bios` on the
  same Geargrafx core): a pending IRQ is accepted *inside* the TAM instruction, and the handler's
  three-byte stack push lands in whatever bank the swap exposed. Stopping at the instruction boundary
  does not help. Bracket every MPR swap with `SEI`/`CLI` (saving the caller's I flag via `php`/`plp`),
  or do not swap; restoring the bank on every exit is necessary but not sufficient.
- **Zero page is RAM on this core; the VDC ports need ABSOLUTE addressing.** `sta $0002` assembles to
  `85 02` (zero page) and lands in work RAM, so a "read VRAM through `$0002`" guard reads back its own
  last write (measured: it returned the MARR low byte `$08` instead of `$98`). Use `sta.w`/`lda.w` — WLA
  DX rejects ca65's `a:` prefix. The trace shows it instantly: the game's own `STA $0002` carries a
  `[VDC1] REG VWR($02)` annotation, a zero-page store carries none.
- **A shared dispatcher keyed on `PCL & $0F` must be entered at the address the index was computed for.**
  Monbit's renderer dispatcher reads the return address the JSR pushed and picks a table entry from its
  low nibble, so hooking `jsr $7915` (a `jsr boot / rts` wrapper) pushes `$7918` and dispatches to the
  wrong routine — it silently ran the shift helper for weeks of runs. Call `boot` (`$7919`) directly, as
  every other patched site does, so the pushed `$5C9F` yields index F.
- **Message-box pool geometry (VRAM words):** six line slots at `0x74E + k*0x1B0`, stride `0x1B0` =
  432 words = **27 tiles of 16 words = 864 bytes** (a tile is 8x8 4bpp = 32 B, NOT 16 B). Slot 6 starts
  `0x7D50` and ends exactly at `0x7F00` = `DVSSR` = the sprite attribute table; VRAM wraps at `0x8000`.
  The drawer wraps at **30 glyphs**; the shipped encoded stream holds **max 26 bytes, 0 lines over**
  across 32,557 segments split on BOTH terminators `0x0D` and `0x1E`. Any "27-byte slot" claim is a
  unit error, and splitting on `0x0D` alone manufactures 112 phantom overflows.
- **`$7B`/`$7C` are layout counters** — pixel column and line index. `$7C` is reloaded from `$3534` at
  every line start. They are not a VRAM pointer pair.
- **The line-slot copy is `$40AA: TIA $2640,$0002,#$0020`**, reached
  `$8103 -> $841A -> $72C4 -> $7324 -> $733F -> $40AA`. It fires on an ordinary JP dialogue advance too,
  so a BAT-row defect is not an EN-only code regression. At the JP hit `MAWR = 0x74E0`, `MARR = 0x7ED1`
  (end of slot 6).
- **A BAT row is not a screen row — apply BXR/BYR before quoting either.** Screen `y = (8*row - BYR) mod 256`
  (`x = (8*col - BXR) mod 256`), and the 32-row BAT is taller than the 240-line display, so the rows at
  y240-255 never appear. Monbit's menu/status captures run `BYR=224`, i.e. BAT row 30 is the TOP of the
  screen and a panel that looks like rows 0-9 is really rows 30,31,0..5 — measure panels and label blocks
  in SCREEN space (map each cell, then flood-fill) and report both rects, or every crop and every "row N"
  annotation ends up 2-3 rows off and the same tool silently measures the wrong band. Reported symptom:
  a tool that crops `y0*8..y1*8` from a BAT rect frames the widget 16-24 px too high.
- **A corrupt BAT row full of glyph *pattern* bytes is a copy that went to the wrong destination.**
  Measure the footprint (word span, values, how many tile indices >= `0x800`) and match it to a source
  address before theorising. Monbit's strip is 32 words at `0x60..0x7F`, 16 with tile >= `0x800` = the
  low 16 bits of `0x7D60`, so a lost destination high byte fits; a wrap from `0x7F00` would need 22
  unbroken 16-word pushes and does not.
- **There is no x86 in a PC Engine.** A region that decodes as 16-bit Turbo Pascal (`55 8B EC`
  prologues, `9A seg:off` far calls) is **data** from Hudson's PC-98 toolchain: x86-16 decodes 640/640
  windows of this body at >=0.85 coverage and `9A` occurs ~330 times per 32 KB. A writer may still
  legitimately refuse to put English there — but the reason is "unclaimed data", never "it would
  execute".
- **Palette:** 512 VCE entries = 32 blocks of 16; Monbit defines colours 0-7 and 15 and holds `$3F`
  (magenta) in 8-14 of **every** block. Magenta is real art (a field creature is drawn in it), and a
  renderer reading the wrong CG plane reproduces the same magenta — so magenta is not corruption.
- **A grafted state carries the OLD build's CD-RAM, so it cannot show a rebuilt disc's text.** Replaying a
  RetroArch/Geargrafx save on a new disc loads that state's own CD-RAM banks (and card RAM), not the disc.
  A patched message or slot table stays invisible until you write the BUILT-DISC bytes into the state
  (`cd_ram` offset = bank base `0x4000*n` + CPU addr, e.g. `$90A5` in bank `$82` -> `0x50a5`, `$B7E3` ->
  `0xb7e3`) before the trigger. Verify renders against bytes copied out of `t2_en_disc.bin`, never against a
  state's own bytes; and regraft old saves with `beetle_to_ggs.py --crc <new media crc>`.
- **State discipline:** a savestate load re-applies the audio snapshot (diagnose audio from a clean
  boot only), and `debug_reset`/state loads **zero the whole 192 KB card RAM**, so an INTACT/TOUCHED
  canary verdict is only valid inside one continuous run.
- **A shipped binary can be older than its source, and that is invisible.** Monbit's name packer looked correct in `helpers/*.asm` for a session and a half while the disc carried a pre-fix build of the same routine: the bank-`$68` blob was assembled before the fix landed. After editing a helper, read the INSTALLED bytes out of the disc image (de-frame the sector, address by bank: `bank68` blob is `$C000`-based, so `$DC80` is file offset `$1C80`) and compare the guard/constant bytes — never the source, never a build log line that says "unchanged".
- **The resident 256-glyph page is shared by text AND stock art.** Page at ud `0x093000`, cell `n` → VRAM tile `n + $80`, uploaded WHOLESALE (measured: 252/256 tiles matched a live VRAM dump). A record drawing literal bytes goes through `$6C50`'s `tile = byte + $80`, so any literal in `$00-$EF` lights up a font slot: injecting an alphabet into cells `$61-$7A` silently turned a compass row drawn as `63 64 65` into `c d e`. Fix by moving the ART to blank page cells (`$EF-$F1` here) and repointing the literal bytes — never by moving the text. Legal literals avoid the composer's opcodes (`$21 $F2 $F4 $F9 $FB $FC $FD`) and the terminators `$FE/$FF`.
- **A gate that reads a source table measures the source, not the product.** Two false greens in one
  session: `line_chars` counted source characters including `@[NN]` markup against a limit that does
  not exist, and `tam_guard` watched the `$3540` hook in `card_dte_rec.pce` — a byte sequence that
  occurs **0 times** in the shipped disc. Before trusting a green gate ask *what file it opened*;
  identify shipped code by BYTE SIGNATURE in the disc, never by a file whose name matches the topic.
- **No writer may sit outside a declared span — now a GATE.** `build/declared_range_gate.py` (gate
  `declared_range`, session 38) requires every changed user-data byte in the body image to lie inside a
  span some artifact DECLARED; the declaration is **derived** from the writer's own slot function
  (`reinsert.slot_spec`/`body_start`), the short-record draft, the outside-class slot table and the
  patchers' own OLD byte strings — never a hand list. Measured on `52b59e36` (2026-12-06): 17,202
  claims -> 5,526 spans, 409,679/409,679 changed bytes covered, **0 stray**; floors ratchet
  spans/claims/coverage so an emptied table fails, and a poison flips one byte in a gate-computed gap.
  Two traps it cost: ledger offsets can be **RAW 2352** (reading them as user-data offsets covers only
  61 % of the diff and looks plausible), and "a record may write up to the next claim's start" is an
  over-declaration that also scores 99 % — use the writer's slot function. The earlier one-off
  measurement (disc `4972a2af`, 2026-12-05) stands as the class description: 966,924 changed bytes, of
  which 297,030 are EDC/ECC recompute and 9,408 the appended installer; of the remaining 27,934
  unclaimed runs the pristine content is data 25,533 / tiny 1,304 / text 1,097 — zero code, zero
  graphics. The **disc stage is measured but not gated** (PA-2b): ~251 KB in 27,928 runs of
  banner/label/installer/stub writes, printed by `--disc-report`.

- **A byte→tile composer is not ASCII-safe: check INK at the destination tile.** Monbit's composer (the
  stats panel `つよさ`, the field menu, the file select) draws `tile = byte + $80` from the resident page at
  ud `0x93000` (tiles `$080-$17F`), so ASCII letters work because the stock page holds capitals at
  `$C1-$DA` — but a punctuation code can land on a BLANK cell: ASCII `:` (`$3A`) maps to tile `$BA`
  (empty), while the game's own colon is byte **`$DE`** → tile `$15E`. A hand-written English label using
  `$3A` drew its words and silently dropped the colon, and every text gate stayed green. Prove the mapping
  from a JP state's BAT (row 10 cols 2-4 = `$141 $134 $15E` for ち え :), and gate the class by reading each
  cell's destination tile and failing on zero ink — never on the byte alone.
- **A Japanese page cell can be "owned" by the English set without anyone noticing.** Diff the page image
  pristine vs built to get the owned cells (`$A1`, `$A6-$A9`, `$AC-$B9`, `$BF`, `$E1-$FA`, `$16F-$171` here);
  any JP string still drawn through that page emits a colliding code and shows a Latin letter (`モンビ●トの印`
  → `o` because `$6F` = the lowercase cell). Census the strings, not the tiles.
- **A rebuild guard exists; treat the pinned image as its backup.** `build/BUILD_FREEZE` refuses
  `disc_only_assemble.sh` unless `ALLOW_BUILD=1` (one deliberate run). Before that run copy the pinned image
  aside and diff afterwards: only the intended user bytes plus that sector's EDC/ECC may move. A rebuild that
  reproduces the patcher+edcre reference byte-for-byte is what retires a hand edit.
- **A composer row may spend its own cells PLUS one spare `FE` — for ART too — and any tool that counts
  the row's JP length misses the extra cell.** Monbit rows end `... text FE FE` (or `FE FF`), so the spare
  `FE` buys one more cell: an ascii row gets one byte, and an art row gets a third 8-px cell where the JP
  text was two (`ツノ` `82 89` -> `Horn` at 19 px). Two tools silently assumed `cells == len(ja)`: the
  gate's "painted cells" list read only `len(ja)` bytes and lost the codes of the cells that live in the
  spare slot, so the plan allocated `$7F`/`$83` and the gate reported them as never painted. Read a row
  as wide as its `cells`, and restore the spare byte to `FE` before comparing (idempotence: once written,
  that byte is our art, not the terminator).
- **A checker run on the SHIPPED disc measures a different image than the build sees.** Monbit's place
  names are translated by `place_names_patch.py`, which runs AFTER `menu_labels_patch.py`; on a finished
  disc those six fields hold ASCII, so `live_codes()` there omits the JP kana codes — and a pin chosen
  from that pool fails the build with "pinned cell is drawn by a live string" on a cell that looked free.
  The stage rebuilds the disc from the body each run (`build/disc_only.py`), so the honest pool is the one
  measured on the disc as the build leaves it BEFORE that patcher: pin from a probe of the stage state, or
  from the codes inside the downstream patcher's own source, never from the shipped image.

- **A shipped patch must never depend on an environment variable nobody sets.** Monbit's NAME-FADE-1 hook was
  written only when `BANNER_HOOK=1` was exported; the build script never exported it, so every rebuild printed
  `SKIP`, shipped the stock bytes, and all gates stayed green — the fix was verified on hand-built images and was
  never in a pinned disc. Make the behaviour default-on with an explicit opt-out (`os.environ.get('X','1') != '0'`),
  gate the written bytes (site + destination table entry + routine head, not just "the patcher ran"), and add the
  same check to the build *after* the checksum step. If you write such a gate, exclude the auditor from its own
  inventory — its docstring and selftest quote env reads and will fail the build on its own examples.

- **"Zero in N savestates" is not free RAM — treat every BaseRAM byte as owned until a BOUND says
  otherwise.** Two consecutive fixes on Monbit parked our bytes in a byte that was empty in every
  capture and belonged to the game anyway: `$353E` (entry 0 of the marker-slot table at `$7658`) and
  then `$35B5-$35BA` (destination of a `ldx #$05` copy from `$38BC`: the loop exits at the FIRST `$FF`,
  so a string shorter than six is never wiped and is copied in full — a clear-loop that *looks* like it
  wipes everything does not). A rarely-run writer leaves no trace in a snapshot, and pointer-based
  writers (`$FA/$FB := dest`) never show up in an address grep at all. Before claiming a byte, find the
  code that WRITES it and the literal bound that keeps it away (`sta $359B,x` guarded by `cpy #$16` is a
  bound; "all 147 states are zero" is not).
- **Prefer space the game cannot address, and say so as a construction argument.** Monbit's own bank
  `$68` (mapped at `$C000` while our code runs) has a dead hole between the advance table and the
  decoder; stock never maps `$68`, so nothing it runs can read or write there — unreachable *by
  construction* rather than by observation. Every routine that touches such a byte must run with that
  bank mapped, which is checkable in the emulator (a test program that seeds the byte with MPR6 unmapped
  silently writes another bank and every read comes back 0). Make it a build rule, not a note: a gate
  that fails any operand below `$C000` is worth more than a paragraph of reasoning.
- **A bank we own is not zeroed by the game's boot RAM clear.** Moving a flag into bank `$68` means the
  installer's blob write is what resets it; if any path can enter our code without the installer having
  run since reset, a flag left set by an aborted pair survives into the next message. Either prove the
  installer runs on every boot or clear the flag in the hook you already own.

- **A save-state trace is evidence only if the event class you need is in it.** `set_trace_log` refuses to start
  until its output directory exists (`mkdir` first), and a capture armed at the title screen yields ADPCM register
  traffic with **zero** SCSI reads — an annotated emptiness, not a finding. Before quoting a trace, `grep -c` the
  class you need; arm the logger *before* entering the scene; keep the annotator in `build/` (a tool that produces
  cited evidence must not live in a pruned scratch dir), and ship it with a usage line and a non-zero exit when
  the trace has no matching events.
- **Compare UNITS, and say which side you measured.** A page/wrap bug looks like "the counter is off by a few",
  but on Monbit stock `$7B` and `$352C` are **characters** (`$10`/`$11`, measured live on JP), our VWF makes `$7B`
  a **pixel** column, and the stock test is `beq` (exact). Measure the pristine JP disc at the same record first;
  if JP is clean the defect is ours, and if a value "looks close" the two sides may not be in the same unit at
  all — assert a unit only for the side you actually read.

## The text path (verify per game, but expect this shape)

1. A pump draws **one character per call** from a pointer in zero page; a message is
   `0x1E <body> 0x1B`, `0x00` ends it, `0x0D` is a newline, `0x1A`+param is an inline tag.
2. Game byte -> **2-byte Shift-JIS** by adding a per-range base (digits `$824F+`, hiragana `$829F+`,
   katakana, kanji passthrough). This is why ASCII bytes render as kana: `0x41` falls in the
   hiragana range.
3. The glyph comes from the **System Card BIOS**: `EX_GETFNT` at `$E060` (jump table), routine at
   `$F124`. Args: `$F8/$F9` = SJIS (LSB first), `$FA/$FB` = destination pixel buffer, `$FF` = font
   size (`0` = 16x16, `1` = 12x12). The buffer is 16 rows x 2 bytes; for the 12x12 font the glyph
   begins at buffer offset **+2** (write your glyph at `dst+2`).
4. Placement: advance is usually **1.5 tiles = 12 px** (`(3*x)/2`), with a **4-pixel bitmap shift on
   odd columns**, and a 16x16 glyph written as 4 tiles. Tiles are **read-modify-written**
   (`tai $0002,$2400,$0020` ... `tia`), so text is composited into whatever tile it lands on — a
   static BAT/font-bank match will never reproduce a text row.
5. The System Card 12x12 font is dumpable: **18 bytes per glyph, 12 rows x 12 bits packed
   MSB-first**, kana block anchored at a fixed ROM offset (`あ` = SJIS `$82A0`). Outside kana the
   ordering is **not** SJIS, so "point ASCII at full-width Latin" fails — measure before patching
   base constants.

## Reference index

| file | read this when... |
|---|---|
| `references/scanning-and-coverage.md` | you are building or fixing a scanner/row model: coverage gaps, marker-less bodies, bulk-translating that class |
| `references/render-and-vwf.md` | text renders wrong in width/advance terms, or a menu drops every second character: VWF, SJIS full-width runtime numbers, DTE holes, cooked-row pitch |
| `references/live-debugging.md` | you must prove which code draws a piece of text, or prove a patch worked with no debugger: breakpoints, cold boot, live forensics, pixel A/B |
| `references/build-and-gates.md` | you are placing text or hooks and checking fits: the English recipe, free space in bytes, page breaks, gates that lie |
| `references/disc-only-install.md` | you are building or booting a disc-only install on a stock System Card: CD-RAM driving, the install pipeline, probing |
| `references/pipeline-ops.md` | you are running day-to-day pipeline operations: corpus freeze, savestate conversions, TSV page tokens, the full-width marker, lane hygiene |
| `references/gating-pinned-maps.md` | a map harvested from traces shrank while its gate still printed PASS, or you need to pin evidence to a build |
| `references/geargrafx-state-loading.md` | a savestate will not load in Geargrafx/RetroArch, or the first screenshot after a load is blank |
| `references/is-it-drawn.md` | a scan found a plausible string but you must prove it is actually drawn (pointer reference plus slab coverage) |
| `references/lane-text-revision.md` | you are sending a translation lane a byte-budgeted revision, or a lane deleted words to hit a shorter target |
| `references/page_fill.md` | a box pauses in the wrong place, a page never turns, or a text line count disagrees with the bytes |
| `references/prior-art.md` | you are designing a hook from scratch and want a shipped, worked answer from another PCE-CD title |
