# Engine facts — layout, disc, encoding, patch sites, panel, invariants, record kinds

## HARDENED — verified 2026-12-05, do not re-derive

Each item is tagged with how it is known: **[measured]** = observed on the running emulator or by parsing a
state; **[documented]** = stated in the vendored `build/vendor/oss-pce-cd-bios` repo (which measured the same
Geargrafx core); **[static]** = computed from the images themselves.

### 1. BIOS entry points we actually call — [documented] + [measured]
Source: `build/vendor/oss-pce-cd-bios/docs/api-inventory.md`.

| slot | entry | name | meaning |
|---|---|---|---|
| `$39` | `$E0AB` | `EX_SETRED` | set VDC VRAM **read** address |
| `$3A` | **`$E0AE`** | **`EX_SETWRT`** | set VDC VRAM **write** address (MAWR). Scope is **partial, measured**: 176 `JSR $E0AE` in the Track-2 body, **0 in the card image** — card code writes the VDC data ports directly (123 `STA $0002`/`STA $0003`). "Every VRAM destination goes through it" was false. |
| `$3B` | `$E0B1` | `EX_SETDMA` | VDC DMA source/destination/length |
| `$3C` | `$E0B4` | `EX_BINBCD` | binary → BCD |

Call convention, [measured]: **A = address low byte, X = address high byte** — callers load exactly this way,
e.g. `$779A: LDA $07 / LDX $08 / JSR $E0AE` (confirmed live: `A=0x00, X=0x7F` → `MAWR = 0x7F00`).

**Where BIOS facts come from — source order, do not improvise:**
1. **The System Card docs, i.e. the official Hu7 manuals** (`build/vendor/manuals/Hu7 CD System - BIOS
   Manual.pdf`, `... - Software Manual.pdf`). This is the authority.
2. The pinned card itself, `build/vendor/stocksys/syscard3.pce`, for anything the OCR mangles — verify by behaviour.
3. `build/vendor/oss-pce-cd-bios/` — a **reimplementation**, useful commentary, *not* authority.

From the BIOS Manual's function table (OCR of the `Memory Layout` list, so slot digits are the least reliable
part): `EX_SATCLR [$37]`, `EX_SPRPUT [$38]`, `EX_SETRCR [$39]`, `EX_SETRED [$3A]`, `EX_SETWRT [$3B]`,
`EX_SETDMA [$3C]`, `EX_CDLorCMD [$3D]`, `EX_BINBCD [$3D/$3E range — OCR ambiguous]`, `EX_BCDBIN [$3E]`,
`EX_RND [$3F]`.

**RESOLVED from the card itself (2026-12-05) — the table is executable and it settles the question.**
`build/vendor/stocksys/syscard3.pce` is **bank-shifted: the file starts with the fixed bank, so CPU `$E000` is
file offset `0x0000`** and slot N's entry is a 3-byte `JMP abs` at `$E000 + 3*N`. Slot `$3A` therefore *must*
live at `$E0AE` — the arithmetic alone fixes the label. Deriving it, and identifying each routine by the VDC
register it selects (`LDA #imm / STA $F7 / STA $0000`):

| slot | entry | target | VDC reg | = |
|---|---|---|---|---|
| `$39` | `$E0AB` | `$E42F` | `$01` MARR | `EX_SETRED` |
| `$3A` | `$E0AE` | `$E446` | `$00` MAWR | `EX_SETWRT` |
| `$3B` | `$E0B1` | `$E45D` | `$10` SOUR | `EX_SETDMA` |
| `$3C` | `$E0B4` | `$E621` | — | `EX_BINBCD` |

So the vendored reimplementation was **right** (`$39/$3A/$3B/$3C`) and the manual's OCR was **one slot high**
(`[$3BJ` where it should read `[$3A]`). The `$3A` body is `PHA / LDA #$00 / STA $F7 / STA $0000 / PLA /
STA $0002 / STX $0003 / …`, which is also the proof that **A = low byte, X = high byte** — read off the code,
not from convention.

Machine-checked: `build/bios_spec.py` (`--ratchet`, gate `bios_spec`) re-derives all four and fails on a wrong
card, a header-shifted image, or a doc/table drift. `--selftest` proves all three detections fire.

