# Revising translated text with a byte budget (lane job spec)

Measured on a real batch (2026-12-05, 191 rows, Gemini 3 Flash, free lane): told to "make each row at
least 2 characters shorter", the lane hit the target by **deleting function words** —

```
"was turned into a cat"        ->  "was turned into cat"
"by a curse from the sea!"     ->  " curse sea!"
"I entrust you with peace's"   ->  "I entrust you peace's"
"stuck in a pothole"           ->  "stuck pothole"
"Dracin grass to heal it"      ->  "grass heal it"
```

49 of 107 rows in the first batch were damaged; the second batch 8 of 84. Structural gates see none of
it: `{1A}`/`{1B}`/`{1E}` counts, line breaks, `@[NN]` markers and ASCII all survive, and the row really
is shorter. Only reading the text, or counting the language's skeleton, catches it.

## The guards, in the order they save you

1. **Function-word counter** (cheap, deterministic, catches this class): count
   `a an the of to in for by from with as at on into` before and after. Contractions drop at most one
   (`do not` -> `don't`); more than one loss = the sentence was broken to hit the budget. Reject.
2. **Pairing check** — `orig_en` must equal the current corpus text exactly. A lane working from a stale
   copy returns rows that look plausible and apply to the wrong slot.
3. **Token multiset** — same `{1A}`/`{1B}`/`{1E}` counts AND identity.
4. **Marker arithmetic** — you may ADD `@` to a bare `[NN]` (that is the job) but may not lose an
   existing `@[NN]` or change the set of marker numbers.
5. **Digits-only marker regex.** The project rule is `(?<!@)\[[0-9]{2}\]`. `[1B]`/`[1F]` are
   control-byte spellings, not variable markers; a hex regex rejects correct fixes.
6. **Independent fidelity check** on a second model: give it `ja`, `orig_en`, `new_en` and ask
   OK / LOSS / INVENTED / UNSURE per row, with "do not reward shortness" stated explicitly, and tell
   it the byte budget belongs to another tool.

## Prompt rules that prevent it

- "The budget is a budget, not a licence: **never delete a function word**, never drop a clause."
- "If the row cannot be shortened without losing meaning, SKIP IT and write why to a skipped file."
  (A lane with permission to skip produces honest output; one without it invents.)
- Give the failure examples above verbatim — models copy the shape of the examples they are shown.
- Do not ask for a numeric character target alone. Pair it with the forbidden operation.

## Where it lands

Lane output is text; bytes are always emitted by deterministic code. Apply into the **owning draft**
(the corpus is derived and re-snapshotted), then let the fitter be the final judge: a row that still
overflows goes back to the queue rather than being cut to fit.
