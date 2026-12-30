# Opcodes — what the shipped helper code uses, and what `cpu_sim` can run

`build/cpu_sim.py` is a **subset** HuC6280 interpreter: 126 of 256 opcodes. "Subset" is only honest if
the coverage is *measured against the code we intend to execute*. `build/opcode_census.py` does that
measurement; this note records the result.

## The census (2026-12-06)

```
python build/opcode_census.py            # per-routine table + the union of missing opcodes
python build/opcode_census.py --missing  # just what to add to cpu_sim.OPS
python build/opcode_census.py --routine advstride --strict
```

| routine | at | size | distinct ops | implemented | missing |
|---|---|---|---|---|---|
| `decoder` (DTE) | `$C710` | 57 B | 16 | **16** | 0 |
| `advstride` (T2 digit stride) | `$C960` | 38 B | 12 | **12** | 0 |
| `advance` | `$C7B0` | 30 B | 10 | **10** | 0 |
| `shift` | `$C750` | 80 B | 25 | **25** | 0 |
| `glyph` (disc glyph fetch) | `$C800` | 335 B | 38 | 37 | 1 (`$FF`, data) |
| `dispatch` (renderer index) | `$CD00` | 62 B | 17 | 14 | 3 (table bytes) |
| `install` (boot installer) | `$CA00` | 123 B | 14 | **14** | 0 |
| `tramp` (page-1 bootstrap) | `$7915` | 38 B | 13 | 9 | 4 (`$43`/`$53` = tma/tam) |
| `labels` (name-entry painter) | `$A500` | 296 B | 27 | 22 | 5 (`$78`+…, see below) |
| `name` (name writer) | `$D400` | 70 B | 19 | **19** | 0 |

Sources: the assembled `build/helpers/*.bin` (the bytes `patches_gate` proves are in the disc) plus
`dte_patch.decoder()` and `patches_gate.EXPECT_ADV`.

## What is still missing, and why it is acceptable

After this census the only opcodes not implemented are:

- **`$43` TMA / `$53` TAM** — MPR bank mapping. Deliberately out of scope: `cpu_sim` has no paging, so a
  caller places the bank at its CPU window instead. A routine whose *job* is to map banks (tramp,
  dispatcher prologue) cannot be simulated until that changes.
- **`$FF`, `$5F`, `$C7`** — not code. `$FF` sits after `glyph`'s RTS; `$5f c9`/`4f c7` at `$CD2A` are the
  dispatcher's **target table** (`TGT_IDX6`, entries stored as target−1 → `$C960-1 = $C95F`).
- `$78` SEI in `labels` was implemented in the same pass; the labels routine's remaining gaps are stack
  and flag forms that only appear in its cursor path.

## The trap this census exists to avoid

A **linear sweep of the whole bank** (`$C000-$DFFF`) is worthless: it decodes the 96-code DTE table at
`$DE00` as instructions, starts mid-routine wherever a routine has no alignment, and it runs past every
`rts` into the data that follows. The first version of this census reported **45 missing opcodes** on the
bank; nearly all were table/padding bytes. The tool therefore sweeps **per file from offset 0** and
treats a `00` run as linker padding, not `brk`.

## The dynamic census agrees with the static one

`sim_decoder_check` executes exactly **16 distinct opcodes** over all 17,202 record bodies, and the static
census of the 57-byte decoder says **16** — same set, all implemented. When the two disagree, the static
one is missing a path (a poisoned/branchy variant) — a useful signal, not noise.

## Adding a routine to the simulator

1. `python build/opcode_census.py --routine <name> --strict` → add whatever it names to `cpu_sim.OPS`
   (and the matching `_op_*` method — the interpreter raises on an unknown opcode by design, so a
   forgotten method fails loudly rather than silently doing nothing).
2. `python build/cpu_sim.py` → 7/7 self-test still passes.
3. Write the check in the shape of `build/sim_decoder_check.py`: take the bytes **out of the built disc**,
   run them, compare against the model, and add a `--poison` that mutates one routine byte in memory.
4. Wire it into `selftest_build_tools` and add its `--poison` to `gate-selftests`.

Rule of thumb from `build/notes/ops.md` §Prior-art rules 3: if a check's reference is another one of our
models, the check cannot catch our model being wrong.
