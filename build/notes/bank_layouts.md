# Bank layouts — card bank `$68` and the name-entry pages (measured 2026-12-06, s41/s42)

Where our code and data live in memory, one table per bank. Sources: the built image `build/bank68.bin`
(last non-zero byte per slot), the blob sizes in `build/helpers/*.bin`, and the constants in
`build/disc_only.py` / `build/romaji_name_patch.py`. **The constants are authoritative; re-measure this note
after any change to them** — a doc claim a measurement contradicts is corrected in the same pass.

## Card bank `$68` (`$C000-$DFFF`, installed by the IPL; window = MPR6)

`bank68.bin` is the image **before** the installer and the name tables are added: the installer goes into
`bank68_install.bin`, and `romaji_name_patch.py` writes the name tables into the disc's copy of the bank.

| range | slot | used | what | set in |
|---|---|---|---|---|
| `$C000-$C5FF` | 1,536 | 1,513 | font, 8×16, 96 glyphs | `disc_only.FONT` |
| `$C600-$C67F` | 128 | 96 | width / advance table (`$C600-$C65F`) + DTE state flags (`$C670-$C671`) | `WIDTH` |
| `$C680-$C70F` | 144 | 121 | `$354E` battle direction trampoline (`bdir.bin`, index 1, s86g) | `disc_only.BDIR` |
| `$C710-$C74F` | 64 | 57 | DTE decoder (reads `$DE00`) | `DECODER` |
| `$C750-$C7AF` | 96 | 80 | VWF shift/mask (`helper_shift.bin`) | `SHIFT` |
| `$C7B0-$C7FF` | 80 | 30 | advance 18 B + advance2 12 B (`helper_adv.bin`) | `ADV`, `ADV2 = $C7C2` |
| `$C800-$C94F` | 336 | **335** | glyph deposit (`disc_glyph.bin`), **1 B spare** — bounded by the **stride at `$C950`** (s46c; it used to be checked against `$CD00`, 3.8× too loose) | `GLYPH`, `layout_guard` |
| `$C950-$C9FF` | 176 | 54 | dialogue name stride (`romaji_stride.bin`, `$75EB` hook) | `STRIDE` |
| `$CA00-$CBFF` | 512 | 123 | boot installer (`install.bin`), in `bank68_install.bin` only | `INSTALL` |
| `$CC00-$CCFF` | 256 | — | the five call-site replacements (`NEWBLOBS`) | `NEWBLOBS` |
| `$CD00-$D1FF` | 1,280 | 62 | renderer dispatcher + target table (`dispatch.bin`), bounded by `TABLES` at `$D200` | `DISPATCH` |
| `$D000-$D1FF` | 512 | 483 | English spell names (`spells.bin` from `tr/spell_names.tsv`, s59 SPELL-NAMES-1), read by `namecopy` for source `$38BC`; subs (`$CE00`) is now bounded by it | `disc_only.SPELLS` |
| `$D200-…` | see below | — | **name-entry tables** (s40; `romaji_labels_v2`) | `disc_only.TABLES`, `romaji_name_patch.CELLS…PAPER` |
| `$DAC1-$DDFF` | 831 | **790** | **name4x7** — `$FC` name-row packer: PRE + tables + NAME (`name4x7.bin`), 41 B spare, bounded by the DTE table at `$DE00` | `NAME4X7` |
| `$DE00-$DEBF` | 192 | 192 | DTE table, 96 codes `$A0-$FF` | `disc_only.TABLE` |
| `$DEC0-$DF3F` | 128 | — | name4x7's tile payload buffer (first byte after the table) | `disc_only.SCRATCH` |
| `$DF40-$DFFF` | 192 | 91 | pump ASCII name copier (`namecopy.bin`, s59), 101 B spare | `disc_only.NAMECOPY` |

### Name-entry tables in bank `$68` — the layout as built in s42 vs the one the code needs

| table | records × B | **as built (wrong)** | **needed** | rule |
|---|---|---|---|---|
| `CELLS` grid | 90 × 18 | `$D200` | `$D200-$D853`, 7 passes `a-f` ×14 + `g` ×6 (`g` = `$D7E8`) | `build_cells()` writes 90 slots |
| `BANNER` | **11 × 10** (s50) | `$D854` | **`$D854`** | CELLS + 90·18; record = MAWR word + 8 glyph rows |
| `ACTIONS` | 9 × 18 | `$D93E` | **`$D8C2`** | BANNER + 0x6E (11·10) |
| `BAT_TABLE` | **26 × 4** (s50) | `$D9E0` | **`$D964`** | ACTIONS + 0xA2 |
| `PAPER` | **2 × 2** (s50) | `$DA84` | **`$D9CC`** | BAT_TABLE + 0x68 |
| end / reservation | | `$D99F` (`0x7A0`) | **`$DA9B` (`0x89C`)** | `disc_only.py:68,187,191` |

