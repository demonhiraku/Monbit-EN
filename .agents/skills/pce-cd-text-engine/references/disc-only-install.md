Verbatim split of the old SKILL.md's disc-only install material: driving the renderer from CD RAM, and the stock-System-Card install pipeline.

## Driving the whole renderer from CD RAM (no patched card)

- **The Hu7 CD BIOS manual is authoritative and easier than reverse-engineering by hand:**
  archive.org item `PCEDev`, `Hu7 CD System - BIOS Manual.pdf` (grab the `..._hocr_searchtext.txt.gz`
  derivative — 16 KB, greps instantly). EX_GETFNT, p.27: `IN _AX` = SJIS code, `_BX` = destination,
  `_DH` = mode (`$00` 16x16 / `$01` 12x12), `OUT AREG` = `$00` ok / `$01` kanji-code error, pattern =
  16 rows x 2 bytes. `_AL/_AH = $F8/$F9`, `_BL/_BH = $FA/$FB`, `_DL/_DH = $FE/$FF`.
- **A bank-swap trampoline MUST preserve A in both directions.** Restoring the mapper with
  `lda saved_bank` destroys the routine's return value in A (`plp` restores flags only), so a decoder
  that returns a character in A returns the *bank number* instead and the entire text stream becomes
  one repeated byte. Shape: `pha / tma #$40 / sta scratch / lda #newbank / tam #$40 / pla / jsr target
  / sta scratch2 / php / lda scratch / tam #$40 / plp / lda scratch2 / rts`. This single bug cost
  hours and looked exactly like "the font data is wrong".
- Space the stubs for their real size (28 B here, 30 for the one that needs `sei`); 0x10 spacing made
  each stub overwrite the previous one's tail, so only the first of five worked.
- Block interrupts (`sei ... cli`) in any routine that runs *remapped* for longer than a few
  instructions: an IRQ taken while the page-6 bank is swapped runs the handler out of the wrong bank
  and the draw loop dies after the first glyph.
- **Probe memory only where you have proven it is free.** `$3C00+`/`$3D00+` are live game RAM and
  produce beautifully plausible garbage (interleaved 16-bit pointers that read like a counter). The
  stub gap (`$39CA-$3B96`) stays zero for a whole run — log there, and confirm the probe area is yours
  by writing a counter first.
- Route `$F9` (the BIOS `_AH`) into the glyph index, and for any code outside the ASCII font clear the
  cell, set `RET_CODE = 1` and **do not advance the pen** — that is what the stock BIOS does on a code
  error, and skipping it shifts every line by the width of the rejected glyph.
- Expected end state: glyph shapes and x positions identical to the patched-card build, with the only
  difference being untranslated kanji (which an ASCII-only font cannot draw).

## Complete disc-only install pipeline (boots on stock System Card)

A working cold-boot path that needs **no patched BIOS** — the installer runs from the IPL load, reads the
program from CD, copies BaseRAM stubs, patches five call sites, and jumps to the game entry point.

### Pipeline components

1. **`build/helpers/install.asm`** — 110 B installer at `$CA00`:
   - `CD_READ` (LBA 32 × 16 sectors → `$4000`, MPR mode)
   - Copy BaseRAM stub block to `$39CA`
   - Patch five `jsr $e060` call sites (redirect to trampolines)
   - `jmp $4000` (game entry)
   - Assembled with **WLA DX** (`wla-huc6280` + `wlalink -b`) — cross-checks every hand byte

2. **`build/disc_only.py --with-installer`** → `build/bank68_install.bin` (2 records = 4096 B):
   - Record 1: `$C000-$C7FF` (renderer + trampolines)
   - Record 2: `$C800-$CFFF` (installer at `$CA00`)

