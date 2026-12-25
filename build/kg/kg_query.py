#!/usr/bin/env python3
"""Query the notes knowledge graph built by kg_build.py.

  python build/kg/kg_query.py '$1695'      # where a symbol/entity is mentioned
  python build/kg/kg_query.py --list       # top entities by weight
  python build/kg/kg_query.py --neigh '$76FE'   # co-occurring entities
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

KG = Path(__file__).resolve().parent / "kg.json"


def load():
    g = json.loads(KG.read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in g["nodes"]}
    return g, nodes


def find(nodes, q: str):
    ql = q.lower()
    return [n for n in nodes.values() if n["kind"] == "entity" and ql in n["label"].lower()]


def mentions(g, node_id: str):
    out = []
    for e in g["edges"]:
        if e["r"] == "mentions" and e["d"] == node_id:
            out.append((e["w"], e["s"]))
    return sorted(out, reverse=True)


def main() -> int:
    if not KG.exists():
        print("no kg.json — run: python build/kg/kg_build.py")
        return 1
    g, nodes = load()
    args = sys.argv[1:]
    if not args or args[0] == "--list":
        deg = Counter()
        for e in g["edges"]:
            if e["r"] == "mentions":
                deg[e["d"]] += e["w"]
        print(f"{len(nodes)} nodes / {len(g['edges'])} edges\n")
        for nid, w in deg.most_common(40):
            print(f"{w:5d}  {nodes[nid]['label']}")
        return 0
    q = args[0]
    neigh = "--neigh" in args
    hits = find(nodes, q)
    if not hits:
        print(f"no entity matches {q!r} — try --list")
        return 1
    for n in hits[:6]:
        print(f"\n## {n['label']}  ({n['id']})")
        for w, sec in mentions(g, n["id"])[:12]:
            s = nodes.get(sec, {})
            print(f"  {s.get('file','?')}:{s.get('line','?')}  {s.get('label','')}  (x{w})")
        if neigh:
            c = Counter()
            for e in g["edges"]:
                if e["r"] == "co_occurs" and n["id"] in (e["s"], e["d"]):
                    other = e["d"] if e["s"] == n["id"] else e["s"]
                    c[other] += e["w"]
            print("  neighbours: " + ", ".join(nodes[o]["label"] for o, _ in c.most_common(12)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
