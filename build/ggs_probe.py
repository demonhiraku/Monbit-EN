"""Geargrafx `.ggs` probe — what was the game doing when the state was saved?

Sibling of `build/state_diff.py`, which is **Mednafen-only** (gzip + `MDFNSVST`); this one reads the
raw Geargrafx container the project uses today (WRAM 0x15, CDRAM 0x8019, palette 0x48867, VRAM 0x48C67).

Built for the field-menu hang (LB-4): the walk at `$6A30` scans a 0x50-byte staging buffer for the byte
in `$340E` (`#$FE`) with **no other bound**, advancing by the width table at `$6BDF` (FD/FC/FB = 4,
F9 = 6, F4/F2 = 2, else 1). When the scan misses, `$33E3` never increments and the menu stops
responding. Every state captured so far was taken before the walk moved, so one capture taken *after*
the hang is enough — point this tool at it.

  python build/ggs_probe.py --walk build/scratch/qa_menu_hang.ggs
      named variables (walk counters, pen, pump/scan pointers), where each pointer lands in memory,
      and how far the scan pointer is from the next `$FE`/`$FF`.

  python build/ggs_probe.py --diff A.ggs B.ggs [--top 12]
      clustered diffs (WRAM/CDRAM/VRAM) with the named variable that owns each first difference.

  python build/ggs_probe.py --regions
      block map + the CPU->memory rule, for sanity-checking a new emulator build.

CPU->memory (this is where earlier notes slipped): `seg = cpu >> 13`, `bank = MPR[seg]`;
CDRAM is banks $80-$87 and WRAM is banks $F8-$FB, so
`off = (bank - base) * 0x2000 + (cpu & 0x1FFF)`. A 16-bit CPU address is NOT a WRAM offset.
"""
import argparse
import pathlib
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
WRAM, WRAM_SIZE = 0x15, 0x8000
CDRAM, CDRAM_SIZE = 0x8019, 0x10000
VRAM, VRAM_SIZE = 0x48C67, 0x10000
PAL = 0x48867

WATCH = [
    ("wram", 0x00F8, 2, "ZP $F8/$F9 - scan/write pointer (menu walk, pump)"),
    ("wram", 0x0079, 2, "ZP $79/$7A - text pump pointer"),
    ("wram", 0x007B, 1, "ZP $7B - pen x / indent"),
    ("wram", 0x007C, 1, "ZP $7C - pen y (line)"),
    ("wram", 0x00AA, 1, "$AA - name-slot selector (player)"),
    ("wram", 0x00AB, 1, "$AB - name-slot selector (enemy)"),
    ("wram", 0x33E3, 1, "$33E3 - menu walk entry counter (0 = never advanced)"),
    ("wram", 0x33E5, 1, "$33E5 - walk line count"),
    ("wram", 0x340C, 1, "$340C - drawn line counter"),
    ("wram", 0x340E, 1, "$340E - terminator byte the scan hunts (expect $FE)"),
    ("wram", 0x352D, 1, "$352D - substitution latch (marker spliced)"),
    ("wram", 0x352E, 1, "$352E - draw stride"),
    ("wram", 0x3534, 1, "$3534 - stored line/row state"),
    ("wram", 0x36B0, 6, "$36B0 - raw name buffer (player)"),
    ("wram", 0x154E, 8, "$354E via MPR $F8 - slot 1 (enemy/item)"),
    ("wram", 0x155E, 8, "$355E via MPR $F8 - slot 2 (value)"),
]


def load(path):
    blob = pathlib.Path(path).read_bytes()
    if len(blob) < VRAM + VRAM_SIZE:
        raise SystemExit(f"{path}: too small for a Geargrafx .ggs")
    return blob


def areas(blob):
    return {
        "wram": blob[WRAM:WRAM + WRAM_SIZE],
        "cdram": blob[CDRAM:CDRAM + CDRAM_SIZE],
        "vram": blob[VRAM:VRAM + VRAM_SIZE],
        "pal": blob[PAL:PAL + 0x400],
        "mpr": list(blob[0x0D:0x15]),
    }


def map_cpu(mpr, cpu):
    seg = (cpu >> 13) & 7
    bank = mpr[seg]
    if 0x80 <= bank <= 0x87:
        return ("cdram", (bank - 0x80) * 0x2000 + (cpu & 0x1FFF), bank)
    if 0xF8 <= bank <= 0xFB:
        return ("wram", (bank - 0xF8) * 0x2000 + (cpu & 0x1FFF), bank)
    return (None, None, bank)


