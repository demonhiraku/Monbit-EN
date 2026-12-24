# TASKS — open work (checkboxes, cross-session)

**Live state:** `NEXT.md` + `build/tr/handoff_s86.md`. Disc `build/t2_en_disc.bin` sha1 `bd7973d434ac03ec3ba4420fd28ac4c4cc36cc0e` (s86g), pinned in `build/PINS.tsv` + `build/CHAIN.json`. Completed items live in `build/notes/tasks_history.md`.

## Active — current disc (s86g)
- [ ] **S84-PLAYTEST** — remaining on s85 disc: the dragon's naming scene, a boss speech, and comparing "can't do anything" on the dragon's turn against the JP disc (Marble in party verified in `build/tr/s85_ui_sweep/01_marble_badges.png`).
- [ ] **S83-PLAYTEST** — seen so far: title screen, Kabachi town box, Kabachi house talk. Still to see: item description, spell description, shop weapon, battle, Magic Dice result (`u_9111fe72c00d`), sector-edge split (`u_97f463ca6678` + `u_3df69e517425`), one more 7-letter town. (Old saves keep old text until the next area loads.)

## Needs the user's call
- [ ] **GATE-FOLLOWUPS** — `build/tr/gate_review.md` §6: `PYTHONUTF8` in build scripts, `reloc_gate` vs pristine + eligibility, disc twins for `untranslated`/`subst_gate`, `engine_syntax` baseline (legacy rewrite-gate epochs lowered to `0` in s85).
- [ ] **ENEMY-NAMES-REVIEW** — all 22 shortened names expanded + `サソリアン → Sasorian` duplicate resolved in s86c (`0` `fit:` rows, `0` duplicates, 297 unique names); ~230 katakana names remain optional (`build/tr/rewrite/canon_review.md`).
- [ ] **TERM-COHERENCE-1** — relocation-aware s86c `build/tr/term_coherence.tsv` (A: 0/72 bracketed; B: 31 families / 682 rows; C: `charm` 357 [0 `spell`], `exp` 105, `psi` 231, `damage` 99, `stance` 34, `strikes first` 80 [0 `(none)`]). Closed `obtained→got` (`u_b6d852dc9b28`, `u_18b14329b59d`) and `マヒ毒→stun toxin` (`u_43d95faaabd5`); `0xA9A424` keeps `Lightning blow!` (12+2 B sector-wall slot). Remaining B items are distinct spells/toxins or natural inn wording variety.
- [x] **NEXT-WORD PULLS** — closed in s86c: `digit_join.py` finds `0 row(s) to join` on the rewritten corpus, `ragged_gate` = 0 (stale s62 list had 4/28 matching).
- [x] **MENU-NAMING-POLISH** — closed in s86d (`ITEM-NAMES-NARROW-1`): bank-`$7F` narrow proportional VWF font + 177 full item names (`<= 72 px` ink) via `$7AC0`/`$C9A0` trampoline (0 extra VRAM tiles). Verified live in `build/tr/s86_narrow_items/01_narrow_items.png`, `02_narrow_equip.png`, and `03_narrow_maxwidth.png`. Shop stat descriptions (`0x269992`) already full words.

## Needs a fresh save/state on the current disc (render checks)
- [x] **APPEARED-ON-SCREEN** — verified live cold-boot battle on s86b disc (`Jakabo / appeared.` via bank-`$69` trampoline) in `build/tr/s86_enemy_trampoline/bat_03.png`.
- [x] **FIELD-CAST-1 render** — verified on s85 disc in `build/tr/s86_renders/05f_field_cast_tas_msg_r2.png` (`Hero used / Tas's magic.`).
- [ ] **MENU-KANA-2 wording** — `Tail`, `3_Stage` (hyphen renders as low `_`), and `Charm` verified (`04_attr_2hit.png`, `04a_charm_menu.png`); remaining: `SHADOW`, Course screen.
- [x] **BUG-A-RENDER** — verified Hero's item list on s85 disc in `build/tr/s86_renders/01_bug_a_items.png` (`cmd -> Items -> I`).
- [x] **SAVE-UI-1** — verified Charm menu (`Save/Raise/Curse/Grow`), confirm prompt (`YES NO`), slot prompt, `MONBIT1 Yourland..MONBIT4`, and `Loaded.` in `build/tr/s86_renders/`.
- [x] **MENU-TAIL-1 render** — verified ` ABCDEF ` header + untouched `Dad Note` row below in `build/tr/s86_renders/02_menu_tail_abcdef_r3.png`.
- [ ] **NAME-SHIFT-1** — page-flip trigger not reproduced; low priority (`build/tr/s61_nameshift/name_shift_s61.md`).

## Engineering & analysis (no save needed)
- [x] **RELOC-HARDEN-2** — static audit + 3 Phase 4 gates (`reloc_budget`, `reloc_eligible`, `reloc_pump_only`) wired in `gate_sweep.py`; LBA `22967..25308` zero-run & 1,011 `0x1E` rows verified (`build/tr/reloc_harden2_s86.md`).
- [ ] **PAGE-BREAK-1** — measure `$353B`/`$7B`/`$352C` between the 3 lines (`build/tr/page_break_review_s54.md`).
- [ ] **PA-1** — status panel, Stats, and message box (`WWWWWW`, `A`, empty via `Dad Note`) verified clean (`build/tr/s85_ui_sweep/`, `build/tr/s86_renders/03*_r3.png`); remaining: shop render.
- [ ] **RUN-SELECT-1** — bank `$6A` cold-boot load verified; `RUN+SELECT` at intro/title did not fire `$CA00` (`build/tr/run_select_s86.md`); next: test from tent with BPs on `$E000`/`$4000`/`$CA00`.
- [ ] **TRACE-1** — SCSI/ADPCM trace with explicit CD-track detail, armed before the event.
- [ ] **PHASE05-FOLLOWUP** *(optional)* — measure DTE retrain impact on a story/narration scene (`build/phase05_overflow.py`).
- [ ] **BACKLOG-OLDER** — never started: `STRIDE-CENSUS-1`, `BANNER-TRACE-1`, `CANVAS-TOOL-1`, `QA-POINTERS-1`, `RENDER-1d` (detail in `build/notes/tasks_history.md`).

*(Standing rule: any edit to `build/helpers/disc_glyph.asm`'s stride prologue must re-run `build/title_gate.py` AND check the title on screen.)*
