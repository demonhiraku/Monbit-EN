# Is this string actually DRAWN? — two cheap negatives that settle it

Written after a corpus row (`0x08E1F7`, `アラ{1A}` → `Ara{1A}`) turned out to be a byte-shape
artifact inside compiled 16-bit x86 that Hudson shipped as data. The project had carried it as an open
defect for a session because the question was framed as "we might be writing into code".

## 1. Pointer search — nothing is reachable without a reference

A pointer-driven text engine cannot draw bytes it is never handed. Search the whole image for the
target address in every form the engine uses, and **compare the count against chance**:

| form | bytes | why |
|---|---|---|
| 16-bit CPU address | `lo hi` | the usual in-bank pointer |
| banked pointer | `lo hi bank` | CDRAM / card-RAM references |
| big-endian / segmented | `hi lo …` | some toolchains and table formats |

Chance rate for a specific 2-byte pair in an N-byte image is `N/65536` — **≈916 occurrences in a 60 MB
track**. A count *below* that is not a signal, it is noise with a story attached. Measured on the Monbit
track: `F7 E1` occurs 172 times (below chance), `F7 E1 08` once, `08 E1 F7` zero times, and the single
3-byte hit sat inside instruction bytes rather than a table.

Read the context of every hit before believing it: a pointer table shows even, regular entries; a hit
next to `cmp`/`mov` immediates is code that happens to contain the bytes.

## 2. Slab coverage — was it ever in RAM?

The loader copies **contiguous disc ranges (slabs)** into CDRAM, so a region that appears in **none of
the measured slabs** can never be addressed by the drawer in those states. `build/tr/slabs.tsv` holds one
row per (state, slab) with `u_lo..u_hi` in **user-flat** space:

```
u(off) = (off // 2352) * 2048 + (off % 2352 - 16)      # 16 <= off % 2352 < 2064
```

Measured: the offset's user-flat position was inside **0 of 307 slabs** spanning 23 captured states.
Raw-offset comparison is wrong (the loader strips the sector overhead) and a delta-consistent span is not
proof — byte-verify it.

Both negatives together — nothing points at it, nothing ever loads it — are decisive without capturing a
screenshot.

## 3. Corroborating tells

- **It is the only text-class row in a large window.** One lone "string" inside 44 KB of a contiguous
  compiled blob is a scan artifact; a real table has neighbours.
- **The "body" is an instruction pair.** `74 DC` = `JZ`, `3D 1A 00` = `CMP AX,1Ah`. The `1A 00` a
  marker-less walk keys on is the *immediate operand*, and the original toolchain used `#13`/`#26`/NUL as
  its own line/end markers — identical to the game's `0x0D`/`0x1A`/`0x00` tag bytes. Shape cannot
  separate them, which is the same reason ~85 % of this disc's bytes decode as plausible kana.
- **A same-kana run elsewhere is often not a sibling.** The second `74 DC 3D` occurrence sat above the
  measured `0xE10000` text line, i.e. in compressed data, and was booked by no ledger — so dropping the
  artifact loses no real string.

## 4. What the answer changes

- The write is real and lands (`74 DC 3D 1A 00` → `41 72 61 1A 00` in the built image), so it is not a
  filter that silently skipped; it must be removed at the source draft and the corpus re-snapshotted.
- "We are writing into code" was the wrong framing: nothing on this hardware executes x86, and the block
  is never loaded. The correct framing is **unclaimed data that no game code references** — still worth
  not writing into, but a different fix and a different risk.
- A gate whose verdict says "inside x86 function" should say what it means: *inside a compiled foreign-
  toolchain blob that nothing references*. The verdict is right, the reason misleads the next session.