def walk(path):
    a = areas(load(path))
    wr, cd, vr, mpr = a["wram"], a["cdram"], a["vram"], a["mpr"]
    print(f"{path}   MPR " + " ".join(f"{b:02X}" for b in mpr))
    print()
    for area, off, n, label in WATCH:
        buf = wr if area == "wram" else cd
        print(f"  {label:56s} {buf[off:off + n].hex(' ')}")
    print()
    for zp, label in ((0x00F8, "scan/write"), (0x0079, "pump")):
        cpu = wr[zp] | (wr[zp + 1] << 8)
        area, off, bank = map_cpu(mpr, cpu)
        where = f"{area} 0x{off:X} (bank ${bank:02X})" if area else f"unmapped (bank ${bank:02X})"
        print(f"  {label:11s} pointer ${cpu:04X} -> {where}")
        if area == "wram" and off is not None and zp == 0x00F8:
            # $6B32 stages 0x50 bytes at CPU $32D7, i.e. WRAM 0x12D7 through MPR[1] = $F8
            lo, hi = 0x12D7, 0x12D7 + 0x50
            inside = lo <= off < hi
            print(f"              {'inside' if inside else 'OUTSIDE'} the walk buffer "
                  f"($32D7..$3327 = WRAM 0x{lo:04X}..0x{hi - 1:04X})"
                  + ("" if inside else "   <-- runaway scan"))
            if inside:
                buf = wr[lo:hi]
                term = wr[0x340E] or 0xFE
                d = buf[off - lo:].find(bytes([term]))
                print(f"              next ${term:02X} at +{d if d >= 0 else 'not in the rest of the buffer'}")
        if area == "cdram" and off is not None:
            term = wr[0x340E] or 0xFE
            window = cd[off:off + 0x100]
            d_fe = window.find(bytes([term]))
            d_ff = window.find(b"\xff")
            hits = [x for x in (d_fe, d_ff) if x >= 0]
            print(f"              next ${term:02X} at +{d_fe if d_fe >= 0 else '>255'}, "
                  f"next $FF at +{d_ff if d_ff >= 0 else '>255'}"
                  + ("   (no terminator in 256 B — runaway)" if not hits else ""))
            print(f"              bytes: {window[:24].hex(' ')}")
    print()
    e3, e5, lc = wr[0x33E3], wr[0x33E5], wr[0x340C]
    if e3 == 0 and e5 == 0 and lc == 0:
        print("  VERDICT: captured before the walk moved (counters all 0) — see "
              "build/tr/menu_capture_protocol.md")
    elif e3 == 0:
        print("  VERDICT: walk started, $33E3 never advanced — the $6BA4 scan is the suspect")
    else:
        print(f"  VERDICT: walk advanced {e3} entry(ies), {lc} line(s) drawn")
    words = [struct.unpack_from('<H', vr, 2 * w)[0] for w in (0x60, 0x61, 0x62, 0x63)]
    print("  VRAM words 0x60..0x63: " + " ".join(f"{x:04X}" for x in words))
    return 0


def diff(p1, p2, top=12):
    a1, a2 = areas(load(p1)), areas(load(p2))
    print(f"A: {p1}\nB: {p2}\n")
    for area in ("wram", "cdram", "vram"):
        x, y = a1[area], a2[area]
        d = [i for i in range(len(x)) if x[i] != y[i]]
        pages = {}
        for i in d:
            pages.setdefault(i // 16, []).append(i)
        print(f"{area}: {len(d):,} byte(s) differ in {len(pages)} 16-byte page(s)")
        for pg in sorted(pages)[:top]:
            first = pages[pg][0]
            named = next((lbl for ar, off, n, lbl in WATCH
                          if ar == area and off <= first < off + max(n, 16)), "")
            print(f"   0x{pg * 16:04X}: {len(pages[pg]):3d} B   {named}")
        if len(pages) > top:
            print(f"   ... {len(pages) - top} more page(s)")
        print()
    return 0


def regions():
    for name, off, n in (("header", 0x0, 0x15), ("wram", WRAM, WRAM_SIZE),
                         ("cdram", CDRAM, CDRAM_SIZE), ("palette", PAL, 0x400), ("vram", VRAM, VRAM_SIZE)):
        print(f"  {name:8s} 0x{off:05X}  {n:6,} B")
    print("\n  CPU->memory: seg = cpu>>13; bank = MPR[seg];")
    print("    CDRAM off = (bank-$80)*0x2000 + (cpu & 0x1FFF)   banks $80-$87")
    print("    WRAM  off = (bank-$F8)*0x2000 + (cpu & 0x1FFF)   banks $F8-$FB")
    return 0


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--walk", metavar="STATE")
    g.add_argument("--diff", nargs=2, metavar=("A", "B"))
    g.add_argument("--regions", action="store_true")
    ap.add_argument("--top", type=int, default=12)
    a = ap.parse_args()
    if a.walk:
        return walk(a.walk)
    if a.diff:
        return diff(a.diff[0], a.diff[1], a.top)
    return regions()


if __name__ == "__main__":
    sys.exit(main())
