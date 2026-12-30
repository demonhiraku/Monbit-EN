# Renderer & display facts — the box writer, panel layout, palette, bank `$68` map

Split out of `notes/engine.md` on 2026-12-05 so that file fits its read-in-one-sitting budget
(`build/notes.py` caps `engine.md` at 400 lines). **The text is unchanged** — only its home moved.
Engine-level facts (layout, disc, encoding, patch sites, slot invariants, record kinds, the artifact
chain) stay in `engine.md`.

## Message-box line writer (measured live 2026-12-05, JP **and** EN — same code)

- The instruction that moves one line's glyph tiles is **`$40AA: TIA $2640,$0002,#$0020`**, reached by
  `$8103 → $841A → $72C4 → $7324 → $733F → $40AA`. `history.md:134` already records this family at
  `$782B`; both are copies of the same transfer.
- **It fires on an ordinary dialogue advance in the JP build too** (elder cutscene, 3 lines,
  `qa_s28_jp_elder_cutscene.ggs`). So the writer is not an EN-only path and the strip is *not* a
  regression we introduced in the copy routine — the difference has to be in the slot index or the
  content that reaches it.
- At the JP hit: `MAWR (R0) = 0x74E0`, `MARR (R1) = 0x7ED1`. `0x74E0` is the **first line slot's tile
  base** (`0x74E × 16`), and `0x7ED1` sits at the **end of slot 6** (`0x7D5..0x7EF`) — i.e. this call is
  the line-slot copy/scroll, and the slot it targets is decided by that address, not by the BAT.
destinations. Slot geometry in **VRAM words**: `0x74E / 0x769 / 0x784 / 0x79F / 0x7BA / 0x7D5`, stride
**`0x1B0` = 432 words = 27 tiles x 16 words**. One tile is **32 bytes** (8x8, 4bpp, bit-interleaved planar:
bytes 0-1 plane 0/1 row 0, bytes 16-17 plane 2/3 row 0) — corroborated by the vendored Snatcher reassembly
(`build/vendor/_ref/snatcher/TECHNICAL.md` 2.1). *Earlier wording here said "16-byte tile units" — wrong
unit; the arithmetic was right, the label was not.*
- **Slot 6 ends flush against the sprite table.** `DVSSR ($13) = 0x7F00`, so the SAT occupies
  `0x7F00..0x7FFF` and slot 6 (`0x7D50`, length `0x1B0`) ends at `0x7F00`.
- **L1 strip — SOLVED (s41, `build/notes/archive/l1_strip_root_cause_s41.md`):** neither VRAM wrap, nor lost page byte,
  nor BYR scroll. Corpus row `0XD06111` (`draft_markerless_rec.tsv`) misclassified the elder scene's BG tile map
  (`ud 0xB57220`, `0x780` B; palette byte `$71`) as kana and overwrote map row 1. Quarantined and gated by
  `map_claim` + `claim_target`.

## Panel text layout (measured live 2026-11-28 — do not re-derive)

- **`$81 $40` (ideographic space) is a FULL 12 px cell.** It is not an ASCII space. Mapping it onto
  `0x20` gave it 3 px, which collapsed every wide indent in a JP-layout string — measured on the shop
  list, whose price line is literally `"　　　　10G"` (four wide spaces = 48 px of indent). Every
  full-width code we map onto an ASCII glyph inherits that glyph's advance: check the advance, not
  just the shape. Fix lives in `build/helpers/disc_glyph.asm` (blank cell, `$353D = 12`).
- **The JP shop list is STACKED** — name on one line, price on the next, pushed to the right edge by
  those wide spaces (`cmp_t_shop.png`: name x195, price x275). Do not "fix" our list into a side-by-side
  layout; it already matches JP once the cell advance is right.
- **The shop panel's two draws (breakpoint map, `$76FE` armed BEFORE the list is opened):**

  | draw | `X` | `Y` | string buffer | caller |
  |---|---|---|---|---|
  | item name | 0 | row counter `$70` | `$38A5` | `$7ACC` (via `$7AC0`) |
  | item price | 0 | name row + 1 | `$2667` (work RAM, `"　　　　10G"`) | `$BB6B` (bank `$83`) after `jsr $4369` |

