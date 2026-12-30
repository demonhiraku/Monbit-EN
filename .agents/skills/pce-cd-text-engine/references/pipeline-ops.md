Verbatim split of the old SKILL.md's pipeline-operations material: prior art to check first, corpus freeze, savestates, TSV page tokens, the full-width marker, lane hygiene.

## Check for existing work first

Before writing tooling, read these — they cover the same ground:

- **`pepasjc/snatcher-translated`** (`pce/` = Snatcher CD-ROMantic, a shipped PCE CD English patch).
  Closest analogue: same box model, three rows a page. Take `pce/tools/pcedict.py` first — a
  **per-module dictionary on CELLS** (not characters), with the decoder stub that makes a row-`0x84`
  code with lo `0x41..0xFF` "insert entry k". A reference costs 1.5 bytes and each cell it replaces
  cost 1.5, so a run of n cells seen m times saves `1.5(n-1)m`; working on cell pairs keeps row
  widths unchanged. Also `pce/translation/README.md`: control codes (`<nl> <wait> <end> <cmdN>`) cost
  **no cell**, and a row of exactly 18 cells wraps by itself — check whether a game's tags are free
  length before budgeting them. `pce/tools/pcecd*.py`, `pce_stitch.py`, `opencards.py` cover CD
  alignment/CD-DA/track stitching and System Card inspection.
- **`minhnhattonthat/translate-retro-game`** (`skills/translate-retro-game/`) — a whole fan-translation
  playbook with scripts worth running before writing your own: `scripts/boxes.py` (box gate: every
  text group needs a measured box **and a screenshot proving it was seen**, English must fit
  `line_max`), `scripts/jp_left.py` (leftover-Japanese scan; `--orig` reports only runs unchanged
  from the original — the right shape when the game's kana share bytes with ASCII and a byte scan
  cannot tell them apart), `scripts/qa_gate.py` (screenshot manifest with per-sheet sha1 + verdicts,
  so changed pixels invalidate a pass), `scripts/record.py`/`replay.py` (emulator input tapes),
  and the method docs `skills/translate-retro-game/references/{pipeline,emulator-qa}.md`.
- **`suppertails66/emdrtools`** — Emerald Dragon (PCE Super CD-ROM²) *full-source rebuild*: strings as
  `.inc` asm tables, fonts, `discaster/`+`libdiscaster/` to rebuild the disc, `libpce/`, and
  `blackt/` (`TThingyTable`) for table encode/decode. Reference for a rebuild pipeline when in-place
  patching is not possible.
- `dshadoff/SYSCARD_Translatefont` — documents `EX_GETFNT` and ships an 8x12 / 8x16 ASCII font plus a
  patched System Card (adds `$FF = 2|3` for ASCII). Use its font; it is already correct.
- `second-save/tengai-makyou-2-pce-cd` and `...-psp` — Mesen2 Lua scripts for real work:
  `tools/debug/msg.lua` (force a message), `tools/lua/msgwho.lua` (log who prints),
  `tools/debug/goto.lua` (walk to an NPC by RAM position, then talk). Also `docs/re/notes.md`.
- `Fabiano-Gelain/YsRecomp` `docs/ys_bios.md` — BIOS entry-point catalogue (counts, RAM touched).
- Established solutions for half-width Latin: either supply your own font (Ys, Monbit) or patch the
  System Card (dshadoff). There is no ASCII code path in the game text engine.

