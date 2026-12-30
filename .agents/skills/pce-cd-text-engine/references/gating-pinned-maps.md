# Gating a map that was harvested from traces

Runtime evidence is the only way to find code reached through pointers, but a map derived from traces has a
failure mode that byte-level gates do not catch: **it can silently shrink, and every row it loses is a
check that stops running while the gate still prints PASS.**

Measured on Monbit (2026-12-06): a 9-site / 35-pair dispatch map was regenerated from one better trace and
came out 9 sites / 22 pairs. The gate that validates the map against the image passed, because 22 rows of
22 checked fine. Thirteen real checks had disappeared.

## Rules

1. **Union every trace, never regenerate from "the latest".** Two traces of different routes overlap but
   neither contains the other: the warm trace had 13 (site,target) pairs the cold one never reached, and
   the cold one had 4 sites the warm route never executed. Merge with `Counter.update()` per site and
   write the union.
2. **Put a floor in the gate, not just in the generator.** `MAP_FLOOR = {'sites': N, 'pairs': M}` checked
   at the top of the report; fail with "the pinned map has shrunk below its floor — re-harvest and UNION;
   do not lower the floor". Raise the floor when a harvest legitimately grows; never lower it to make a
   build pass.
3. **Prove the floor fires before you trust it.** Copy the pinned file, `head -12` it, run the gate with
   `--map` pointed at the copy, and require a FAIL. A ratchet you have only seen pass is decoration.
4. **Ratchet coverage too, separately.** A census of "every indirect jump in the image" vs "every site the
   map resolves" is the honest coverage number (Monbit: 7 of 29 = 24 %). Gate it as a floor so a rebuild
   cannot quietly lose a route.
5. **Pin the unresolved sites as declared rows.** A static scan can prove a `JMP (abs)` exists, its opcode
   and its operand — not its target. Those rows catch a moved pointer even when no trace ever reached it.
   Keep targets empty rather than inferred; a statically invented target is a guess that poisons the map.
6. **Report the banks you cannot see.** Sites in banks with no anchored base are invisible to every gate.
   Say so in the tool's CANNOT-SEE list; an unanchored bank is the next session's anchor task, not silence.

## Archiving the evidence

CPU traces are 0.5-1 GB of text and compress about 20:1. Keep them gzipped under a git-ignored archive dir
(`build/archive/traces/`), never raw, and write a **tracked** note recording per file: raw size, gz size,
sha1, the route it covers, and what it is the only evidence for. Delete a trace only after its unique
findings — **including negatives** ("zero stores to $7747 in 6.5 M instructions, because the bank is still
zeros at the title screen") — are written into a note.

## Pitfall: gates that only ever read the artifact

A gate shaped "check the image against the map" can never detect that the *map* is stale or truncated.
Every pinned artifact needs three checks: content matches the image, size/count meets a floor, and the
floor has a demonstrated failure path.
