---
name: geargrafx-romhacking
description: >-
  Hack, modify, and translate TurboGrafx-16 / PC Engine / SuperGrafx ROMs using
  the Geargrafx emulator MCP server. Provides workflows for memory searching,
  value discovery, cheat creation, data modification, sprite/text finding, and
  translation patching. Use when the user wants to create cheats, find game
  values in memory, modify ROM data, translate a PC Engine game, patch game
  behavior, create ROM hacks, discover hidden content, change sprites or
  graphics, find text strings, do infinite lives or health hacks, search for
  score or item counters, or reverse engineer data structures in TurboGrafx-16
  or PC Engine games. Also use for any ROM hacking, memory poking, or game
  modification task involving Geargrafx.
compatibility: >-
  Requires the Geargrafx MCP server. Direct tool mode is the default. Before
  installing or configuring, call debug_get_status to check if the server is
  already connected. If --mcp-router is enabled, use get_tool_info and
  execute_tool for routed tools.
metadata:
  author: drhelius
  version: "1.0"
---

# TurboGrafx-16 / PC Engine ROM Hacking with Geargrafx

## Overview

Hack, modify, and translate TurboGrafx-16, PC Engine, and SuperGrafx ROMs using the Geargrafx emulator as an MCP server. Search memory for game variables, create cheats, find text strings for translation, locate sprite data, and reverse engineer data structures — all through MCP tool calls. Use save states as checkpoints and fast forward to reach specific game states.

**If the job is TRANSLATING a CD title, load `pce-cd-text-engine` as well.** This skill owns the emulator side (memory search, cheats, sector/EDC/ECC conventions, slot arithmetic); the text skill owns how a CD title actually draws text — the text path, VWF, page breaks, disc-only installs, and the gates that keep a built image honest. Do not rebuild a text pipeline from a memory search when that skill already answers it.

## MCP Server Prerequisite

**IMPORTANT — Check before installing:** Before attempting any installation or configuration, you MUST first verify if the Geargrafx MCP server is already connected in your current session. In the default mode, call `debug_get_status` directly. If Geargrafx was intentionally started with `--mcp-router`, call `get_tool_info` with `{"name":"debug_get_status"}`, then call `execute_tool` with `{"name":"debug_get_status","arguments":{}}`. A valid response from either workflow means the server is active and ready.

Only if neither workflow is available or the call fails, you need to help install and configure the Geargrafx MCP server:

### Installing Geargrafx

Run the bundled install script (macOS/Linux):

```bash
bash scripts/install.sh
```

This installs Geargrafx via Homebrew on macOS or downloads the latest release on Linux. It prints the binary path on completion. You can also set `INSTALL_DIR` to control where the binary goes (default: `~/.local/bin`).

