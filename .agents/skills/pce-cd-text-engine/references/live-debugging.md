Verbatim split of the old SKILL.md's live-forensics material: identifying the drawer, cold-booting into gameplay, junk-screen forensics, pixel A/B, harness-only verification.

## Identifying who draws a given piece of text (breakpoints that actually fire)

- **Arm the breakpoint BEFORE the screen is drawn.** A rendered panel is static: it does not re-draw on
  cursor moves (measured twice on Monbit's shop — pressing down/left/right inside the menu never
  re-ran the drawer). Set the BP on the draw routine, THEN open the menu/list from the parent screen.
  A BP armed while the panel is already up will sit unfired and look broken.
- **Read the caller from the stack, not from a guess about the routine.** At a breakpoint on the draw
  entry, `SP` points just below the pushed return address: read `SP+1` (low), `SP+2` (high) in SYSTEM
  RAM and you have the exact `jsr`+3. Combined with the argument registers (X/Y = pen) and the text
  pointer in zero page, one hit identifies name-vs-price-vs-menu text precisely.
- **Never derive a live `PHYSICAL` address from a disassembly address by guessing the MPR.** MPR values
  change per scene; `bank<<13 | (cpu & $1FFF)` is only right for the bank mapped at that moment. A wrong
  guess writes stray bytes into unrelated RAM code (Monbit: `0x103D95` for a `$DD95` that lives in bank
  `$83`) and the only clean recovery is a media reload. Locate code by BYTE PATTERN in the image, patch
  the image, and prove a live patch with `memory_find` of the new bytes.
- **A CPU address is not a routine until you name its bank.** Reading `$DD9E` from savestates whose
  MPR6 was `$86`/`$87` returns a 16-bit data table or zeros, and it is very easy to write down "that
  routine is data" and act on it. The routine lives in bank `$81`, where the same address is
  `plx / ply / lda $3860 / sta $359B,x` — the shop/equipment price path. Find a routine by byte pattern
  (or by a known instruction in it), then read it in the bank that actually holds it: a state's MPR
  describes the moment of capture, not where the code lives. This produced a wrong correction that
  reached two design notes before the disassembly disproved it.
- **A hardware variable's name in your own notes can be wrong for years.** Monbit's `$3539` looked like
  a "blit mode" in the docs; `blit_test.py` shows it is the VRAM **colour/plane** index the glyph
  composites into. Before building a theory on a register, grep your own tooling for what it really
  writes.

## Cold-booting into gameplay for QA (Monbit's name-entry screen)

A cold boot reaches title -> NEW GAME -> a **kana name-entry screen** (its title and the `おわり` /
`もどる` labels are pre-rendered tiles, so they show correctly even on an ASCII-font build).

**Verified key sequence, 2026-11-28** — from the top-left glyph (`ア`): `DOWN x5` -> `ACCEPT` (enters a
kana) -> `RIGHT x10` -> `DOWN` -> `ACCEPT`. The 10 rights land one cell ABOVE `おわり`, so the extra
DOWN is what puts the cursor on it. The grid is 6 rows x 3 blocks of 5 kana; `おわり` is bottom-left of
the third block, one row under the `す / む` cell. Do not trust a count of "2 rights" from an older
note — that came from a run with dropped presses.

**Driving input through the MCP: frame-hold length matters.** `tap` (1 frame) is *ignored* by this
game's poll, and a 50-frame hold triggers the pad's auto-repeat so one press moves several cells — both
look like "the emulator randomly mis-navigates". A **6-frame press with a ~40-frame gap** registers
exactly one step. Use `controller_macro` with explicit `press`/`wait`/`release` triples, not `tap`.
**And Geargrafx's MCP input can stop registering altogether once the game owns the pad**: measured on
Monbit, the press that boots the System Card works, then `run`/`down`/`right` do nothing across
thousands of frames with correct holds, in both `controller_macro` and `controller_button` +
`debug_step_frame` forms. Stop retrying, reload the state, and **hand the pad to the maintainer** — one press
from them beats twenty scripted ones.

The screen silently refuses to advance while the name field is empty, and `ACCEPT` on a kana cell
enters that character rather than confirming.

**Decode the live text to PROVE your translation is drawing** (cheaper and more truthful than a
screenshot, which can be a stale framebuffer): while the pump types, ZP `$79/$7A` is the text pointer;
probe `bank << 13 | (ptr & 0x1FFF)` across the CDRAM banks and decode the one that reads as text with
the shipped DTE table. On Monbit the narration lives in bank `$85` at `+0x0A00`. `build/zp_text.py`
(in that repo) does this from a `.ggs`: reads ZP, scores each bank, prints the message from its `0x00`
boundary. Two gotchas it encodes: **CDRAM inside a `.ggs` is a size-prefixed block, not flat physical
addressing** (`Memory::SaveState` writes `u32 size` then data — index `(bank-$80)*0x2000+off` from the
`cdrom_ram` offset), and a naive "printable chars" scorer happily picks a `0xFF` fill region at
score 1.00, so score only letters/digits/basic punctuation.

## Which disc bytes drew a junk screen (live forensics, no guessing)
When text renders as broken Latin, find the exact source instead of eyeballing glyphs (the VWF
advance is not monospaced, so "it looks like a space" is meaningless):

1. **Catch it while it draws.** The pump is dormant once a message completes, so its pointer is only
   live mid-typewriter: press one button, wait ~4 frames, `debug_pause`. Pausing 45 frames later gives