For HuC6280 disassembly: `r2` has no 6502/6280 architecture and Ghidra ships only base 6502, both
mis-decode 6280-only opcodes. Use capstone (`CS_MODE_MOS65XX_W65C02`) plus hand-decoded extras:
`ST0/ST1/ST2`, `TAM/TMA`, `CLA/CLX/CLY`, `SXY/SAX/SAY`, `CSL/CSH`, `BSR`, `TII/TDD/TIN/TIA/TAI`,
`TST` forms. Better: the **`TiCoKH/Ghidra_HuC6280`** processor module (drop its `Ghidra/Processors/HuC6280`
into the Ghidra install's `Ghidra/Processors/`) gives real HuC6280 disassembly including the MMU
`TAM/TMA` and block-transfer instructions. For assembling/re-inserting HuC6280 bytes, **WLA DX**
(`wla-huc6280` + `wlalink`, Windows binaries on the GitHub releases) is a proper cross-assembler — use
it to cross-check any hand-assembled bytes (an independent assembler catching an opcode/offset error
is worth more than a Python model that re-implements your own asm).

**If you use `pceas` (MagicKit / the authentic HuC assembler) instead, two syntax traps assemble
WITHOUT an error into DIFFERENT bytes** — lifted from `buranko-kun/snatcher`'s `tools/lint_pceas.py`,
which is worth running over any pceas source before trusting it:

* **Indirect modes need `[ ]`, never `( )`.** `lda ($XX),Y` is parsed as `abs,Y` and emits 3 bytes
  where the HuC6280 indirect `(zp),Y` is 2. Same for `lda ($XX)`, `lda ($XX,X)`, `jmp ($XXXX)`.
  Write `lda [$XX],Y`.
* **`tam` / `tma` take the MPR INDEX (0..7), not the bitmask the instruction encodes.** Every note in
  this file that says `tam #$20` (= MPR5) must become `tam #5` under pceas; `tam #$20` is rejected.
  The bitmask form is what the *opcode byte* holds, not what the assembler wants in the operand.

Text compression: digraph **DTE/MTE** is the standard field technique for tight English budgets — a
1-byte code expands to a 2-char (or N-char) sequence via a lookahead stack / pending char (either
"render char1 + decrement pointer" or "hold pointer with advance=0"). References worth stealing from:
`KodingBTW/hexstring` (`src/analizer.py` `multi_length_mte_counter` — multi-length MTE optimizer, gain
= freq×(len−1), anti-overlap), `danielburgess/SFCRetroTools` (`find_digraphs`/`build_dte_table`/
`savings_estimate`), `Simopich/unbound-translator` (`docs/DTE_DIGRAPH_SPEC.md`).

## A stale corpus freeze re-merges into a different corpus

Before any "rebuild just for this code fix", prove the frozen work set still reproduces:
`rec_assemble` copies `build/tr/corpus.tsv` to the work set and refuses a stale freeze
(`corpus_snapshot.py fresh`). Re-freezing is **not** a no-op maintenance step: on Monbit it re-merged
**867 rows** with different page/line breaks (the FIT-TAIL class) — a corpus change nobody reviewed,
which a code-only build would ship silently under the code fix's name. `check` (snapshot vs work set)
and `fit-compare` (byte-identical fit/hex) both PASS on the committed pair, so the drift is only in
the re-merge. Diff the regenerated corpus against the committed one and get a decision on the
867 rows, or add a freeze-from-current-file path — never build through it.

## Savestates: two conversions before a libretro harness will take them

RetroArch writes `#RZIP` containers: magic `#RZIP` + version, ~20-byte header, then blocks of
`u32 compressed_size` + zlib data. Unwrap by walking the blocks.

Sizes differ between core builds (418,976 B from RetroArch vs 418,951 B for the harness core) and
`retro_unserialize` hard-rejects a mismatch. Both are mednafen var streams
(`u8 namelen, name, u32 size, data`), so rebuild into a known-good template by copying every var
that exists in both with an equal size — 240/240 copied cleanly in practice.

**Never patch emulated RAM by address arithmetic.** On PCE the CPU->CDRAM mapping differs per 8 KB
page (a code bank at `$4000` is CDRAM offset 0, while a script buffer at `$B9xx` sits at its own CPU
address). Locate patch sites by byte pattern instead; address arithmetic silently writes into code
and looks exactly like "the renderer does not redraw".

## Message text in a TSV that a fitter will page

If a page break is a token the fitter splits on, the token must sit on its own line (`\n{1E}\n`, i.e.
newline-backslash-n on both sides). Written inline (`now.{1E}I know`) the split never fires, the whole
message is treated as ONE page, the shrinker is asked to fit a 20-line block into a 4-line box, and it
destroys the row by word-trimming and re-paging. Ten hand-written rows were lost that way before the
format was checked; the fitter's own output is the reference for the exact spelling of the token.

## A name/variable marker is the FULL-WIDTH `＠` (`81 97`) + code, not ASCII `@`

Monbit's pump handler at `$75DF` tests `cmp #$81` / `cmp #$97` and substitutes a table entry or the
name buffer. ASCII `0x40` is drawn as an ordinary glyph, so `@[11]` paints as `@1` and `@M` as `@M`
while the JP (which stores `＠Ｍ` / `＠·11·`) shows the substituted text. Encode markers as `81 97 nn`
(3 bytes for `@[nn]`; 4 for the named forms: `81 97 82 6C` = Ｍ, `82 70` = Ｑ, `82 63` = Ｄ — the
SJIS FULL-WIDTH letter, not ASCII; `'M'.encode('cp932')` is just 0x4D and draws literally).
**Keep a marker ATOMIC through both encoders:** the greedy loop must copy all 3/4 bytes without
pairing, and the DP's reconstruction must append the whole raw token — a reconstruction that appends
one byte per token silently drops the marker's tail while the pick table still looks right (the 'l'
of `82 6C` is 0x6C and pairs with the following comma if you let it). **And the residue gate must scan
the BUILT run when a page-bounded record was written flat:** `strict_scan`'s n comes from the JP page
break (`0D 1E`), but the writer replaces that break with text, so a whole 4-byte marker at the old
boundary reads as a split SJIS pair (`resid@31:81`, 0x22C2C0). When the built body no longer has the
separator, extend to the built body's own `0x00` before the residue check. The substituted name buffer
holds kana on Monbit (kana-only name entry), which an ASCII font cannot draw — a separate fix from the
marker encoding. Teach the residue gate to skip the sequence (else every
marked row reads as SJIS residue), and expect the fitter to re-fit the rows that grow.

