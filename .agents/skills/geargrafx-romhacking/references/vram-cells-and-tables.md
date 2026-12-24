# VRAM cells, tile tables and "free" bank space

Lessons from converting a PCE-CD name-entry grid to Latin glyphs (Seiryu Densetsu / Monbit, 2026-12-06).
Each one cost a build.

## Prove a bank region is free by who READS it, not by `$FF` fill

A CD-bank range full of `$FF` looked like padding and was used for a 2 KB glyph-record table. The panel
came up with the table rasterised into the last column of every row: the engine's own uploader
(bank `$80`, a per-byte `LDA $FE / STA $0002 / LDA $FF / STA $0003 / INC $309C` loop) streams that bank
region into VRAM as tile data — `$FF` had simply been "blank tiles".

**Method that finds this in one shot:** pick a screen cell that looks wrong, arm a VRAM **write**
breakpoint on its word address (`tile*16`), let the screen draw, and read the PC + call stack at the
stop. The writer is named; no guessing about composition order.

## Tile arithmetic

A background tile is 16 words: rows 0-7 of planes 0/1, then rows 0-7 of planes 2/3. Plane-2 row *r* of
tile *t* is word `t*16 + 8 + r` — row 1 is `+9`, and writing `+10` silently lands on row 2 (looks like
"the write did nothing").

## Colour is the OR of the planes

Pixel index = `p0 | p1<<1 | p2<<2 | p3<<3` inside the BAT word's palette nibble. A glyph written into
plane 2 only inherits whatever planes 0/1 hold underneath: a kana ghost through banner text, frame art
around a letter. Flatten planes 0/1 of every hijacked cell to `$FF` (cheap: a table of word addresses,
16 × `$FF` each).

## A 1 px rule needs both halves

Stock dashes were colour 7 (both lower planes set); `FF` into plane 2 only paints colour 4 and is
invisible. Write `word+1 = FFFF` (planes 0/1) **and** `word+9 = 00FF` (plane 2) per cell to join dashes
into one line.

## Copy loops: two indices, never one

Copying an 18-byte record (`[addr][16 bytes]`) into VRAM needs the record offset *and* a byte index.
Zeroing the offset register for the byte loop made every cell in a pass receive that pass's first glyph
(`AAAAA / FFFFF / KKKKK` on screen). Keep the record offset in `Y` walking `off+2 … off+17` and count the
8 words in `X`; `Y` then lands on `off+18` — the next record — for free.

## Never a zero-page pointer in a BIOS-called routine

The PCE direct page is the I/O bank; `jsr $e0ae` (BIOS MAWR) clobbers `$F0-$F7`. A pointer kept in `$F0`
is destroyed mid-copy. Use absolute,Y with per-group table bases; VDC stores must be 3-byte absolute
(`.db $8D,$02,$00`), never zero-page `sta $02`.

## Gates that name an artefact go stale silently

A VRAM-contract gate looked for `romaji_labels.bin` while the shipped blob was `romaji_labels_v2.bin`,
and the build script still assembled only the old one — a green gate vouching for a file that was no
longer in the image. Derive the name from the tool that writes it, and make the build script produce
every blob the consumers read.

## Scan tools mistake data for code

A static `JMP (abs)` census flagged two false sites inside the new glyph table (`7C lo hi` with an
operand in the pointer window). Keep an explicit DATA_SPANS exclusion for table regions rather than
narrowing the scan.
