"""AUDIT-1 CLI — read-only static audit of a PC Engine CD image.

  python build/audit/cli.py --config build/audit/monbit.toml map  [--image built|pristine|PATH]
  python build/audit/cli.py --config build/audit/monbit.toml gate

`map` prints/writes the code map; `gate` runs the M1 contracts (A1, A2, A7).
No stage ever writes to an image.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import classify as C  # noqa: E402
import load as L  # noqa: E402

OUT = HERE / "out"


def build_map(cfg, image_key):
    space = L.build_space(cfg, image_key)
    entries = [L.parse_addr(e) for e in cfg["classify"]["entries"]]
    declared = []
    if cfg["classify"].get("declare", False):
        declared = [L.parse_range(s) for s in cfg["classify"].get("code_ranges", [])]
    dcfg = cfg["classify"].get("dispatch")
    dispatch = None
    if dcfg:
        dispatch = {"trampoline": L.parse_addr(dcfg["trampoline"]),
                    "table": L.parse_addr(dcfg["table"]),
                    "stride": int(dcfg.get("stride", 2)),
                    "bias": int(dcfg.get("bias", 1))}
    cm = C.classify(space, entries, declared,
                    data_ref_max=int(cfg["classify"].get("data_ref_max", 64)),
                    dispatch=dispatch)
    return space, cm


def summarise(cfg, space, cm, image_key):
    code_ranges = [[a, b] for a, b in cm.ranges()]
    a1 = {}
    for spec in cfg["classify"].get("code_ranges", []):
        a, b = L.parse_range(spec)
        total = b - a + 1
        hit = cm.covered(a, b)
        reach = sum(1 for k in range(a, b + 1) if cm.origin[k] == "reachable")
        decl = sum(1 for k in range(a, b + 1) if cm.origin[k] == "declared")
        st = next((d for d in cm.declared_stats
                   if d["start"] <= a and b <= d["end"]), None)
        a1[spec] = {
            "bytes": total,
            "code": hit,
            "pct": round(100.0 * hit / total, 2),
            "reachable": reach,
            "declared": decl,
            "undecodable": st["undecodable"] if st else None,
            "conflicts": st["conflicts"] if st else None,
        }
    a2 = {}
    for neg in cfg["classify"].get("negatives", []):
        a = L.parse_addr(neg["addr"])
        n = int(neg["size"])
        a2[neg["name"]] = {
            "start": f"${a:04X}",
            "size": n,
            "code_bytes": cm.covered(a, a + n - 1),
        }
    return {
        "project": cfg["project"]["name"],
        "image": image_key,
        "regions": [
            {
                "name": r.name,
                "cpu": f"${r.cpu_base:04X}-${r.end - 1:04X}",
                "size": len(r.data),
                "source": r.source,
            }
            for r in space.regions
        ],
        "entries": [f"${L.parse_addr(x):04X}" for x in cfg["classify"]["entries"]],
        "insn_count": len(cm.insns),
        "code_bytes": sum(cm.code),
        "code_ranges": code_ranges,
        "a1": a1,
        "a2": a2,
        "conflicts": [list(x[:2]) + [x[2]] for x in cm.conflicts],
        "ambiguous_count": len(cm.ambiguous),
        "ambiguous_samples": [[a, reason, text] for a, reason, text in cm.ambiguous[:40]],
        "table_refs": sorted(cm.table_refs),
        "unreachable_entries": [f"${a:04X}" for a in cm.unreachable_entries],
    }


def write_report(data, path):
    lines = [f"# audit map — {data['project']} ({data['image']})", ""]
    lines.append(f"- regions: " + ", ".join(
        f"`{r['name']}` {r['cpu']} ({r['size']} B)" for r in data["regions"]))
    lines.append(f"- entries: {', '.join(data['entries'])}")
    lines.append(f"- instructions reached: **{data['insn_count']}**, "
                 f"code bytes: **{data['code_bytes']}**")
    lines.append("")
    lines.append("## A1 — known code ranges (≥99.5 % required)")
    lines.append("")
    lines.append("`reachable` = BFS from configured entries; `declared` = clean linear decode of a")
    lines.append("project-declared code range (0 undecodable, 0 conflicts required).")
    lines.append("")
    lines.append("| range | bytes | code | % | reachable | declared | undecodable | conflicts |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for k, v in data["a1"].items():
        lines.append(f"| `{k}` | {v['bytes']} | {v['code']} | {v['pct']} | {v['reachable']} | "
                     f"{v['declared']} | {v['undecodable']} | {v['conflicts']} |")
    lines.append("")
    lines.append("## A2 — negatives (must be 0 code bytes)")
    lines.append("")
    for k, v in data["a2"].items():
        lines.append(f"- `{k}` at {v['start']} (+{v['size']}): **{v['code_bytes']}** code bytes")
    lines.append("")
    lines.append(f"## Ambiguity — {data['ambiguous_count']} record(s), first {len(data['ambiguous_samples'])}")
    lines.append("")
    for a, reason, text in data["ambiguous_samples"]:
        lines.append(f"- `${a:04X}` {reason} — `{text}`")
    lines.append("")
    lines.append(f"## Conflicts — {len(data['conflicts'])}")
    for a, clash, text in data["conflicts"][:40]:
        lines.append(f"- `${a:04X}` decodes into code started at `${clash:04X}` — `{text}`")
    lines.append("")
    lines.append(f"## Block-move table references — {len(data['table_refs'])}")
    for src, dst, n, site in data["table_refs"][:80]:
        lines.append(f"- `${site:04X}`: `${src:04X}` -> `${dst:04X}` len `${n:04X}`")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_map(cfg, image_key, out_dir):
    space, cm = build_map(cfg, image_key)
    data = summarise(cfg, space, cm, image_key)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"code_map_{image_key}.json").write_text(
        json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    write_report(data, out_dir / f"code_map_{image_key}.md")
    print(f"{data['insn_count']} instructions, {data['code_bytes']} code bytes -> "
          f"{out_dir}/code_map_{image_key}.json")
    for k, v in data["a1"].items():
        print(f"  A1 {k:<14} {v['code']}/{v['bytes']} = {v['pct']}%")
    for k, v in data["a2"].items():
        print(f"  A2 {k:<18} {v['code_bytes']} code bytes (want 0)")
    print(f"  ambiguous={data['ambiguous_count']} conflicts={len(data['conflicts'])} "
          f"table_refs={len(data['table_refs'])}")
    return data


def cmd_gate(cfg, out_dir):
    fails = []
    d1 = cmd_map(cfg, "built", out_dir)
    for k, v in d1["a1"].items():
        if v["pct"] < 99.5:
            fails.append(f"A1 {k}: {v['pct']}% < 99.5%")
        if v["undecodable"]:
            fails.append(f"A1 {k}: {v['undecodable']} undecodable byte(s) in a declared code range")
        if v["conflicts"]:
            fails.append(f"A1 {k}: {v['conflicts']} instruction conflict(s) in a declared code range")
    for k, v in d1["a2"].items():
        if v["code_bytes"] != 0:
            fails.append(f"A2 {k}: {v['code_bytes']} code bytes (must be 0)")

    # A7 — deterministic: a second run must serialise identically.
    space2, cm2 = build_map(cfg, "built")
    d2 = summarise(cfg, space2, cm2, "built")
    if json.dumps(d1, sort_keys=True) != json.dumps(d2, sort_keys=True):
        fails.append("A7 determinism: two runs differ")

    # Report on the pristine reference too (A1 should hold there as well).
    space_p, cm_p = build_map(cfg, "pristine")
    dp = summarise(cfg, space_p, cm_p, "pristine")
    (out_dir / "code_map_pristine.json").write_text(
        json.dumps(dp, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    write_report(dp, out_dir / "code_map_pristine.md")
    for k, v in dp["a1"].items():
        if v["pct"] < 99.5:
            fails.append(f"A1(pristine) {k}: {v['pct']}% < 99.5%")
    for k, v in dp["a2"].items():
        if v["code_bytes"] != 0:
            fails.append(f"A2(pristine) {k}: {v['code_bytes']} code bytes")

    print()
    if fails:
        for f in fails:
            print("FAIL ", f)
        return 1
    print("PASS  A1 code ranges >=99.5% (built and pristine)")
    print("PASS  A2 no code inside configured negatives (built and pristine)")
    print("PASS  A7 deterministic rerun")
    return 0


def cmd_var(cfg, addrs, depth=3):
    space, cm = build_map(cfg, "built")
    import xref as X
    ix = X.build(cm, [L.parse_addr(e) for e in cfg["classify"]["entries"]])
    for addr in addrs:
        print(f"== ${addr:04X}")
        w = sorted(ix.writes.get(addr, []))
        r = sorted(ix.reads.get(addr, []))
        print(f"   writes {len(w)}   reads {len(r)}")
        for site, text in w:
            r0 = ix.routine_of(site)
            print(f"   W ${site:04X}  {text:<26} routine ${r0:04X}")
            for lvl, caller, cs, ct in ix.callers_of_site(site, depth):
                print(f"        <- L{lvl} ${cs:04X} {ct} (routine ${caller:04X})")
        for site, text in r:
            print(f"   R ${site:04X}  {text}")
    return 0


def cmd_readscan(cfg, out_dir, lo=0x0000, hi=0x3FFF):
    """A9 — variables with readers and ZERO writers, inside [lo, hi]."""
    space, cm = build_map(cfg, "built")
    import xref as X
    ix = X.build(cm, [L.parse_addr(e) for e in cfg["classify"]["entries"]])
    rows = []
    for addr in sorted(set(ix.reads) | set(ix.writes)):
        if not (lo <= addr <= hi):
            continue
        nr, nw = len(ix.reads.get(addr, [])), len(ix.writes.get(addr, []))
        if nr and not nw:
            rows.append((addr, nr, sorted(ix.reads[addr])))
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "a9_read_never_written.tsv"
    with p.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write("addr\treads\twriters\tsites\n")
        for addr, nr, sites in rows:
            fh.write(f"${addr:04X}\t{nr}\t0\t"
                     + ";".join(f"${s:04X}" for s, _ in sites) + "\n")
    print(f"A9: {len(rows)} read-never-written addresses in ${lo:04X}-${hi:04X} -> {p}")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(HERE / "monbit.toml"))
    ap.add_argument("--out", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("map")
    m.add_argument("--image", default="built", choices=["built", "pristine"])
    sub.add_parser("gate")
    v = sub.add_parser("vars")
    v.add_argument("--addr", action="append", required=True)
    v.add_argument("--depth", type=int, default=3)
    rs = sub.add_parser("readscan")
    rs.add_argument("--lo", default="$0000")
    rs.add_argument("--hi", default="$3FFF")
    a = ap.parse_args()

    cfg = L.load_config(a.config)
    out_dir = pathlib.Path(a.out) if a.out else OUT
    if a.cmd == "map":
        cmd_map(cfg, a.image, out_dir)
        return 0
    if a.cmd == "vars":
        return cmd_var(cfg, [L.parse_addr(x) for x in a.addr], a.depth)
    if a.cmd == "readscan":
        return cmd_readscan(cfg, out_dir, L.parse_addr(a.lo), L.parse_addr(a.hi))
    return cmd_gate(cfg, out_dir)


if __name__ == "__main__":
    raise SystemExit(main())
