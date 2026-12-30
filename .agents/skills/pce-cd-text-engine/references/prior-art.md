# Prior art: PCE-CD / TG-CD English text injection

Projects that solved the problems this skill describes, with the technique each one proves. Check
here before designing a new hook — every one of these is a worked, shipped answer.

## AuroraQuest-English (PC Engine Super CD-ROM2, 2026)
`github.com/ENjoyBlue2021/AuroraQuest-English`

- Translates dialogue, **battle messages, status/config screens and casino UI** with an 8x12
  half-width English font **plus a DTE compression hook on the HuC6280**.
- **Hooks THREE draw paths, not one** — the engine has separate renderers and each is patched:
  `0x68A6 jsr d1_new` / `0x68F6 jmp d1_entry`, `0x6BA5 jsr d2_init` / `0x6BA9 jmp d2_entry`,
  `0x6FED jsr d3_init` / `0x6FF5 jmp d3_entry`.
- The DTE table + renderer + `step_stream` live in a **resident engine bank (+$10, `$DAF0-$DFFD`)
  mirrored across Boot/Restore/Battle/Kotobuki**, so any scene can reach them; a `read_ptr_byte`
  MPR6 bank-switcher selects the caller's bank (modes 0-15). *This is the pattern when the hook
  routine must run in scenes whose bank mapping differs.*
- Pipeline rule worth copying verbatim: **deduplicate UI / battle / location / terminal strings —
  store one canonical entry and record every disc location.** (This is the defect class a project
  discovers as "the same JP text at two offsets, only one of them translated".)
- Player-name macro is opcode `0x08` -> `<HERO>`, i.e. the same idea as Monbit's `81 97` marker.
- `tools/huc6280_hook.py` is a symbolic HuC6280 mini-assembler that emits the patches; read it for
  hook-builder structure even if the addresses are meaningless for another title.

## snatcher-translated — PCE port docs (`docs/pce.md`)
`github.com/pepasjc/snatcher-translated`

- The PCE port draws with the System Card's 12x12 font via `EX_GETFNT`; the **glyph fetch itself is
  hooked** (`$6473`, hook at `$648C`) instead of any string routine.
- **Two letters per 2-byte glyph cell** ("pair codes"): a code in SJIS rows `0x88-0x98` is looked up
  in the module's own pair table (`[n u16]`, then `{glyph a, glyph b}` entries, glyph = ASCII-0x20),
  and the pair is composed into the 32-byte glyph buffer from a 6x12 half-width font the module
  carries. Result: **"an English line costs what the Japanese did"** — same density as SJIS.
- An **English flag** raised by a marker (`84 40`) and cleared at message init scopes the hook, so
  menus/labels that use other paths are unaffected.
- Because the hook is at the glyph fetch, EVERY renderer that fetches a glyph gets English; that is
  the cheapest way to cover "battle box draws through a different routine" without hooking each
  routine.
- Also carries: `asm6280.py` (HuC6280 subset assembler), `sim6280.py` (runs stubs against real module
  data), `huc6280.py` (disassembler) — all worth reading before writing another one.

## Detective Conan (WonderSwan Color) — engine-per-hook writeup
`github.com/mariovirgili/WonderSwanColor-AI_Translation` (release notes HIMConan)

- "**Look for the narrowest point the text passes through**" — one copy routine hooked plus a lookup
  keyed by ROM address translated the whole game without moving a single pointer.
- A **second text engine** (notebook/quiz/registration) had its own renderer and font and needed its
  own hook. Expect at least two engines in a text-heavy title.
- Packs two letters into one buffer word to keep the JP budget.

## psxrecomp STRING_TRANSLATION.md (PS1, but the taxonomy is exact)
`github.com/novapowers0/psxrecomp/docs/STRING_TRANSLATION.md`

- Names the failure mode: **"Two draw paths — only one is interceptable."** Message/dialogue text
  passes a *string pointer* to a formatter (hookable); HUD/title/menu labels are drawn *per glyph as
  sprites* (glyph index -> tile -> sprite), so a formatter-level hook can never reach them. The fix
  is a second hook at the per-glyph draw that remaps the glyph index.
- Notes that slots are padded with `81 40` (full-width space) so the existing per-glyph routine
  draws Latin — the same `8140` special case Monbit's `EX_GETFNT` wrapper checks at `$7877`.

## Reading order when a new title misbehaves
1. Find every routine that ends in a glyph fetch/blit; count them (expect 2-3).
2. Ask which one is shared by all of them — if the glyph fetch is shared, hook there and pack two
   letters per cell (snatcher pattern); density stays at ~1 byte/letter.
3. If the fetch is NOT shared, hook each path's init/entry (AuroraQuest pattern) and keep the DTE
   table in a bank resident in every scene.
4. Only then consider per-record re-encoding: one letter per cell costs 2 B/letter and overflows
   almost every slot (measured on Monbit: 316 of 17,210 rows fit); pair packing recovers ~25%
   (4,412 of 17,210) but still costs ~9.5 B/record more than DTE.
