# Seiryuu Densetsu Monbit — English Translation (PC Engine CD-ROM²)

> **100% AI-Developed Project:** All reverse engineering, HuC6280 assembly hooks, VWF/DTE text engine patches, script translation/rewriting, automated verification gates, and build tooling in this repository were **100% AI-developed**, with human direction, playtesting, and review.

This repository contains the build pipeline, translation corpus, assembly sources, automated test gates, and disc-only `.bps` patch for **Seiryuu Densetsu Monbit** (*聖竜伝説モンビット*, Hudson Soft, 1991, Japan Rev 4).

No copyrighted disc images, audio tracks, or System Card BIOS ROMs are included in this repository.

---

## Download & How to Play

1. Obtain your own Redump dump of **Seiryuu Densetsu Monbit (Japan) (Rev 4)**.
   - Only **Track 2** (`MODE1/2352`) is patched; Tracks 1, 3, 4, and 5 are untouched.
   - Expected pristine Track 2: `60,067,728` bytes, CRC32 `528F0F46`.
2. Apply [`build/release/monbit_disc_only_7be58eed.bps`](build/release/monbit_disc_only_7be58eed.bps) (`1,262,029` bytes) to Track 2 using:
   - [Flips](https://github.com/Alcaro/Flips) (desktop), or
   - [RomPatcher.js](https://www.marcrobledo.com/RomPatcher.js/) (browser)
3. Verify the patched Track 2:
   - **Size:** `60,086,544` bytes
   - **CRC32:** `063321D6`
   - **SHA-1:** `bd7973d434ac03ec3ba4420fd28ac4c4cc36cc0e`
   - **SHA-256:** `7be58eed232465ab55e2fc7dd718e72b0f108534e109f439b8436719400cdbb6`
4. Keep your patched Track 2 alongside your original Tracks 1, 3, 4, and 5 and `.cue` sheet, and boot with a **stock System Card 3.0** (`syscard3.pce`) — no modified BIOS is required.

---

## Technical Overview

- **Disc-only installation:** The modified IPL block at Track 2 LBA 1 loads our bank-`$68` runtime into SysCardRAM at boot, patches the engine's text/rendering call sites in memory, and boots the game normally.
- **8×16 Variable-Width Font (VWF) & DTE compression:** Replaces fixed-width Shift-JIS dialogue rendering with proportional ASCII and 2-byte dictionary compression, with script relocation into appended card banks (`$6A–$7F`).
- **Automated verification:** Built and gated by `build/gate_sweep.py` (`93/93` quick gates passing), `build/verify_outputs.py` (`39/39` passing), `build/script_gate.py`, and headless Geargrafx cold-boot/savestate harness tests (`build/gg_harness.py`).

For the build tooling index and tracked file layout, see [`build/TOOLS.md`](build/TOOLS.md) and [`build/FILEMAP.md`](build/FILEMAP.md).

---

## Credits & Acknowledgments

This project stands on the shoulders of the retrocomputing and PC Engine fan-translation community. Thank you to the authors whose tools, formats, and open-source prior art made this possible:

### Tools & Formats
- **Near (byuu)** — BPS patch format specification.
- **minhnhattonthat** — [`translate-retro-game`](https://github.com/sven-io/translate-retro-game) (QA gate methodology, leftover-JP scanning concepts, and the dependency-free `bps.py` implementation used to generate and verify patches).
- **YoungerDryas89** — [`PCE-Disasm`](https://github.com/YoungerDryas89/PCE-Disasm) (MIT-licensed HuC6280 disassembler used as reference during early analysis).
- **Ville Helin (`vhelin`) & contributors** — [`WLA-DX`](https://github.com/vhelin/wla-dx) (`wla-6280` / `wlalink` assembler and linker for all bank-`$68` assembly hooks).
- **drhelius** — `Geargrafx` PC Engine / CD-ROM² emulator and MCP debugging interface.
- **`edcre`** — CD-ROM Mode 1 ECC/EDC sector regenerator.
- **Alcaro** ([Flips](https://github.com/Alcaro/Flips)) & **Marc Robledo** ([RomPatcher.js](https://www.marcrobledo.com/RomPatcher.js/)) — end-user BPS patching tools.
- **Frederic Cambus** ([Spleen](https://github.com/fcambus/spleen)) — 8×16 bitmap font distributed in binary form inside the `.bps` patch (BSD 2-Clause License, included below).

### Spleen Font License (BSD 2-Clause)

```text
Copyright (c) 2018-2026, Frederic Cambus
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

  * Redistributions of source code must retain the above copyright
    notice, this list of conditions and the following disclaimer.

  * Redistributions in binary form must reproduce the above copyright
    notice, this list of conditions and the following disclaimer in the
    documentation and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS
BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.
```

### Fan-Translation Prior Art (Studied for PCE-CD Patterns)
- **`pepasjc`** — `snatcher-translated` (*Snatcher CD-ROMantic* English translation tooling & CD-sector patterns).
- **`suppertails66`** — `emdrtools` (*Emerald Dragon* PCE-CD translation tools).
- **`buranko-kun`** — `snatcher-reassembly`.
- **`stevemonaco`** — `Atlas` (MIT-licensed script insertion concepts).
- The authors of the *Tengai Makyou II* (`tengai-makyou-2-pce-cd`), *Benkei Gaiden* (`benkei-gaiden-pce-en`), *Xak I & II* (`xak-i-ii-pce-english`), *Linda³* (`linda3pce-english`), *Aurora Quest* (`AuroraQuest-English`), and *Tengai Makyou Ziria* (`tenmatools`) fan-translation projects.