- **`$DD88`/`$DD9E` (`$79/$7A = $3868`, `tii $ADB8,$3868,$0008`, `$3539 = 2`) is the EQUIPMENT screen
  draw, not the shop list.** Patching its `cly` to `ldy $70` changed nothing on the shop list
  (measured) and would have moved the equipment text; `build/price_row_patch.py` implements that patch
  and is **DISABLED** in `disc_only_assemble.sh` for that reason.
- **`$3539` is the VRAM colour/plane index** the glyph composites into (`$0` shop names, `2` equipment
  text) — a palette selector, NOT a layout or size mode. `build/blit_test.py` documents it.
- **The YES/NO prompt cursor is per-OPTION, and the row must be wide enough to hold it** (resolved
  2026-11-28, tenth session). `$76D8` takes `A` = string selector (`0` → `$76F2` = `$81 $40` erase,
  `1` → `$76F6` = `$81 AC` ▶) and `X` = the option index into `$76FA`; the caller `$76CC`/`$76D2` passes
  `X = $353C ^ 1` for the erase and `X = $353C` for the arrow. Shipped `$76FA` = `30 02 60 02` (pens 80,
  128) — both multiples of 8 (fineX 0), because at fineX 6 (pen 78) the ▶ renders as a 3 px sliver on
  some frames. Ink: `▶`80–85 (6 px before `YES` at 92) and `▶`128–133 (5 px before `NO` at 139), close to
  JP's own 5–6 px ▶-to-word gap. **A pen must be changed in the IMAGE, never in a live session** — the
  erase only clears the other option's slot, so the old arrow survives as a 4 px fragment and the screen
  shows two cursors. The prompt string at `$7689` is 8 glyphs / 16 bytes and carries two `$81 $40` wide
  spaces; with ASCII 3 px spaces the row collapsed to 92–139 and the `NO` cursor had to ink the `S` of
  `YES`. Advance, not just shape.

## Palette facts (measured 2026-12-05 from a live JP field state)

- 512 VCE entries = **32 blocks of 16**. Every block in use defines colours **0-7 and 15 only**;
  colours **8-14 hold `$3F` (magenta)** in all 32 blocks. That is a real colour, not corruption:
  the field creature south of the rocks is drawn *in* it, and a renderer that reads the wrong CG
  plane shows exactly the same magenta (that is what made the render bug look like a BAT problem).
- Background blocks seen on the field: block 4 = grass/dirt (colour 2 `$110`, 3 `$119`, 6 `$130`),
  block 5 = rock/tree (`$1AD`, `$0A0`). BAT entries on the field read `$41E4` (palette 4, tile `$1E4`).
- Sprite blocks are 16-28; they carry real data in 0-7 and the `$3F` fill in 8-14, same as background.
- **Message-box text colour is a health readout, not a style choice** (user, 2026-12-05): it goes
  **white -> orange -> red as HP drops**. Red dialogue text in an EN capture is therefore correct behaviour
  and must not be "fixed" to white. Any colour comparison between a JP and an EN build has to match HP
  first, or the difference is the health tier, not the translation.

## Address card (all verified — see `engine.md` §Patch sites)

`bank $68` = the renderer, installed at boot from the last 4 sectors: font `$C000`, widths `$C600`,
dispatcher `$CD00` (`PCL & $0F`), DTE expander `$C710` (`lda $DE00,X` at `$C722`), table `$DE00`
(192 B). The pump is `$73FB` (swaps MPR5 from `$FFF5` **before** reading `($79)`); the string drawer
is `$76FE` (four `jsr` callers, 2-byte reads unless the narrow name path is taken); `$7444` is the
per-cell advance hook (`advstride`, bank `$68` `$C960`). `$771C` is **mid-routine** — its stub must be
`jsr` + **NOP**, never `+ RTS`. `$7B` is a PIXEL column while every `$76FE` caller passes CELLS. Text
tables all live below `0xE10000`.

## Text byte classes

`[NN]` is a raw BYTE, `@[NN]` is the 3-byte substitution marker; 0x10..0x19 are the digit glyphs
０..９ and only 0x10..0x17 address the 8-slot table. Decoded 2026-12-05: `build/notes/text_byte_classes.md`.

## Sprite layer (measured 2026-12-05 in `ggs_render.py`; the same day the BG path was frozen)

The renderer draws sprites now. Everything below was read from a live state, not inferred, and the three
bugs it fixed each *looked* like a different problem:

