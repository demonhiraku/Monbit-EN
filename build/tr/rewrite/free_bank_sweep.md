# Free-bank / free-region sweep across all mapped states (Monbit PCE-CD)

Read-only analysis, 2026-12-16. No file in the repo was modified except this report; no build, disc write, emulator, MCP or Geargrafx tool was invoked. Every number below is from a Python read of files on disk; command excerpts are included.

## 0. Verdict (short)

- **Best free memory: card-RAM banks `$6A–$7F`** — 22 banks × 8,192 B = **180,224 B (176 KiB)**, every byte zero in all **377/377 non-canary states** (74/74 JP, 136/136 EN-labelled, 167/167 other unlabelled). The only non-zero occurrences are the 9 canary states, where the bytes are the deliberate `0xA5` test fill (see §3.4).
- **Best immediately usable (already loaded) space: the tail of bank `$69`** — **5,072 B** contiguous at bank offset `$0C30–$1FFF` (CPU `$AC30–$BFFF` when mapped at `$A000` via MPR5). Bank `$69` is already CD_READ by the installer on every boot; the existing pump already maps bank `$69` (`$7933=$64`) for subtitles. Caveat: base `$64` also enables `subs_pre`'s 0C/0E/speed/indent overrides (`build/helpers/subs.asm`), so ordinary game text needs either a code change or use for more subtitles.
- **No other large free RAM region exists** in the states: CD-RAM is used in every bank (mean nonzero 5,601–7,991 B of 8,192 per bank; only 327 B always-zero tail in bank `$86`), WRAM has no large all-state-zero window (largest 170 B), `$68` is our own nearly-full bank (tail 3 B).
- **New finding: disc-side free space does exist, contrary to `build/notes/engine.md:243` and `build/tr/s44_followup_answers.md:22`.** Using the correct MODE1 user-data offset (16, not `scan_free.py`'s 24), pristine JP Track 2 has **5,177 all-zero and 1,451 all-`FF` user-data sectors**, including two all-zero blocks of **2,368 sectors (4,849,664 B, LBA 6,176–8,543)** and **2,342 sectors (4,796,416 B, LBA 22,967–25,308)**. The second block ends exactly where our appended bank `$68` starts (LBA 25,309). This is disc storage, not CPU memory: it needs a loader, and no static load-target/trace check was done here.
- **Capacity is sufficient in principle** for the measured corpus (1,416 rows / 92,096 B, `build/notes/engine.md:250-251`) vs 180,224 B untouched card RAM + 5,072 B bank-`$69` tail = **185,296 B**, but per-bank window is 8 KB and banks `$6A–$7F` are **not loaded by the present installer**.

## 1. Method and commands (reproducible)

- **State inventory / mapping source:** `build/state_map.py` (`ROOTS` line 44-45, `HEADER_LEN = 13` line 47, `read_ggs` lines 71-82, `walk` lines 85-105) and its generated `build/STATE_MAP.md`. A `.ggs` header is: byte 0 `cdrom_hardware_enabled`; u32 LE `content_crc` @1; u64 LE `cycles` @5; MPR[8] @0x0D; WRAM @0x15 (0x8000 B); u32 `cdrom_ram_size` @0x8015; CD-RAM @0x8019 (65,536 B); u32 `card_ram_size` @0x18019; card RAM @0x1801D (196,608 B = 24 × 8,192, banks `$68–$7F`). Offsets verified against `build/ggs_state.py` (VRAM anchor `0x048C67`, line 50; layout doc lines 7-19).
- **Scripts:** all analysis scripts lived outside the repo under `~/AppData/Local/hermes/cache/scratch/` (`freebank_sweep2.py`, output `freebank_out/sweep.txt`, `sweep.json`, `states_swept.tsv`) and inline `python3 -B` via stdin. Command pattern used:
  - `PYTHONDONTWRITEBYTECODE=1 python3 -B ~/AppData/Local/hermes/cache/scratch/freebank_sweep2.py`
  - inline checks, e.g. `python3 -B - <<'EOF' ... EOF` reading each path in `states_swept.tsv` at the offsets above.
- **State roots walked:** `['build', 'build/states_in', 'build/states_captured', 'build/states_out', 'build/states_seen', 'build/scratch']` recursively, deduplicated by resolved path (same as `state_map.py`).
- **What was measured per state:** MPR bytes 0x0D–0x14; WRAM `0x15..0x8015`; CD-RAM `0x8019..0x18019`; card RAM `0x1801D..0x4801D`; VRAM only for 503,479-B states (see §2.4). For each bank: nonzero-byte count per state, union-of-nonzero, always-zero bytes and runs.
- **Disc scans (static):** Python read of `Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin`, `... (Track 5).bin`, `build/t2_en_disc.bin`; MODE1 raw sector 2352 B, user data at raw offset 16 length 2048 (NB: `build/scan_free.py` uses 24 — see §5). Also byte-pattern scan for adjacent `A9 <68..7F> 53 <MPR mask>` (`lda #$68..$7F ; tam #$mask`) in user data, and parsing of `build/cdram_disasm.txt` (30,163 instructions) for `lda #imm` immediately preceding `tam`.
- **Exact state list:** Appendix A (386 rows: path, crc, cycles).

## 2. States swept

### 2.1 Counts and exclusions

- **386 `.ggs` states swept.** Sizes: 383 × 503,479 B, 3 × 751,287 B.
- **Excluded: 228 non-`.ggs` state files** (`*.state`, `*.state.raw`, RetroArch format under the same roots) — counted by the same walk, not parsed because they are not `.ggs` and not MCP-loadable in this form; `STATE_MAP.md` says conversion is via `build/use_state.py`. They are not silently skipped.
- **3 oversized `.ggs` (751,287 B)** — `build/scratch/qa_s26_menu_hover.ggs`, `qa_s27_dmg_manual.ggs`, `qa_s27_slot1_spacing.ggs`, crc `D61ED24E` — decode correctly at the memory fields (`cdsz=65536`, `csz=196608`, tail `68 7f 48 55 42 4d`), so they are included in card/CD-ROM/WRAM sweeps, but **excluded from the VRAM table** because the VRAM anchor `0x048C67` is only validated for the 503,479-B layout (`build/ggs_state.py:24-37`).
- **Canary fill states:** the 9 files `build/canary_t0.ggs … build/canary_t8_battle.ggs` have card banks `$69–$7F` filled with `0xA5` (deliberate test fill, `build/canary_results.md`). They are included in the state list but excluded from "free" verdicts; see §3.4 for evidence.
- **STATE_MAP.md is stale:** 603 signature rows in the file vs 614 files on disk (386 `.ggs` + 228 non-ggs). Missing: `build/tr/s67_dewgrass/dewgrass.ggs` (crc `516B5639`, 1 state; NEXT.md:2 / TASKS.md:4 name media crc `516B5639` as the current disc) plus 11 `.state/.state.raw` files; one old `watch_monbit_disc.state` row has a different size. `516B5639` therefore has no row in STATE_MAP.md. Reconstructed counts in §2.2.

### 2.2 By content_crc family (what disc/build each state belongs to)

`STATE_MAP.md` family labels (only where a note establishes them); unlabelled = not proven, exactly as `state_map.py` prints. 33 distinct CRCs.

| CRC | label (STATE_MAP / note) | n | cycles min | cycles max |
|---|---|---:|---:|---:|
| `1B764E84` | JP pristine (Rev 4) control | 74 | 855,475,548 | 339,640,852,023 |
| `FAE2E43D` | unlabelled | 45 | 161,224,285,977 | 162,154,083,012 |
| `2F145734` | EN disc, 2026-11-28 generation | 44 | 534,175,020 | 38,809,862,925 |
| `CA2D822D` | unlabelled | 44 | 2,351,766,708 | 162,029,870,751 |
| `D61ED24E` | EN disc, session 27/28 generation | 34 | 738,802,155 | 165,311,803,035 |
| `60D8B143` | EN disc, session 27 generation | 27 | 995,483,589 | 69,211,354,524 |
| `5D212554` | EN disc, pre-session-27 generation | 17 | 2,215,707,600 | 99,408,950,058 |
| `709F524D` | unlabelled (hint: s34 captures) | 16 | 4,098,995,376 | 32,177,789,295 |
| `67E5ACDA` | unlabelled (hint: canary set; canary_t0–t8 + 3 others) | 12 | 0 | 217,119,448,476 |
| `096C8676` | EN disc, session 35+ | 12 | 946,301,280 | 28,521,425,217 |
| `0EDA55BF` | unlabelled | 9 | 323,085,951 | 904,661,646,543 |
| `9FAD68FD` | unlabelled | 7 | 161,224,285,977 | 161,415,989,295 |
| `BC4F2DCA` | unlabelled | 5 | 2,561,778,786 | 662,962,518,855 |
| `E1539CFA` | unlabelled | 5 | 41,294,473,725 | 41,473,605,831 |
| `355DD846` | unlabelled | 5 | 58,775,728,848 | 91,438,529,928 |
| `C600FD63` | unlabelled | 4 | 466,683,945 | 1,220,573,466 |
| `F960BB15` | unlabelled | 4 | 15,390,465,114 | 541,697,238,825 |
| `C1630FD7` | unlabelled | 3 | 9,017,585,859 | 16,039,887,051 |
| `37C42EA2` | unlabelled | 2 | 29,690,312,925 | 48,847,004,130 |
| `365CA479` | unlabelled | 2 | 55,834,482,795 | 58,170,473,112 |
| `5D5324E6` | unlabelled | 2 | 1,136,337,969 | 1,136,778,612 |
| `5CCD34A2` | unlabelled | 2 | 161,224,285,977 | 161,224,285,977 |
| `B4478EB1` | EN disc, 2026-11-28 generation (`_en_startcont.ggs`) | 1 | 1,227,753,345 | 1,227,753,345 |
| `93262B7C`, `DD4F7D43`, `A7BA374D`, `902C998B`, `B022B39F`, `2FFD5509`, `0D242612`, `58284FFC`, `A41628D2` | unlabelled | 1 each | — | — |
| `516B5639` | EN current disc per `NEXT.md:2`, `TASKS.md:4` (no STATE_MAP row) | 1 | 161,224,285,977 | 161,224,285,977 |

Subsets used in the tables: **JP = 74** (`1B764E84`); **EN-labelled = 136** (`2F145734` 44 + `D61ED24E` 34 + `60D8B143` 27 + `5D212554` 17 + `096C8676` 12 + `B4478EB1` 1 + `516B5639` 1); **unlabelled = 176** (includes the 12 canary-family states). 74 + 136 + 176 = 386.

### 2.3 By directory

| directory | .ggs count |
|---|---:|
| `build/scratch` | 91 |
| `build/shots` | 65 |
| `build/states_in` | 63 |
| `build/scratch/s56_sub` | 10 |
| `build/states_captured` | 24 |
| `build/tr/s61_indent` | 23 |
| `build/tr/s59_encounter` | 17 |
| `build/tr/s59_longnames` | 17 |
| `build/tr/s59_nameentry` | 14 |
| `build/tr/s61_desc` | 10 |
| `build/tr/s59_lv3` | 8 |
| `build/tr/s60_items` | 8 |
| `build/tr/s59_cast` | 5 |
| `build/tr/s61_nameshift` | 5 |
| `build/states_out` | 4 |
| `build` | 17 |
| `build/tr/s59_items` | 2 |
| `build/gg_scenarios/s56_battle` | 1 |
| `build/scratch/s56_battle` | 1 |
| `build/tr/s67_dewgrass` | 1 |
| **total** | **386** |

### 2.4 MPR bank bytes 0x0D–0x14 (all 386 `.ggs`)

`MPR0`: `FF`×385, `67`×1; `MPR1`: `F8`×385, `96`×1; `MPR2`: `80`×385, `F0`×1; `MPR3`: `81`×385, `FC`×1; `MPR4`: `82`×379, `86`×6, `8E`×1; `MPR5`: `83`×358, `85`×21, `87`×6, `F0`×1; `MPR6`: `86`×356, `87`×17, `02`×6, `01`×3, `84`×2, `68`×1, `BF`×1; `MPR7`: `00`×386.
**Only one state has any MPR byte in `$68–$7F`:** `build/states_in/s45_panel_name_hit.ggs` (`MPR = FF F8 80 81 82 83 68 00`) — MPR6=`$68`, i.e. our own tramp/bank captured mid-call. No state in the entire set has an MPR byte `$69–$7F`; no stock state (all 74 JP included) has MPR `$68` either.

## 3. Per-space tables

### 3.1 Card RAM (196,608 B, banks `$68–$7F`) — state statistics

Per-bank nonzero byte counts across states (n=386). "zero" = nonzero count 0. "used in" describes which families have nonzero bytes.

| bank | n | nonzero states | zero states | min / max / mean nz | JP (n=74) | EN-labelled (n=136) | unlabelled (n=176) | content / verdict |
|---|---:|---:|---:|---|---|---|---|---|
| `$68` | 386 | 300 | 86 | 0 / 4,748 / 2,264.1 | 74/74 zero, max 0 | 2 zero, max 4,745 | 10 zero, max 4,748 | **our bank** (font/decoder/dispatcher/installer/subs/DTE…; `writer_audit_s59.md:53` D3), used |
| `$69` | 386 | 117 | 269 | 0 / 8,192 / 1,052.1 | 74/74 zero, max 0 | 135 zero, 1 used max 3,105 (`516B5639`) | 60 zero, max 8,192 (canary fill) | **voice-subtitle bank** on EN discs (`voice_subs_build.py`); canary states are `0xA5`; JP never uses it |
| `$6A–$7F` (22 banks, identical) | 386 | **9** (only canary t0–t8) | **377** | 0 / 8,192 / 191.0 each | **74/74 zero**, max 0 | **136/136 zero**, max 0 | 167 zero, 9 canary max 8,192 | **free in every non-canary state**; only non-zero bytes are `0xA5` canary fill |

Per-state detail for `$69` nonzero states (re-measured): exactly `nz=3105, last=$0C2F` in 106 states; `nz=3107, last=$0C31` in 1 state (`build/scratch/s56_sub/full_after.ggs`); `nz=135, last=$00C3` in 1 state (`build/scratch/s56_sub/subtest_closed.ggs`); `nz=8192, last=$1FFF` in 9 canary states. So the used subtitle region is `0x0000–0x0C2F` (3,105 nonzero bytes; builder reports 3,121 of 8,192 B allocated, `build/tr/voice_subs_layout.txt:1`).

`$6A–$7F` identical stats: JP n=74 zero 74 max 0; EN-labelled n=136 zero 136 max 0; unlabelled n=176 zero 167 max 8192 (nonzero only the 9 canary states). Nonzero states listed exactly: `build/canary_t0.ggs`, `canary_t1_title.ggs`, `canary_t2_cutscene.ggs`, `canary_t3_saveroom.ggs`, `canary_t4_english.ggs`, `canary_t5_shop.ggs`, `canary_t6_blankline.ggs`, `canary_t7_shopscreen.ggs`, `canary_t8_battle.ggs` (all crc `67E5ACDA`).

Free runs (measured on the files; offsets are bank-relative):

| region | free bytes | range | note |
|---|---:|---|---|
| `$69` tail | **5,072** | `0x0C30–0x1FFF` | contiguous zero in every state that loads `$69` (and in `bank69.bin`); last nonzero `0xC2F`. One test state `full_after.ggs` has nonzeros to `0xC31`, leaving 5,070 there. |
| `$6A–$7F` whole banks | **180,224** | 22 × 8,192 | all-zero in 377/377 non-canary states; physically contiguous across banks but **not linearly addressable** (see §4) |
| `$68` internal zero runs (current `bank68_install.bin`) | 4,389 zero bytes total | top: `0x11BC` len 2,309; `0x0ADB` 293; `0x0C45` 187; `0x0660` 176; `0x0F5D` 163; `0x1EC0` 128 | 3,803 nonzero bytes of 8,192; first nonzero `0x18`; **last nonzero `0x1FFC`, tail = 3 B**. Largest gap is pinned by the existing blob layout (`writer_audit_s59.md:53` D3 says `layout_guard PASS`); not assumed allocatable. |

Provenance of `$68` / `$69`: `build/bank68_install.bin` (8,192 B, 3,803 nz, last `0x1FFC`, top zero runs above); `build/bank69.bin` (8,192 B, 3,105 nz, last `0xC2F`, tail `0xC30` len 5,072). `build/bank68.bin` (pre-install 8,192 B) has 3,527 nz, last `0x1FFC`, same top gap `0x11BC` len 2,309.

### 3.2 CD-RAM (64 KiB, banks `$80–$87`) — rejected for bulk

Nonzero bytes per 8,192-B bank across all 386 states; "zero states" = entire 64 KB CD-RAM zero (4 states: `canary_t10_bios` etc.). Always-zero = bytes zero in every state; top run = longest contiguous always-zero run. Per-family numbers are in `freebank_out/sweep.txt`.

| bank | min | max | mean | always-zero bytes | longest always-zero run (offset,len) | verdict |
|---|---:|---:|---:|---:|---|---|
| `$80` | 0 | 7,943 | 7,832.5 | 206 | `0x11BB`, 15 | used (resident program) |
| `$81` | 0 | 8,038 | 7,951.4 | 152 | `0x18B9`, 5 | used |
| `$82` | 0 | 8,115 | 7,990.7 | 37 | `0x12C`, 4 | used |
| `$83` | 0 | 8,029 | 7,727.0 | 3 | `0x5C4`, 1 | used |
| `$84` | 0 | 8,083 | 7,523.2 | 48 | `0xE90`, 3 | used |
| `$85` | 0 | 7,966 | 6,776.2 | 10 | `0x2`, 2 | **text bank** (`battle_trace_s56.md:78`; 21 states show it at MPR5) |
| `$86` | 0 | 7,658 | 5,600.9 | 361 | **`0x1EB9`, 327** | **only meaningful tail**: 327 B always-zero (`0x1EB9–0x1FFF`) across all 386 states; `0x1E48` region is zero in JP/EN subsets (440 B) but not in all states; module/script bank, per-scene reload risk |
| `$87` | 0 | 7,932 | 7,184.6 | 15 | `0x17F7`, 9 | used |

No CD-RAM bank is free; only the 327-B `$86` tail is uniform. It maps to CPU `$DEB9–$DFFF` when MPR6=`$86` (356/386 states) or `$BEB9–$BFFF` if mapped at MPR5; it is a module tail of the per-scene bank, so using it is both tiny and fragile (inference: a future/other scene could load a larger module there; no trace was run).

### 3.3 WRAM (8 KiB work RAM, bank `$F8`; state field is 0x8000 and also stores `$F9–$FB`)

- Bank `$F8` (MPR1=`$F8` in 385/386 states): min/max/mean nonzero = 0 / 3,521 / 2,104.6; 1 state all zero (`build/canary_t10_bios.ggs`). Union of nonzero = 5,804 of 32,768 bytes; always-zero = 26,964 bytes (this includes the 24,576 always-zero bytes of the never-mapped `$F9–$FB`).
- `$F9`, `$FA`, `$FB` are zero in **386/386** states and never appear as MPR1 (MPR1=`$F8`×385, `$96`×1). Hardware/PCE has 8 KB WRAM; `$F9–$FB` are emulator state padding (inference from PCE architecture + MPR evidence; `build/notes/engine.md:446` says the 8 KB is the physical size). **Rejected**: not backed by hardware.
- Inside `$F8`, longest always-zero runs across all 386 states: `0x0D13` len **170**, `0x0E33` len **170**, `0x0EF3` len 83, `0x0B8C` len 74, `0x0BEE` len 74. Largest single-state zero run: 32,768 (`canary_t10_bios.ggs`), 32,114 (`build/scratch/s56_sub/boot_900.ggs`, `build/scratch/qa_boot_bios.ggs`, `build/canary_t0.ggs`), 25,687 (`build/states_in/banner_wide_tokos.ggs`). **Rejected**: volatile, no disc backing, and the all-state window is only 170 B; no static proof it is unused at runtime.
- **Disagreement:** `build/helpers/tramp.asm:8` says "No 96-byte window of work RAM is even zero across 43 live dumps"; across the 386 states now present the union has two 170-byte always-zero runs (`0x0D13`, `0x0E33`) in `$F8`. Verified directly in `build/_jp_startcont.ggs`: bytes `0xD13–0xDBD` nonzero count 0, `0xE33–0xEDD` nonzero count 0. Not usable as a text store regardless.

### 3.4 Canary evidence and the canary disagreement

- Files `build/canary_t0.ggs … build/canary_t8_battle.ggs` (9 files, crc `67E5ACDA`): banks `$69–$7F` each have **8192 nonzero bytes, all `0xA5`**; `$68` has our blob (nonzero 1,645–1,838 B; t0 has `$68` zero). `canary_t9_afterload.ggs` has only `$68` (`0xA5` in `$69–$7F` gone after reset) and `canary_t10_bios.ggs` is all zero — both described as `debug_reset` artifacts in `build/canary_results.md:22-25`.
- Therefore the canary tested **23 banks (`$69–$7F`) = 188,416 B (184 KiB)** in each canary state, not just `$7B–$7F` (~40 KB). This disagrees with the table header `build/canary_results.md:11` (`$7B-$7F`) and with `build/tr/rewrite_plan.md:43,199` ("old canary measured only `$7B–$7F` (~40 KB)"). Measured bytes in the saved states are the evidence: each of the 23 banks is 8,192 × `0xA5`.

## 4. Candidate relocation targets — capacity, CPU mapping, constraints

Card-RAM banks are not permanently visible: only one 8 KB bank sits in each 8 KB MPR window. The pump (`build/cdram_disasm.txt` `$73FB–$7404`: `tma #$20 / pha / lda $7933 / clc / adc #$05 / tam #$20`, patched from `lda $FFF5`; documented `build/helpers/tramp.asm` `base:` lines 63-66 and `build/helpers/subs.asm:6-7`) maps **MPR5 (`$A000–$BFFF`) = `$7933 + 5`** for text. Thus:

- pump text-bank window: **CPU `$A000–$BFFF`**, bank = `base+5`. Stock `base=$80` → bank `$85` (text bank, `battle_trace_s56.md:78`); subtitle `base=$64` → bank `$69`; **bank `$6A–$7F` requires `base=$65–$7A`**.
- `subs_msg` runs at **every message start** (`build/helpers/subs.asm:19-22`, 137-149; hook site `$7368` written by `install.asm:160-174`), so it is the natural place for a per-message bank/base selector.
- **No contiguity across banks:** the text pointer (`$79/$7A`, 16-bit) addresses `$A000–$BFFF` only; all banks alias at that window. A single message must fit wholly in one bank; switching banks mid-message is not possible without changing the pump. Maximum per-string capacity = 8 KB minus terminator; partition work by message/scene.

### 4.1 Ranking

| rank | target | capacity | evidence | practical constraints / risks |
|---:|---|---:|---|---|
| 1 | **Card-RAM banks `$6A–$7F`** (22 × 8 KB) | **180,224 B** total; max 8,191 B per message per bank | zero in 377/377 non-canary states; JP 74/74, EN 136/136, unlabelled 167/167 zero; only 9 canary A5 states nonzero; no MPR `$6A–$7F` in any of 386 states; JP Track2/Track5 static scan for `lda #$68–$7F; tam` = 0 hits | **Not loaded today**: installer only IPL-loads `$68` (4 records) and CD_READs `$69` (`install.asm:46-48,128-149`). Need loader + per-message base selection + pointer disambiguation (pointers alias across banks). Adding 8 KB per bank as appended Track-2 sectors = +4 sectors/bank; current disc already +8 sectors vs JP, and s44 documents that Tracks 3–5 shift (ADPCM absolute-sector risk, `s44_followup_answers.md:25-34,40-45`). Alternative source: existing Track-2 all-zero sectors (§4.2) without LBA shift. |
| 2 | **Bank `$69` tail** | **5,072 B** contiguous (`$AC30–$BFFF` at MPR5; bank offset `$0C30–$1FFF`) | every state loading `$69` has tail zero; `voice_subs_build.py` reports 3,121/8,192 B used; installer already loads `$69` on every boot; pump mapping proven | `$69` already contains subtitles (`3,105` nonzero bytes). Mapping bank `$69` requires `base=$64`, which triggers `subs_pre` special handling for 0C/0E/speed/indent (`subs.asm:35-43,136-149`); ordinary game text there needs a hook change or must use the subtitle mechanism. One test state (`full_after.ggs`) reaches `0xC31` → conservative worst-case tail is `0xC32–0x1FFF` = 5,070 B. |
| 3 | **Disc-side all-zero Track-2 regions** (storage for #1; not CPU-readable) | **9,646,080 B** in two zero blocks (4,849,664 B LBA 6,176–8,543; 4,796,416 B LBA 22,967–25,308) + Track 5 tail 475,136 B (232 sectors) + many `FF` runs up to 27 sectors (55,296 B, JP T2 LBA 5,637–5,663) | corrected H=16 scan: JP T2 zero 5,177 sectors, FF 1,451 sectors; EN T2 keeps both blocks (`zero 5,179`); prints in §5 | **Not directly usable**: needs a loader into free RAM (card banks or CD-RAM). Existing installer already does `CD_READ` to `$69`; same mechanism could read these LBAs. **Unverified**: static load-target check/trace not done; assumption that no loader/read expects zeros there. Chance of dependence is low but must be tested before writing. Using existing zero sectors causes **no LBA shift** (no append). |
| 4 | **CD-RAM bank `$86` tail** | **327 B** (`0x1EB9–0x1FFF`; CPU `$DEB9–$DFFF` at MPR6=`$86`, or `$BEB9–$BFFF` at MPR5) | zero in 386/386 states (always-zero run 327 B); subset threshold `$1E48` gives 440 B in JP/EN only | tiny; bank `$86` is the per-scene module/script bank (MPR6=`$86` in 356 states); future or unseen scenes could overwrite; requires mapping it at MPR5 (`base=$81`) and changing the pump path, or adding code that reads `$DEB9`; reject for bulk, only a handful of short strings with proof. |

**Rejected targets:** bank `$68` (our code: 3,803 nonzero bytes, tail 3 B; gaps pinned by `layout_guard`, `writer_audit_s59.md:53`); bank `$69` used region `0x0000–0x0C2F`; CD-RAM `$80–$87` except the 327 B `$86` tail (mean nonzero 5,601–7,991 B of 8,192 per bank; largest always-zero run outside `$86` is 15 B); WRAM `$F8` (largest all-state-zero run 170 B, volatile) and `$F9–$FB` (never mapped, not physical); VRAM (not CPU-linear; only 267/2,048 always-zero tiles, largest zero tile run 38 tiles; tile region `$57E–$5FF` no longer empty — 5 `s61_desc` states write it, see §5); backup RAM/ADPCM RAM (save/audio, not a text store).

### 4.2 Disc free-space/constraint numbers (corrected scan; reproduces the bug)

Method: raw 2,352-B sectors; MODE1 user data `raw+16 .. raw+2064` (2,048 B); sector classed `zero` if all 2,048 bytes 00, `ff` if all FF. Command excerpt (inline python3, same code):

```
JP T2 zero sectors=5177 runs=5 top: [(6176, 2368), (22967, 2342), (-230, 230), (89, 199), (314, 38)]
JP T2 ff   sectors=1451 runs=176 top: [(5637, 27), (1895, 23), (5705, 23), (1065, 21), (1130, 20)]
JP T2 total sectors=25539
EN T2 zero sectors=5179 runs=6 top: [(6176, 2368), (22967, 2342), (-230, 230), (89, 199), (314, 38)]
EN T2 ff   sectors=1451 runs=176 top: [(5637, 27), ...]
EN T2 total sectors=25547
JP T5 zero sectors=767 runs=87 top (raw file sectors): [(25152, 232), (0, 224), (8549, 27), (8681, 23), (8713, 23)]
JP T5 ff   sectors=1544 runs=184 top: [(5861, 27), (2119, 23), (5929, 23), (1289, 21), (1354, 20)]
JP T5 total sectors=25384
```

(`T2` top pairs are Track-LBA values = raw sector − 230; the `-230, 230` run is the pregap. `T5` values are raw file-sector indices.) Sizes: 2,368 sectors × 2,048 = 4,849,664 B; 2,342 × 2,048 = 4,796,416 B; T5 232 × 2,048 = 475,136 B.

Track-length arithmetic: JP Track2 file = 25,539 × 2,352 = 60,067,728 B; `build/t2_en_disc.bin` = 25,547 × 2,352 = 60,086,544 B (+8 sectors = +18,816 B). `disc_only_install.py:76` computes `first = len(img)//2352 - 230`; current appended records are bank `$68` at Track-LBA 25,309–25,312 and bank `$69` at 25,313–25,316 (the zero tail ends at LBA 25,308). Current EN T2 keeps the zero blocks intact.

### 4.3 Static cross-checks (game never maps/touches candidate banks)

- **MPR histogram** (§2.4): 386/386 states — no MPR byte `$69–$7F` ever; one state has `$68` (ours). Basis for "never mapped by sampled game code".
- **Adjacent instruction scan** of JP pristine Track2 and Track5 user data (`lda #$68..$7F ; tam #mask` for all 8 masks): **0 hits** both tracks. EN current Track2: **2 hits**, both our own code: raw file `0x12F83C` (sector 528; JP has `FF` bytes at that offset) and sector 25,540 (appended bank-`$68` blob, matching `bank68_install.bin` offset `0x0C0A`). Static parse of `build/cdram_disasm.txt` (30,163 instructions): zero `lda #$68–$7F` values immediately preceding a `tam`; the observed `tam` values are `$01/$02/$20/$40` etc., with bases set through variables (`$7933`). Caveat: static disassembly covers the resident program; the full-track byte scan covers all T2/T5 data for the adjacent pattern, not every indirect/computed MPR load.
- **Bank `$68` provenance** (current build; not free): D3 list in `writer_audit_s59.md:53` (font, width, decoder, shift, adv, glyph, stride, installer `$CA00`, NEWBLOBS `$CC00`, dispatcher `$CD00–$CDFF`, subs `$CE00`, spells `$D000`, name tables `$D200`, name4x7 `$DAC1`, DTE `$DE00`, scratch `$DEC0`, namecopy `$DF40`). 3,803 nonzero bytes; tail after `0x1FFC` = 3 B.
- **Bank `$69` provenance**: installer reads 4 records into `$69` from the LBA stored at `$CBFD` (`install.asm:46-48,128-149`; `disc_only_install.py:80` fills the cell `first+4`). On-disc payload was checked equal to `build/bank69.bin`; `bank69.bin` is the built subtitle blob (`voice_subs_build.py:43-44,162-191`).
- **Card RAM start state:** card RAM is zero at boot except what the IPL/installer loads; `writer_audit_s59.md:34` F1 measured JP 94/94 all zero; this sweep confirms JP 74/74 all zero. "Free" for `$6A–$7F` = **free in every sampled state + zero by boot construction**; it is *not* free by any static proof that the game never maps it (the indirect-pattern caveat above), though canary survival (23 banks A5 intact through t8) and absence from all 386 MPR snapshots are strong measured support.

## 5. Disagreements with prior notes (exact evidence)

1. **Track 2 "no free sectors" is wrong (tool bug).** `build/notes/engine.md:243` ("Track 2 has ZERO unused sectors... no uniform run ≥16 sectors"), `build/tr/s44_followup_answers.md:22` ("T2 has no free sectors"), `build/tr/disc_audio_map_search.md:25` (same). `build/scan_free.py:19` has `DATA_OFF = 24`, line 45 slices `s*SECTOR + DATA_OFF` for 2,048 B; MODE1 user data starts at **16** and ends at 2,064, so the slice includes 8 bytes past user data (EDC/zero) and starts 8 bytes late. Measured side by side on the same JP Track2:
   `scan_free DATA_OFF=24 {'zero': 80, 'other': 25459}` vs `correct MODE1 user data=16 {'zero': 5177, 'other': 18911, 'ff': 1451}`.
   The 2,368- and 2,342-sector zero blocks above are the missed space. (`scan_free.py` pre-gap is also 230; line 71 assumes separate handling.)
2. **Canary covered `$69–$7F` (23 banks), not `$7B–$7F` (5 banks).** `build/canary_results.md:11` table header says `$7B-$7F`; `build/tr/rewrite_plan.md:43,199` says old canary measured only `$7B–$7F` (~40 KB). Actual saved states `build/canary_t0.ggs … t8_battle.ggs`: every bank `$69–$7F` has `nz=8192, last=$1FFF`, all bytes `0xA5` (verified by scanning `0x1801D+0x2000` through `0x1801D+0x4000`); 23 × 8,192 = 188,416 B per canary state (1,695,744 B across the 9 states).
3. **VRAM tile region `$57E–$5FF` no longer all-zero.** `build/tr/long_names_s59.md:150-152` claimed across all 735 503,479-B `.ggs`, tiles `$57E–$5FF` (130 tiles) are zero. Current repo holds 383 standard `.ggs`; **378/383** have that tile range all zero, but 5 states have 1,220 nonzero bytes in tiles `$57E–$5DE`: `build/tr/s61_desc/en_c0.ggs`, `en_c1.ggs`, `en_c2.ggs`, `en_c3.ggs`, `en_items.ggs`. Always-zero intersection in that 4,160-byte range = **2,940 B**. So the claim is stale/violated by the s61 description states (probably new since s59). VRAM is rejected as a text store anyway.
4. **`tramp.asm:8` "No 96-byte window of work RAM is even zero across 43 live dumps"** vs measured union over 386 states: `$F8` always-zero runs include `0x0D13` len 170 and `0x0E33` len 170 (verified zero in `build/_jp_startcont.ggs`). Not a usable target, but the note is now inaccurate.
5. **`s44_followup_answers.md:19-20` "EN uses only `$68` (1,838–1,888 B)"** is stale: current-state measurements have bank `$69` nonzero in 117/386 states (106 at 3,105 B, +1 at 3,107, +1 at 135, +9 canary fill); EN-labelled `$69` nonzero in `516B5639` (current disc) and unlabelled EN-session states use it too. Also s44:25 says EN Track2 is 4 sectors longer; current `build/t2_en_disc.bin` is **8 sectors** longer (60,086,544 vs 60,067,728 B).
6. **`writer_audit_s59.md:34` F1 mention of "no native JP state has `$68`/`$69` in any MPR"** confirmed for all 386 present `.ggs` (no MPR byte `$68–$7F` in any JP state; only the one EN state `s45_panel_name_hit.ggs` has `$68` at MPR6 from our tramp). No disagreement; listed because it is the prior-art anchor.

## 6. What this sweep cannot conclude

- **Runtime-only writes/reads:** `$6A–$7F` are zero in every sampled state, but absence from these 386 snapshots is not a proof that no code path (unvisited scene, cutscene, battle, shop, name-entry, ending, or a computed `tam`) touches them. Canary A5 survived t0–t8 inclusive of battle and normal gameplay, but the canary is valid only within one continuous run (`canary_results.md:25`) and was run on an earlier EN family (`67E5ACDA`), not the current `516B5639` disc.
- **No emulator/MCP/trace was run** (read-only constraint), so there is no breakpoint proof of whether any loader reads the all-zero disc LBAs (LBA 6,176–8,543; 22,967–25,308) or whether any runtime writes land in the `$86` tail. Static adjacent-pattern and MPR snapshots are the only static evidence.
- **No installer prototype** exists for loading banks `$6A–$7F` or for a pointer→bank selector; the claim that they are "usable" is feasibility based on measured zero memory + proven `CD_READ`/IPL mechanism for `$68`/`$69`, not a booted feature. Adding banks by appending Track-2 sectors would increase the existing Track-3+ shift and ADPCM absolute-sector exposure (`s44_followup_answers.md:40-51`); using the zero disc blocks would avoid that but is untested.
- **State-format caveat:** the 3 × 751,287-B `.ggs` (`D61ED24E`) are included only for memory fields; their VRAM was not evaluated. VRAM stats cover 383 standard-size `.ggs` only. The 228 RetroArch `.state/.state.raw` files were not parsed at all.
- **Pointers alias by bank:** a 16-bit text pointer at `$A000–$BFFF` cannot encode which card bank is mapped. Any relocation design must add a bank-selection mechanism (e.g. scene/message table updating `$7933` in `subs_msg`, or a selected bank per script), and code/pointer rewrites are outside this read-only sweep.

---

## Appendix A — exact states swept (386 `.ggs`: path, crc, cycles)

| path | content_crc | cycles |
|---|---|---:|
| `build/_en_startcont.ggs` | `B4478EB1` | 1227753345 |
| `build/_jp_startcont.ggs` | `1B764E84` | 1284833550 |
| `build/_jp_title.ggs` | `1B764E84` | 951686211 |
| `build/_probe.ggs` | `C1630FD7` | 9017585859 |
| `build/canary_t0.ggs` | `67E5ACDA` | 143588454 |
| `build/canary_t10_bios.ggs` | `67E5ACDA` | 0 |
| `build/canary_t1_title.ggs` | `67E5ACDA` | 1155595350 |
| `build/canary_t2_cutscene.ggs` | `67E5ACDA` | 13704265614 |
| `build/canary_t3_saveroom.ggs` | `67E5ACDA` | 64476928464 |
| `build/canary_t4_english.ggs` | `67E5ACDA` | 71765244915 |
| `build/canary_t5_shop.ggs` | `67E5ACDA` | 129861046782 |
| `build/canary_t6_blankline.ggs` | `67E5ACDA` | 141306884370 |
| `build/canary_t7_shopscreen.ggs` | `67E5ACDA` | 183201959850 |
| `build/canary_t8_battle.ggs` | `67E5ACDA` | 217119448476 |
| `build/canary_t9_afterload.ggs` | `67E5ACDA` | 8338726320 |
| `build/gg_scenarios/s56_battle/jp_battle_open.ggs` | `1B764E84` | 143364643713 |
| `build/live_filesel.ggs` | `93262B7C` | 1515667377 |
| `build/live_msg.ggs` | `67E5ACDA` | 29800524429 |
| `build/scratch/_anchor.ggs` | `1B764E84` | 23678223684 |
| `build/scratch/_cal.ggs` | `1B764E84` | 23678223684 |
| `build/scratch/_live_probe.ggs` | `D61ED24E` | 37285570161 |
| `build/scratch/_probeA.ggs` | `60D8B143` | 54609950850 |
| `build/scratch/_probeB.ggs` | `60D8B143` | 54731291160 |
| `build/scratch/battle_menu_live.ggs` | `1B764E84` | 161211003135 |
| `build/scratch/battle_spy_name_live.ggs` | `1B764E84` | 161254082553 |
| `build/scratch/f200.ggs` | `096C8676` | 1038562986 |
| `build/scratch/live_hp_probe.ggs` | `D61ED24E` | 133230932868 |
| `build/scratch/name1_c1.ggs` | `709F524D` | 8636692179 |
| `build/scratch/name1_fit7.ggs` | `709F524D` | 15031470132 |
| `build/scratch/name1_jp_gt.ggs` | `1B764E84` | 20240128557 |
| `build/scratch/name1_live_now.ggs` | `709F524D` | 12918066549 |
| `build/scratch/name1_noоr_wide.ggs` | `709F524D` | 4603383333 |
| `build/scratch/name1_pen10.ggs` | `709F524D` | 9392735658 |
| `build/scratch/name1_poke7.ggs` | `709F524D` | 4586510607 |
| `build/scratch/name1_pre_town.ggs` | `709F524D` | 4098995376 |
| `build/scratch/name1_w13.ggs` | `709F524D` | 7047421326 |
| `build/scratch/name1_w14.ggs` | `709F524D` | 8140561101 |
| `build/scratch/name1_wide.ggs` | `709F524D` | 6199116120 |
| `build/scratch/name_hud_probe.ggs` | `1B764E84` | 43516287372 |
| `build/scratch/pre_band_scene.ggs` | `60D8B143` | 48878954679 |
| `build/scratch/pre_jp_check.ggs` | `DD4F7D43` | 58537356171 |
| `build/scratch/qa_1char_lock.ggs` | `60D8B143` | 17777781873 |
| `build/scratch/qa_3char_lock.ggs` | `60D8B143` | 46681187307 |
| `build/scratch/qa_5char_lock.ggs` | `60D8B143` | 42666546195 |
| `build/scratch/qa_5char_slot1.ggs` | `60D8B143` | 36842211315 |
| `build/scratch/qa_band_text_hit2.ggs` | `60D8B143` | 47574419616 |
| `build/scratch/qa_band_writer_hit.ggs` | `60D8B143` | 14245832664 |
| `build/scratch/qa_battle_attackmiss.ggs` | `60D8B143` | 65944141014 |
| `build/scratch/qa_battle_dmg_var.ggs` | `60D8B143` | 65691049557 |
| `build/scratch/qa_battle_fresh.ggs` | `60D8B143` | 64772022351 |
| `build/scratch/qa_boot_bios.ggs` | `60D8B143` | 995483589 |
| `build/scratch/qa_egg_chest_garbage.ggs` | `60D8B143` | 61370903721 |
| `build/scratch/qa_enemy_name_garbage.ggs` | `60D8B143` | 66007324149 |
| `build/scratch/qa_enemy_name_junk.ggs` | `60D8B143` | 65691049557 |
| `build/scratch/qa_item_menu_artifact.ggs` | `60D8B143` | 69211354524 |
| `build/scratch/qa_jp_clean.ggs` | `1B764E84` | 46677956346 |
| `build/scratch/qa_jp_menu.ggs` | `1B764E84` | 18992620959 |
| `build/scratch/qa_magic_lock.ggs` | `60D8B143` | 19437056772 |
| `build/scratch/qa_menu_lock.ggs` | `60D8B143` | 9773270343 |
| `build/scratch/qa_menu_lock_prepatch.ggs` | `60D8B143` | 15860030568 |
| `build/scratch/qa_menu_ok.ggs` | `60D8B143` | 7238765643 |
| `build/scratch/qa_name6_field_lock.ggs` | `A7BA374D` | 53777082459 |
| `build/scratch/qa_name_5char_cap.ggs` | `60D8B143` | 22578980982 |
| `build/scratch/qa_name_translation_bug.ggs` | `60D8B143` | 29380500252 |
| `build/scratch/qa_s26_after_elder.ggs` | `D61ED24E` | 50018763807 |
| `build/scratch/qa_s26_battle_open.ggs` | `D61ED24E` | 78948016875 |
| `build/scratch/qa_s26_chest_egg.ggs` | `D61ED24E` | 72937004610 |
| `build/scratch/qa_s26_chest_egg2.ggs` | `D61ED24E` | 73586426562 |
| `build/scratch/qa_s26_cut_late.ggs` | `D61ED24E` | 39652424190 |
| `build/scratch/qa_s26_dmg_bad.ggs` | `D61ED24E` | 79370195010 |
| `build/scratch/qa_s26_en_field_before_jp.ggs` | `D61ED24E` | 33361754808 |
| `build/scratch/qa_s26_junk_msg.ggs` | `D61ED24E` | 74143945800 |
| `build/scratch/qa_s26_l1_cut.ggs` | `D61ED24E` | 34497614970 |
| `build/scratch/qa_s26_l1_cut2.ggs` | `D61ED24E` | 34814607576 |
| `build/scratch/qa_s26_l1_visible.ggs` | `D61ED24E` | 35909542305 |
| `build/scratch/qa_s26_menu_hang.ggs` | `D61ED24E` | 80602265841 |
| `build/scratch/qa_s26_menu_hover.ggs` | `D61ED24E` | 63410713296 |
| `build/scratch/qa_s26_now.ggs` | `D61ED24E` | 74143945800 |
| `build/scratch/qa_s26_pad2_b.ggs` | `1B764E84` | 22927565136 |
| `build/scratch/qa_s26_pad2_hot.ggs` | `1B764E84` | 21740368671 |
| `build/scratch/qa_s26_pad_hold.ggs` | `D61ED24E` | 29002837518 |
| `build/scratch/qa_s27_battle_open.ggs` | `D61ED24E` | 48701611158 |
| `build/scratch/qa_s27_battle_pre.ggs` | `D61ED24E` | 121531285803 |
| `build/scratch/qa_s27_dmg_manual.ggs` | `D61ED24E` | 49681308513 |
| `build/scratch/qa_s27_dmg_player.ggs` | `D61ED24E` | 57233127330 |
| `build/scratch/qa_s27_dmg_player2.ggs` | `D61ED24E` | 57265436880 |
| `build/scratch/qa_s27_name5_field4.ggs` | `D61ED24E` | 27237659103 |
| `build/scratch/qa_s27_session_end.ggs` | `D61ED24E` | 44296742511 |
| `build/scratch/qa_s27_slot1_spacing.ggs` | `D61ED24E` | 33944762670 |
| `build/scratch/qa_s27_strange_break.ggs` | `D61ED24E` | 65888496783 |
| `build/scratch/qa_s27_v3_dmg.ggs` | `D61ED24E` | 738802155 |
| `build/scratch/qa_s27_v3_dmg_live.ggs` | `D61ED24E` | 23923776252 |
| `build/scratch/qa_s28_jp_box_geom.ggs` | `1B764E84` | 109201243515 |
| `build/scratch/qa_s28_jp_elder_cutscene.ggs` | `1B764E84` | 112596977238 |
| `build/scratch/qa_s28_jp_field_menu.ggs` | `1B764E84` | 46834837158 |
| `build/scratch/qa_s28_jp_ring_box.ggs` | `1B764E84` | 47896026372 |
| `build/scratch/qa_s28_l1_strip_reproduced.ggs` | `D61ED24E` | 35863949955 |
| `build/scratch/qa_s28_menu_jp_live.ggs` | `D61ED24E` | 149180003715 |
| `build/scratch/qa_s28_pre_hp_test.ggs` | `D61ED24E` | 146756069475 |
| `build/scratch/qa_s28_ring_box_en.ggs` | `D61ED24E` | 165311803035 |
| `build/scratch/qa_s28_scene_now.ggs` | `D61ED24E` | 37159921911 |
| `build/scratch/qa_s28_strip_onscreen.ggs` | `D61ED24E` | 36765745392 |
| `build/scratch/qa_strip_frame.ggs` | `60D8B143` | 49193075319 |
| `build/scratch/qa_t1_fix_battle_cmd.ggs` | `60D8B143` | 54763959717 |
| `build/scratch/qa_t1_fix_battle_msg.ggs` | `60D8B143` | 54904685757 |
| `build/scratch/qa_t1_live_battle.ggs` | `60D8B143` | 46695906117 |
| `build/scratch/s40_jp_transition_nextscene.ggs` | `1B764E84` | 113468976099 |
| `build/scratch/s40_strip_onscreen.ggs` | `BC4F2DCA` | 23952945891 |
| `build/scratch/s44_menu6.ggs` | `BC4F2DCA` | 4988943981 |
| `build/scratch/s56_battle/jp_battle_open.ggs` | `1B764E84` | 143364643713 |
| `build/scratch/s56_sub/boot_900.ggs` | `0EDA55BF` | 323085951 |
| `build/scratch/s56_sub/cold_boot_900.ggs` | `902C998B` | 872707305 |
| `build/scratch/s56_sub/full_after.ggs` | `0EDA55BF` | 895332443481 |
| `build/scratch/s56_sub/op_box_open.ggs` | `0EDA55BF` | 904529177370 |
| `build/scratch/s56_sub/op_box_text.ggs` | `0EDA55BF` | 904661646543 |
| `build/scratch/s56_sub/op_box_writer_hit.ggs` | `0EDA55BF` | 904483989945 |
| `build/scratch/s56_sub/opening_line0.ggs` | `0EDA55BF` | 893987648190 |
| `build/scratch/s56_sub/opening_line1.ggs` | `0EDA55BF` | 894707074170 |
| `build/scratch/s56_sub/opening_line2.ggs` | `0EDA55BF` | 894974884455 |
| `build/scratch/s56_sub/subtest_closed.ggs` | `0EDA55BF` | 894900213501 |
| `build/shots/chk_cursor.ggs` | `2F145734` | 2538803085 |
| `build/shots/chk_d.ggs` | `2F145734` | 3590658435 |
| `build/shots/chk_e.ggs` | `2F145734` | 3639481773 |
| `build/shots/chk_f.ggs` | `2F145734` | 3639481773 |
| `build/shots/chk_g.ggs` | `2F145734` | 3639481773 |
| `build/shots/chk_h.ggs` | `2F145734` | 3750770226 |
| `build/shots/chk_i.ggs` | `2F145734` | 3857750727 |
| `build/shots/chk_sc_a.ggs` | `2F145734` | 825678945 |
| `build/shots/chk_sc_b.ggs` | `2F145734` | 836448816 |
| `build/shots/chk_sc_c.ggs` | `2F145734` | 980046795 |
| `build/shots/cur_nameentry.ggs` | `2F145734` | 10309608855 |
| `build/shots/en_boot_hold60.ggs` | `2F145734` | 1080565407 |
| `build/shots/en_clean_right.ggs` | `2F145734` | 1107849033 |
| `build/shots/en_clean_run.ggs` | `2F145734` | 1313194170 |
| `build/shots/en_idle200.ggs` | `2F145734` | 1792452495 |
| `build/shots/en_right_title.ggs` | `2F145734` | 869476353 |
| `build/shots/en_sc1.ggs` | `2F145734` | 784035540 |
| `build/shots/en_sc2.ggs` | `2F145734` | 830704875 |
| `build/shots/en_sc_right.ggs` | `2F145734` | 1008048420 |
| `build/shots/en_tape.ggs` | `2F145734` | 534175020 |
| `build/shots/final_scene.ggs` | `2F145734` | 14287273461 |
| `build/shots/final_step1.ggs` | `2F145734` | 14473232883 |
| `build/shots/final_step2.ggs` | `2F145734` | 14754684966 |
| `build/shots/jp_after_6f.ggs` | `1B764E84` | 2461619178 |
| `build/shots/jp_after_run.ggs` | `1B764E84` | 1355555583 |
| `build/shots/jp_after_run2.ggs` | `1B764E84` | 2068160655 |
| `build/shots/jp_before_run2.ggs` | `1B764E84` | 1919177730 |
| `build/shots/jp_boot_I.ggs` | `1B764E84` | 1562336700 |
| `build/shots/jp_boot_hold60.ggs` | `1B764E84` | 1662855297 |
| `build/shots/jp_boot_run.ggs` | `1B764E84` | 1458946146 |
| `build/shots/jp_cook_pre.ggs` | `1B764E84` | 1133892510 |
| `build/shots/jp_idle200.ggs` | `1B764E84` | 1427354586 |
| `build/shots/jp_lbl_ref.ggs` | `1B764E84` | 2945903415 |
| `build/shots/jp_macro_I.ggs` | `1B764E84` | 3064371765 |
| `build/shots/jp_macro_right.ggs` | `1B764E84` | 3263614011 |
| `build/shots/jp_macro_run.ggs` | `1B764E84` | 2870873460 |
| `build/shots/jp_right_alone.ggs` | `1B764E84` | 1466126043 |
| `build/shots/jp_title.ggs` | `1B764E84` | 1191853845 |
| `build/shots/junk_live.ggs` | `2F145734` | 20321620425 |
| `build/shots/lbl_test.ggs` | `C600FD63` | 466683945 |
| `build/shots/lbl_test2.ggs` | `C600FD63` | 825678966 |
| `build/shots/lbl_test3.ggs` | `C600FD63` | 1076975463 |
| `build/shots/lbl_test4.ggs` | `C600FD63` | 1220573466 |
| `build/shots/live_down.ggs` | `2F145734` | 2263453938 |
| `build/shots/live_hold.ggs` | `2F145734` | 1367402415 |
| `build/shots/live_now.ggs` | `2F145734` | 929787507 |
| `build/shots/live_now2.ggs` | `2F145734` | 940557345 |
| `build/shots/live_now3.ggs` | `2F145734` | 962097060 |
| `build/shots/menu_closed.ggs` | `2F145734` | 38809862925 |
| `build/shots/menu_en.ggs` | `2F145734` | 18232987533 |
| `build/shots/menu_open.ggs` | `2F145734` | 34781939031 |
| `build/shots/menu_verified.ggs` | `2F145734` | 14914078746 |
| `build/shots/name_after_press.ggs` | `2F145734` | 2911439913 |
| `build/shots/narration_en.ggs` | `2F145734` | 14967928014 |
| `build/shots/new_boot_6s.ggs` | `2F145734` | 3223406556 |
| `build/shots/new_boot_after.ggs` | `2F145734` | 3223406556 |
| `build/shots/new_cutscene.ggs` | `2F145734` | 3637686789 |
| `build/shots/new_sc_before.ggs` | `2F145734` | 1793888475 |
| `build/shots/now.ggs` | `2F145734` | 17133744822 |
| `build/shots/pair1.ggs` | `2F145734` | 27217914375 |
| `build/shots/render_live.ggs` | `2F145734` | 3805696458 |
| `build/shots/s1.ggs` | `2F145734` | 20885601573 |
| `build/shots/title_en.ggs` | `2F145734` | 2987546853 |
| `build/shots/title_en_A.ggs` | `C1630FD7` | 16025886243 |
| `build/shots/title_en_B.ggs` | `C1630FD7` | 16039887051 |
| `build/states_captured/11cf028d_name_entry.ggs` | `5D212554` | 2215707600 |
| `build/states_captured/chest_field_01.ggs` | `5D212554` | 43889283186 |
| `build/states_captured/en_elder_00_pre.ggs` | `5D212554` | 30410456913 |
| `build/states_captured/en_elder_01_box1.ggs` | `5D212554` | 30798889485 |
| `build/states_captured/en_elder_02_box3_junk.ggs` | `5D212554` | 31521546432 |
| `build/states_captured/en_elder_field_02994.ggs` | `5D212554` | 38880584925 |
| `build/states_captured/en_elder_fixed_test.ggs` | `5D212554` | 30410456913 |
| `build/states_captured/en_elder_marker_test.ggs` | `5D212554` | 38880584925 |
| `build/states_captured/fix_hotpatch_bp75DF.ggs` | `5D212554` | 49311195258 |
| `build/states_captured/jp_chest_1kana.ggs` | `1B764E84` | 48287689920 |
| `build/states_captured/name_entry_01.ggs` | `5D212554` | 3458189280 |
| `build/states_captured/name_entry_s8.ggs` | `B022B39F` | 5535005349 |
| `build/states_captured/name_pump_bp_01.ggs` | `5D212554` | 7646949288 |
| `build/states_captured/npc_elder_namecall_01.ggs` | `5D212554` | 99408950058 |
| `build/states_captured/our_bb_namecall_01.ggs` | `5D212554` | 46750114332 |
| `build/states_captured/play_20261129_mode_panel.ggs` | `37C42EA2` | 48847004130 |
| `build/states_captured/ram_scan_20261129.ggs` | `5D212554` | 35224938858 |
| `build/states_captured/romaji_label_proof.ggs` | `5D212554` | 2692811955 |
| `build/states_captured/romaji_probe2_01.ggs` | `5D212554` | 39802125090 |
| `build/states_captured/s16_fieldmenu_pitch.ggs` | `37C42EA2` | 29690312925 |
| `build/states_captured/s22_jp_cutscene_band.ggs` | `1B764E84` | 34553259234 |
| `build/states_captured/s8_chest_box.ggs` | `365CA479` | 58170473112 |
| `build/states_captured/s8_chest_pre.ggs` | `365CA479` | 55834482795 |
| `build/states_captured/seam_probe.ggs` | `5D212554` | 30748271202 |
| `build/states_in/banner_wide_tokos.ggs` | `709F524D` | 4603383333 |
| `build/states_in/battle_attack_drawn_jp.ggs` | `1B764E84` | 161229670899 |
| `build/states_in/battle_attack_msg_jp.ggs` | `1B764E84` | 161224285977 |
| `build/states_in/battle_jp.ggs` | `1B764E84` | 144632614047 |
| `build/states_in/battle_jp2.ggs` | `1B764E84` | 144453475530 |
| `build/states_in/battle_jp3.ggs` | `1B764E84` | 144825753363 |
| `build/states_in/battle_pre_jp.ggs` | `1B764E84` | 143069549826 |
| `build/states_in/bug5_fixed_en_650.ggs` | `E1539CFA` | 41383857081 |
| `build/states_in/bug5_fixed_en_790.ggs` | `E1539CFA` | 41434116372 |
| `build/states_in/bug5_fixed_en_900.ggs` | `E1539CFA` | 41473605831 |
| `build/states_in/chest_blank_stuck.ggs` | `355DD846` | 66080200116 |
| `build/states_in/chest_jp_open.ggs` | `1B764E84` | 26572082355 |
| `build/states_in/chest_scripted_open_jp.ggs` | `1B764E84` | 136987815525 |
| `build/states_in/chest_scripted_post_jp.ggs` | `1B764E84` | 136675848870 |
| `build/states_in/chest_scripted_pre_jp.ggs` | `1B764E84` | 136548405630 |
| `build/states_in/cutscene1_jp.ggs` | `1B764E84` | 8670437685 |
| `build/states_in/door_open_jp.ggs` | `1B764E84` | 134974930560 |
| `build/states_in/door_pre_jp.ggs` | `1B764E84` | 131551554243 |
| `build/states_in/elder_cutscene_jp.ggs` | `1B764E84` | 284031090537 |
| `build/states_in/elder_gift_moss_jp.ggs` | `1B764E84` | 309853241898 |
| `build/states_in/en_box_cursor_chest.ggs` | `709F524D` | 32177789295 |
| `build/states_in/en_box_first.ggs` | `709F524D` | 22451178774 |
| `build/states_in/en_canvas_hit.ggs` | `E1539CFA` | 41366276133 |
| `build/states_in/en_ptr_hit2.ggs` | `E1539CFA` | 41294473725 |
| `build/states_in/jp_box_first.ggs` | `1B764E84` | 28527169125 |
| `build/states_in/jp_canvas_hit.ggs` | `1B764E84` | 143356042080 |
| `build/states_in/jp_canvas_hit2.ggs` | `1B764E84` | 143417790147 |
| `build/states_in/jp_nameentry_pre.ggs` | `1B764E84` | 855475548 |
| `build/states_in/lbl_record2_draw.ggs` | `5D5324E6` | 1136337969 |
| `build/states_in/lbl_screen_done.ggs` | `5D5324E6` | 1136778612 |
| `build/states_in/lbl_startcont_en.ggs` | `2FFD5509` | 1485870768 |
| `build/states_in/new_glyph_jp.ggs` | `1B764E84` | 140409396873 |
| `build/states_in/npc1_jp.ggs` | `1B764E84` | 36345721230 |
| `build/states_in/npc_elder_hint_jp.ggs` | `1B764E84` | 280387291293 |
| `build/states_in/npc_nenpa_chest_hint_jp.ggs` | `1B764E84` | 276790520382 |
| `build/states_in/post_cutscene_elder_jp.ggs` | `1B764E84` | 291621321828 |
| `build/states_in/s34_battle_draw.ggs` | `709F524D` | 27846784620 |
| `build/states_in/s34_chest_egg.ggs` | `709F524D` | 21571282026 |
| `build/states_in/s34_hiraku_pre_save.ggs` | `096C8676` | 28521425217 |
| `build/states_in/s34_hiraku_preconfirm.ggs` | `096C8676` | 6129471096 |
| `build/states_in/s34_item_name.ggs` | `709F524D` | 28652817375 |
| `build/states_in/s34_nameentry_mid.ggs` | `096C8676` | 946301280 |
| `build/states_in/s37_cold_hit_A25E.ggs` | `096C8676` | 2557854768 |
| `build/states_in/s37_nameentry_hit_pre.ggs` | `096C8676` | 1096386123 |
| `build/states_in/s37_nameentry_pre.ggs` | `096C8676` | 966763983 |
| `build/states_in/s37_stress_A.ggs` | `096C8676` | 28521425217 |
| `build/states_in/s37_stress_AAAAAA.ggs` | `096C8676` | 28521425217 |
| `build/states_in/s37_stress_WWWWWW.ggs` | `096C8676` | 28521425217 |
| `build/states_in/s37_stress_empty.ggs` | `096C8676` | 28521425217 |
| `build/states_in/s37_title_start_hover.ggs` | `096C8676` | 2169756237 |
| `build/states_in/s39_nameentry_fade_pre.ggs` | `BC4F2DCA` | 2561778786 |
| `build/states_in/s45_fc_name_hit.ggs` | `BC4F2DCA` | 661005006909 |
| `build/states_in/s45_panel_after_retarget.ggs` | `0D242612` | 25117793610 |
| `build/states_in/s45_panel_name_hit.ggs` | `58284FFC` | 35436475329 |
| `build/states_in/s45_saveslot.ggs` | `BC4F2DCA` | 662962518855 |
| `build/states_in/s46_audio_thrash_en.ggs` | `F960BB15` | 33792548811 |
| `build/states_in/s46_panel_blank.ggs` | `F960BB15` | 15390465114 |
| `build/states_in/s46_panel_ok.ggs` | `F960BB15` | 541697238825 |
| `build/states_in/user_item_menu.ggs` | `F960BB15` | 44613376092 |
| `build/states_in/sell_menu_jp.ggs` | `1B764E84` | 75830504313 |
| `build/states_in/shop_curse_jp.ggs` | `1B764E84` | 271812695718 |
| `build/states_in/sysmsg_received_moss_jp.ggs` | `1B764E84` | 339640852023 |
| `build/states_in/town_giil_dialog_jp.ggs` | `1B764E84` | 275150272236 |
| `build/states_out/en_junk_probe.ggs` | `355DD846` | 61120684191 |
| `build/states_out/en_name_msg.ggs` | `355DD846` | 69202738605 |
| `build/states_out/en_sellmenu_fb3b8c88.ggs` | `355DD846` | 58775728848 |
| `build/states_out/pre_s14_banked.ggs` | `355DD846` | 91438529928 |
| `build/tr/s59_cast/c1.ggs` | `FAE2E43D` | 161242594710 |
| `build/tr/s59_cast/c2.ggs` | `FAE2E43D` | 161264134395 |
| `build/tr/s59_cast/c3.ggs` | `FAE2E43D` | 161286033108 |
| `build/tr/s59_cast/cast_graft.ggs` | `FAE2E43D` | 161224285977 |
| `build/tr/s59_cast/hit7444.ggs` | `FAE2E43D` | 161230098513 |
| `build/tr/s59_encounter/adv_hit.ggs` | `CA2D822D` | 161244095649 |
| `build/tr/s59_encounter/e00.ggs` | `CA2D822D` | 161254441542 |
| `build/tr/s59_encounter/e01.ggs` | `CA2D822D` | 161319060630 |
| `build/tr/s59_encounter/e02.ggs` | `CA2D822D` | 161383679748 |
| `build/tr/s59_encounter/e03.ggs` | `CA2D822D` | 161448298851 |
| `build/tr/s59_encounter/e04.ggs` | `CA2D822D` | 161512917930 |
| `build/tr/s59_encounter/e05.ggs` | `CA2D822D` | 161577537045 |
| `build/tr/s59_encounter/e06.ggs` | `CA2D822D` | 161642156151 |
| `build/tr/s59_encounter/e07.ggs` | `CA2D822D` | 161706775248 |
| `build/tr/s59_encounter/e08.ggs` | `CA2D822D` | 161771394348 |
| `build/tr/s59_encounter/e09.ggs` | `CA2D822D` | 161836013430 |
| `build/tr/s59_encounter/e10.ggs` | `CA2D822D` | 161900632530 |
| `build/tr/s59_encounter/e11.ggs` | `CA2D822D` | 161965251645 |
| `build/tr/s59_encounter/e12.ggs` | `CA2D822D` | 162029870751 |
| `build/tr/s59_encounter/field5.ggs` | `CA2D822D` | 161224285977 |
| `build/tr/s59_encounter/ptr_w1.ggs` | `CA2D822D` | 161236220088 |
| `build/tr/s59_encounter/pump_hit.ggs` | `CA2D822D` | 161244040332 |
| `build/tr/s59_items/state1_graft.ggs` | `5CCD34A2` | 161224285977 |
| `build/tr/s59_items/state_graft.ggs` | `5CCD34A2` | 161224285977 |
| `build/tr/s59_longnames/f2_b.ggs` | `CA2D822D` | 161516866875 |
| `build/tr/s59_longnames/jp_battle_mag_A.ggs` | `1B764E84` | 161254800540 |
| `build/tr/s59_longnames/jp_battle_mag_B.ggs` | `1B764E84` | 161254800540 |
| `build/tr/s59_longnames/jp_bm_pre.ggs` | `1B764E84` | 161211003135 |
| `build/tr/s59_longnames/probe_field_up5.ggs` | `CA2D822D` | 161573947101 |
| `build/tr/s59_longnames/probe_field_up6.ggs` | `CA2D822D` | 161610564585 |
| `build/tr/s59_longnames/probe_field_up6b.ggs` | `CA2D822D` | 161654002965 |
| `build/tr/s59_longnames/probe_field_up6c.ggs` | `CA2D822D` | 161696364393 |
| `build/tr/s59_longnames/probe_st_cursor.ggs` | `CA2D822D` | 161272391280 |
| `build/tr/s59_longnames/probe_stats_A.ggs` | `CA2D822D` | 161328394500 |
| `build/tr/s59_longnames/probe_stats_B.ggs` | `CA2D822D` | 161328394500 |
| `build/tr/s59_longnames/probe_stats_up5c.ggs` | `CA2D822D` | 161393731608 |
| `build/tr/s59_longnames/st_closed.ggs` | `CA2D822D` | 161239004760 |
| `build/tr/s59_longnames/state3_graft.ggs` | `CA2D822D` | 161224285977 |
| `build/tr/s59_longnames/state4_graft.ggs` | `CA2D822D` | 161224285977 |
| `build/tr/s59_longnames/state5_graft.ggs` | `CA2D822D` | 161224285977 |
| `build/tr/s59_longnames/state8_graft.ggs` | `CA2D822D` | 161224285977 |
| `build/tr/s59_lv3/a047_cap6.ggs` | `9FAD68FD` | 161415989295 |
| `build/tr/s59_lv3/a047_learned.ggs` | `9FAD68FD` | 161415989295 |
| `build/tr/s59_lv3/a047_newcode.ggs` | `9FAD68FD` | 161415989295 |
| `build/tr/s59_lv3/a047_spells.ggs` | `9FAD68FD` | 161415989295 |
| `build/tr/s59_lv3/state3_graft.ggs` | `A41628D2` | 161224285977 |
| `build/tr/s59_lv3/state4_graft.ggs` | `9FAD68FD` | 161224285977 |
| `build/tr/s59_lv3/state5_graft.ggs` | `9FAD68FD` | 161224285977 |
| `build/tr/s59_lv3/state8_graft.ggs` | `9FAD68FD` | 161224285977 |
| `build/tr/s59_nameentry/fix_test_ok_accepts.ggs` | `CA2D822D` | 2932261623 |
| `build/tr/s59_nameentry/fix_test_sp_blank.ggs` | `CA2D822D` | 2514032430 |
| `build/tr/s59_nameentry/jp_space_susumu.ggs` | `1B764E84` | 1402942905 |
| `build/tr/s59_nameentry/ne_grid.ggs` | `CA2D822D` | 2351766708 |
| `build/tr/s59_nameentry/t10_after_END.ggs` | `CA2D822D` | 2884156293 |
| `build/tr/s59_nameentry/t1_A.ggs` | `CA2D822D` | 2366485485 |
| `build/tr/s59_nameentry/t2_onSp.ggs` | `CA2D822D` | 2446900365 |
| `build/tr/s59_nameentry/t3_Sp.ggs` | `CA2D822D` | 2458029225 |
| `build/tr/s59_nameentry/t4_onBlank.ggs` | `CA2D822D` | 2515468428 |
| `build/tr/s59_nameentry/t5_blank.ggs` | `CA2D822D` | 2526597267 |
| `build/tr/s59_nameentry/t6_onOK.ggs` | `CA2D822D` | 2589780375 |
| `build/tr/s59_nameentry/t7_OK.ggs` | `CA2D822D` | 2600909238 |
| `build/tr/s59_nameentry/t8_OK2.ggs` | `CA2D822D` | 2612038086 |
| `build/tr/s59_nameentry/t9_END.ggs` | `CA2D822D` | 2668759281 |
| `build/tr/s60_items/jp_itemlist.ggs` | `1B764E84` | 161235414795 |
| `build/tr/s60_items/user_page1.ggs` | `FAE2E43D` | 161224285977 |
| `build/tr/s60_items/user_page1_glyph61.ggs` | `FAE2E43D` | 161224285977 |
| `build/tr/s60_items/user_page2.ggs` | `FAE2E43D` | 161224285977 |
| `build/tr/s60_items/user_page2_glyph61.ggs` | `FAE2E43D` | 161224285977 |
| `build/tr/s60_items/state1_graft_new.ggs` | `FAE2E43D` | 161224285977 |
| `build/tr/s60_items/state_cmd.ggs` | `FAE2E43D` | 161270596323 |
| `build/tr/s60_items/state_graft_new.ggs` | `FAE2E43D` | 161224285977 |
| `build/tr/s61_desc/en_c0.ggs` | `FAE2E43D` | 161247620646 |
| `build/tr/s61_desc/en_c1.ggs` | `FAE2E43D` | 161258749470 |
| `build/tr/s61_desc/en_c2.ggs` | `FAE2E43D` | 161291059038 |
| `build/tr/s61_desc/en_c3.ggs` | `FAE2E43D` | 161334497415 |
| `build/tr/s61_desc/en_items.ggs` | `FAE2E43D` | 161246902656 |
| `build/tr/s61_desc/jp_c0.ggs` | `1B764E84` | 161225003943 |
| `build/tr/s61_desc/jp_c1.ggs` | `1B764E84` | 161236132785 |
| `build/tr/s61_desc/jp_c2.ggs` | `1B764E84` | 161268442335 |
| `build/tr/s61_desc/jp_c3.ggs` | `1B764E84` | 161311880748 |
| `build/tr/s61_desc/jp_items.ggs` | `1B764E84` | 161224285977 |
| `build/tr/s61_indent/f1.ggs` | `FAE2E43D` | 161375422857 |
| `build/tr/s61_indent/f2.ggs` | `FAE2E43D` | 161483480361 |
| `build/tr/s61_indent/f3.ggs` | `FAE2E43D` | 161591537856 |
| `build/tr/s61_indent/f4.ggs` | `FAE2E43D` | 161699595351 |
| `build/tr/s61_indent/f5.ggs` | `FAE2E43D` | 161807652840 |
| `build/tr/s61_indent/p10.ggs` | `FAE2E43D` | 162154083012 |
| `build/tr/s61_indent/p2.ggs` | `FAE2E43D` | 161461940655 |
| `build/tr/s61_indent/p3.ggs` | `FAE2E43D` | 161548458450 |
| `build/tr/s61_indent/p4.ggs` | `FAE2E43D` | 161634976245 |
| `build/tr/s61_indent/p5.ggs` | `FAE2E43D` | 161721494040 |
| `build/tr/s61_indent/p6.ggs` | `FAE2E43D` | 161808011838 |
| `build/tr/s61_indent/p7.ggs` | `FAE2E43D` | 161894529636 |
| `build/tr/s61_indent/p8.ggs` | `FAE2E43D` | 161981047410 |
| `build/tr/s61_indent/p9.ggs` | `FAE2E43D` | 162067565226 |
| `build/tr/s61_indent/state7.ggs` | `FAE2E43D` | 161224285977 |
| `build/tr/s61_indent/state7_fit.ggs` | `FAE2E43D` | 161224285977 |
| `build/tr/s61_indent/t060.ggs` | `FAE2E43D` | 161246184657 |
| `build/tr/s61_indent/t180.ggs` | `FAE2E43D` | 161289264060 |
| `build/tr/s61_indent/t420.ggs` | `FAE2E43D` | 161375422857 |
| `build/tr/s61_indent/w180.ggs` | `FAE2E43D` | 161375422845 |
| `build/tr/s61_indent/w400.ggs` | `FAE2E43D` | 161454401766 |
| `build/tr/s61_indent/w60.ggs` | `FAE2E43D` | 161332343463 |
| `build/tr/s61_indent/w800.ggs` | `FAE2E43D` | 161597999745 |
| `build/tr/s61_nameshift/page1_new_afterI.ggs` | `FAE2E43D` | 161231824866 |
| `build/tr/s61_nameshift/page1_old_afterI.ggs` | `FAE2E43D` | 161231824866 |
| `build/tr/s61_nameshift/page2_new_afterI.ggs` | `FAE2E43D` | 161231824866 |
| `build/tr/s61_nameshift/page2_old_afterI.ggs` | `FAE2E43D` | 161231824866 |
| `build/tr/s61_nameshift/user_page2_pal.ggs` | `FAE2E43D` | 161224285977 |
| `build/tr/s67_dewgrass/dewgrass.ggs` | `516B5639` | 161224285977 |