Alternatively, download from [GitHub Releases](https://github.com/drhelius/Geargrafx/releases/latest) or install with `brew install --cask drhelius/geardome/geargrafx` on macOS.

### Windows, no installer (verified on this machine 2026-11-28)

```bash
# 1. binary: the plain zip, not the .mcpb bundle
mkdir -p ~/tools/geargrafx && cd ~/tools/geargrafx
C:/Windows/System32/curl.exe -sL -o gg.zip \
  https://github.com/drhelius/Geargrafx/releases/download/1.8.9/Geargrafx-1.8.9-desktop-windows-x64.zip
7z x -y gg.zip    # -> Geargrafx.exe, SDL3.dll, shaders/, mcp/resources/hardware/*.md

# 2. register with Hermes (never hand-edit mcp_servers in config.yaml)
printf 'y\n' | hermes mcp add geargrafx \
  --command "~/tools/geargrafx/Geargrafx.exe" --args "--mcp-stdio"
hermes mcp test geargrafx      # lists the 90 tools; proves the connection now
```

Traps worth knowing:

* `hermes mcp add` runs discovery first and ends with an interactive `Enable all 90 tools? [Y/n/select]`.
  Without a TTY it prints `Cancelled.` and writes nothing, so pipe the answer in (`printf 'y\n' |`).
* The tools only join the **running** session after `/reload-mcp` (or a new session) — `tool_search`
  returns nothing for them until then, which looks exactly like a failed install. `hermes mcp test`
  is the immediate check.
* Names arrive as `mcp_geargrafx_<tool>`; the schema lives in the server, so `hermes mcp test geargrafx`
  is the fastest way to read the real tool list (90 in 1.8.9: `debug_get_status`, `set_breakpoint`,
  `read_memory`, `get_screenshot`, `memory_find`, `get_trace_log`, `get_disassembly` …).
* Stdio transport is newline-delimited JSON-RPC (protocol `2025-11-25`), so a 20-line `subprocess`
  probe with `initialize` + `tools/list` proves the binary without Hermes in the loop.
* The desktop build opens an emulator window when the server starts; put `--headless` before
  `--mcp-stdio` if you need it windowless.
* The zip's `mcp/resources/hardware/*.md` are the same reference docs this skill ships — usable as
  `resources/read` targets from the server itself.
* **The zip carries NO `skills/` directory** (checked on 1.8.9), so drhelius's two repo skills are
  not installed by extracting it. Fetch them from raw GitHub straight into the Hermes skills tree:
  `curl -sSL -o C:/Users/<u>/AppData/Local/hermes/skills/geargrafx-debugging/SKILL.md \
   https://raw.githubusercontent.com/drhelius/Geargrafx/main/skills/geargrafx-debugging/SKILL.md`
  plus its `references/*.md` (7 files, same content as the bundle's `mcp/resources/hardware/`).
  `geargrafx-debugging` covers breakpoint memory areas (rom_ram/vram/palette/huc6270_reg/huc6260_reg),
  step modes, the trace-log filters and rewind; `geargrafx-romhacking` covers memory search, cheats and
  translation. They are separate skills — load whichever the task needs.
* `curl` is a native exe: pass it `C:/...` paths, never `/c/...` (it fails `(23) client returned
  ERROR on write` and leaves a truncated file that still looks plausible).

### Connecting as MCP Server

Configure your AI client to run Geargrafx as an MCP server via STDIO transport. For Claude Code:
```bash
claude mcp add --transport stdio --scope user geargrafx -- /path/to/geargrafx --mcp-stdio
```
For Codex:
```bash
codex mcp add geargrafx -- /path/to/geargrafx --mcp-stdio
```
Replace `/path/to/geargrafx` with the actual binary path from the install script. Add `--headless` before `--mcp-stdio` on headless machines.

### Hardware Documentation (References)

PC Engine hardware documentation is available in the [references/](references/) directory. Load them into your context when you need data formats, memory layout, or hardware details.

| Reference | File | Load when... |
|---|---|---|
| HuC6280 CPU | [references/huc6280_cpu.md](references/huc6280_cpu.md) | CPU registers, MPR mapping, timer, I/O, opcode reference |
| Instruction Set | [references/huc6280_instructions.md](references/huc6280_instructions.md) | Opcode reference, addressing modes, cycle counts |
| PSG | [references/huc6280_psg.md](references/huc6280_psg.md) | 6-channel sound: waveform, noise, LFO, DDA |
| HuC6270 VDC | [references/huc6270_vdc.md](references/huc6270_vdc.md) | BAT, sprites, scroll, DMA, VRAM layout |
| HuC6260 VCE | [references/huc6260_vce.md](references/huc6260_vce.md) | Palette, dot clock, color format |
| HuC6202 VPC | [references/huc6202_vpc.md](references/huc6202_vpc.md) | Video Priority Controller (SuperGrafx): window, priority |
| Memory Map | [references/memory_map.md](references/memory_map.md) | Full memory map: MPR pages, I/O, WRAM, VRAM, ROM banking |

---

## Core Technique: Memory Search

Memory search is the primary tool for ROM hacking. It uses a capture → change → compare cycle to isolate memory addresses holding game values.

### The Search Loop

```
1. memory_search_capture    → snapshot current memory state
2. (change the value in-game using controller_button, fast forward, etc.)
3. memory_search            → compare against snapshot to find changed addresses
4. Repeat 2-3 until only a few candidates remain
5. read_memory / write_memory → verify and modify the found addresses
```

### Search Operators and Types

`memory_search` supports these **operators**: `<`, `>`, `==`, `!=`, `<=`, `>=`

**Compare types**:
- `previous` — compare current value to last captured snapshot (most common)
- `value` — compare current value to a specific number
- `address` — compare current value to value at another address

**Data types**: `hex`, `signed`, `unsigned`

### Example: Finding the Lives Counter

```
1. memory_search_capture                         → snapshot with 3 lives
2. Lose a life in-game (play or use controller_button)
3. memory_search (operator: <, compare: previous) → values that decreased
4. memory_search_capture                         → snapshot with 2 lives
5. Lose another life
6. memory_search (operator: <, compare: previous) → narrow further
7. Or use: memory_search (operator: ==, compare: value, value: 1)
   → find addresses holding exactly 1
8. write_memory on the candidate address to set lives to 99
9. get_screenshot to verify the change took effect
```

### Example: Finding a Score Counter

Score values are often stored as multi-byte (16-bit little-endian on HuC6280):

```
1. memory_search_capture                                → snapshot at score 0
2. Score some points in-game
3. memory_search (operator: >, compare: previous)       → values that increased
4. memory_search_capture
5. Score more points
6. memory_search (operator: >, compare: previous)       → narrow down
7. read_memory on candidates — look for values matching current score
8. write_memory to set a custom score
```

For 16-bit values: the low byte is at address N, high byte at N+1 (HuC6280 is little-endian).

---

## Fast Forward for Efficiency

Use fast forward to speed through gameplay when you need to trigger in-game changes:

```
set_fast_forward_speed (4 = unlimited)
toggle_fast_forward              → enable
(play through the game section)
toggle_fast_forward              → disable
```

This is essential when you need to reach specific game states without waiting in real-time.

---

## Save States as Checkpoints

Save states are critical for ROM hacking — they let you save your position and retry modifications:

```
select_save_state_slot (1-5)     → pick a slot
save_state                       → save current state
(try modifications)
load_state                       → revert if something breaks
```

Use different slots for different game states (e.g., slot 1 = start, slot 2 = boss fight, slot 3 = specific level).

`list_save_state_slots` shows all slots with ROM name, timestamp, and screenshot availability.

### Rewind as an Alternative

The emulator also records continuous snapshots into a rewind ring buffer. Use `get_rewind_status` to check availability, then `rewind_seek` to jump to any recorded point without manual save/load. This is especially useful for quickly reverting after a failed memory write — pause, seek back a few snapshots, and retry.

---

## Finding and Modifying Game Data

### Text and String Discovery

To find text strings for translation or modification:

1. Determine the character encoding — PC Engine games often use custom character maps stored in VRAM tiles, not ASCII
2. `read_memory` across ROM scanning for known byte patterns
3. Use `memory_find` with `text` for literal strings or `hex_bytes` for encoded byte sequences
4. Set read breakpoints on suspected text addresses with `set_breakpoint` (type: read) to confirm they're used for rendering
5. `get_screenshot` to correlate displayed text with memory contents

### Sprite and Graphics Data

1. `list_sprites` to see all 64 sprites with position, size, pattern, and palette info
2. `get_sprite_image` to capture individual sprite images as PNG
3. `get_huc6270_registers` to find BAT address, sprite attribute table settings
4. `read_memory` on VRAM and SAT areas to analyze tile and sprite data
5. Set read breakpoints on sprite data addresses to find the rendering code
6. `get_screenshot` before/after modifications to see visual changes

Reference the VDC hardware docs ([references/huc6270_vdc.md](references/huc6270_vdc.md)) for BAT and sprite format details.

### Data Tables and Structures

1. `debug_pause` → `get_disassembly` around code that loads data
2. Look for LDA/LDX/LDY instructions with absolute or indexed addressing — these point to data tables
3. `read_memory` at the target addresses to dump the table contents
4. `add_memory_bookmark` to mark discovered data regions
5. `add_symbol` to label data table entry points for future reference

---

## Creating Cheats

### Infinite Lives / Health

```
1. Find the address using the search loop (above)
2. Set a write breakpoint: set_breakpoint (type: write) on the address
3. debug_continue → when it hits, get_disassembly to see the decrement code
4. Note the instruction (e.g., DEC $0042 or STA $0042)
5. Option A: add_cheat with a RAM code, rewritten every frame (e.g. 1F0042:09)
6. Option B: Identify the decrement routine and add_cheat with a ROM code that NOPs it (HuCard only)
```

### Cheat Codes

Cheats use the de facto PC Engine format `AAAAAA:VV`:

- `AAAAAA` is a 21-bit physical address: `bank << 13 | (address & 0x1FFF)`. The offset in the `PHYSICAL` memory area is the cheat address.
- Work RAM (bank `$F8`): `1F` + 4-digit offset, e.g. WRAM `$0042` (zero page) → `1F0042`. On SuperGrafx, work RAM extends to `1F7FFF`.
- CD RAM (banks `$80-$87`): `100000-10FFFF`. Super CD RAM (banks `$68-$7F`): `0D0000-0FFFFF`. Backup RAM (bank `$F7`): `1EE000-1EE7FF`.
- HuCard ROM (banks `$00-$7F`): bank from the MPR mapping the CPU address (`get_huc6280_status`) or the disassembly bank. ROM codes patch the ROM; System Card BIOS banks on CD games are rejected.
- Codes with a bank byte + CPU address (e.g. `F82042`) are also accepted.
- `VV`: 1-2 hex digits, 3 decimal digits (`231`), or 4 hex digits for a 16-bit little-endian value (`03E7` writes `E7` then `03`).
- `AAAAAA?CC:VV` writes only when the current byte is `CC`. Join several codes with `+`.

Use `add_cheat`, `remove_cheat` and `list_cheats` to apply and test cheats; they appear in the emulator's Cheats window. Check `active` in the result: a valid code that targets unmapped or BIOS memory is not applied.

### Watching Values in Real-Time

Use `add_memory_watch` on discovered addresses. Watches appear in the emulator's GUI memory editor, letting you monitor values as the game runs — useful for verifying cheats work across different game situations.

### Write Breakpoint Technique

The most powerful cheat-finding technique:

1. Find the variable address via memory search
2. `set_breakpoint` (type: write) on that address
3. `debug_continue` — the emulator stops when the game writes to that address
4. `get_huc6280_status` + `get_disassembly` reveals the exact code modifying the value
5. `get_call_stack` shows what triggered the write
6. You now know exactly where and how the game manages that variable

---

## Translation Workflow

### 1. Identify the Font System

1. `get_screenshot` of a screen with text
2. Find text rendering code by setting read breakpoints on VRAM areas
3. Trace back to find the character mapping table
4. `read_memory` to dump the font/character table from VRAM tiles
5. `add_symbol` to label the font table and rendering routine

### 2. Find String Data

1. Look for sequential text bytes in ROM using `read_memory` with large ranges
2. Use `memory_find` with `text` for literal strings or `hex_bytes` for known byte patterns
3. Cross-reference with the character table to decode strings
4. `add_memory_bookmark` to mark each string location

### 3. Measure Space Constraints

ROM hacking translations must fit within existing space:

1. `read_memory` to determine how much space each string occupies
2. Check for string terminators (commonly $00, $FF, or length-prefixed)
3. If the translation is longer, look for unused ROM space or abbreviate

### 4. Apply and Test

1. `write_memory` to patch translated strings into memory
2. `get_screenshot` to verify rendering
3. `save_state` before each change so you can `load_state` if it breaks
4. Test all screens that display modified text

---

## Verifying a PCE-CD boot-time install (no harness needed)

A CD game that patches itself at boot (IPL block -> appended records -> installer -> game entry) can be
checked entirely from the MCP, on the real disc image:

1. `load_bios` with the stock System Card first (`type: syscard`); `load_media` on the `.cue` fails
   with a bare "Failed to load media file" if no BIOS is set, which looks like a bad image.
2. `load_media` the cue, then `debug_step_frame` (async, ~700 frames), `controller_button`
   press_and_release `run` at the BIOS screen, then step again. `sync` frame stepping can return
   "interrupted before all requested frames completed" — use `async` + a sleep.
3. **Read the installed code straight out of the target bank.** The `PHYSICAL` memory area (id 15) is
   addressed as `bank << 13 | offset`, so Super CD RAM bank `$68` at CPU `$CD00` is offset `D0D00`.
   `read_memory(area=15, offset="D0D00", size=N)` returning the assembled blob byte-for-byte is proof
   the installer ran and the payload is resident — the same fact a harness probe stub used to
   establish, without the stub. Read it only after execution has reached the game (a read taken
   while still paused in the BIOS returns zeros).
4. `get_screenshot` for the visual state; `debug_get_status` shows `pc` inside the installer range
   (`$CA00`… on Monbit) while it is still running, which is a useful checkpoint.

The MCP also retires savestate-date-checking for one-off questions: a fresh boot plus a screenshot is
cheaper and cannot carry the code of an older build the way a `.state` does.

## Reading a Geargrafx `.ggs` savestate offline

The container is **flat and uncompressed**, and its layout is in the emulator's own source — read
`src/memory.cpp::Memory::SaveState` and `src/geargrafx_core.cpp::GeargrafxCore::SaveState` rather than
guessing (it is NOT a mednafen var-stream, so tools written for those will fail on it):

```
bool cdrom_hardware_enabled(1) | u32 content_crc(4) | u64 master_clock_cycles(8)   <- body at 0x0D
Memory: mpr[8], wram[0x8000], u32 cdrom_ram_size + data, u32 card_ram_size + data,
        card_ram_start, card_ram_end, backup_ram[0x800], enabled, io_buffer, mpr_buffer, mapper
huc6202, huc6260, huc6270_1 (VRAM), huc6270_2, huc6280, audio, input,
[cdrom, scsi, cdrom_audio, adpcm], random
```

**Self-check the parse**: bytes `0x0D..0x14` must equal `MPR[0..7]` from `get_huc6280_status`, and the
two size fields must decode sanely. If they do not, it is the wrong file or the wrong build.

**`content_crc` is a build key, not a region tag.** At offset 1 (u32 LE) it binds the state to the exact
media it was captured on: `load_state_file` refuses a state whose crc differs from the live
`get_media_info().crc` (`Failed to load state file`). It changes with every rebuild of the shipped image,
so a state from yesterday's build of the same translation is unusable today — and a state selected by
filename across sessions will silently be the wrong build. Inventory the tree before choosing: read the
crc and `master_clock_cycles` (offset 5, u64 — how far into the route the capture sits) out of every
header, group by crc, and label a family only with the note that established it. `build/state_map.py`
re-serialises that inventory into `build/STATE_MAP.md` and gates it on a `path|size|crc|cycles`
signature, so a re-saved or deleted state cannot leave a stale index behind. Two states are comparable
only when they share a crc **and** sit near each other in cycles.

**VRAM's offset after `Memory` depends on huc6202/huc6260's own layouts — anchor it, don't compute it:**
`save_state_file` to scratch, then `read_memory(area=4 /*VRAM*/, offset="0800", size=256)` on the same
live machine, and `find` that exact sequence in the file (expect one unique hit); `vram_base = hit -
0x1000`. Sanity: the gap it leaves for huc6202+huc6260 should be ≈1024 B plus a few registers, because a
512-colour VCE palette alone is 1024 B. Re-anchor after any emulator/BIOS/build change.

With VRAM in hand, compare two states at the same screen: diff the **BAT** (VRAM word 0, 1024 words,
32x32) separately from the **pattern tiles**, and check whether a differing tile is actually
BAT-referenced. A glyph that looks wrong on screen but has 0 BAT entries differing is a **sprite**
problem (patterns are SAT-referenced), not a background-text problem — that distinction decides which
subsystem to investigate, and getting it backwards sends you into the font for days.

## Code reached only by runtime pointers (harvest it, then gate it)

On this class of engine (Monbit), whole screens are entered through **WRAM pointers**: the screen
record is copied into a staging buffer, a small routine loads it into zero page, and an indirect jump
dispatches to it (`82:8888 JMP ($2005)` into the name-clear routine). Consequences that cost real time:

- **A static search for the call site returns nothing.** `jsr $A255` occurs 0 times in the whole image
  while the code runs every time the screen opens. Concluding "the routine is dead code" or "the hook
  never fires" from that search is wrong.
- **The trace resolves it for free.** Every trace line is `<seq|@cycle> bank:addr ... mnemonic operands`,
  so for `JMP (...)`/`JSR (...)` the **next line's `bank:addr` is the target**. One pass builds the map;
  `build/trace_xref.py` is the implementation (`--tsv` pins it). Disk traces have no `@cycle` prefix;
  accept both formats or you will parse zero dispatches and believe the screen has none.
- **Gate the map statically afterwards.** Checked-in `site -> targets` table + four static checks: the
  bank→image offsets are re-verified by the bytes that established them (the CD load map is not a
  formula), each site still holds `$6C`/`$7C` and its pointer operand, each target starts on a byte that
  is neither `$00` nor `$FF`, and no written byte of the build covers a target's first byte. That last
  check is the one no other gate can make: it catches a patch written into an entry that only a runtime
  pointer can reach.
- **Bank→image offsets are placed, not computed.** Measured on one build: `$80→0x83000`, `$81→0x85000`,
  `$82→0x87000`, `$84→0x90800`, `$85→0x108000` in the 2048-byte user-data stream — non-linear, because
  each bank is loaded by its own descriptor. Anchor every entry on bytes you can re-verify.
- **Persistence trap:** a plane the engine's own repaint does not touch survives. Monbit's Latin name
  column lives in plane 2 of the grid tiles and the JP repaint rewrites planes 0/1 only, so the labels
  appear instantly on re-entry and only look "2 s late" on the cold entry — verify which you are
  measuring (execution trace, not the screenshot) before calling a delay a delay.

## Documents that describe git-ignored artifacts need a generated index

A repo map built from `git ls-files` **cannot** list savestates, vendor clones, build outputs or any other
git-ignored artifact — so a README that describes them goes stale unnoticed, and a pointer from the map to
that README looks like coverage while naming two files out of hundreds. The fix is a generated, tracked
index beside the git-ignored data: scan the directory tree, emit one row per artifact with the fields that
decide usability (crc, cycles, size), embed a machine signature, and gate the file on `--check` that
re-scans and compares the signature. Keep mtimes **out** of the signature so a re-copy does not redden the
gate while a re-save does; keep speculative labels out of the table or mark them as hints, because a
guessed family label is worse than `unlabelled`.

## Before measuring anything: is the machine actually running?

A freshly attached session can have a **dead core with a stale framebuffer**. Symptom set seen on
Geargrafx 1.8.9: `debug_get_status` says `paused:false`, `get_screenshot` keeps returning a plausible
game screen, but `get_huc6280_status` shows `PC=0000`, `A/X/Y/S/P=00`, `SP=2100`, speed 1.79 MHz, and
`read_memory` on VRAM/SAT returns all zeros while PALETTES still reads real data. Every pixel and
memory claim taken in that state is fiction. Check `PC != 0000` + `SPEED = 7.16 MHz` + a non-zero VRAM
word before trusting a single measurement, and reload BIOS+media rather than stepping.

Related: `get_screenshot` can lag the core by an arbitrary amount (it showed the title while VRAM held
the start/continue screen). **Classify the current screen by diffing VRAM between states**, not by
looking at the capture: two states that are byte-identical in BAT+tiles are on the same screen.

## A breakpoint-aborted macro leaves its button HELD

`controller_macro` interrupted by a breakpoint ("Controller macro interrupted by breakpoint") never
reaches its `release`, so the button stays down. The next measurements then show a permanently pressed
pad: the game's BIOS pad byte ($2228 = JOY,5 on Super CD-ROM System 3.0) reads e.g. $20 forever and the
game swallows every new press. Call `get_input_state` and release anything still pressed before
concluding the game ignores input.

Also: `remove_breakpoint` does not clear an already-hit state — `debug_get_status` keeps reporting
`at_breakpoint:true` at the old PC, and later macros fail with "interrupted by breakpoint" until you
`debug_continue` once.

## `.ggs` states saved by the CURRENT emulator build load fine

`load_state_file` accepting or rejecting a `.ggs` is per-file, not a format limit: states written by
today's 1.8.9 load, older tracked ones can fail with "Failed to load state file". Save a fresh state
before any A/B experiment and reuse that — it makes "same machine, same screen, N frames later"
comparisons exact, and it is far cheaper than re-driving a cold boot.

## Handing the emulator back to a human

`controller_macro` and `debug_step_frame` execute their own frames and **leave the machine PAUSED**
when they finish. Drive input and then stop calling tools, and the user finds a frozen emulator and
reports "it's stuck on the start screen" — the game is fine, the debugger is halted. **End every
driving sequence with `debug_continue`**, and confirm with `debug_get_status` (`paused: false`)
before handing back.

This bites the *boot* path too: `load_bios` → `load_media` → `debug_step_frame(400..500, async)` is the
standard cold-boot sequence, and it ends PAUSED. If a human is at the keyboard, the last call of that
sequence must be `debug_continue` — otherwise they sit watching a still frame while the agent waits for
them to press buttons. Confirm `paused: false` and take one screenshot before saying "your turn".

Related symptom, different cause, same fix path: a paused machine also makes `controller_macro` fail
with `No media loaded`. That is usually NOT an ejected disc — check `debug_get_status` before
reloading media, because a reload resets the machine and loses the state the user was working in.

## Breakpoint and CD-RAM traps (measured on 1.8.9, Monbit)

- **VRAM breakpoints take WORD addresses.** A byte address (`0xCCA0` for tile `0x665`) is rejected
  as "out of range"; the same range as words (`0x6650-0x693F`) is accepted. `get_huc6270_registers`
  then shows `MAWR` and the VDC data port for the access that fired.
- **A VRAM write breakpoint over any large region fires during BOOT**, because the game fills VRAM
  with `FFFF` through the VDC data port before drawing anything (hundreds of hits, sequential
  `MAWR`). Do not read those as "the routine that draws X" — check `MAWR` and the data value.
- **`load_media` clears breakpoints** (and resets the machine). Set execute/write breakpoints *after*
  loading, or use `debug_reset`, or your entry-point breakpoint silently never fires.
- **`debug_step_frame` leaves the machine PAUSED**, so "two states N frames apart" taken by stepping
  are byte-identical *because nothing ran*. To sample a running machine: `debug_continue`, sleep in
  the shell, `save_state_file`. This is how a blinking cursor was mistaken for a frozen one.
- **CD-RAM offsets differ between a `.ggs` and the live area.** For the live `CDROM RAM` area the
  address is `(bank-$80)*0x2000 + (cpu & 0x1FFF)` — CPU `$7915` in bank `$81` is offset `0x3915`.
  Deriving the same address from a `.ggs` got it 4 KB high and produced a wrong conclusion ("the site
  is unpatched"); when a `.ggs` and `read_memory` disagree, the live read wins.
- **A boot-time installer's patches are invisible in the disc image.** `jsr $E060` in the file can be
  `jsr $7919` in RAM. Verify patched code by reading it out of CD-RAM at runtime, never by
  disassembling the image.
- **Arm the breakpoint BEFORE the screen is drawn.** Rendered panels are static: a menu that is already
  on screen does not re-run its draw routine when you move the cursor or press buttons (measured
  repeatedly on Monbit's shop). Set the execute BP, then open the menu from the parent screen; a BP set
  while the panel is up sits unfired and looks like a broken tool.
- **Read the caller from the STACK, not from a guess.** At an execute BP on a draw entry, `SP` (from
  `get_huc6280_status`) sits just below the pushed return address: `read_memory` SYSTEM RAM at `SP+1`
  (low) and `SP+2` (high) gives the exact `jsr`+3 that called it. That plus the argument registers and
  the source pointer in ZP identifies which caller drew what, in one hit.
- **Never compute a live `PHYSICAL` offset from a disassembly address by guessing the MPR.** The mapping
  is per-scene; `bank<<13 | (cpu & $1FFF)` is only correct for the bank mapped at that instant. A wrong
  guess silently corrupts unrelated RAM code and only a media reload fixes it (a stray `A4 70` written
  into bank `$81` for a `$DD95` that lived in `$83`). Find the site by BYTE PATTERN (`memory_find` after
  loading, or in the image) and prove a live patch by `memory_find`-ing the new bytes.
- **`memory_find` is the cheap truth test.** Before believing "the patch is/isn't loaded", search
  PHYSICAL for the patched bytes and for the original bytes; one of them must hit exactly once.

## Assembling HuC6280 stubs with WLA DX

- **A `.org` label is deferred to link time, and WLA then picks zero-page addressing for
  `lda label,x` / `stx label`** — fixup fails with "value $DAB0 is too much to be an 8-bit value"
  even though the label is plainly 16-bit. Two workarounds that hold: emit the RAM cell and table
  addresses as `.DEFINE $DAB0`-style constants (a literal > $FF always assembles absolute), and put
  tables BEFORE the code so their labels are already known when the code indexes them.
- **`bra` is 8-bit signed**: a loop body over ~127 bytes cannot be reached with it; end such a loop
  with `beq .done / jmp .top`.
- **A no-op helper rebuild must not rewrite the `.bin`.** When a `verify_outputs`-style gate compares
  mtimes (the install blob must not predate `install.bin`), regenerating every artifact on unchanged
  sources forges a stale-chain failure out of nothing: assemble to `x.bin.new` and `cmp`-replace only
  when the bytes differ.

## Memory Map Quick Reference

### Measured on a Super CD title (Monbit, Geargrafx 1.8.9, 2026-12-05) — prefer these over guesses

- **CARD RAM is banks `$68-$7F` = 196,608 B**, not `$60-$7F`. Card-RAM offset for CPU `$C960` in bank
  `$68` is `0x0960` / physical `0x0D0960`; the `(bank-$60)*0x2000` form is 64 KB high and reads `00`.
- **CD-RAM offset is `(bank-$80)*0x2000 + (cpu & 0x1FFF)`** for the live area (bank `$81` `$7915` =>
  `0x3915`). A `.ggs` stores CDRAM as a **size-prefixed block**, not flat physical addressing — index
  from the `cdrom_ram` offset, never from `bank<<13`.
- **Never `load_state`/`load_state_file` into a user's running emulator** (it froze the core and cost a
  restart); `save_state_file` is safe, analyse the `.ggs` offline. A state also carries the code of its
  own era, so it hides disc-side edits, and a state load **zeroes the entire card RAM**.
- **A "breakpoint never fires" result is an addressing bug, not a missing feature**: use the bank's own
  copy (above), a RANGE for RAM addresses, and WORD addresses for VRAM. See `geargrafx-debugging`.
- **`tam` with IRQs enabled is unsafe on this core** — a pending IRQ is taken inside the instruction and
  its stack push lands in the swapped bank. `SEI` around any MPR swap (saving the caller's I flag) or
  don't swap.
- **Disc-side truth beats any file name:** a hook present in a source artifact may occur **0 times** in
  the shipped disc. Verify a patch by byte signature in the image, never by the file that "should" contain it.

Use `list_memory_areas` to get the full list with IDs and sizes. Common areas:

| Area | Description | Use |
|---|---|---|
| WRAM | Working RAM (8KB, 32KB on SGX) | Game variables, state, stack |
| ZP | Zero Page ($0000-$00FF) | Fast variables: lives, health, score, position |
| ROM | Game ROM | Code and static data |
| CARD RAM | HuCard RAM | Extra RAM on some cards |
| BRAM | Backup RAM (2KB) | Save data, high scores |
| PALETTES | VCE color table (512 bytes) | Color palette data |
| VRAM | VDC video RAM (64KB) | Tiles, BAT, sprite patterns |
| SAT | Sprite Attribute Table (512 bytes) | Sprite positions, sizes, patterns |
| CDROM RAM | CD-ROM working RAM | CD game data |
| ADPCM | ADPCM sample RAM (64KB) | Voice/sample playback data |
| ARCADE | Arcade Card RAM | Arcade Card game data |

Zero Page ($0000-$00FF) is the most common location for game variables (lives, health, score, position) because HuC6280 zero page addressing is faster.

---

## Bookmarks and Organization

Keep your hacking session organized:

- `add_memory_bookmark` — mark discovered data regions, variable locations, string tables
- `add_memory_watch` — track values that change during gameplay
- `add_symbol` — label addresses in disassembly for readability
- `add_disassembler_bookmark` — mark code routines you've identified

Use `list_memory_bookmarks`, `list_memory_watches`, `list_symbols`, `list_disassembler_bookmarks` to review.

---

## Persisting Changes

Changes made via `write_memory` to ROM areas are applied to the emulator's in-memory copy only — they are **not** persisted to the ROM file on disk. To create a permanent patch, use command-line tools (e.g., a binary patch script) to apply the discovered modifications to the actual ROM file.

Cheats added with `add_cheat` are not saved either: they are cleared when another ROM is loaded. Give the user the final `AAAAAA:VV` codes so they can enter them in the Cheats window or a RetroArch `.cht` file.

## Reference index

| reference | read this when... |
|---|---|
| `references/huc6280_cpu.md` | you need the CPU itself: registers, flags, addressing modes, interrupt/timer behaviour |
| `references/huc6280_instructions.md` | you are decoding or writing HuC6280 opcodes (software view: mnemonic, bytes, cycles, flags) |
| `references/memory_map.md` | you are resolving an address to a region (RAM, card RAM, CD-RAM, MPR banks) or backing a bank formula |
| `references/huc6270_vdc.md` | VRAM/BAT/sprite questions: MAWR/MARR, VRAM word addressing, tile and sprite attribute layout |
| `references/huc6260_vce.md` | colour and timing questions: palette entries, dot clock, CTA/CTA scanline and sync behaviour |
| `references/huc6202_vpc.md` | SuperGrafx priority windows and dual-VDC selection (harmless to skip on a normal PC Engine) |
| `references/huc6280_psg.md` | audio questions: channel count, DDA, noise, and what a savestate's audio snapshot replays |
| `references/vram-cells-and-tables.md` | you are writing tile/glyph data into VRAM, or choosing a CD-bank region for a new table: how to prove a region is free, tile/plane arithmetic, and the copy-loop traps |