3. **`build/disc_only_install.py`** — appends records past end of Track 2 (no LBA shifts), rewrites
   IPL block, runs `edcre`:
   ```
   IPLBLK = first appended LBA (e.g. 25309)
   IPLBLN = 2                    # record count
   IPLSTA = $C000                # load address
   IPLJMP = $CA00                # installer entry (NOT $C000)
   IPLMPR6 = raw $E8             # MPR6 value for $C000-$DFFF window
   ```
   - **Key insight**: `IPLMPR6` must be the *raw* MPR value (`$E8` = 8 KB page 232), not a CPU address.
     Writing `$C0` there loads the wrong page and the installer never runs.
   - `edcre.exe -k -s 230 -i <disc.bin>` recomputes EDC/ECC for the modified sectors

4. **Boot**: `python build/pceharness.py --content build/t2_en_disc.cue --sysdir build/vendor/stocksys`
   - Cold boot, stock System Card, reaches MONBIT title screen

### SOLVED: the blob install needs no RAM at all (bootstrap in the game's own code slot)

The original plan put five 28-byte bank-swap trampolines in work RAM at `$39CA`. **That cannot work on
Monbit and probably not on any game like it:** `$2620-$3BFF` is live game RAM (the init does
`tai $4091,$2620,$15E0` at `$4035`, a zero-fill of the whole arena, and real variables sit there —
`sta $39CA` at `$5CD2`, `lda/ora $39CB` at `$5F02/$8CC9/$8D59`). Measure "free work RAM" as *never
nonzero across every live `--ram` dump* (that test found **no 96-byte window at all** in 43 dumps);
a handful of savestates reading zero is not evidence, because a lazily-used arena is zero until the
scene that uses it.

The shipped design instead uses the bytes you already own in CD RAM plus a dispatcher in SysCardRAM:

* **Bootstrap in the card build's own slot.** The card build replaces the VWF shift routine at `$7915`
  with `jsr`+`rts`, i.e. 38 bytes of *your* space, in page 1 (MPR3), which is mapped at every call
  site. Put the bootstrap there and make all five sites `jsr $7919`.
* **Pick the routine from the return address**, not from a per-site argument: `PCL & $0F` is unique
  across the five sites, so one 26-byte dispatcher in bank `$68` (`$CD00`) can index a 16-entry table.
  The sites stay 3 bytes each, which is what lets `jsr $E060` (a 3-byte slot) be re-pointed at all.
* **Stash values in self-modified immediates, not on the stack.** A 38-byte bootstrap cannot afford
  stack bookkeeping: `pha`/`tma`/`sta ret2_lda+1`/`lda #bank`/`tam`/`pla`/`sta disp_lda+1`/`jmp` fits,
  and `ret2` restores MPR6 from its own patched `lda #imm`. (This is yunatools' bank save/restore
  idiom; `sta restore@slot+1` appears all over Supper's `bootloader.s`.)
* **Do not `sei`/`cli` around the mapped window** unless you also save the caller's I flag: an
  unconditional `cli` re-enables interrupts inside the game's critical sections, and an unconditional
  `sei` leaves them off after the call. The four short routines ran without either and were fine.

Two CPU facts that decide whether any of this works — get either wrong and *some* routines work while
others corrupt silently:

1. **`JSR` pushes PC-1**, so the byte on the stack is `site+2`, not `site+3`. Keying the table on
   `site+3` still "worked" for three of five sites and hung the rest.
2. **`RTS` adds 1 to the popped address**, so a push-and-`rts` jump must push **target-1**. Forget that
   and every routine is entered one byte late — mid-instruction, which looks like a decoder bug.

Debug technique that found all of the above in one sitting: patch a **debug vector** into a spare bank
(`jmp $CE00` from the bootstrap), have it `sta`/`stx` the values you care about into work RAM, then run
6 frames with `--ram` and read them. Cheaper and far more legible than guessing at stack offsets.

### Keeping the copy in the installer honest

`data[i:i+3] = bytes.fromhex('80fe')` in a probe script **shrank the whole 60 MB image by one byte**
and every sector after the patch shifted; `edcre` then reported "no sectors needed" and the boot hung.
After any byte patch in Python, assert `len(out) == len(src)`.

**Gate a blob's size against its SLOT, never against a pinned byte count.** Monbit's assembler asserted
`glyph == 280 bytes`; a legitimate 14-byte fix (a new 12 px path for the ideographic space) was
rejected as a build failure even though the routine's slot is 1280 bytes (`$C800`..`$CD00`, where the
dispatcher starts). Assert `len(blob) <= limit - base` for every placed blob, and put the real
neighbours in the error message — an exact-size check converts a working build into a false negative,
and the next person's instinct is to edit the gate, not to read it.