*Earlier versions of this line invented slots `$37/$3A/$3D/$40` and an entry `$E0A7` for EX_SETRED — neither
came from any source, both were wrong.* *An earlier version of this line said "Y = low byte"; Y is not
an operand — the live `X=0x7F, Y=0x00` sighting was `A=0x00, X=0x7F`.* (seen live: `X=0x7F, A=0x00` →
`MAWR = 0x7F00`). Do not hunt for a game-side MAWR writer; it is this BIOS call.

### 2. `tam` with IRQs enabled is a corruption window — [documented] + [measured]
Source: `build/vendor/oss-pce-cd-bios/docs/498-mpr1-tam-irq-measurement.md` and `647-decode-time-tam-refusal-irq-deferral.md` (same pinned core).

A pending IRQ is accepted **inside the TAM instruction itself**; the handler's own 3-byte stack push lands in
whatever bank the swap exposed (`$2104`, `$2103`, `$2102`). Stopping at the instruction boundary does not help —
the side effect has already happened. Their verdict: **UNSAFE**.

Our `0x01FB0` does `tma #$40 / sta $3540 / lda #$01 / tam #$40 … jsr $D94F … tam #$40` with no `SEI`, so it sits
in this class. Any patch that changes an MPR must either `SEI` around it, restore before every exit path, or not
swap at all. See `TASKS.md` row 41.

**What actually ships (verified in `build/t2_en_disc.bin`, 2026-12-05).** The hook that reaches the disc is
NOT the `$3540` one at `card_dte_rec.pce:0x01FB0` — that sequence occurs **zero** times in the disc. The shipped
hook stores `$792D`:

```
48        pha
43 40     tma #$40      ; save MPR6  [was 'MPR2' - see the corrected scope note]
8d 2d 79  sta $792D
a9 68     lda #$68
53 40     tam #$40      ; enter bank $68 — all of $CD00 runs with MPR6 = $68  [$C000-$DFFF]
68        pla
8d 17 cd  sta $CD17
4c 00 cd  jmp $CD00
```

No `SEI`. The disc holds **94** paired `tma #$40 … tam #$40` windows and **none** has an SEI within range; the
one above is ours. Gate: `tam_guard_shipped` (`--shipped build/t2_en_disc.bin`), baseline 1. This is the
artifact that matters — the earlier `tam_guard` charge was aimed at an image that never ships.

**Scope note (2026-12-05, CORRECTED 2026-12-08) — the register in this note was wrong, so the scope was
understated.** `TAM`'s operand is a one-hot mask of MPRs (bit *n* selects MPR*n*), so `tam #$40` selects
**MPR6 = `$C000-$DFFF`**, not MPR2 (`$4000-$5FFF`) as this note said in three places. Consequence: any
interrupt that lands between our `tam #$40` and its restore sees **our bank-$68 font, width table, DTE
decoder and dispatcher at `$C000-$DFFF`** instead of the scene's own bank — and the stock game swaps MPR6
the same way in **94** sites, so its handler is expected never to depend on that window. Our exposure is
therefore "an IRQ handler, NMI or VBlank routine that reads `$C000-$DFFF` inside the window", which is
wider than the note claimed but still needs a measurement: see `tr/audio_bug_briefing_s46.md` §6.
`SEI` is present in only two of our routines (`romaji_labels_v2`'s painter and the BaseRAM **glyph** stub,
whose own comment says "long routine, IRQ would run the page-6 handler out of $68"); the shift / advance /
advance2 / decoder stubs and the bank-$68 dispatcher run with interrupts **enabled**. Each stub slot is
32 B with 28 B used, so `php/sei` … `plp` (3 B) would fit if the measurement says it is needed.

### 3. Subsystem map — [static] (port-store clustering)
Method: scan for `STA abs` (`8D lo hi`) whose target is a hardware port, and cluster addresses within 256 B.
Command shape: see `build/tr/l1_strip_repro_s28.md` §instrument-that-converges.

Card-RAM image (`build/card_dte_rec.pce`, 256 KB):