**S43: built this way.** The painter is 502 B (471 + one 42 B pass, 12 B saved with `cly`), the four
tables sit at the "needed" column, and the reservation is `0x89C`. `romaji_name_patch.py` now asserts the
whole ladder (`BANNER == CELLS + 90*18`, …), so the constants cannot drift from `build_cells()` again.

Fix spec: `build/tr/name_tables_fix_s42.md`.

## Bank `$85` — the name-entry module page (code; loaded with the name scene)

| address | what | size | constant |
|---|---|---|---|
| `$A255` / `$A279` | name-clear routine prologues (anchor: 2 hits, `$24` apart) | — | `CLEAR`, `PROLOGUE` |
| `$A25E` | hook `lda $20AB` → `jsr $A500` (labels, clear path) | 3 | `HOOK_LABELS` |
| `$A2A5` | hook `lda $389A` → `jsr $A510` (labels, cursor path) | 3 | `HOOK_CURSOR` |
| `$A271`, `$A297` | `cpy #$04` → 6 (clear loop / "is name empty") | 1 each | `CLEAR_OP`, `EMPTY_OP` |
| `$A2AB`, `$A2B4` | pen table operands → `$A4F0` | 2 each | `PEN_LO_OP`, `PEN_HI_OP` |
| `$A2FC`, `$A313` | field table operands → `$A4E0` | 2 each | `FIELD_HI_OP`, `FIELD_LO_OP` |
| `$A3B6` | code table, 90 B (block-1 column → `$41-$5A`) | 90 | `TABLE` |
| `$A425-$A4D8` | 90-cell cursor table (X lo, Y hi) | 180 | `CELL_POS` |
| `$A4E0` | 6-cell field address table (interleaved lo,hi) | 12 | `FIELD_TABLE` |
| `$A4F0` | cursor pen table, 6 pairs (must stay in `$85`) | 12 | `PENS` |
| `$A500` / `$A510` / `$A520` | painter entries: clear / cursor / body (`romaji_labels_v2.bin`) | 471 → **502 with pass g** (`cly`; 10 B spare) | `LABELS`, `LABELS_CURSOR` |
| **`$A6FF`** | **hard end of painter code** — `romaji_name_patch.py:389` refuses past `$A700` | 10 B spare after the fix (ends `$A6F5`) | |
| `$A700-…` | **NOT free**: the scene's text staging page (shop `$A700+504`, `$A980+803`; battle `$A8B6+1233`, `$AD88+409`) | | s40 measurement |

## Bank `$84` and bank `$81` hooks

| bank:addr | what | constant |
|---|---|---|
| `$84:$CFE4` | string-pump entry hook (`cly / lda ($F8),y` → `jsr $7919`, dispatcher index 6 → advstride prefix → bank `$68` `$DF40`; s59) | `HOOK_NAME`, `HILO` |
| `$84:$D400` | **RETIRED s59 (LV3-CRASH-1)** — was the ASCII name copier. Disc padding is NOT runtime-free: battle loads enemy records at `$D400+` (every byte of `$D400-$DFFF` is written by some scene, 561 states), so the hook ran enemy data and crashed at the spell-learn line. Copier now `namecopy.bin` at bank `$68` `$DF40`. Check any new padding claim with `build/padding_runtime_audit.py`. | `NAMECOPY` (retired) |
| `$81:$75EB` | dialogue name handler `inc $352D` → `jsr $7919` | `HOOK_STRIDE` |
| `$81:$7444` | the pump's per-cell pointer advance (`jsr $7598`) | `ADVANCE_SITE` |
| `$7915` / `$7919` | page-1 trampoline (`tramp.bin`, 38 B) + bootstrap: saves A/MPR6, maps `$68`, dispatches by return address | `BOOTSTRAP` |
| BaseRAM `$39CA+` | entry stubs, 28-30 B each, `0x20` apart (shift, adv, adv2, glyph, decoder, copy) | `disc_only.BRAM`, `STUB_*` |

## Traps this layout has already cost
* **Constants must be derived, not copied.** The s40 move to `$D200` copied `BANNER…PAPER` from a 76-record
  painter while `build_cells()` writes 90; the patch comment `# = CELLS + 90*18` was false for a session.
  `romaji_name_patch.py` now asserts the ladder at import (s43), so that class fails at once, not at a build.
* **`lda base,y` cannot leave `base+0..+255`** — a pass is at most 14 records (`13*18+2+15 = 251`).
* **Bank `$85 $A700+` is not free** even when the image shows `$FF` there (runtime staging).
* `bank68.bin` shows empty slots that are filled later: judge free space against `bank68_install.bin` *and* the disc.