- **The VDC register block sits at VRAM_end+4** in a Geargrafx 1.8.9 state (`0x058C6B` when VRAM is at
  `0x048C67`). Read it, never assume: `CR=R05`, `BXR=R07`, `BYR=R08`, `MWR=R09`, `DVSSR=R19` (the
  manual's `R13` is index 19 of 20). A block 8 words off still "looks" plausible (`CR=0x00EF`,
  `MWR=0`) and renders a different screen with no error, so the anchor is gated on 256-word-aligned
  `DVSSR`, `HDR` low 7 bits = 31 (32 chars), and `VDR` = 200..263 lines.
- **`CR` bit 7 = background enable, bit 6 = sprite enable.** Most menu states carry `CR=0x008C`, i.e.
  **sprites OFF** with 4 stale SAT entries that are not on screen (`qa_s26_menu_hang`). Sprites are on
  in `_en_startcont`, `title_en_A/B`, `jp_cook_pre`, `lbl_test4` (`CR=0x00CC`).
- **SAT** = `DVSSR`..+256 words, 4 words/sprite (layout from `vendor/_ref/emdrtools/libpce/.../PceSpriteId.h`):
  W0 y, W1 x, W2 = `pattern<<1 | CGX`, W3 = `vflip(15) | height(13-12: 16/32/64/64) | hflip(11) |
  width32(8) | priority(7) | palette(3-0)`. X/Y are biased by (32,64). The palette is **W3 bits 0-3**,
  not W2's high nibble (that is the BG BAT's field); reading it there gives every sprite palette 0,
  whose colours 8-14 are the `$3F` magenta fill, so the whole layer comes out pink.
- **A sprite cell is 64 words, 4 planes x 16 rows, bit 15 = leftmost; multi-cell sprites are ROW-MAJOR
  and CONSECUTIVE** — a 32x64 sprite is `pat+0,1` (top band), `+2,3`, `+4,5`, `+6,7`. Striding the rows by
  16 reads a different graphic per band and smears the sprite into horizontal strips. Calibrated on the
  title logo (`_en_startcont`), which only assembles in this order. Here sprites use indices 0-7 only.
- **Slot 6 is flush against the SAT, and that is a gate now.** `box_geometry.py` asserts
  `$74E0 + 6 x $1B0 = $7F00 = DVSSR`: zero slack, so a 6th drawn line writes into the SAT.
  Gated by `box_cumulative` (`l1_overflow` baseline `0`).
- Render order: background from **BAT word 0**, virtual screen from `MWR` bits 4-6 (`0x0010` => 64x32),
  pixel scroll `BXR`/`BYR`; then sprites — **NOT gated on `CR` bit 6** (corrected 2026-12-06: sprites
  render with `CR=0x008C`, verified against the live framebuffer), low priority first, SAT 63 first with
  SAT 0 on top. A sprite-off state renders **byte-identical** to the pre-sprite tool (md5 `6d319a46…`), so
  the background path did not move.

## Banner box geometry — the 13-byte panel record (measured 2026-12-06)

The place-name banner's box is sized by a **record**, not by the `0x50` byte and not by a routine
argument: `$8C5C` loads `($F8)` = `$DD33`, `$663F` copies 13 bytes into WRAM `$33D6`, `$72DE` unpacks
the fields, `$6EFD` draws the frame.

- **Location:** bank `$87` off `0x1D33` (CD-RAM `$DD33`) = **file `0x9DAA3`**; unique in the image,
  byte-identical in pristine and built. **Shared by all 43 banner sites** — no per-site descriptor, so
  an edit re-shapes every banner. Loaded with the scene bank (RAM patch survives re-entry; disc edit ships).
- **Fields:** `+0/+1` base word (`$6640` = tile `0x664`) · `+2/$1C` pen X (cells, 12 px pitch) ·
  `+3/$1D` pen Y · `+4/$1E` text strip (tiles) · `+5/$1F` text rows · `+6/$33DC` frame origin X ·
  `+7/$33DD` frame origin Y · `+8/$33DE` frame WIDTH · `+9/$33DF` frame HEIGHT.
- **Derived-size trap:** `$663F` computes `$3408 = $33DC + $33DE`, `$3409 = $33DD + $33DF`, so raising
  frame X (`+6`) without lowering the width (`+8`) *shifts* the box instead of opening it.