| subsystem | where |
|---|---|
| PSG / music driver | `0x004CB2..0x004CFA` and `0x0056B4..0x0056FC` (**two 73-byte blocks**), plus `0x00405B..0x004072` |
| VDC / renderer | `0x02E060..0x02E3E6` (903 B), `0x00925F..0x00958E` (816 B), `0x02EC5D..0x02EE89` (557 B), `0x000288..0x000496` (527 B) — **at least four separate regions** |
| CD / SCSI layer | `0x0008F7..0x00097E`, `0x001795..0x0017F8` |
| timer / IRQ setup | `0x009450`, `0x008FC4`, `0x0006B9` |
| ADPCM | **present in card RAM**: 10 stores to `$1808-$180B` inside one coherent driver at `0x133E-0x1800`, adjacent to the CD block — not scattered singletons. (An earlier line here said "no ADPCM code in card RAM"; that scan was wrong.) |
| ADPCM RAM | **holds the item NAME TABLE** (measured s61: the maintainer's Beetle state6 has "VigorMoss" in `ADPCM.RAM` at `+0xFBE4`; the item-description `@[10]` slot is filled from it). ggs offset = VRAM + `0x22145` (`beetle_to_ggs.ADPCM_FROM_VRAM`, anchored by `gg_scenarios/s61_desc/adpcm_anchor.json`). A graft that leaves ADPCM RAM to its template draws the template's names. |

Still unmapped: **the cutscene player**. The tool for that is the emulator's function profiler
(`set_profiler`/`get_profiler_data`) — never used yet.

### 4. RETRACTED: "the line pool is 27 bytes and 2,374 lines overflow it" — [measured, self-refuted]
This claim was wrong in its unit *and* in its number. It was withdrawn on 2026-12-05 after an independent audit;
do not revive it.

- **Unit error.** The VRAM slot is **27 tiles = 432 words = 864 bytes**, not 27 bytes. (27 x 32 B; a tile is
  8x8 4bpp, 32 bytes — see the Snatcher `TECHNICAL.md` 2.1 entry above.) The only "27-byte" structure is a
  *proposed* WRAM pool at `0x074E` that no one has shown the code touching, and its own proposer marks it `[U]`.
- **Number error.** The 2,374 came from counting **source characters including `@[NN]` markup**. Strip the
  markup and it is **1,051**; `box_budget.cells()` already strips markup and gates 27 cells / 192 px (188 px since s56 WRAP-EDGE-1), and every
  one of those lines passes. Nothing was overflowing.
- **The real invariant holds by construction.** Measured on the shipped encoded stream (`build/tr/dte_out_rec.tsv`,
  32,557 line segments split on both terminators `0x0D` and `0x1E`): **max = 26 bytes, 0 lines over**. Something
  upstream already enforces 26 bytes and is doing it correctly. (Splitting on `0x0D` alone appears to show 112
  lines over 27 — that is an artifact: it merges lines across page breaks. Do not repeat that mistake.)
- **Consequence for the strip:** slot overflow cannot explain the L1 strip, because there is no overflow. See 3.

Gate kept, re-scoped to the number that is real: `build/enc_line_gate.py` (`enc_line`, budget 26, baseline 0),
with a selftest that plants a 27-byte line and requires the page-break split to be respected.

### 5. Address-space correction — [measured]
`$7xxx` is **CDRAM** (MPR3 = `$81`), not card ROM. A card-image file offset does not map there; disassemble
those addresses from the live machine (`get_disassembly bank=81`) or from the Track-2 body via the loader map.
A subagent's "correction" of `$774B` to `A0 04 B9 70 77` was read from the wrong space — the live bytes are
`A0 04 B1 77 AA BD 70 77` (`LDY #$04 / LDA ($77),Y / TAX / LDA $7770,X`).

### 6. There is no x86 in this machine — the `0x08539E` region is data — [documented] + [measured]
The PC Engine has exactly one CPU (HuC6280, 7.16 MHz); the CD add-on adds a drive, ADPCM, 64 KB CD-RAM and the
System Card BIOS, and SuperGrafx adds a **second VDC**, not a second processor. There is no x86-compatible
hardware, so no x86 can execute. Verified reassembly of another PCE-CD title (vendored
`build/vendor/_ref/snatcher/REASSEMBLY.md`: "a verified, source-level reassembly ... for the PC Engine CD
(HuC6280 CPU)", byte-identical against the Redump rip) is proof by existence that these discs are 6280 code
plus asset blobs.

Why the bytes fooled us: x86-16 decodes almost anything (**640/640** body windows at >=0.85 coverage) and the
`9A seg:off` far-call idiom appears **199,537** times, **~330 per 32 KB everywhere** — a background rate, not a
program. The convincing-looking window sits immediately after the boot-credit text (`PRODUCER`,
`CD-ROM SIMULATOR`, `12x12 KANJI FONT`), i.e. inside that screen's font/bitmap assets, and planar
bit-interleaved tiles (see 1 above) are ideal generators of x86-shaped byte runs.

**Do not re-litigate this as "Hudson left DOS code on the disc".** The x86 belongs to their PC-98 toolchain,
not to the shipped product.

### 7. Withdrawn claims — do NOT resurrect
- "`$7B`/`$7C` are a VRAM destination pointer pair" — **false**: they are layout counters (`INC` + `CMP` against `$7770,X` and descriptor field 5).
- "The L1-strip is a lost page byte / VRAM wrap / BYR scroll bug" — **false**: proved in s41 (`build/notes/archive/l1_strip_root_cause_s41.md`) to be corpus row `0XD06111` written over the elder scene's BG tile map (`ud 0xB57220`, `0x780` B). Gated by `map_claim` + `claim_target`.
- "Track 2 has ZERO unused sectors" — **false**: disproven in s67/s68 (`build/tr/rewrite/free_bank_sweep.md`); `scan_free.py` used `DATA_OFF=24` instead of `16`. Pristine Track 2 has 5,177 all-zero sectors including LBA `22,967–25,308`, where LBA `25200` now stores our relocated text banks (`$6A–$7F`).
- "3,959 / 20,575 of the 275,751 UNOWNED regions are code" — artifact of a loose x86 test (`build/tr/region_class_s28.md`); measured split is 76.2 % data / 23.7 % text-shaped / 134 tiny.

*(RAM ownership rules for bank `$68` `$C670`/`$C671` live in `build/notes/rules.md` §"RAM we may use for our own bytes" and `build/notes/bank_layouts.md`.)*

## Layout

- `Games/` — track dumps + `Seiry-Densetsu-Monbit_TurboGrafx-CD_JA_Rev-4.zip` (126 MB). **That zip is
  the pristine backup — never delete or overwrite it.** `.bin`s may be read; write new images to
  `build/`. Savestates and `Games/` may be scanned freely — standing permission, do not re-ask.
- `build/` — tools, corpora, notes. `build/TOOLS.md` (`python build/tools.py`) and `build/FILEMAP.md` index
  the live tools. `build/shots/` = screenshots, converted states, gate evidence. `build/archive/` = archived
  session docs, superseded docs, and dead one-off tools (`archive/tools/`).
- `build/states_in/` — **the clean captures to test with** (dialogue boxes, menus, shop/inn scenes; the
  user maintains these). They are RetroArch `#RZIP` blobs *or* `.state.raw` at the RetroArch size
  (418,976 B); the harness core wants 418,951 and **`--state` hard-rejects anything else**, so always
  convert first:

  ```bash
  python build/use_state.py boxjustopened          # -> build/boxjustopened.raw (handles rzip + transplant)
  python build/use_state.py monbit_talk --disc build/t2_en_dte_rec.bin   # + the disc's message bodies
  ```

  `use_state.py` regenerates the gitignored `build/state_auto.raw` template itself. Do not hand-roll
  `rzip`/`transplant` unless you are debugging them.


## Disc facts (verified — do not re-probe)

- 5 tracks, 2352-byte sectors: T1 audio (blank lead-in), **T2 and T5 raw MODE1 data**, T3/T4 CD audio.
- **T2 data begins at sector 230** (byte 540,960), cue `INDEX 01 = 00:03:05`; 80-229 is a zero-filled
  pregap. Sector 230 opens with dev-toolchain SJIS strings (`82 B1 82 CC 83 76`), not game text.
- **Sector 230 (track LBA 0) is BOOT-VERIFIED — no writer may touch it.** Its strings are the Hudson
  copyright notice (「このプログラムの著作権は株式会社…」), which the UI-string walk happily booked as a
  18-row translatable table; translating it made the 2026-11-28 disc print `LOAD ERROR!` instead of
  booting, while every gate stayed green and `edcre` reported nothing to regenerate. Measured by
  **byte bisect**: flipping any byte of its first **1311** data bytes fails the boot, byte 1311+ is
  unchecked, and a spaces-only fill fails identically — so it is content-verified, not text. Track
  LBA 1 holds the IPL block, which `disc_only_install.py` owns. The ranges live in
  **`build/protected.py`** and are enforced by `ui_string_scan.py`, `tr_merge_all.py`, `reinsert.py`
  and `untranslated_scan.py`. Diagnostic that found it: sector-bisect two images (a booting control
  from `build/release/*.bps` and the suspect) and classify the screen by pixels, not by eye.
- **No ISO9660** — no `CD001` at data-sector 16; raw sector access, text uncompressed.
- **Track 2 all-zero blocks (corrected s67/s68, `build/tr/rewrite/free_bank_sweep.md`):** with MODE1
  user-data offset 16 (not `scan_free.py`'s wrong `24`), pristine Track 2 has **5,177 all-zero sectors**,
  including **LBA 6,176–8,543** and **LBA 22,967–25,308**. Our text relocation loader (s68/s80) packs
  banks `$6A–$7F` at **LBA 25200** with zero LBA shift.
- **The scene script is a linear disc→CDRAM copy:** `disc 0x22BFA4 → CDRAM 0xB756`, delta
  **`0x22084E`** (cross-checked on 14 messages). Messages are packed `0x1E <body> 0x00`; a nested
  `0x1E` inside a body is a page break, `0x1B` inside a body is a one-cell markup byte.
  **A slot's length is `index of the first 0x00 after the marker − (offset + 1)` — the image is the
  authority, never a TSV column** (`build/slot_audit.py` re-derives it). Corpus map, measured: 1,416
  rows / **92,096 B**, zero overlaps, 991 rows end with `0x1B`, and **450 rows carry a nested `0x1E`
  page break inside their own slot** — their English must cover the whole span or page 2 is padded
  away. Two rows must never share bytes: `reinsert.py` refuses overlapping slots.
- **Text tables live below `0xE10000`** — the highest clean cluster is `0xE04620`; everything above
  is compressed data that only *looks* like messages. Never reinsert into a row above that line.
- **A record is only writable in one of two shapes: body then `0x00` (a whole run), or body then
  `0D 1E` (one page of a longer message, separator untouched).** That is the writer's own test, so
  `slot_spec` must agree with it: a record with no `0x00` inside its sector is bounded by the image's
  first real `0x1E` (a box break not followed by `0x00` within 3 bytes), not rejected — 59 of the last
  63 untranslated units were first pages of runs whose terminator sits in the next sector. A merged
  multi-page run (one row for the whole message) is only valid while its span stays inside one
  sector's user area; otherwise it must be written page by page, or `slot_spec` narrows it back and
  the later pages are lost.
- **The game has its own LZSS codec** (measured s58b, `build/lzss.py`). It lives at bank `$80` `$5D09-$5DA0`;
  `$5D49` gets the next byte and `$5D25` returns the end pointer. The ring is 256 B at `$309E`, zero-filled, with the
  first write at `$EF`. Bits are MSB-first: flag 1 = 8-bit literal; flag 0 = 8-bit ABSOLUTE ring position + 4-bit
  (n−2). There is no end code, because the caller pulls a fixed count.
  **Enemy battle records** (79 B, name Shift-JIS at +`$41`) are compressed this way. There are 670 streams on Track 2
  (`tr/enemy_records.tsv`). The next item is read from the end pointer, so any re-encode must keep the exact
  compressed length (`build/enemy_names_patch.py`).
  The chain from disc to screen is `$5D49` → `$B77A` cook `$32D7` → `$A5BE` record `$D400+` → `$A635` cell `$9321` →
  `$92E3` slot `$354E`.
- **The DTE encoder drops `{1A}`** (`dte_compress.enc_body`). Moving `{1A}` in English changes no byte, so a missing
  space has to be a real space.


## Encoding — SOLVED — do not re-derive

**Hiragana = single bytes `0x21-0x72`**, gojūon order with voiced pairs adjacent and small kana
interleaved: `あぁいぃうぅえぇお(ぉ) かがきぎくぐけげこご さざしじすずせぜそぞ ただちぢっつづてでとど
なにぬねの はばぱひびぴふぶぷへべぺほぼぽ まみむめも ゃやゅゆょよ らりるれろ [6D] わ [6F][70] を ん`
(れ=6B, ん=72).

**Katakana = single bytes in TWO segments** split by the kanji-lead block: `0x74-0x80` `アァイィウゥエェオカガキ[ギ]`
(**KANA-DECODE-1, s57:** = hiragana + `0x53` exactly, with no small ォ - like hiragana, which has no ぉ. Until s57 the table
read `7D-80` as `ォカガキ`, one slot off, so every JP column decoded before then shows カ as ォ, ガ as カ, キ as ガ: ォリアランド
was カリアランド, ブラガール was ブラキール, ォノジ was カノジ. `dialogue_msg_rec.tsv` + `markerless_ledger.tsv` were re-decoded by
`tr/kana_redecode_s57.py`; the ~100 older work TSVs still carry the misread. The HUD banners use SJIS and were never affected.)
and `0xA0-0xE6` `ギクグケゲコゴサザシジスズセゼソゾタダチヂッツヅテデトドナニヌネノハバパヒビピフブプヘベペホボポマミム[?]メモャヤュユョヨラリルレロワヲ[?][?][?]ン`
(ッ=B5, ト=BA, メ=D4, イ=76). Unattributed slots: D3, E3, E4, E5 (+hiragana 6D/6F/70), never seen.

**Kanji = standard SJIS pairs, lead `0x81-0x9F` ONLY** (全=9153, 滅=96C5, 耳=8EA8, 長=92B7, 族=91B0).
`0xE0-0xE6` are katakana, never kanji leads.

**Box model (measured, do not re-derive):** the box draws **3 lines**, scrolls 2 per `A`; a nested `0x1E` **pauses the
message** (JP: 450 rows) and does **NOT reset the pen** — off a line start it draws the next page's words past the box
edge and prints as a blank cell (2026-12-06, `0x2332B7`), so `enc_body` writes `0D 1E` and `page_sep` gates it. It
reads as a page turn only because the JP fills the box first: its pages are 3 drawn lines (675 records; **558** of ours
are not). English needing two boxes MUST carry `{1E}`; `dte_fit` auto-pages at `PAGE_LINES` (5 = CAPACITY, JP = 3).

**Control:** `0x0D`=\n · `0x00`=**terminator** · `0x1E`=**message pause** (page break; no pen reset) ·
`0x1A`=inline tag · `0x1B`=markup (one blank cell, 3 px) · `0x1D`=ー · `0x1C`=？ · `0x20`=、
· `0x10-0x19`/`0x1F`=runtime variables (names/numbers; `＠·10·` = "＠[var 10]").

Anchors: `あ=21 い=23 う=25 え=27 お=29 か=2A が=2B し=36 た=3E ち=40 っ=42 て=45 ね=4C み=5E ゃ=62
だ=3F れ=6B ん=72` · `モ=D5 ン=E6 ビ=C5 ッ=B5 ト=BA メ=D4 マ=D0 ラ=DC ル=DE`.

**Decoder** (`build/decode.py`, `build/table.json`): per byte — SPECIAL (`0x0D,0x1A..0x20,0x00`) →
mapped char; `0x10-0x19`/`0x1F` → `·XX·`; `0x21-0x72` → hiragana; `0x74-0x80`/`0xA0-0xE6` → katakana;
`0x81-0x9F` + trail `0x40-0xFC` → SJIS kanji; else `·XX·`. Katakana is checked before any SJIS-lead
reading. `table.json`'s small-kana slots are mis-ordered (renderer order is `SJIS = code + 0x7F`,
i.e. `0x22`=ぃ not ぁ); irrelevant for the English pass.


## Our card-RAM patch: what it touches (decoded 2026-12-05)

`build/card_dte_rec.pce` vs `build/card_noop.pce` differ in **6 ranges, 321 bytes** (audit 2026-12-05).
Decoded memory touches: `$35B6/$35B7` (legacy card-only SAVE/MPR, never ships), `$C670` (shipped DTE
half-pair flag in bank `$68`), `$352E` (pump phase), `$DA00,X` (DTE table read), `$7B` (column counter),
MPR6 (`tam #$40`, see §HARDENED 2 above for the IRQ-window measurement and shipped `$792D` hook), and
`JSR $D94F / JSR $FF5A / JMP $775B`. No PSG/ADPCM/VDC writes. Full bank map: `build/notes/bank_layouts.md`.

## Patch sites (all located by byte pattern — never by arithmetic)

- **Dispatcher → ASCII (12 bytes)**, `build/discpatch.py` (historical `t2_en_code.bin` archived in `build/_prov/`):
  T2 `0x9A308` (1 B), `0x9A31C` (2 B), `0x9A81E` (2 B), `0x9A35C` (6 B), `0x9A2FA` (1 B).
  Full table + why each byte: `build/font_vwf_notes.md` §2. Note the **two** bias branches:
  `0x20-0x72` (`$74B9`) and `0x73-0x7F` (`$74AD`) both need `$00`, or `s t u v w x y z` draw as
  `@ A B C D E F G`.
- **VWF (8 game-side sites)**, `build/vwf_patch.py --stage vwf [--disc]`: `$789F`, `$78A7`, `$78AD`,
  `$78E5`, `$7915`, `$7747`, `$771C` (+ the dispatcher bytes). Table: `build/font_vwf_notes.md` §4.
  **`$771C` is MID-ROUTINE** (inside the `$76FE` draw-string loop): its stub must be `jsr advance2` +
  **NOP**, never `+ RTS` — an RTS there returns out of `$76FE` after ONE glyph and truncates every
  string-drawing screen (`$76FE` has four callers). Cost two sessions of wrong theories; see
  `build/title_labels_notes.md` §seventh session + §archaeology.
- **Column table `$6DE9` (30 B)**, `build/column_table.py`: cell indices (`x = k*12`, the stock 12x12
  font) → pixels, because our VWF pen `$7B` is pixels. Applied by `disc_only_assemble.sh` step 3b
  alongside `labels_patch.py`; without it every `$FB` record of a cooked stream draws at the first
  record's x (both menu labels on top of each other).
- **System Card**, `build/cardfont.py` → `build/card_vwf.pce`: FONT1 `$CDBF` (spleen 8x16, 1536 B),
  advance table `$D8E0`, fetch stub `$D940` (reached by a `jsr` trampoline over `$D84F`), helpers in
  always-mapped bank 0 at `$FF0A`; free regions `$D8DC-$DFFF` (1,824 B) and `$FF0A-$FFA9` (160 B).
  Copy it to `build/vendor/carddir/syscard3.pce` before any harness run that needs it.
- **EDC/ECC**: `build/vendor/edcre/edcre-v1.1.0-windows-x86_64-static/edcre.exe -k -s 230 <image>`.
  `-k` is mandatory (the 230-sector pregap breaks edcre's LBA model).

## Renderer / display facts -> `notes/renderer.md`

Moved there verbatim on 2026-12-05 so this file fits its read-in-one-sitting budget (`notes.py`, 400
lines); nothing was rewritten: **Message-box line writer** (`$40AA` slot copy, slot geometry, the
strip's two candidate causes) - **Panel text layout** (`$81 $40` = 12 px, the stacked JP shop list, the
YES/NO cursor pens) - **Palette facts** (32 blocks, `$3F` in 8-14, box text colour as an HP readout) -
**Address card** (the bank `$68` map).

## Encoding & slot invariants (merged from recovery_notes 2026-11-30)

- **A message slot never crosses a sector boundary.** Raw MODE1: 2352 B = 16 B header + **2048 B user data**
  + 288 B EDC/ECC; bytes at sector offset 2064+ are EDC/ECC, never text (`reinsert.slot_spec` clamps `0x00`
  searches to `sector*2352 + 2064`; `rec_work.py` validates every write unit).
- **A slot's length is a function of the ROW SET, not of the bytes.** Dropping a page widens its neighbour's
  span, so any row filter must re-derive survivors to a fixpoint.
- **Known-untranslatable residue:** 72 records / 2,971 B cut off by a sector boundary (tail is ECC).


## The four record kinds, and where each is gated

*(Since s83, all player-visible script units live in `build/tr/rewrite/final_en.tsv` — 4,243 units connected via
`build/final_en_draft.py --write` into the corpus draft + `reloc.tsv` and verified back off the disc by `script_gate.py`.)*

| kind | how it is found | written by | gate |
|---|---|---|---|
| `0x1E … 0x00` records | `strict_scan.py` → `build/dialogue_msg_rec.tsv` | `reinsert.py` (`dte_fit.py`) + `reloc_text.py` (banks `$6A+`) | `script_gate`, `untranslated`, `jp_census` |
| marker-less bodies (no `0x1E`) | `markerless_enumerate.py` → `build/tr/markerless_enum.tsv`; heads `tr/markerless_heads.tsv` | `markerless_expand.py --write` (guard `markerless_guard.py`) | `script_gate`, `jp_census`, `vm_operand` |
| `00`-terminated UI strings | `ui_string_scan.py` → `draft_ui_rec.tsv` | `ui_expand.py` (writes every copy) | `script_gate`; gate the **disc**, never the body |
| item/spell/enemy names + labels + banners + voice subs | per-bank tables, `labels_patch.py`, `item_names_patch.py`, `enemy_names_patch.py`, `ui_banner_patch.py`, `menu_labels_patch.py`, `romaji_name_patch.py` | disc-stage patchers (`disc_only_assemble.sh`) | per-feature built-disc gates + `script_gate` |

A record is only writable in one of two shapes — body then `0x00`, or body then `0D 1E` — and a
merged multi-page run is only valid while its span stays inside one sector's user area. Slot length
is always the IMAGE's (`index of the first 0x00 after the marker − offset − 1`), never a TSV column;
`slot_audit.py` re-derives it.


## Track-2 artifact chain (measured 2026-12-04 — `build/CHAIN.json`)

The build is a chain, not one pass from pristine. A build re-derives only the **last two** layers:

```
Games/…(Track 2).bin      pristine, read-only
 -> build/_prov/t2_en_code.bin  discpatch.py      (menu/code patches; historical intermediate)
 -> build/t2_vwf.bin        vwf_patch.py --disc   (font + VWF engine)
 -> build/t2_en_dte_rec.bin rec_assemble.sh       (corpus text, reinsert.py)
 -> build/t2_en_disc.bin    disc_only_install.py  (blob + IPL + reloc banks + edcre)
 -> disc-stage patchers (labels, items, enemies, banners, romaji, party names, …), then edcre again
```

- **`t2_vwf.bin` is a SOURCE artifact, not reproducible.** Re-deriving it from pristine through today's
  scripts differs in **30 bytes** (`0x99B0A-0x99B26`, `0x9A56F`). Back it up; never regenerate it
  casually — that silently changes shipped code. Hash pinned in `build/CHAIN.json`.
- `t2_en_code.bin` had gone **missing** from the tree unnoticed (nothing but `vwf_patch.py` reads it);
  re-derived, kept in `build/_prov/`. `chain_provenance.py check` now fails on a missing/drifted layer.
- `bank68.bin` vs `bank68_install.bin` drifting apart is what `t1_gate.py` exists to catch — same class.

## WRAM party record (measured live 2026-12-05 — `build/tr/hp_address_investigation.md`)

- **Base `$190C`** in WRAM bank `$F8`. `$190C-$1910` = the player name (ASCII, the save's name — a unique
  anchor: `name`+`$01` occurs once in 8 KB). `$1911` = LV. `$1912-$191B` = **five** u16 stat words.
  `$191C` = **max HP** (u8+pad), `$191E` = the HP cell a cheat can hold.
- **Reach it through the MPR, not by address aliasing.** With MPR = `FF F8 80 81 82 83 86 00` the record
  is CPU **`$391E`** (segment 1 = bank `$F8`); CPU `$191E` is bank `$FF`, a different bank. Physical bus
  address = `0x1F191E`, which is what a cheat code wants. `$391E/$591E/$791E` are plain cells (`00`),
  not mirrors — the 8 KB is the physical size, not an alias map.
- **The status panel does NOT read `$191C/$191E`.** With `$191E` held at 15 and then 7, the panel drew
  `HP 1 15`: it draws from the formatted buffer cluster (`$154E` slot buffer, `$1695` expanded copy,
  `$16B0` raw name buffer are the four `AAAAA` sites besides `$190C`). Max HP happened to match; the
  earlier "HP 8 matched `$191E`=8" was coincidence.
- `$1928..$1947` is a 32-byte array scanned by `$8CCF` (`LDA $3928,Y / CMP $3A / INY / CPY #$20`) — an
  item/flag test, and a cheap way to find inventory code.
- **BRAM slots** `MONBIT1`..`MONBIT4`, node-relative: `+0x00` u16 length, `+0x02` u16 checksum (negated 16-bit sum over `[node+4,node+len)`), `+0x04` the 12-byte id (`00 00`+`MONBIT1`+3 spaces), **name `+0x10`**, `$8F +0x15`, constant `19 11 99 +0x16` (not a checksum — identical in the JP save), pad, state `+0x1F`.
  **Name block since s84 (PARTY-NAMES-1), RAM `$36B0` = node `+0x10`:** hero `$36B0-$36B5`, `$36B6-$36B8` unused, dragon
  `$36B9-$36BE` (the stock slot `$36BA` minus one, so six letters end before the flags), no `$FF` anywhere; Marble is the constant
  "Marble" at card `$DFFA`. **`$36BF...` is the story-flag bit array.** Panel: `name4x7.asm` (`FC B0/B5/BA 36 nn`, count 6 = the member
  in `$387A`; tiles `$9C`/`$108`/`$168`, four each). Dialogue: `namecopy.asm`. Gate `party_names`. Saves from older discs with a
  named dragon: `build/repair_dragon_save.py`.
  The old note's `+0x0A` was measured from the id string, not the node.
