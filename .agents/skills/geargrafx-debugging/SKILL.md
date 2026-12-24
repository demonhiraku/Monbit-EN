---
name: geargrafx-debugging
description: >-
  Debug and trace TurboGrafx-16 / PC Engine / SuperGrafx games using the
  Geargrafx emulator MCP server. Provides workflows for HuC6280 CPU debugging,
  breakpoint management, hardware inspection, disassembly analysis, and
  execution tracing. Use when the user wants to debug a PC Engine game, trace
  code execution, inspect CPU registers or hardware state, set breakpoints,
  analyze interrupts, step through HuC6280 instructions, reverse engineer game
  code, examine VDC/VCE/PSG registers, view the call stack, or diagnose
  rendering, audio, or timing issues. Also use when the user mentions PC Engine
  development, TurboGrafx-16 homebrew testing, SuperGrafx debugging, CD-ROM
  game debugging, or HuC6280 debugging with Geargrafx.
compatibility: >-
  Requires the Geargrafx MCP server. Direct tool mode is the default. Before
  installing or configuring, call debug_get_status to check if the server is
  already connected. If --mcp-router is enabled, use get_tool_info and
  execute_tool for routed tools.
metadata:
  author: drhelius
  version: "1.0"
---

# TurboGrafx-16 / PC Engine Game Debugging with Geargrafx

## Overview

Debug TurboGrafx-16, PC Engine, and SuperGrafx games using the Geargrafx emulator as an MCP server. Control execution (pause, step, breakpoints), inspect the HuC6280 CPU and hardware (HuC6270 VDC, HuC6260 VCE, HuC6202 VPC, PSG), read/write memory, disassemble code, trace instructions, and capture screenshots — all through MCP tool calls. Hardware documentation is available in the [references/](references/) directory.

**When the target is a CD title being translated, load `pce-cd-text-engine` too.** It carries what a trace will not tell you on its own: where the text lives, which routine draws it, how VRAM/tile maps are addressed on this hardware, and which measurements count as proof. Trace first here, then interpret with that skill rather than inventing a text model from one hit.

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

PC Engine hardware documentation is available in the [references/](references/) directory. Load them into your context when investigating specific hardware.

| Reference | File | Load when... |
|---|---|---|
| HuC6280 CPU | [references/huc6280_cpu.md](references/huc6280_cpu.md) | CPU registers, MPR mapping, timer, interrupts, I/O, speed modes |
| Instruction Set | [references/huc6280_instructions.md](references/huc6280_instructions.md) | Opcode reference, addressing modes, cycle counts |
| PSG | [references/huc6280_psg.md](references/huc6280_psg.md) | 6-channel sound: waveform, noise, LFO, volume, DDA |
| HuC6270 VDC | [references/huc6270_vdc.md](references/huc6270_vdc.md) | Video Display Controller: BAT, sprites, scroll, DMA, interrupts |
| HuC6260 VCE | [references/huc6260_vce.md](references/huc6260_vce.md) | Video Color Encoder: palette, dot clock, color format |
| HuC6202 VPC | [references/huc6202_vpc.md](references/huc6202_vpc.md) | Video Priority Controller (SuperGrafx): window, priority |
| Memory Map | [references/memory_map.md](references/memory_map.md) | Full memory map: MPR pages, I/O, WRAM, VRAM, ROM banking |

---

## Debugging Workflow

### 1. Load and Orient

```
load_media → get_media_info → get_huc6280_status → get_screenshot
```

Start every session by loading the ROM, confirming it loaded correctly, then checking CPU state and taking a screenshot to understand the current game state. If a `.sym`, `.lbl`, or `.noi` file exists alongside the ROM, symbols are loaded automatically. The game runs after a load or reset unless the emulator's Start Paused setting is on; pass `stop_at_start: true` to `load_media` or `debug_reset` to stop before the first instruction, and read `paused` in the answer.

Load additional symbols with `load_symbols` or add individual labels with `add_symbol`.

### 2. Pause and Inspect

Always call `debug_pause` before inspecting state. While paused:

- **CPU state**: `get_huc6280_status` — registers A, X, Y, S, P (flags), PC, MPR mapping, timer, interrupts, I/O port, speed mode
- **Disassembly**: `get_disassembly` with a start/end address range — only shows executed code paths
- **Call stack**: `get_call_stack` — current subroutine hierarchy
- **Memory**: `read_memory` with a memory area tab ID (use `list_memory_areas` to discover available areas and their IDs)

### 3. Set Breakpoints

Use breakpoints to stop execution at points of interest:

| Breakpoint Type | Tool | Use Case |
|---|---|---|
| Execution | `set_breakpoint` (type: exec) | Stop when PC reaches address |
| Read | `set_breakpoint` (type: read) | Stop when memory address is read |
| Write | `set_breakpoint` (type: write) | Stop when memory address is written |
| Range | `set_breakpoint_range` | Cover an address range (exec/read/write) |

