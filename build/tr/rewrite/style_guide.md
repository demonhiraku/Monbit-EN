# Monbit rewrite style guide (Phase 2, s74)

Scope: every English row the rewrite emits (`build/tr/rewrite/final_en.tsv`, English column only).
The JP table (`units.tsv` col 3) and the unit registry stay untouched. Enforcement: `style_gate`,
`name_canon_all`, `name_presence` (see `gate_sweep.py --list`).

## 1. Faithfulness and space (the maintainer, 2026-12-17)

- Carry the same content and context as the JP: who speaks, to whom, what happened, names,
  numbers, items, directions, tone.
- Rewording for space is allowed; machine trimming, word dropping, and deleting a fact are not.
  A unit that still cannot carry its content after honest rewording is relocated (Phase 4,
  bank `$85` dialogue only) or escalated in `rewrite_notes` — never silently shortened.
- Keep the JP register: the game mixes brisk NPC chatter, child talk (ブン, イムカ, トーイ),
  formal priestly speech (大神官), and boisterous villains. Match the voice, not the grammar.
- Nothing in the JP is decorative: ね/よ/さ/な carry tone; render the tone, not a particle.
- No added jokes, memes, modern slang, or fourth-wall asides.

## 2. Names (the single source of truth)

- `build/tr/rewrite/canon_names.tsv` is the only name list. In prose (dialogue, records, descriptions,
  UI sentences) every JP mention of an entity carries the row's full `en`; the approved `short_en`
  (byte-budgeted menu label: item menu, spell grid, 6-cell HUD banner, enemy record) is used ONLY in
  those menu-table units (540 rows). Item descriptions open with full `en`, never the menu label.
- Do not respell, re-abbreviate, or translate a canon name in passing. Every legacy variant that
  the board marks `forbidden_variants` is a gate failure (variant finding).
- Where the legacy English is consistent, it is the canon (the maintainer's ruling). the maintainer approved
  every proposed name on 2026-12-19; a new open question is marked `needs-user` (use the board's proposed
  `en` until decided).  See `build/tr/rewrite/canon_review.md`.
- No romaji of meaningful common words (e.g. a place named after a mountain is the mountain's
  English name if it is obvious and fits); no invented honorifics.

## 3. Honorifics and address

- No Japanese honorific suffixes in English: no `-san`, `-chan`, `-sama`, `-dono`, `-kun`, `-senpai`.
  **One exception (the maintainer, 2026-12-19): when Gheel's minions speak to him, ギール様 is `Gheel-sama`.** Talking about
  him to someone else stays `Lord Gheel` / `Evil Emperor Gheel`. The lines are in `style_allowlist.tsv`; `style_gate`
  fails `-sama` anywhere else, and fails a listed line that lost it.
- No `Mr.`, `Mrs.`, `Ms.` (gate rule `honorific-title`).
- `Lord` / `Lady` are allowed only when the JP uses さま/どの/おじょうさん as a rank or a
  courtly address (legacy: 39 `Lord`, 5 `Lady`). `おじょうさん` as casual address → "miss" or
  "young lady" is fine where the speaker is being familiar, not feudal.
- `大神官` → `Great Priest`; `邪王` → `Evil King`; `邪帝` → `Evil Emperor` (board rows).
- Exceptions, if any, are recorded per unit in `build/tr/rewrite/style_allowlist.tsv` with
  `approved=yes` (the maintainer's approval); the gate skips only approved rows.

## 4. Terms and recurring lines

- `build/tr/rewrite/glossary.tsv` holds the frozen UI labels (do not change), the recurring
  terms, and one canonical template per battle/system message family (>1 legacy shape).
- Use the frozen labels' English when a dialogue line names the same thing: 念波 `Psi`,
  まじない `Charm`, 経験 `EXP`, かまえ `stance`, 先制攻撃 `strikes first`, 現れた `appeared`.
- Country seals (s75): ユーアの印 `Yua's seal`, オースの印 `Aus's seal`, カリアの印 `Karia's seal`,
  アメリの印 `Ameri's seal`, シーアの印 `Shia's seal`; モンビットの印 `Monbit seal`;
  コマ要塞 `Koma Fortress`. Titles are part of the name: 邪王エロー `Evil King Ero`,
  邪王バーブ `Evil King Baab`, 邪帝ギール `Evil Emperor Gheel`, 大神官 `Great Priest`.
  `rewrite_terms_gate.py` enforces every listed term on prose units whose JP names it.
- Keep substitution codes intact: `@[10]`..`@[17]` only; `[1B]` is the terminator; `{1A}`
  is the line-break token, `{1E}` the page break (0x1E), and a bare `\n` in the JP text is the
  newline escape — copy the JP markup shape unless the row's constraint says otherwise
  (`display_constraints` col 10). Never add a `{1B}` where the frozen corpus has none.
- Item descriptions open with the full item name alone: no `@[10]` (the short menu name) and no bracketed
  reading (the maintainer). `＠·10·（＠·12·）` becomes `@[12]`. `rewrite_markers_gate.py` enforces it.

## 5. Formatting

- ASCII only in English text (gate rule `raw-japanese` for kana/kanji leaks).
- Fit the row's budget from `units.tsv` `display_constraints` (col 10): `max_slot=N` = image byte
  slot (prose/record/UI rows); `max_cells=N` = menu budget (item = the JP entry's byte length,
  spell = 6, enemy = 13); `jp_lines=N` = the JP original's drawn-line count (descriptive metadata,
  not a cap — the box holds 5 drawn lines per page and wraps/paginates; `dte_fit` 188 px/line).
- Never break a canon name across `{1A}` unless the line break falls at a space the wrap can
  take; names like `Great Priest` are one concept and must stay readable.
- Ellipsis: `...`; do not add spaces before `!`/`?`; no em dashes unless the JP uses one.
- Numbers and units as digits where the JP uses digits; keep counter meanings (人/匹/本) as
  natural English counters.

## 6. Workflow facts the rewrite lane must know

- Target file: `build/tr/rewrite/final_en.tsv`, columns `unit_id`, `class`, `en`, `source`, `ok`
  (written by `python build/rewrite_lane.py compile` from `lane/out/*.json`). The gates read it
  automatically when present, or accept `--work <path>`.
- One row per `unit_id` from `units.tsv`; missing ids are an error (coverage is Phase 3 exit).
- Phase 3 workflow (s75): `python build/rewrite_lane.py prep | run --workers 8 | compile`; review
  `python build/rewrite_review.py prep | run --workers 8 | aggregate`; after any `final_en` edit,
  re-run `prep` and clear `review/out/*` or `fidelity_gate` fails. Terms gate
  `python build/rewrite_terms_gate.py`; marker gate `python build/rewrite_markers_gate.py`;
  handoff: `build/tr/handoff_s75.md`.
- `build/tr/rewrite/canon_names.tsv`, `glossary.tsv`, `units.tsv` are read-only inputs; do not
  edit them from a translation lane. Propose board changes in `canon_review.md` or `TASKS.md`.
