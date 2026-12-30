# Skills this project depends on (generated — do not hand-edit)

Repo-local skills mirrored in this workspace (portable across Claude, Antigravity, and Hermes).
Source: `.agents/skills`. Regenerate with `python build/skills.py --write`; gate `skills_map` keeps it current.

## Load order for this project

1. `skill_view('pce-cd-text-engine')` — the text engine (body = always-on rules + reference index).
   Topic depth is NOT in the body: load it as `skill_view(name, 'references/<topic>.md')`.
2. `skill_view('geargrafx-debugging')` — breakpoints, trace filters, memory areas (emulator side).
3. `skill_view('geargrafx-romhacking')` — disc/sector conventions, EDC/ECC, slot arithmetic.

Loaded per task, not per project: `hermes-agent`, `verify-subagent-claims`, `systematic-debugging`.

## Project skills

| skill | version | lines | what it is for |
|---|---|---|---|
| `pce-cd-text-engine` | 1.1.0 | 300 | Use when reversing PCE-CD text or translating a title. |
| `geargrafx-debugging` | — | 627 | Debug and trace TurboGrafx-16 / PC Engine / SuperGrafx games using the Geargrafx emulator MCP server. Provides… |
| `geargrafx-romhacking` | — | 596 | Hack, modify, and translate TurboGrafx-16 / PC Engine / SuperGrafx ROMs using the Geargrafx emulator MCP server.… |
| `geargrafx-harness` | 1.0.0 | 130 | Use for ANY automated Geargrafx test or measurement (boot, load a state, read memory/VRAM, breakpoint, trace,… |

## `pce-cd-text-engine` — reference files

| reference | read this when... |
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

## `geargrafx-debugging` — reference files

| reference | read this when... |
|---|---|
| `references/huc6280_cpu.md` | you need the CPU itself: registers, flags, addressing modes, interrupt/timer behaviour |
| `references/huc6280_instructions.md` | you are decoding or writing HuC6280 opcodes (software view: mnemonic, bytes, cycles, flags) |
| `references/memory_map.md` | you are resolving an address to a region (RAM, card RAM, CD-RAM, MPR banks) or backing a bank formula |
| `references/huc6270_vdc.md` | VRAM/BAT/sprite questions: MAWR/MARR, VRAM word addressing, tile and sprite attribute layout |
| `references/huc6260_vce.md` | colour and timing questions: palette entries, dot clock, CTA/CTA scanline and sync behaviour |
| `references/huc6202_vpc.md` | SuperGrafx priority windows and dual-VDC selection (harmless to skip on a normal PC Engine) |
| `references/huc6280_psg.md` | audio questions: channel state, DDA, noise, and what a savestate's audio snapshot replays |

## `geargrafx-romhacking` — reference files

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

## `geargrafx-harness` — reference files

| reference | read this when... |
|---|---|
| — | no `## Reference index` table found; files listed on disk only |