Breakpoints support 5 memory areas: `rom_ram` (default), `vram`, `palette`, `huc6270_reg`, `huc6260_reg`.

**Important**: Read/write breakpoints stop with PC at the instruction *after* the memory access.

Manage breakpoints with `list_breakpoints`, `remove_breakpoint`.

### 4. Step Through Code

After hitting a breakpoint or pausing:

| Action | Tool | Behavior |
|---|---|---|
| Step Into | `debug_step_into` | Execute one instruction, enter subroutines |
| Step Over | `debug_step_over` | Execute one instruction, skip JSR calls |
| Step Out | `debug_step_out` | Run until RTS/RTI returns from current subroutine |
| Step Frame | `debug_step_frame` | Execute until next VBlank; use `mode: "sync"` before dependent calls |
| Run To | `debug_run_to_cursor` | Continue until PC reaches target address |
| Continue | `debug_continue` | Resume normal execution |

After each step, call `get_huc6280_status` and `get_disassembly` to see where you are.

### 5. Trace Execution

The trace logger records CPU instructions interleaved with hardware events (VDC, VCE, PSG, timer, CD-ROM, SCSI, ADPCM, input).

1. `set_trace_log` with `enabled: true` to start recording (optionally filter event types)
2. Let the game run or step through code
3. `set_trace_log` with `enabled: false` to stop (entries are preserved)
4. `get_trace_log` to read recorded entries

Available trace event filters: `cpu_irq`, `vdc`, `vce`, `psg`, `timer`, `input`, `cdrom`, `adpcm`, `scsi`. CPU tracing is always on.

Tracing is essential for understanding timing-sensitive code, interrupt handlers, and hardware interaction sequences.

**Two traps that waste a capture:** the logger **refuses to start** (`Unable to start trace logger`) when its output directory does not exist — create it first; and a trace is only evidence if the event class you need is in it (a capture armed at a title screen yields ADPCM register writes and **zero** SCSI reads). Arm the logger before entering the scene, then `grep -c` the class before analysing, and prefer `output: memory` unless the capture is short.

### 6. The emulator window, menu and debug panels are CONFIG, not code

Everything about how the emulator *looks* is in `config.ini` next to the exe or under the user profile
(Windows: `%APPDATA%/Geardome/Geargrafx/config.ini`), read at **startup**:

| key | what it does |
|---|---|
| `[Emulator] WindowWidth` / `WindowHeight` | the window's own size — **this** is "make the output smaller", not an OS resize |
| `[Emulator] AlwaysShowMenu` | `false` hides the menu bar until the mouse reaches the top edge — the answer to "the menu is hidden" |
| `[Debug] Debug` + `Screen` / `Memory` / `Processor` | whether the debug windows open on boot — turn these off for a clean play session |

Change the setting, restart the emulator, reload the media. **Never drive the user's desktop windows with
`SetWindowPos`/PowerShell**: the MCP server *is* the window the user is playing in, so an MCP call
(`load_media`, `read_memory`, a pause) is a call on their screen, and a window that is the wrong size is a
config edit, not a system-level fix. `computer_use` is not available everywhere — check before promising it.

---

## Hardware Inspection

### HuC6270 VDC (Video Display Controller)

- `get_huc6270_status` — VDC state: position, control, interrupt flags
- `get_huc6270_registers` — all 20 VDC registers (0x00-0x13), Address Register (AR), Status Register (SR)
- `write_huc6270_register` — write to a VDC register (0-19) or AR (20). Use vdc parameter (1 or 2) for SuperGrafx
- `list_sprites` — all 64 sprites with position, size, pattern, palette
- `get_sprite_image` — get a sprite as a PNG image

### HuC6260 VCE (Video Color Encoder)

- `get_huc6260_status` — VCE state: position, sync signals, dot clock, control

### HuC6202 VPC (SuperGrafx only)

- `get_huc6202_status` — VPC state: window settings, priority configuration

### PSG (Programmable Sound Generator)

- `get_psg_status` — all 6 PSG channels: waveform, frequency, volume, noise, LFO, DDA

### CD-ROM Subsystems (CD games only)

- `get_cdrom_status` — CD-ROM drive status
- `get_cdrom_audio_status` — CD audio playback status
- `get_adpcm_status` — ADPCM audio status
- `get_arcade_card_status` — Arcade Card status

### CPU

- `get_huc6280_status` — full CPU state: registers, MPR, timer, interrupts, I/O, speed
- `write_huc6280_register` — modify a register live

### Screenshots

- `get_screenshot` — current rendered frame as PNG

Use screenshots after stepping or continuing to see the visual impact of changes.

---

## Common Debugging Scenarios

### Input / Pad Debugging

**Memory addresses for pad state (Monbit / standard PC Engine BIOS):**