### Prove a live box with a FRESH one, not with `boxjustopened`

`boxjustopened` is captured mid-typewriter, so its first line already holds glyphs drawn *before* your
patch — you get "races live in" where the script says "Many races live in", with stale kana to the
left of it, and that survives every code change because the pixels were never redrawn. A/B-ing it
against the card build gives 0 differing pixels and proves nothing about the first characters. To prove
the renderer draws English from the first glyph, use `facingnpcnomenu` (a field state with no box),
convert with the English disc (`use_state.py facingnpcnomenu --disc build/t2_en_final.bin`), then press
talk in-harness (`A:10,A:60,A:120,A:180,A:240,A:300`) so the whole box is drawn after the patch.

### The line-break phase patch has a card-side helper — carry it yourself

`indent_patch.py`-style fixes (continuation lines must return to the **line origin**, not x=0) are
often written for the card build as a 7-byte helper (`lda #$03 / sta $7b / jmp $775b`) parked in the
card's free ROM at `$FF5A`, with the two line-break sites (`stz $7b / jsr $775b` — one behind
`cmp $fe / beq +1 / rts`, one behind `jsr $7770 / cmp $7b / bne +5`) re-pointed at it. On a **stock
card that address is BIOS ROM**, so a disc-only build silently loses the fix and every continuation
line sits N px left of line 1 (3 px on Monbit). Put the helper inside your own page-1 block (Monbit:
the last 7 bytes of the 38-byte slot, called as `jsr $7934`) and have the installer re-point both
sites — that is two more patch loops, not a card dependency. Gate it by measuring: `line_ink.py` must
report the **same first-ink x for every line** of a freshly opened box.

### Probe technique: isolate the copy

Patch the installer's `jmp $4000` → `bra *` (infinite loop) so execution halts after the BaseRAM copy:

```python
# build/probe_inst.py
# Find the jmp at record-2 offset 0x26B ($CA6B) and replace 4C 00 40 → 80 FE
# Append records, patch IPL, run edcre, then:
python build/pceharness.py --content build/probe_inst.cue --sysdir build/vendor/stocksys \
    --frames 900 --press START:120 --shot build/shots/probe_inst.png --ram build/ram_pi.bin
# Read $39CA at offset 0x19CA in ram_pi.bin — should hold the stub block if copy landed
```

**Sector addressing pitfall**: The IPL `base` points at record 1's DATA (offset 16 into sector).
Record 2's DATA starts at `base + SECTOR + 16` (next sector + 16 byte header), **not** `base + 2048`.
A probe that reads `base + 2048` hits the sector header, not the installer bytes.

### State management

**Clean savestates live in `build/states_in/`** — load with `build/use_state.py` before any run.
Multiple sessions forgot this and re-captured states unnecessarily.

### Verification commands (all from repo root `C:/AIProject`)

```bash
# Full pipeline rebuild
python build/disc_only.py --with-installer
python build/disc_only_install.py

# Probe the copy in isolation
python build/probe_inst.py
# edcre path per your env
build/vendor/edcre/edcre-v1.1.0-windows-x86_64-static/edcre.exe -k -s 230 -i build/probe_inst.bin
python build/pceharness.py --content build/probe_inst.cue --sysdir build/vendor/stocksys \
    --frames 900 --press START:120 --shot build/shots/probe_inst.png --ram build/ram_pi.bin
python -c "import pathlib; r=pathlib.Path('build/ram_pi.bin').read_bytes(); print(' '.join(f'{r[0x19CA+i]:02x}' for i in range(10)))"

# Stock card smoke test (must pass before any change)
python build/pceharness.py --content build/t2_en_disc.cue --sysdir build/vendor/stocksys \
    --frames 600 --press START:120 --shot build/shots/smoke.png
```
