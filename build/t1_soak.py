"""T1 soak — is `$35B5` a safe home for the DTE decoder's half-pair flag?

Re-asserts, offline over every `.ggs` in `build/states_in/` + `build/scratch/`:

  * the WRAM byte the decoder writes is zero in every captured state. CPU `$35B5` sits in the
    `$2000-$3FFF` segment, mapped by **MPR[1]** — `$F8` in every captured state — so the byte is
    WRAM logical `$15B5`, **file `0x15CA`**. Both WRAM mirrors (`$15B5` and `$35B5`, i.e. MPR[1]
    `$F8`/`$F9`) are checked;
  * no code anywhere references `$35B5` — no `B5 35` (little-endian operand), no `35 B5`,
    no `B5 15` (the WRAM-mirror form) in either the 64 KB CDRAM or the 32 KB WRAM;
  * for contrast, the old flag `$353E` *is* referenced (the slot table at CDRAM `$7658` is one),
    which is exactly why it could not stay.

This is the soak half of T1. The live half (cold boot `build/_t1_probe.cue`, enemy name, and the
byte read at every `$75DF` return across two scenes) is a session step, not this script.

A nonzero byte or a reference means the address is NOT free: fall back to a dedicated 16-byte
carve-out plus a slot-table edit rather than a bare byte.

Usage:
    python build/t1_soak.py                  # all states, table + verdict
    python build/t1_soak.py --tsv build/tr/t1_soak.tsv
    python build/t1_soak.py -v               # per-state detail incl. where the old flag is referenced
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
WRAM_BASE, WRAM_SIZE = 0x00015, 0x8000
CDRAM_BASE = 0x008019
VRAM_BASE = 0x048C67

NEW_FLAG_CPU = 0x35B5
NEW_FLAG_WRAM = 0x15B5          # CPU $35B5 - $2000, with MPR[4] = $F8 (WRAM bank $F8)
OLD_FLAG = 0x353E

PATTERNS = {
    "B5 35": bytes.fromhex("b5 35"),
    "35 B5": bytes.fromhex("35 b5"),
    "B5 15": bytes.fromhex("b5 15"),
    "3E 35": bytes.fromhex("3e 35"),
}


def soak_patterns(cpu):
    """Every way one CPU $2xxx-$3xxx byte can be referenced."""
    lo, hi = cpu & 0xFF, (cpu >> 8) & 0xFF
    return {f"{lo:02X} {hi:02X}": bytes([lo, hi]),      # `lda $35B5` - little-endian operand
            f"{hi:02X} {lo:02X}": bytes([hi, lo]),      # big-endian / table data
            f"{lo:02X} 15": bytes([lo, 0x15])}          # the WRAM mirror $15B5


def states():
    out = []
    for d in ("states_in", "scratch"):
        out.extend(sorted((ROOT / "build" / d).glob("*.ggs")))
    return out


def load(path):
    blob = path.read_bytes()
    if len(blob) < VRAM_BASE + 0x10000:
        raise SystemExit(f"{path.name}: too small for a Geargrafx .ggs ({len(blob)} B)")
    wram = blob[WRAM_BASE:WRAM_BASE + WRAM_SIZE]
    cdram = blob[CDRAM_BASE:CDRAM_BASE + 0x10000]
    return blob, wram, cdram


def hits(buf, pat):
    out, i = [], buf.find(pat)
    while i >= 0:
        out.append(i)
        i = buf.find(pat, i + 1)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tsv")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--addr", default="35B5",
                    help="comma-separated CPU addresses to soak (default 35B5)")
    a = ap.parse_args()
    addrs = [int(x.strip().lower().replace("0x", ""), 16)
             for x in a.addr.split(",") if x.strip()]
    if not addrs:
        raise SystemExit("--addr is empty")

    rows, bad = [], []
    for p in states():
        blob, wram, cdram = load(p)
        vals, newrefs, ok = [], 0, True
        for cpu in addrs:
            off = cpu - 0x2000
            v = wram[off] if 0 <= off < WRAM_SIZE else None
            vals.append(v)
            refs = sum(len(hits(b, pat)) for pat in soak_patterns(cpu).values()
                       for b in (wram, cdram))
            newrefs += refs
            ok = ok and v == 0 and refs == 0
        old = sum(len(hits(b, PATTERNS["3E 35"])) for b in (wram, cdram))
        rows.append((p.parent.name, p.name,
                     " ".join("--" if v is None else f"{v:02X}" for v in vals),
                     newrefs, old, ok))
        if not ok:
            bad.append(rows[-1])
        if a.verbose:
            where = [f"wram 0x{i:X}" for i in hits(wram, PATTERNS["3E 35"])]
            where += [f"cdram 0x{i:X}" for i in hits(cdram, PATTERNS["3E 35"])]
            print(f"{p.name:48s} {rows[-1][2]} new-refs={newrefs} "
                  f"old-refs={len(where)} -> {', '.join(where) if where else 'none'}")

    n = len(rows)
    names = ",".join(f"${c:04X}" for c in addrs)
    zero = sum(1 for r in rows if set(r[2].split()) == {"00"})
    print(f"addresses soaked: {names}   states checked: {n}")
    print(f"  all-zero in: {zero}/{n}   new references: {sum(r[3] for r in rows)}   "
          f"old-flag references present in: {sum(1 for r in rows if r[4])}/{n}")

    if a.tsv:
        out = pathlib.Path(a.tsv)
        out.parent.mkdir(parents=True, exist_ok=True)
        cells = "\t".join(f"cpu_{c:04X}" for c in addrs)
        out.write_text(("dir\tstate\t" + cells + "\tnew_refs\told_flag_refs\tok\n") +
                       "".join("\t".join(str(c) for c in r) + "\n" for r in rows),
                       encoding="utf-8")
        print(f"wrote {out}")

    if bad:
        print("FAIL: the address is not free in:", ", ".join(r[1] for r in bad))
        return 1
    print(f"PASS: {names} zero and unreferenced in every captured state")
    return 0


if __name__ == "__main__":
    sys.exit(main())
