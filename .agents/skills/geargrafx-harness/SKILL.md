---
name: geargrafx-harness
version: 1.0.0
description: "Use for ANY automated Geargrafx test or measurement (boot, load a state, read memory/VRAM, breakpoint, trace, screenshot): write one scenario and run build/gg_harness.py instead of calling geargrafx MCP tools one by one."
platforms: [windows, linux, macos]
author: Hiraku
license: MIT
metadata:
  hermes:
    tags: [pc-engine, turbografx, geargrafx, emulator, testing, harness]
---

# Geargrafx harness — one scenario, one command, one verdict

**Do not chain `mcp__geargrafx__*` calls for a test.** Write a scenario file and run:

```
python build/gg_harness.py run build/gg_scenarios/<name>.json
```

It starts a private headless Geargrafx (never the maintainer's), checks every call against the real schema before it
is sent, runs the steps, writes data to files, prints one line per step, and closes.

**Exit code is the verdict:** `0` passed · `1` an assertion failed (a FINDING: report it) · `2` setup problem (fix
the scenario/state/binary; it is NOT a test result).

## Why (measured in your own logs, 2026-12-04..06, deepseek-flash)
~60 calls failed on arguments (`size`, `bytes`, `file_path` missing; `count`, `execute`, `hex` invented;
`area:"ZP"`; `0x60` inside JSON). 17+ state loads failed (wrong build). 6+ macros left a button held. The MCP
process died and restarted silently. Traces would not start. Contexts reached 500k tokens. The harness fixes or
blocks every one of these.

## Session start (once)
```
set GEARGRAFX_EXE=<the geargrafx binary from your MCP config>
set GEARGRAFX_LIBRETRO=<geargrafx_libretro.dll>      (RetroArch core; makes `render` exact)
python build/gg_harness.py doctor
```
`doctor` must show `tools_live` 92-ish, `sync_frame_step`, and the private `running_copy`. Then do not touch
the MCP tools for testing again this session.

## Templates — copy, change the marked parts, run

**Is the build OK at a scene? (state + byte assertions)**
```json
{"name": "WHAT THIS PROVES",
 "steps": [
  {"op": "boot", "media": "build/monbit_disc.cue", "bios": "build/vendor/stocksys/syscard3.pce"},
  {"op": "load_state", "file": "build/scratch/STATE_FOR_THIS_DISC.ggs"},
  {"op": "read", "name": "BAT row 1 cols 32-63", "area": "vram", "offset": "0x0060", "words": 32, "expect_words": "7180 7198"},
  {"op": "render", "save": "scene.png"}
 ]}
```
**Who writes X? (breakpoint + caller)**
```json
{"name": "who writes X", "steps": [
  {"op": "boot", "media": "build/monbit_disc.cue", "bios": "build/vendor/stocksys/syscard3.pce"},
  {"op": "load_state", "file": "build/scratch/STATE_BEFORE_X.ggs"},
  {"op": "break", "address": "0x4250", "access": "execute", "frames": 900, "save": "hit.json", "state": "build/scratch/gg_runs/hit.ggs"}
 ]}
```
`hit.json` has the registers and `caller_jsr` (the JSR that called it, from the stack). Use `"access": "write"` with
`"area": "vram"` and a WORD address to catch a VRAM writer.

**What happens across a transition? (trace window to a file)**
```json
{"name": "trace transition", "steps": [
  {"op": "boot", "media": "build/monbit_disc.cue", "bios": "build/vendor/stocksys/syscard3.pce"},
  {"op": "load_state", "file": "build/scratch/STATE_BEFORE.ggs"},
  {"op": "trace", "filters": ["psg", "adpcm", "cdrom", "system.mpr"], "frames": 300, "save": "trace.txt"}
 ]}
```
**Does input reach the game? (macro, then check)**
```json
{"op": "input", "macro": [{"tap": "I"}, {"wait": 30}, {"press": "right"}, {"wait": 20}, {"release": "right"}]}
```
**Run the project's own state tools at this exact moment (BAT crawl, probe, render)**
```json
{"op": "tool", "script": "bat_crawl.py", "args": ["--state", "{state}"], "save": "bat.txt"},
{"op": "tool", "script": "ggs_probe.py", "args": ["--walk", "{state}"], "save": "probe.txt"}
```
`{state}` is a `.ggs` the harness saves at that step. These offline tools read Geargrafx states directly;
prefer them over the framebuffer.

**Cold boot only:** `{"op": "boot", ..., "frames": 600}` then `{"op": "save_state", "file": "build/scratch/gg_runs/boot.ggs"}`.

All ops and keys: `build/gg_scenarios/README.md`. Working examples: `build/gg_scenarios/*.json`.

## Rules
1. **A state works only on the disc it was saved on.** Pick by crc: `python build/gg_harness.py state-info X.ggs`
   vs `build/STATE_MAP.md`. The harness refuses a mismatch (exit 2). Never try state after state.
   **The crc is a LAYOUT id, not a build id**: two builds with the same track sizes share it (measured s43:
   the s40 EN state loads on the completed s43 disc, both `BC4F2DCA`). States the harness saves carry a
   `<file>.sha256` sidecar (sha256 of the MODE1 tracks) and loading one back onto a different build is
   refused; GUI-saved states have no sidecar, so for those the crc is all you get.
2. **VRAM / SAT / palette: `offset` is a WORD index.** Use `"words": N`. `ram` offset = CPU address − `$2000`
   (CPU `$368E` → `0x168E`). Area names: `ram zp cd_ram rom vram vram2 sat sat2 palette card_ram backup_ram adpcm physical`.
3. **Look with `render`, prove with bytes.** `render` = the exact frame, drawn by Geargrafx's own core from a
   state (`build/ggs_frame.py`; raster splits, sprites, priorities all right). Measured s43: the MCP
   `screenshot` after ONE synchronous `frames: 1` step and the libretro render of the same state are
   **pixel-identical** (0 of 61,952 differ, 256x242), so the MCP path is exact too - use `screenshot` when
   you are already in a run, `render` for a state on disk without an emulator. If `render` says
   **APPROXIMATE**, the core was not found and you got the old register render: one scroll band only, never
   judge a split screen from it - set `GEARGRAFX_LIBRETRO`. A claim still needs a `read` with
   `expect`/`expect_words`/`expect_not`.
   Any `.ggs`: `python build/ggs_frame.py STATE.ggs OUT.png --cue <its disc> --scale 3` (hard pixels, exact palette;
   GUI states with a preview need no core).
4. **Read only what you need from the output folder.** Quote file + bytes. Never paste a dump or a trace.
5. **A failed assertion is the finding.** Quote step, expected, got. Never edit the expectation to pass.
6. **Poison every new check:** run it once on a known-bad state; it must FAIL.
7. **No live-RAM fixes.** `write` needs `"allow_write": true` and is a test only. Real fixes = patcher or draft + rebuild.
8. **the live GUI emulator is separate.** When he is playing and says "bp"/"unpause", use the live MCP tools read-only per
   `geargrafx-debugging`. Never load a state into it, never drive his controller.

## Errors → what to do
| message | do |
|---|---|
| `missing required [...]` / `unexpected argument(s)` | `python build/gg_harness.py schema TOOL`, fix that step |
| `invalid JSON at line L col C` | fix that line (hex `0x60`, `//` comments and trailing commas are already accepted) |
| `saved on build X but the media is Y` | wrong state for this disc: find one with crc Y |
| `dead core` / `process died` | rerun the whole scenario; nothing survived |
| `OVERRUN` in a trace | fewer frames or filters |
| `unknown trace filter` | use a family (`psg`) or a name from the printed list |

After a Geargrafx upgrade: `doctor` (schema drift) and `python build/gg_harness.py --selftest` (no emulator).

## Files
`build/gg_harness.py` · `build/ggs_frame.py` (exact state render via the libretro core) · `build/gg_tools.json` (92 tool schemas from Geargrafx `mcp_server.cpp`; regenerate with
`build/gg_extract_schemas.py`) · `build/gg_fake_server.py` (stand-in for `--selftest`) · `build/gg_scenarios/`.