| Address | Area | Meaning |
|---|---|---|
| `$2228` | ZP | Raw port read — what the hardware currently returns (steady when held) |
| `$267E` | ZP | Key-repeat timer — counts down each frame, reloads to `0x08` on pulse |
| `$267F` | ZP | Pulsed direction — alternates `00` / held value for menu repeat |
| `$2681` | ZP | Raw/unpulsed copy — written every frame from `$2228`, steady when held |

**Workflow to verify input path is clean:**
1. `debug_pause` → `read_memory` area 14 (ZP) at `$2228`, `$267E`, `$267F`, `$2681`
2. `controller_macro` with `press` + `wait` frames to hold a direction
3. `debug_step_frame` 1–2 frames, re-read all four addresses each frame
4. **Clean result**: `$2228` steady, `$267F` pulsing `00`↔value, `$267E` counting down, `$2681` steady
5. If `$2228` or `$2681` flicker → hardware/port issue; if only `$267F` pulses → stock BIOS key-repeat

**Field vs. title screen:** Always test in the field (overworld/battle). Title screen may not run the movement handler; pulse behavior is identical but the *effect* (movement stopping) only manifests in the field handler.

**Macro vs. physical pad:** Use `controller_macro` to hold input. If the macro reproduces the symptom, it is **not** the physical pad — the game sees the same port values either way.

**Fix candidate for "run stops randomly"**: The field movement handler at `$682A` / `$6871` reads `$267F` (pulsed). Swapping those two `lda $267F` to `lda $2681` makes direction continuous and leaves menus' key-repeat untouched. This is a 3-byte patch per site; verify with a check-only patcher before shipping.

---

### Debugger State Management

**`debug_step_frame` leaves the core paused.** Between any sequence of `debug_step_frame` calls, the emulator stays paused. Before handing control back to the user (or before any `controller_macro` / live play), you MUST:
1. `debug_continue`
2. `debug_get_status` → verify `"paused": false`

Failing to unpause makes the game appear frozen — the user sees no response to input because the CPU is not running.

### Visual Inspection — State Render vs Framebuffer (GOLDEN RULE)

**`get_screenshot` is for "is this screen up?", not for pixel measurement.** It lags the core by an arbitrary amount and its 8×8 cells matched VRAM tile partitions for only 3 of 960 cells against a back-to-back state. The renderer adds speckle; never build tile identification on it.

**Even "is this screen up?" should be answered from a state render when the project has one** — prefer `save_state_file` + an offline renderer (`ggs_render.py`), and treat the framebuffer as a convenience only. A renderer that draws noise instead of erroring is the trap: **check its anchors (VRAM *and* palette *and* BAT/CG base) before believing "screenshot" is easier.**