a stale pointer that points into code — that cost half an hour once.
2. `read_memory` area 1 (ZP). The box descriptor is `$77/$78`; the **text pointer is `$79/$7A`**.
3. **The pointer's window is NOT the bank the pump reads.** The pump swaps an MPR bank while drawing,
   so `lda ($79),y` sees a different physical bank than the idle CPU window. Get MPR values from
   `get_huc6280_status`, then probe the same offset across banks in the **`PHYSICAL`** area
   (`offset = bank << 13 | (ptr & 0x1FFF)`); the bank holding text is the script bank. On Monbit the
   window showed code and the text was one bank higher.
4. Decode that bank with your own table, split on `0x00`, and locate each string in the pristine image
   with `bytes.find()` — that gives the disc offset to translate and proves it is unchanged in the
   build.

Useful corollary: a scene bank often carries a **pointer table** into its own mapped window — that
table is the runtime index of which strings the game addresses, i.e. the structure a `0x1E`-only scan
cannot see. Parse it when a title has `0x1E`-less strings.

**Do not classify HUD numerics as junk.** A HUD in a different (often bold Latin) numeral font showing
`0 G` (gold) or `LV 1` reads exactly like broken text and is not: it is a counter. The tell is
structure — a short digit run plus a one-letter unit, right-aligned in its own box. Real pump junk is
multi-word Latin nonsense such as `M N GEa Ir?` / `M 6+ #G :I#g`, usually in interleaved runs with
spaces where Japanese particles were. Check that shape before reporting a defect.

## A/B a pixel question in the harness: rules that decide whether the measurement means anything

- **Freeze the actor.** A state taken while a NPC is walkable keeps running: the NPC leaves talk range
  and later button presses hit nothing — the box appears to close itself and the "next page" you
  measure belongs to a different message. Use a state captured **with the box already open**
  (`boxjustopened`); no interaction is needed and a 900-frame run is repeatable frame-for-frame.
- **Let the typewriter finish before you diff.** A trampoline/dispatcher costs ~100 extra cycles per
  glyph, so at a mid-typing frame two builds differ only in how many characters are drawn so far
  (measured: 371 px and 802 px of "difference" that both went to **0 px** at frame 1500 with no
  presses). A pixel A/B gate must compare finished boxes, or it measures progress, not rendering.
- **Same glyph on every line.** Glyph left-bearing differs, so "line 1 starts at 35, line 2 at 32" may
  just be two different first letters. Use one repeated letter (`MMMMMM`) so any x difference is layout.
- **Press by frame, shoot a dense series.** Presses land in ~8-frame windows; capture every 100 frames
  across the whole sequence rather than guessing a single end frame, and read the series.
- **Measure ink columns, not pixels by eye:** a stdlib PNG decode plus per-band first/last ink column
  (`build/line_ink.py` in the Monbit repo) turns each shot into "band y0-y1, first ink x=N".
- **A single frame cannot prove ABSENCE.** Blinking indicators (cursors, prompts) are off for part of
  their cycle: a screenshot showing no cursor is not evidence there is none. Take two frames ~30
  apart, or read the VRAM/BAT entry instead. This produced a wrong "the original has no cursor either"
  conclusion that briefly inverted a whole diagnosis, and the emulator's own macro/step calls leave the
  machine PAUSED afterwards — end every driving sequence with `debug_continue` or the maintainer inherits a
  frozen picture and reports it as a game hang.
- **Prove the mechanism with an unmissable value.** To test whether a routine is on a path, change its
  constant to something huge (helper set to `#$10` = 13 px instead of `#$03`) — if the pixels do not
  move, the path does not run. This is what separated "wrong patch site" from "wrong theory".

## Verifying without a debugger

A libretro harness with only `retro_serialize` / `retro_get_memory_data(SYSTEM_RAM)` is enough:

- inject a stub into free `0xFF` space, point a per-frame `jsr` at it, do work, `jmp` back to the
  original target — the game keeps running;
- instrument a routine with `inc $zp` to prove whether it executes at all (this is how "the pump is
  dormant once the message is complete" was established: 0 calls in 90 frames);
- **`--save-state` from a libretro host is not memory forensics.** A state written after a run came
  back with every region zeroed (CDRAM, work RAM) while `--ram` (work RAM dump) was live and
  byte-accurate in the same run — control the dump against `irq_cnt` ($2241, increments every
  frame) before trusting any flag you store in RAM.
- **A patch site can be dormant in one scene and live in another.** A stub that `inc $zp` inside the
  40-byte mask/shift block ($7915 on Monbit) stayed at 0 for 400 frames in two different states,
  while the pump was visibly typing — so that block is not on those scenes' draw path. Prove the
  hook runs before concluding anything about the memory it was supposed to touch.
- Cross-assemble every hand-built 6280 stub with WLA DX (`wla-huc6280` + `wlalink`, `-b` for a flat
  binary) — it catches `ora #0x10` vs `#\$10` syntax, `stz abs` encoding and TAM/TMA forms that a
  Python byte-list gets wrong silently.
- verify a glyph on screen by decoding the framebuffer and comparing against the font bitmap at
  hamming distance 0 rather than trusting a vision model — small pixel fonts get mis-read routinely
  (a legible "HELLO WORLD" was transcribed by vision as "jcoortyEA").