**A body that ends at a sector edge may be TWO messages.** Monbit's `0x2333A1` ends on the last user
byte of its sector; the text continues at `0x233500`, the first user byte of the next sector, as a
separate marker-less message. A `0x00` at the sector edge does NOT remove it — the script chains to
that message and the box shows its untranslated junk. Translate the second message in place as a
marker-less row. **The seam has no implicit space:** the JP record's own trailing slack was the
separator, so an English row that fills its slot exactly joins the two boxes as `kings.The people`;
leave one byte of slack (a single space) or the words run together. Verify the seam on screen — the
gap is invisible to the byte gate. A *boundary-terminated* record (`reinsert.slot_spec` → `b'END'`)
fills its sector's user area to the last byte; the 4 bytes past that edge are the next sector's EDC,
not text — extending a slot into them corrupts EDC and does not lengthen the drawn message.

## Lane hygiene when polishing a draft class (measured, Monbit session 10)

- **Score every chunk; the run's exit code tells you nothing.** `tr_api.py` exits 0 on a partial pass
  (it writes accepted + rejected rows and returns 0 when a chunk produced anything). On one 110-row UI
  pass the free groq lane went 12/12, 11/12, 5/12, 1/12, 3/12 — the collapse was 429s, visible only in
  each chunk's `clean N/M`. Print the per-chunk count and read it before believing the pass.
- **Pool only VALIDATED answers, in a monotone store, and regenerate the residual from it.** A retry
  pass writes the same chunk file back, so scraping "the newest out/*.tsv" silently trades good rows
  for worse ones: a third pass over 7-row chunks returned **0/7 twice** on the same rows a second pass
  had already answered. Keep `offset src_bytes en` of passing answers only, never delete an entry, and
  build the next work file from the survivors (draft = best answer so far, not the raw MT).
- **More retries is not more yield.** The internal `CUT_NOTE` retry helps when the shortfall is exact
  (`over 1`/`over 2`) and hurts once the row is semantically unanswerable — stop at 2-3 attempts and
  hand the residual to a different lane or to yourself.

### Adding a Google/Gemini lane through the OpenAI shim

- Endpoint `https://generativelanguage.googleapis.com/v1beta/openai/chat/completions`, bearer
  `GEMINI_API_KEY`; the payload is the same `chat/completions` shape, so no separate client.
- It **400s on `reasoning_effort` and `chat_template_kwargs`** — strip both for this provider (the
  generic "retry once without them on 400" fallback works but costs a round trip per request).
- **Retry 503 the same way as 429.** "This model is currently experiencing high demand" was the answer
  for every `-flash` / `flash-latest` alias on a normal working day, while `gemini-3.1-flash-lite`
  served consistently at ~17 s per request (a reasoning build: a one-token answer also took 17 s). Give
  the call a 300 s timeout; the 120 s default is too short for a 20-row batch.
- **Retired names answer 404 with the replacement spelled out** (`gemini-2.5-flash` -> "use
  gemini-3.8-flash"). `GET /v1beta/models?key=...` (filter `supportedGenerationMethods` for
  `generateContent`) is the cheap way to find a live name instead of guessing from memory.

### Before a lane sees a UI string, read its disc bytes

A UI ledger's `ja` column is a DECODE, and these three shapes decode as plausible kana:

| shape | bytes | what it really is |
|---|---|---|
| already Latin | `4E 41 4D 45 20 49 4E` | the disc's own ASCII (`NAME IN`); the decode renders it `はぢのて、なは` and the lane is asked to "translate" English |
| cooked-row header | `21 <arg> … B0 38` | a record header; the drawn text starts 5-6 B later (`00 4C 6F 6A B3 <DTE> "kud  "`). Writing over the span destroys the record |
| table entry | `10 2D`, `20 10 24` | a 2-3 B member of a fixed-stride table (4/8 copies), not a string |

Measured on Monbit: **87 of 110 queued "untranslated" UI strings were one of these**, and only 23 were
real text. Test `bytes[off:off+slot]` (all printable ASCII? starts `21`? ends `B0 38`? slot <= 4?) and
book the reasons in a `*_nontext.tsv` with the bytes as evidence *before* spending lane calls — the
polish pass is what exposed it, and half the "translations" it produced for those rows were junk that
passed every validator (`[10]R`, `IGRO`, `MZ[12]S`).

### Slot arithmetic for tiny strings (measured by brute force)

- A named marker `@[NN]` costs **3** body bytes (`81 97 NN`); a bare variable `[NN]` costs **1**.
- 3 B slot + 1 bare marker leaves **2** characters (`[10]No`); 2 B + 1 marker leaves **1** (`[11]H`).
  Rows below that are not translatable — do not let a lane invent a fragment for them.
- The `empty-after-tags` rule (3 alphanumerics) counts a marker's **digits**, which is why `[15]N`
  passes and `No.` fails.
- `wide N` is 26 columns per line, so a full sentence in a 49 B slot must be wrapped with `\\n`; a
  hand-written line that fails `wide` looks like a budget failure but is a formatting one.