**Renderer anchor checklist (PCE / Geargrafx state):**
- BAT base: VRAM **word 0x0000** always (MWR bits 4-6 = screen size only; 0x0010 = 64-wide)
- VRAM anchor: **word 0x0800 = byte 0x1000** (the skill's procedure uses word addressing — subtract 0x1000, not 0x0800)
- CG/tile layout: planes 0/1 in bytes 0–15, planes 2/3 in bytes 16–31 per 8×8 tile (NOT 4 bytes/row)
- Palette: 32 blocks × 16 colors; Monbit stores **$3F in colors 8–14 of every block** — magenta pixels are valid art, not corruption. The palette block sits at **VRAM_offset − 1024 − 24**: the huc6260 block keeps a 24-byte register tail, so `−1024` alone reads 24 bytes early, still passes a 9-bit colour check, and ships rainbow noise.
- Scroll: BXR/BYR are **pixel scroll offsets**, not BAT base
- **A defect that exists in VRAM but not on screen is usually hidden by BXR/BYR.** Monbit's message boxes live in cols 0–31 with `BXR=0`, and the game drives `BXR=0x0100` mid-transition — so a corrupt BAT row at cols 32–63 is invisible in play and perfectly visible when you render the state with `--bxr 0x100`. Render BOTH halves before declaring a screen clean.

**Calibrate against a known-good (user) screenshot + state pair** — brute-force the render parameters until the output matches, then lock them in.

### State-Based A/B Testing Workflow

**Save states are the primary comparison tool, not live stepping.** The pattern that worked on Monbit:

1. **Reach the pre-condition** (e.g., outside town), `save_state_file` to scratch (`name1_pre_town.ggs`)
2. **Arm breakpoints**, `debug_continue`, drive to the draw trigger
3. **At breakpoint**: `write_memory` test values into live RAM, `debug_continue` to let frame paint
4. `save_state_file` the painted frame (`name1_poke7.ggs`), `vision_analyze` the render
5. **Load the pre-state** (`load_state_file`), change a *different* variable, repeat
6. **Offline BAT diff** between states (`execute_code` parsing `.ggs` VRAM) — no emulator calls needed

This gives exact, repeatable comparisons without re-driving gameplay. The `.ggs` is flat/uncompressed; VRAM starts at file offset `vram_base` (anchor by searching for live VRAM word 0x0800 content).

---

### Finding an Interrupt Handler

1. Set an execution breakpoint at the IRQ vector address (read the Memory Map resource for the vector table)
2. `debug_continue` to run until the IRQ fires
3. `get_huc6280_status` + `get_disassembly` to see the handler code
4. `get_call_stack` to see how deep you are
5. `add_symbol` to label the handler address and any subroutines it calls

### Diagnosing Graphics Corruption

1. `debug_pause` → `get_huc6270_registers` — check BAT, sprite attributes, scroll, DMA settings
2. `get_huc6260_status` — verify dot clock, color mode
3. `get_screenshot` — capture the current visual state
4. `read_memory` on VRAM and SAT areas to inspect tile/sprite data
5. Set read/write breakpoints (memory_area: `vram` or `huc6270_reg`) on display buffer addresses to catch corruption source

### Analyzing a Subroutine

1. `set_breakpoint` at the subroutine entry point
2. `debug_continue` → when hit, `get_huc6280_status`
3. Step through with `debug_step_into` / `debug_step_over`
4. After each step: check registers, read relevant memory
5. `add_symbol` for the routine and any called subroutines
6. `add_disassembler_bookmark` to mark interesting locations

### Tracking a Variable

1. `add_memory_watch` on the variable's address — watches are visible in the emulator GUI
2. Set a write breakpoint with `set_breakpoint` (type: write) on that address
3. When hit, `get_disassembly` reveals what code is modifying the value
4. `get_call_stack` shows the call chain leading to the write

### Timing Analysis

1. `set_trace_log` with `enabled: true` to start recording timer and VDC events
2. Let the game run through the section of interest
3. `get_trace_log` to see the interleaved CPU + hardware events
4. Check VDC interrupt timing via `get_huc6270_status`
5. Correlate timer fires with code execution in the trace

### CD-ROM Game Debugging

1. `load_media` with a `.cue` file to load a CD-ROM image
2. `get_cdrom_status` to verify drive state
3. `set_trace_log` with `cdrom: true` and `scsi: true` to trace CD access patterns
4. `get_adpcm_status` to inspect ADPCM audio state
5. Set breakpoints on CD-ROM RAM areas to catch data loading

### Debugging Text Draw Routines (PCE-CD)

**Breakpoint timing is the trap:** text draw routines often fire ONLY when a menu/list is OPENED, not while it sits on screen. A `$76FE` breakpoint armed *after* the list is visible will never fire.

Correct sequence:
1. `set_breakpoint` at the draw routine (e.g. `$76FE` for string drawer)
2. `debug_continue`
3. **Drive input to OPEN the menu/list** (e.g. select ものをかう from shop menu)
4. For each hit: `get_huc6280_status` → record caller return address (stack) + `$79/$7A` text pointer
5. The hit whose buffer holds full-width digits (`$82 xx`) is the price/value routine

### Debugging Place-Name / Banner Text (PCE-CD)

Place-name banners (town names, area labels) are often drawn by a *different* code path than dialogue boxes. The Monbit pattern (measured 2026-12-06):

**Command stream in CDRAM** precedes each text field — search CDRAM for the pattern `b3 17 50` (or similar) where `0x50` is the frame width in pixels (6 cells × 16 px = 0x50). The text buffer is copied from this inline script data into a WRAM draw buffer (`$1868` on Monbit) just before the drawer is called.

**Drawer format (measured):**
- 2 bytes per glyph: **high byte = character**, **low byte = `0x20`** (constant)
- String terminated by `00 00` (both bytes zero)
- Drawer reads pairs via `LDA ($79)` → `$F9` (high), `LDA ($79),Y` → `$F8` (low), then calls `EX_GETFNT`
- **Drawer has no cell limit** — it draws until the `00 00` terminator
- **Frame clips at its width** — the `0x50` byte in the command sets the box to 6 cells; a 7th glyph overdraws past the frame edge

**Test workflow (hot-patch at draw time, no disc rebuild):**
1. `set_breakpoint` at the drawer entry (e.g. `$76FE`)
2. `debug_continue`
3. Walk into the banner trigger (e.g. enter town) — pause fires on *every* string draw, so check `$79/$7A` pointer:
   - If it points to WRAM buffer (`$1868` / `$3868`) with kana → that's the banner
   - Continue past unrelated hits
3. On the banner hit: `read_memory` the WRAM buffer to confirm contents
4. `write_memory` ASCII pairs into the buffer (`4E 20 6F 20 6F 20 72 20 20 20 00 00` for `Noor`)
5. **Patch the frame width byte in CDRAM** (`0x50` → `0x70` for 7 cells) if testing long names
6. `debug_continue` — the redraw pulls your patched buffer
7. `get_screenshot` to verify

**The box itself is a 13-byte PANEL RECORD, not the `0x50` byte** (measured on Monbit 2026-12-06,
pristine disc, verified live): the `0x50` handler copies 13 bytes from `($F8)` — a hardcoded
`$DD33` = bank `$87` offset `0x1D33` (file `0x9DAA3`, unique in the image) — into WRAM `$33D6`, and
`$72DE`/`$6EFD` consume it:

| rec | WRAM | meaning | stock | 7-letter fix |
|---|---|---|---|---|
| +2 | `$1C` | text pen X (cells, 12 px pitch) | 11 | 10 |
| +3 | `$1D` | text pen Y | 13 | 13 |
| +4 | `$1E` | text background strip width (tiles) | 9 | 11 |
| +5 | `$1F` | text rows | 2 | 2 |
| +6 | `$33DC` | frame origin X | 10 | 9 |
| +7 | `$33DD` | frame origin Y | 12 | 12 |
| +8 | `$33DE` | frame WIDTH (tiles, fed to the `$4250` fill) | 12 | 13 |
| +9 | `$33DF` | frame height | 4 | 4 |

Frame row = 1 corner + (w−2) fill + 1 corner, tiles `0xF178/0xF17E/0xF17A`, sides
`0xF17C/0xF17D`, bottom `0xF179/0xF17F/0xF17B`. Measured results: 7 cells need **11 glyph tiles**,
the stock interior is 10, and at the stock pen the 7th glyph lands on the right border — the frame is
repainted after the text, which is what clips it (`Torpono`→`Torponc`). `+2=10, +4=11, +6=9, +8=13`
puts 11 ink tiles inside an 11-tile interior with both borders intact. **The record is shared by
every banner site**, so this widens all of them. Budget/geometry arithmetic is settled by the BAT;
do not re-derive it from pixels or from a RAM poke past the 12-byte field.

**Key measurements for shipping:**
- Short names (≤5 letters) fit in the stock 6-cell field (12 bytes + `00 00` = 14 bytes) — same-length swap is safe
- Long names need BOTH: frame width byte change (`0x50` → `0x70` etc.) AND string relocation (field is inline in script; 7 cells = 16 bytes overflows 12-byte slot)
- The command byte (`0x50`) is one byte per site — length-neutral patch
- String relocation requires finding slack in the script block or a repointed 2-byte pointer

### Debugging Text Entry Screens (Name Entry, etc.)

**Two hardware/behaviour facts that decide whether a patch is safe (measured 2026-12-05):**

- **`tam` with IRQs enabled is a corruption window on this core.** A pending IRQ is accepted *inside*
  the TAM instruction and the handler's 3-byte stack push lands in whatever bank the swap exposed;
  stopping at the instruction boundary does not help. Bracket every MPR swap with `SEI`/`CLI` (saving
  the caller's I flag with `php`/`plp`) or do not swap. Restoring the bank on every exit path is
  necessary but not sufficient — audit it with a byte-signature search of the shipped image, because a
  hook that exists in a source file may never reach the disc.
- **A savestate load zeroes the whole 192 KB card RAM** (`debug_reset` too). An INTACT/TOUCHED canary
  verdict is only valid inside one continuous run; never compare one run's state against another's
  baseline and call the difference a regression. Audio is the same class: a state load re-applies the
  audio snapshot, so diagnose audio from a clean boot only.

**Monbit's pad mapping is not the usual one:** `I` confirms (including in the battle grid), `II`
advances a dialogue box but does NOT confirm a menu entry, and `RUN` does nothing in game (it is only
the BIOS boot button on the title). A wrong button looks exactly like a frozen game.

**Selecting a character writes a RAW buffer, not the display buffer.** On kana-grid entry the game
appends one byte per character to a small raw buffer in system RAM (Monbit: `0x16B0`, 4 codes +
`$FF`). The buffer that dialogue reads later (`0x1695`) is a *second*, expanded copy produced by the
generic text pump — so a write breakpoint on the dialogue buffer does not fire while you type, and
may not fire at confirm either. Find the raw buffer first.

Correct sequence:
1. Type one character, then confirm the change is real: pause, `memory_search_capture`, resume one
   or two frames with a further edit, pause, `memory_search` (`compare_type: previous`, `!=`). An 8 KB
   RAM diff across one keystroke isolates the raw buffer immediately — it is usually the only byte
   that changed in the range apart from frame counters.
2. Set a **range** write breakpoint over that buffer (`set_breakpoint_range`), resume, edit one more
   character.
3. At the hit, read ZP: the pump normally takes its source from `($F8),Y` and its destination from
   `($FA)`, with `$FC` as attribute and `$FD` as the converted byte. The caller is a table of
   (src, dst) 4-byte pairs — dump it to get the map of every RAM text buffer at once.

**Two emulator traps, both measured:**
- **Data can be read as an address.** A name/text buffer may be consumed in two ways at once: drawn as text, and its first bytes dereferenced as a pointer (`ZP $79/$7A` -> buffer, then `LDA ($79)`/`LDA ($79),Y` -> `$F8/$F9`). Poking such a buffer with arbitrary ASCII silently rewrites the *pointer* and proves nothing. Find the consumer instruction by disassembling at the hit before concluding.
- **Pad-driving is for reaching a STATE, never for playing.** Scripted presses are safe for navigation
  that is reversible (cursor moves, opening a menu, advancing a message) and dangerous the moment a press
  COMMITS: "new game", overwrite/delete a save, confirm a purchase. Those screens are a hand-over point —
  stop, run `debug_continue`, and let the user press. Measured cost: two `down`+`accept` presses written
  as "navigate to the save" started a NEW GAME instead, and the user had to say so. Locate the state you
  need (title, save loaded, battle) by asking, or by loading a savestate — not by walking menus blind.
- **`list_breakpoints` before interpreting any hit.** A forgotten `set_breakpoint(execute=true)` fires on an unrelated screen and looks exactly like a fresh finding; a read breakpoint on a buffer the UI re-reads every frame makes the machine appear "still paused" after every `debug_continue`. Read BPs are one-shot — remove them when done.
- **`rewind_seek` requires a paused emulator**, and `load_state_file` restores paused; check `debug_get_status` before deciding an input was ignored.
- **Single-address SYSTEM RAM breakpoints may never fire even though the byte changes.** A
  `set_breakpoint(address="1695", memory_area="system_ram", write=true)` stayed silent while
  `0x1695` was demonstrably rewritten; a `set_breakpoint_range(1690..16A0)` fired instantly. Use
  ranges for RAM.
- **A "breakpoints never fire" reading is usually an ADDRESSING bug — corrected 2026-12-05 on the same
  project.** The 2026-11-30 observation (a ZP `$79` write, a `system_ram $364B` write and a CDRAM
  `$AE37` read all armed silently, only a `$F8` write firing) reproduces as: a *logical* address is a
  bank lottery and a single-address RAM watch is unreliable. What fires, measured:
  - a **bank's own copy** — card RAM `offset = (bank-$68)*0x2000 + (cpu & 0x1FFF)` (bank `$68` `$C960`
    => `0x0960`, physical `0x0D0960`; the older `(bank-$60)` form is 64 KB high and reads `00`), CD-RAM
    `(bank-$80)*0x2000 + (cpu & 0x1FFF)` (bank `$81` `$7915` => `0x3915`);
  - a **RANGE**: `set_breakpoint_range(1690..16A0)` fires where a single `1695` write stays silent;
  - **VRAM in WORD addresses** (byte addresses are rejected as out of range), remembering a big VRAM
    write range fires hundreds of times during the boot fill.
  Prove a BP with a control case before concluding the address is wrong — but do not conclude "this
  emulator has no working breakpoints"; that conclusion cost a session's worth of wrong instrument choice.
- **The WRAM pointer crawl answers a different question: which body is loaded.** Drawer pointers are
  plain 16-bit LE values in WRAM pointing inside the loaded block; scan WRAM for
  `0xA000 <= v < 0xC000`, map each to the block that contains it, and `head = v - base`. Locate each
  ledger body once (`cdram.find`) and binary-search the values - do NOT call
  `markerless_enumerate.image_bodies` (PASS 2 is O(n^2) and hangs for minutes). `build/pointer_crawl.py`
  is the reference implementation (`--self-test` PASS). It is the right tool for heads; it is not a
  replacement for breakpoints when you need to know WHO wrote a value.
- **WRAM is 8 KB and mirrored**: `INC $3867` is RAM `0x1867`, and `$1695` is also `$3695/$5695/$7695`.
  Absolute-operand opcode searches (e.g. `8D 95 16`) therefore MISS code that uses a mirror — a
  "negative" static search is not evidence the code does not exist.

**Physical-address arithmetic for live reads:** `read_memory` area `PHYSICAL` takes
`(MPR_value << 13) + (address - window_base)`. A byte at `84:$D052` is physical `0x109052`, not
`0x108052` — getting this wrong returns plausible-looking code instead of your table, silently.

**A logical BP is a bank lottery.** `set_breakpoint(address="C960", memory_area="cpu_addr", execute=true)`
fires on **whatever bank is mapped** at `$C000-$DFFF` when execution reaches that address — it will happily
"hit" inside a bank you were not thinking about, and the bytes you read there are that bank's data. If the
routine you care about lives in a fixed bank (a renderer installed in card RAM, a driver in CD-RAM), BP
that bank's own copy instead.

**CARD RAM base is bank `$68`, not `$60` — the `(bank-$60)*0x2000` formula is 64 KB high.**
Measured on Monbit (Super CD): CARD RAM occupies banks `$68-$7F` (24 × 8 KB = 196,608 B).
- `card_ram` offset for `$C960` in bank `$68` = `0x0960` (physical `0x0D0960`).
- The old formula gives `0x10960`, which reads all `00` and the breakpoint never fires.
- For CD-RAM, `(bank-$80)*0x2000 + (cpu-$C000)` remains correct.

Sanity-check every hit by decoding the first few bytes — expected prologue, not filler.

**Tracing while the game idles is pointless:** with `cpu.instructions` on disk, a 50 MB trace fills in
~2 seconds while the CPU spins in the System Card frame-wait loop (`00:E3C1 CMP $2241 / BEQ`). Use
`output: memory` (100K) and read only the tail after a breakpoint.

### Debugging Cursor/Menu Rendering

When a cursor glyph appears at the wrong X (e.g. stray arrow on `YES` when `NO` selected):
1. Find the cursor drawer (Monbit: `$76D8` draws via string with `$76F2`=space, `$76F6`=▶ glyph)
2. `set_breakpoint` at the drawer
3. Open the menu, navigate to the problem option
4. At breakpoint: read A/X/Y at entry — the drawn X is often NOT the raw table entry
5. Trace back to the caller that computes the position

---

---

## Memory Areas

Use `list_memory_areas` to get the full list with IDs and sizes. Common areas:

| Area | Description | Typical Size |
|---|---|---|
| WRAM | Working RAM | 8KB (32KB for SuperGrafx) |
| ZP | Zero Page (fast variables) | 256 bytes |
| ROM | Game ROM | Varies |
| CARD RAM | HuCard RAM | Varies |
| BRAM | Backup RAM (save data) | 2KB |
| PALETTES | VCE color table | 512 bytes |
| VRAM / VRAM 1 | VDC video RAM | 64KB |
| VRAM 2 | VDC 2 video RAM (SuperGrafx) | 64KB |
| SAT / SAT 1 | Sprite Attribute Table | 512 bytes |
| SAT 2 | SAT for VDC 2 (SuperGrafx) | 512 bytes |
| CDROM RAM | CD-ROM working RAM | Varies |
| ADPCM | ADPCM sample RAM | 64KB |
| ARCADE | Arcade Card RAM | Varies |
| MB128 | Memory Base 128 | 128KB |

---

## Organizing Your Debug Session

- **Symbols**: Use `add_symbol` liberally to label addresses you've identified — makes disassembly readable
- **Bookmarks**: Use `add_disassembler_bookmark` for code locations and `add_memory_bookmark` for data regions
- **Watches**: Use `add_memory_watch` for variables you're tracking across steps
- **Save states**: Use `save_state` / `load_state` to snapshot and restore emulator state at interesting points
- **Rewind**: Use `get_rewind_status` + `rewind_seek` to scrub back through recent execution history without manual save states
- **Screenshots**: Capture visual state with `get_screenshot` after significant changes

---

## Rewind (Time Travel Debugging)

The emulator continuously records snapshots into a ring buffer during gameplay. You can seek to any recorded snapshot to restore full emulator state at that point in time — like time travel debugging.

### Workflow

1. **Check availability**: `get_rewind_status` — returns snapshot count, capacity, buffered seconds
2. **Pause**: `debug_pause` — the emulator must be paused before seeking
3. **Seek**: `rewind_seek` with a snapshot number (1 = oldest, snapshot_count = newest)
4. **Inspect**: `get_huc6280_status`, `get_disassembly`, `get_screenshot`, `read_memory`, etc.
5. **Iterate**: Seek to different snapshots to narrow down when a bug first appeared
6. **Resume or continue debugging**: `debug_continue` to resume from the seeked state

### Tools

| Tool | Description |
|---|---|
| `get_rewind_status` | Snapshot count, capacity, buffered seconds, configuration |
| `rewind_seek` | Jump to snapshot N (1=oldest, count=newest). Non-destructive — can seek repeatedly |

### Key Details

- **Non-destructive seeking**: `rewind_seek` loads a snapshot without removing it. You can seek to the same snapshot multiple times, or jump between different snapshots freely.
- **Snapshot numbering**: Snapshot 1 is the oldest available, snapshot_count is the newest (most recent).
- **Buffer size**: Configured by the user (default: 10 seconds). When full, oldest snapshots are overwritten.
- **Granularity**: Snapshots are taken every N frames (configurable). Default is every frame for maximum precision.

### Bug Reproduction with Rewind

1. Let the game run past the bug occurrence
2. `debug_pause` → `get_rewind_status` to see how far back you can go
3. Binary search with `rewind_seek`: try the midpoint, check if the bug is visible (`get_screenshot`), then narrow the range
4. Once you find the exact snapshot where the bug appears, inspect CPU/memory state
5. Set breakpoints at the relevant code, then `rewind_seek` to a snapshot just before the bug and `debug_continue`

## State-file protocol on a live session (learned the hard way)

- **A state loads only against the build it was captured on.** `load_state_file` requires the state's
  `content_crc` (container offset 1, u32 LE) to equal the live `get_media_info().crc`; a mismatch answers
  `Failed to load state file`, and with no media loaded `No media loaded`. The crc is not a text hash —
  it moves with every rebuild of the shipped image — so pre-flight every state before promising it is
  usable: `python build/ggs_state.py info <state.ggs>` or the project's inventory
  (`build/STATE_MAP.md`, generated by `build/state_map.py`). **Never pick a state by filename alone** —
  names lie across sessions and only the crc says which disc it reproduces. Verify by reading the crc out
  of the header, not by trying a load and interpreting the error after the fact.
- **Never `load_state`/`load_state_file` into the user's running emulator.** It froze the core and cost
  the user a restart. `save_state_file` is safe and cheap: save, then analyse the `.ggs` offline in
  Python. Only load a state into a machine you own end to end.
- **Verify a saved state represents what you think before trusting it.** One `menu open` save turned out
  to be a mid-transition frame: its whole BAT held a single strip tile. Take `get_screenshot` first,
  then save, and sanity-check the analysis (e.g. "is the BAT one repeated pattern?") before drawing
  conclusions.
- **`get_screenshot` is for "is this screen up?", not for pixel measurement.** It is 256×242 with a
  two-row black letterbox at the top (content starts at y=2) and a true 8 px tile pitch, but its 8×8
  cells matched the VRAM tile partitions for only **3 of 960** cells — against a state saved
  back-to-back with the shot. The render adds speckle, so never build tile identification on it.
  It also lags the core by an arbitrary amount, so **even "is this screen up?" should be answered from
  a state render when the project has one** — prefer `save_state_file` + an offline renderer, and treat
  the framebuffer as a convenience only. A renderer that draws noise instead of erroring is the trap:
  check its anchors (VRAM *and* palette *and* BAT/CG base) before believing "screenshot" is easier.
- **A diff of two states is stronger than any single screenshot.** Opening a menu changed 6,313 VRAM
  words: the double-buffered BATs, the box frame patterns, the label glyph tiles and one SAT word. That
  split is only visible in a diff.
- **Save the state BEFORE `debug_continue`.** A paused bad frame exists in exactly two places: the rewind
  ring buffer (10 s by default) and nowhere else. Resuming to "check something else" destroys both the
  buffer contents and the chance to analyse it — `rewind_seek` cannot reach past a resume that ran long
  enough to overwrite the ring. On a frame you care about: `debug_pause` → `get_screenshot` →
  `save_state_file` → only then anything else. The `.ggs` is reloadable later; the live frame is not.
- **A corrupted background row is often a CORRECT row pointing at scratch tiles.** Before blaming the BAT,
  read the same BAT words in a known-good build/scene: if the row is identical, the defect is in the tile
  data at the pattern address, not the map. Then look for structure in the pattern run — a run of
  *consecutive* patterns (e.g. 27 of them, one plane populated, the rest zero) is one line of pumped
  text, not background art, and the fix is usually a pool/address bookkeeping bug in the text drawer.
- **A CPU pointer in `$2000-$3FFF` maps through MPR1, not to CD-RAM offset X.** On a CD title MPR1 is
  often `$F8`-`$FB`, so a pointer of `$32D7` is CD-RAM offset `$12D7`. Reading the raw offset returns
  plausible-looking *code* instead of the table, silently. Subtract the window base before every CD-RAM
  read, and read MPR from `get_huc6280_status` at the moment of the hit.
- **PCE layouts that bite**: a background tile is 16 VRAM words (bytes `4r..4r+3` per row =
  plane0..3, bit 7 leftmost); a **sprite pattern is a 64-word cell** (`p*64 + n*16 + row`, bit 15 =
  leftmost pixel), so editing one as the other garbles it; SAT coordinates are biased by (32, 64); and
  — but **CR bit 6 is NOT a sprite gate** (measured 2026-12-06): with `CR=0x008C` (bit 6 clear) and
  `sprites_enabled:false`, the live framebuffer on the pristine JP disc showed sprite 0 (x 128,
  y 131) drawn under the banner box, and every offline render that honoured that bit had silently
  dropped the whole sprite layer. Decide sprite visibility from a populated SAT entry (y/x/pattern
  not all zero), never from `CR` bit 6 — a renderer carrying the old belief draws a sprite-less,
  misleading picture and makes "the sprite is missing" look like a game bug.

## Reference index

| reference | read this when... |
|---|---|
| `references/huc6280_cpu.md` | you need the CPU itself: registers, flags, addressing modes, interrupt/timer behaviour |
| `references/huc6280_instructions.md` | you are decoding or writing HuC6280 opcodes (software view: mnemonic, bytes, cycles, flags) |
| `references/memory_map.md` | you are resolving an address to a region (RAM, card RAM, CD-RAM, MPR banks) or backing a bank formula |
| `references/huc6270_vdc.md` | VRAM/BAT/sprite questions: MAWR/MARR, VRAM word addressing, tile and sprite attribute layout |
| `references/huc6260_vce.md` | colour and timing questions: palette entries, dot clock, CTA/CTA scanline and sync behaviour |
| `references/huc6202_vpc.md` | SuperGrafx priority windows and dual-VDC selection (harmless to skip on a normal PC Engine) |
| `references/huc6280_psg.md` | audio questions: channel state, DDA, noise, and what a savestate's audio snapshot replays |
