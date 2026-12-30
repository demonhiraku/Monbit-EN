# Text byte classes — what each byte in a string means  [measured 2026-12-05]

Decoded from the shipped Japanese image and verified byte-for-byte in `build/cdram_disasm.txt`.
This file exists because three gates disagreed about `[NN]` vs `@[NN]` and one of them was reading
its own output back (see §4). Everything below is cited; nothing here is inferred.

## 1. The dispatch, in the drawer

| range | meaning | evidence |
|---|---|---|
| `0x00` | string end | `$7471 bne $74DB` falls through only for 0x00 |
| `0x0D` | line break | `$746F c90d` / `d068` -> `$74DE` |
| **`0x10..0x19`** | **digit glyphs ０..９** | `$746B c910 / b008` -> `$7477 c91a / b011` -> `$747B`: `sta $f8; lda #$3F; clc; adc $f8; sta $f8; cla; adc #$82; sta $f9` — builds SJIS `82/(3F+code)`; cp932 `0x824F..0x8258` = ０..９ |
| `0x1A..0x1F` | 6-entry punctuation table | `$748C c920 / b012` -> `(b-$1A)*2` into `$750C/$750D`; table `81 40 81 49 81 48 81 5B 81 75 81 76` = 　！？ー「」 |
| `0x20..0x7E` | ASCII | `$74A2 c9a0` falls through |
| `0x80..0x9F` | Shift-JIS lead + trail pair | `$74A2 c9a0 / b01c`; pair drawn via `$7877` -> BIOS `$E060` |
| `0xA0..0xFF` | DTE code | the 96-code table at `$DE00` (bank `$68`) |

## 2. Substitution is a 3-byte marker, and it has exactly 8 slots

- Handler `$75DF` matches `81 97 NN`.
- `$763D lda $7658,y` indexes the pointer table at `$7658` = **8 entries**: `3E35 4E35 5E35 6E35
  7E35 9536 9E36 A736` = `$353E..$36A7`. Slot = `NN - 0x10`, so **only `0x10..0x17` are legal**.
- `$7613`: `lda (zp),y / sec / sbc #$10 / asl a / tay` — **the index is not bounds-checked.**
- The only other accepted payload is the 4-byte letter form `81 97 82 xx` with `xx` in `6C/70/63/72`
  (Ｍ/Ｑ/Ｃ/Ｓ, compare table `$7668`).

### What an out-of-range index does
| marker | index | reads | result |
|---|---|---|---|
| `@[18]` | 8 | `$7668/$7669` = `6c 82` | pointer `$826C` — **outside work RAM** |
| `@[19]` | 9 | `$766A/$766B` = `70 82` | pointer `$8270` — outside work RAM |
| `@[93]` | `$83` -> `asl` wraps 8-bit to 6 | `$765E` | **silently substitutes slot 3** |

So a widened bound is not a harmless allowance: it turns a typo into a wild pointer or a silently
wrong value. `build/gate_sweep.py` / selftest `marker-range` keeps `0x10..0x17` and should.

## 3. Notational convention (what the ledger tokens mean)

| token in a draft / corpus | emitted | note |
|---|---|---|
| `·NN·` (JP ledger) | raw byte `NN` | a digit is written as one byte, so `·15··10··10·` is the run `５００` |
| `＠·NN·` (JP ledger) | marker `81 97 NN` | the substitution form |
| `[NN]` (English) | raw byte `NN` | `dte_compress.enc_body`: "[hex] raw". `[1B]` = in-string terminator (9,567 rows) |
| `@[NN]` (English) | marker `81 97 NN` | 2 hex digits; `@[819718]` is the long form the canonicaliser writes |
| `{1A}` `{1B}` `{1E}` | markup | dropped / structural, handled by the writer |

Proved on the disc: `0X4B33C2` JP `·15··10··10·ゴールドで` is shipped as `[15][10][10] gold`, while
`0XDD5A90` JP `＠·10·コ−スの券だね` is `@[10]course ticket.` And `81 97 18` occurs **0 times** in
Track 2; the four `81 97 19` hits are all inside high-entropy binary regions, never a text body.

## 4. The gates that were wrong, and why