- **Frame tiles:** row = corner + (w−2) fill + corner, `0xF178/0xF17E/0xF17A`; sides `0xF17C/0xF17D`;
  bottom `0xF179/0xF17F/0xF17B`; built in `$32D7` by `$6F82`, flushed by `$6F6D → $4250`.
- **Stock vs plain-letter banners (updated s83):** stock interior is 10 tiles, clipping 7-cell 12-px names
  (`Torpono` -> `Torponc`). **s83 fix (`ui_banner_patch.build_plain`):** all 43 town boxes now ship as centred
  plain 1-byte letters inside the same 12 bytes (no frame widening or `$AF` descriptor needed; gated by `banners`).


## Session 37 — which plane the engine paints, and which one survives (measured)

The name grid's JP repaint writes **planes 0/1** of each label tile; the Latin column our painter writes
into **plane 2** (`VRAM tile*16+8..15`; hijacked cells need planes 0/1 flattened to `$FF` via `PAPER`, and
plane 2 alone cannot draw a visible field dash — set both `word+1=FFFF`, `word+9=00FF`; no zero page in the
painter because `jsr $E0AE` clobbers `$F0-$F7`) is never touched again and **persists across every re-entry**.
That is why the labels appear instantly the second time, and why the "~2 s late" column only shows on a cold entry.

The engine's cold-frame writes, from a 13.2 M-instruction trace of START -> the name screen:

| writer | form | meaning |
|---|---|---|
| `80:5589` | `STZ $0002/$0003` x5, 19,600 passes | clears **98,000** VRAM words |
| `80:5602`, `80:5632` | `lda ($FA),y` -> 16-bit -> `sta $0002/$0003` | BAT-word writers (9,800 / 6,860 passes) |
| `80:559B` | `sta $2214/$2215` -> `jsr $E09F` | VDC DMA source `$7F00` |
| `81:6011` | `st0 #$05` then port write | **CR (control) writes**, 1,469 of them - not tile data |

`$5B1C-$5B79`, long described as "the panel's tile upload", executes **0 times** in both traces.
Evidence: `build/notes/archive/s37_hooks_and_dispatch.md`, `build/notes/archive/s37_cold_entry_trace.md`.

## Composer byte -> page tile, and the page cells our build owns (measured 2026-12-09)

The byte-string composer (the stats panel `つよさ`, the field menu, the file select) draws
**`tile = byte + $80`** out of the resident page at ud `0x93000`, which covers tiles `$080-$17F`.
Proven on the JP capture `build/states_in/s50_status_panel.state`: its label record holds the cells
`c1 b4 de` (ち え :) and BAT row 10 cols 2-4 are words `F141 F134 F15E` with palette 15 - i.e. tiles
`$141 $134 $15E`, exactly `byte + $80`.

- **ASCII is not automatically safe.** `$20-$7E` lands on tiles `$A0-$FE`, and the stock capitals
  `$C1-$DA`, space `$A0` and digits are all inked - but a punctuation code may map to a BLANK cell.
  `:` is the trap: ASCII `$3A` -> tile `$BA` is empty in both pristine and our build, while the game's
  own colon is byte **`$DE`** -> tile `$15E` (two 2x2 dots). An English label written with `$3A`
  draws its words and silently drops the colon, and no text gate can see it.
- **Any writer into this page must check ink at the destination tile**, not just the byte. The gate
  that catches it is `build/status_labels_patch.py --gate` (reads each cell's page tile, "BLANK" fails).
- **Page cells our build overwrites** (pristine vs built, whole-page diff - the only cells another
  screen may not rely on): `$A1`, `$A6-$A9`, `$AC-$B9`, `$BF` (kana/punctuation), `$E1-$FA` (the
  lowercase alphabet), `$16F-$171` (the compass art moved out of `$63-$65`). Everything else in the
  page is stock.

## A blank glyph steps by the LAST glyph's width (s61, NAME-SHIFT-1)
`disc_glyph.asm` `.blank` does not write `ADV` (`$C671`), and no drawer reads `RET_CODE` (`$EE`):
- `$76FE` → `$771C` and `$7428` → `$7747` add `ADV` unconditionally.

So any code that reaches `.blank` moves the pen by whatever was drawn before it. A code that must hold its place needs its own
cell: `$8140` (12 px blank), and `$81A5`/`$81AB`/`$81AA` (▼ ▼ ▲, 12 px). Lead `$82` alone maps full-width Latin.
Source: `tr/s61_nameshift/name_shift_s61.md`.
