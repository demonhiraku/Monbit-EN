# TASKS — open work

**Current release (`s86i`):** `build/release/monbit_disc_only_eeb9aa9f.bps` (`build/t2_en_disc.bin` SHA-1 `5c898fbde61ad06cdaa48dda868744c8c85f6eaf`, SHA-256 `eeb9aa9f017ea3a795ad2622cb1e6ff9da5ce13640cb4bf77cb78a2191fd6df8`), pinned in `build/PINS.tsv` + `build/CHAIN.json`.

## Open playtest & polish
- [ ] **Playtest verification** — verify late-game/optional scenes in-game: dragon naming scene, boss speeches, item/spell descriptions, shop weapon list, Magic Dice result (`u_9111fe72c00d`), and `SHADOW` / Course screen labels.
- [ ] **Optional katakana enemy names** — all 22 shortened names expanded and duplicate resolved (`297` unique names, `0` `fit:` rows); ~230 katakana names remain optional (`build/tr/rewrite/canon_review.md`).
- [ ] **Optional term coherence** — relocation-aware `build/tr/term_coherence.tsv` (`0` bracketed items; remaining Group B items are distinct spells/toxins or natural inn wording variety).

## Engineering follow-ups (low priority)
- [ ] **Gate polish** — `PYTHONUTF8` in build scripts, `reloc_gate` vs pristine + eligibility, disc twins for `untranslated`/`subst_gate`, `engine_syntax` baseline.
- [ ] **Name-shift / page-break edge cases** — low-priority edge probes (`build/page_lines_gate.py`, `build/name_field_gate.py`).
- [ ] **RUN+SELECT bank-$6A hook** — cold-boot load verified; in-tent trigger test pending.

## Recently closed (`s86`–`s86h`)
- [x] **MENU-NAMING-POLISH (`s86d` / `s86h` / `s86i`)** — bank-`$7F` narrow proportional VWF font + 177 full item names (`<= 72 px` total advance, `Holy Flame Blade` = `71 px`) via `$7AC0`/`$C9A0`, with `ITEM_MODE`/`PTR` at `$C67B..$C67D` (no collision with `subs.asm` `$C672..$C674`).
- [x] **C5/C6/C7 SWEEP (`s86g`)** — 44th HUD banner (`Utopia`), `Trip Cape`, 5 racetrack `$353E` names, 77 battle `$354E` direction hooks (`bdir@$C680`), and 7 `C7` corpus items.
- [x] **APPEARED-ON-SCREEN / SAVE-UI / RELOC-HARDEN (`s86`–`s86f`)** — bank-`$69` enemy-name trampoline (`297` names), Charm/Save UI verified, `reloc_budget`/`reloc_eligible`/`reloc_pump_only` gates green.