## s68 additions — RELOC-FREE-SPACE-1

- **Installer (`$CA00`):** `install.bin` is now **280 B** (was 219); new cells `$CBF8-$CBFA` = `RELOC_LBA`
  (3 B big-endian), `$CBFB` = `RELOC_BANKS` (1 B; 0 skips), `$CBFD-$CBFF` = `SUBS_LBA` (3 B). In the pre-install
  blob these cells ship `00`; `disc_only_install.py` fills them on the disc.
- **`subs` (`$CE00`):** `subs.bin` is now **470 B**, ending before `SPELLS = $D000`; `subs_msg` calls `chk_redir`
  using scratch `$C660` (r_base), `$C661` (r_lo), `$C662` (r_hi) in the `$C600-$C70F` hole. Redirect sets
  `BASE` `$7933` to `base` (`$65..$7A` = bank `$6A..$7F`) for 5-byte source stubs `1E 02 <base> <lo> <hi>` (s80; the
  s68-s79 stub `00 FE` is withdrawn: its `00` shifts later messages). `subs.bin` is 498 B as of s80.
- **Runtime input:** boot loader CD_READs `RELOC_BANKS*4` sectors from `RELOC_LBA` (pilot: LBA 25200) into card
  banks `$6A..`; payload rows come from `build/tr/rewrite/reloc.tsv`. Manifest/packer: `build/reloc_text.py`.

## s84 additions — PARTY-NAMES-1
- **Marble constant:** `"Marble"` lives in bank `$68` at **`$DFFA`** (`disc_only.py` / `name4x7.asm` / `namecopy.asm`).
- **Party RAM name block:** hero `$36B0-$36B5`, dragon `$36B9-$36BE` (no `$FF` terminator; stays clear of story-flag bit array `$36BF...`).
- **Panel tiles:** `name4x7.asm` draws all three members in 4 tiles each (`$9C`, `$108`, `$168`); `Guard`/`Valor` moved to tiles `D1 D2 D5` / `D7` to free `$88-$8B`. Gate: `party_names`.

## s86b additions — Enemy-Name Trampoline
- **Helper (`$CC60-$CCFF`, 160 B slot, 104 B used):** `enemyname.bin` (`build/helpers/enemyname.asm`, dispatcher index `0`). Reads `record[AD]+$41` from saved MPR6 (`$792D`) mapped at MPR5; on tag `01 <lo> <hi>`, maps card-RAM bank `$69` at MPR5 and copies up to 14 B + NUL into `($F8)` = `$9321+15n` (all `tam` swaps wrapped in `php/sei ... plp`; plain 14 B + NUL fallback otherwise). Gates: `enemy_names`, `enemyname_runtime`.
- **Name table (bank `$69` `$B000-$BFFF`, upper 4,096 B, 2,515 B used):** `build/enemy_names_table.bin` holds 297 unique NUL-terminated ASCII enemy names (after voice subtitles at `$A000-$AC2F`, 3,121 B). All 706 enemy records ship `01 <lo> <hi> 00*11` LZSS tags; 77 battle-overlay `$A635`-family hooks call dispatcher index `0`.

## s86d additions — Narrow Item-Name Font (`ITEM-NAMES-NARROW-1`)
- **Bank `$68` stub (`$C9A0-$C9FF`, 96 B slot, 55 B used):** `itemdraw.bin` (`build/helpers/itemdraw.asm`). Persistent state (R-11): `$C672` `ITEM_MODE`, `$C673/$C674` `ITEM_PTR_LO/HI`. Dispatcher index `C` (`$C9A0` `item_glyph_pre`) delegates to `$C800` when `ITEM_MODE == 0`, else maps bank `$7F` at MPR5 and calls `$B800`; index `4` (`$C9C0` `item_start`) maps bank `$7F`, calls `$B803`, and restores caller `X`/`Y` from `$DAB0`/`$DAB1`. Installer data cell `ITEM_LBA` at `$CBF4-$CBF6` (`25300`).
- **Bank `$7F` (`build/bank7f.bin`, 8,192 B, LBA `25300..25303`; reloc capped to `$6A-$7E` = 21 banks):** `$A000`/`$A100` `item_ptr_lo/hi[0..255]`, `$A200..$AA66` 177 full NUL-terminated ASCII names (`<= 72 px` ink on the 9-tile `Items`/`Equip` canvas), `$AE00..$AE5F` narrow proportional widths (96 B), `$B000..$B5FF` 1bpp font bitmaps (baseline row 11), `$B800` `itembank.bin` (188 B). Hooked at unique bank-`$81` `$7AC0` (`ud 0x86AC0`). Gates: `item_narrow`, `itemdraw_runtime`.