1. **`box_budget.canonical_from_hex`** rendered every unhandled raw byte as `@[%02X]`, so a digit byte
   `0x18` came back as `@[18]` — **the marker-range gate was flagging the canonicaliser's own
   output.** Now emits `[%02X]`.
2. **`prose_lint`'s `bare_marker`** matched `\[[0-9]{2}\]`, i.e. the whole digit passthrough. The
   260-row count that justified the rule was largely false positive. Now only `0x20+`.
3. **`build/tr/validate_fidelity.py`** rejected bare `[10]..[19]` in lane proposals; it rejected 23
   valid ones before this was decoded. It now allows the `0x10..0x1F` passthrough and enforces the
   measured prohibition instead: an encoded `81 97 NN` with `NN > 0x17`.

**Rule this leaves behind:** when a gate and a decoder disagree, decode the handler before widening
*or* narrowing a bound. Two of the three "marker" defects this week were the gate.

## 5. How this was found

A translation lane wrote `[18]`/`[19]` in 4 rows (0X131CA9, 0X131D4A, 0X131E3A, 0X131BE6). Their
Japanese is a digit run (`1a 19 10` = ９０), so the lane was right and the validator was wrong.

## 6. Session 30: the rule the decode had to reverse (252 rows)

Decoding the classes disproved the *other* direction too, and that one had already shipped. Session 29
applied 258 rows of "a bare `[NN]` becomes `@[NN]` where the same offset's Japanese carries `·NN·`" -
exactly backwards: in that pairing the Japanese is the LITERAL digit and the bare token is its faithful
form, so each `@` turned a drawn digit into a drawn slot value.

Measured (`build/tr/byte_class_audit.py --all`, 17,209 rows): **252** rows paired a JP literal with an EN
marker and no JP marker of that value; 82 more were correct all along (count-neutral swaps the audit's
count check could not see, plus ASCII-digit spellings), and 196 were a record cut mid Shift-JIS pair
(`·81·` = half of a final `…`: in 187/187 occurrences the record's own length ends right after it, so the
English must NOT emit `[81]`).

What changed, and why each one had to:

| site | was | now |
|---|---|---|
| `build/tr/apply_lane.py` | `BARE = [0-9]{2}` - rejected every `[10]..[19]`, i.e. demanded the wrong form | `[20]`+ only; `--demote` proves a pure `@` removal (mirror of `--mechanism`) |
| `build/tr/jp_en_audit.py` | counted `·NN·` vs `@[NN]` - a one-for-one swap kept the count | delegates to `byte_class_audit.analyse()`, so the two tools cannot disagree |
| `build/tr/validate_fidelity.py` | already fixed in session 29 (bare 0x10..0x1F legal) | unchanged |

Audit effect: `vars` **409 → 105** (the real losses: 99 `DIGIT_LOST` + 6 `MIXED`), total flagged
**717 → 435**. Byte effect per fixed row: `@[NN]` (3 emitted bytes) → `[NN]` (1), so a repair only shrinks.

A wording pass then repaired 73 of those 105 rows (two Gemini lanes, 86 repairs: 67 gate-approved +
6 hand-approved + 1 hand-rewritten) and the numbers are now **`vars` 49, total 379**: 28 `DIGIT_LOST`,
17 `DIGIT_MISMATCH`, 4 `MIXED`.

### The gate that keeps it from coming back
`build/tr/byte_class_audit.py --all --ratchet build/gate_baselines.json` is a `gate_sweep` gate now
(14 gates). Baselines: `literal_became_slot` 0, `slot_became_literal` 0, `slot_dropped` 0,
`slot_invented` 0, `digit_lost` 28, `digit_mismatch` 17, `mixed` 4. `--self-test` runs 10 synthetic
JP/EN pairs so a regex edit cannot drift silently, and a decoded-JP cache keeps the gate at 0.4 s.

`DIGIT_MISMATCH` is new and worth knowing: the Japanese spells a number with literal byte tokens
(`·13··16·` = '36') and the English wrote a different number ("13-16"). It fires only when the English
wrote digits at all, so a row that says the number in words is not judged.

Corpus after: 11,821 markers in six values (`10`..`15`, zero `>0x17`), 10,187 bare tokens of which 9,564
are the `[1B]` terminator and 623 are digit bytes. `marker-range` still matters - it polices `@[NN]`
legality, and it is what reverted 17 rows of the campaign while it ran.

