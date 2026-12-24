#!/usr/bin/env python3
"""Build a knowledge graph over the project notes. Stdlib only, deterministic.

Nodes   : doc sections (file#heading), entities (paths, tools, symbols/addresses, hex offsets,
          commits), docs.
Edges   : doc CONTAINS section, section MENTIONS entity, entity CO_OCCURS entity,
          commit TOUCHED file (from git log).

Outputs : build/kg/kg.json      machine graph (nodes, edges, stats)
          build/kg/GRAPH.md     compact human/agent index: entity -> file:line mentions

Update  : python build/kg/kg_build.py        (after editing any doc; seconds, no model)
Query   : python build/kg/kg_query.py '$1695'
          python build/kg/kg_query.py --list
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KG_DIR = ROOT / "build" / "kg"
DOCS = ["BOOT.md", "NEXT.md", "AGENTS.md", "TASKS.md", "README.md", "CHANGELOG.md"]
ARCHIVE_NOTES = {"history.md", "tasks_history.md", "next_history.md"}

RE_PATH = re.compile(r"\b(?:build|Games|nbuild|docs|tools|vendor)/[\w./*<>-]+")
RE_FILE = re.compile(r"\b[\w-]+\.(?:py|md|tsv|bin|pce|cue|sh|json|asm|ggs|ips|bps|txt)\b")
RE_OFFSET = re.compile(r"\b0x[0-9A-Fa-f]{4,8}\b")
RE_SYMBOL = re.compile(r"\$[0-9A-Fa-f]{2,4}\b")
RE_COMMIT = re.compile(r"`([0-9a-f]{7,12})`")
RE_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")


def doc_files() -> list[Path]:
    out = []
    seen = set()

    def add(p: Path):
        if p.exists() and p not in seen:
            seen.add(p)
            out.append(p)

    for name in DOCS:
        add(ROOT / name)
    for p in sorted((ROOT / "build" / "notes").glob("*.md")):
        if p.name not in ARCHIVE_NOTES:
            add(p)
    for p in sorted((ROOT / "build").glob("*.md")):
        add(p)
    for p in sorted((ROOT / "build" / "tr").glob("handoff_s*.md")):
        add(p)
    for name in ("rewrite_plan.md", "gate_review.md", "pre_phase4_audit.md", "audit_s76_s79.md", "audit_s68_s69.md"):
        add(ROOT / "build" / "tr" / name)
    if (ROOT / "build" / "tr" / "rewrite").is_dir():
        for p in sorted((ROOT / "build" / "tr" / "rewrite").glob("*.md")):
            add(p)
    if (ROOT / "docs").is_dir():
        for p in sorted((ROOT / "docs").rglob("*.md")):
            add(p)
    return out


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:60] or "section"


def sections(path: Path):
    """Yield (heading_path, start_line, lines) per markdown section."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    stack: list[tuple[int, str]] = []
    buf: list[str] = []
    start = 1
    for i, line in enumerate(lines, 1):
        m = RE_HEADING.match(line)
        if m:
            if buf:
                yield " / ".join(t for _, t in stack) or "(top)", start, buf
            level = len(m.group(1))
            title = m.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
            buf = []
            start = i
        else:
            buf.append(line)
    if buf:
        yield " / ".join(t for _, t in stack) or "(top)", start, buf


def entities_in(text: str) -> Counter:
    c: Counter = Counter()
    for rx in (RE_PATH, RE_FILE, RE_OFFSET, RE_SYMBOL):
        for m in rx.findall(text):
            c[m] += 1
    for m in RE_COMMIT.findall(text):
        c[m] += 1
    return c


def git_commits(limit: int = 400):
    git = "~/AppData/Local/hermes/git/cmd/git.exe"
    try:
        out = subprocess.run(
            [git, "-C", str(ROOT), "log", f"-n{limit}", "--pretty=format:%h\t%s", "--name-only"],
            capture_output=True, text=True, timeout=60, check=False,
        ).stdout
    except Exception:
        return []
    commits, cur = [], None
    for line in out.splitlines():
        if "\t" in line and re.match(r"^[0-9a-f]{7,12}\t", line):
            h, subj = line.split("\t", 1)
            cur = {"hash": h, "subject": subj, "files": []}
            commits.append(cur)
        elif line.strip() and cur is not None:
            cur["files"].append(line.strip())
    return commits


def main() -> int:
    KG_DIR.mkdir(parents=True, exist_ok=True)
    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    ent_sections: dict[str, list[str]] = defaultdict(list)
    ent_count: Counter = Counter()

    def add_node(nid, kind, label, **extra):
        if nid not in nodes:
            nodes[nid] = {"id": nid, "kind": kind, "label": label, **extra}

    def add_edge(src, dst, rel, weight=1):
        edges.append({"s": src, "d": dst, "r": rel, "w": weight})

    for path in doc_files():
        rel = path.relative_to(ROOT).as_posix()
        doc_id = f"doc:{rel}"
        add_node(doc_id, "doc", rel)
        seen_sections = Counter()
        for heading, start, lines in sections(path):
            body = "\n".join(lines)
            hkey = f"{heading}#{seen_sections[heading]}"
            seen_sections[heading] += 1
            sec_id = f"{rel}#{slug(heading)}"
            if sec_id in nodes:
                sec_id = f"{sec_id}-{seen_sections[heading]}"
            add_node(sec_id, "section", heading, file=rel, line=start)
            add_edge(doc_id, sec_id, "contains")
            ents = entities_in(body)
            # keep each section's top mentions; a doc mention list stays readable
            for ent, cnt in ents.most_common(14):
                ent_id = f"ent:{ent}"
                add_node(ent_id, "entity", ent)
                ent_count[ent] += cnt
                ent_sections[ent].append(f"{rel}:{start}")
                add_edge(sec_id, ent_id, "mentions", cnt)
            top = [f"ent:{e}" for e, _ in ents.most_common(8)]
            for i in range(len(top)):
                for j in range(i + 1, len(top)):
                    a, b = sorted((top[i], top[j]))
                    add_edge(a, b, "co_occurs")

    # git: commit -> file edges (doc/tool history)
    for c in git_commits():
        nid = f"commit:{c['hash']}"
        add_node(nid, "commit", c["hash"], subject=c["subject"])
        for f in c["files"][:12]:
            f = f.strip()
            if not f:
                continue
            target = f"doc:{f}" if f"doc:{f}" in nodes else f"ent:{Path(f).name}"
            if target in nodes:
                add_edge(nid, target, "touched")

    degree = Counter()
    for e in edges:
        degree[e["s"]] += e["w"]
        degree[e["d"]] += e["w"]

    graph = {
        "root": str(ROOT),
        "nodes": list(nodes.values()),
        "edges": edges,
        "stats": {
            "docs": sum(1 for n in nodes.values() if n["kind"] == "doc"),
            "sections": sum(1 for n in nodes.values() if n["kind"] == "section"),
            "entities": len(ent_count),
            "commits": sum(1 for n in nodes.values() if n["kind"] == "commit"),
            "edges": len(edges),
        },
    }
    (KG_DIR / "kg.json").write_text(json.dumps(graph, indent=1, ensure_ascii=False), encoding="utf-8")

    # ---- GRAPH.md: the part an agent reads ----
    out = []
    out.append("# Notes knowledge graph (generated)\n")
    out.append("Do not hand-edit. Regenerate: `python build/kg/kg_build.py`. "
               "Query: `python build/kg/kg_query.py <entity>` | `--list`.\n")
    st = graph["stats"]
    out.append(f"**{st['sections']} sections · {st['entities']} entities · {st['commits']} commits · "
               f"{st['edges']} edges** across {st['docs']} docs.\n")
    out.append("\n## Hot entities (by mention weight)\n")
    out.append("| entity | mentions | where (first 3) |\n|---|---|---|")
    for ent, cnt in ent_count.most_common(40):
        where = ", ".join(dict.fromkeys(ent_sections[ent][:3]))
        out.append(f"| `{ent}` | {cnt} | {where} |")
    out.append("\n## Symbols and addresses\n")
    out.append("Every `$xxxx` / `0x...` the notes name, with its docs.\n")
    out.append("| symbol | docs |\n|---|---|")
    syms = [(e, c) for e, c in ent_count.items() if RE_SYMBOL.fullmatch(e) or RE_OFFSET.fullmatch(e)]
    for ent, cnt in sorted(syms, key=lambda x: (-x[1], x[0]))[:80]:
        docs = ", ".join(dict.fromkeys(s.split(":")[0] for s in ent_sections[ent]))
        out.append(f"| `{ent}` | {docs} |")
    out.append("\n## Tool and file index\n")
    out.append("| file | docs |\n|---|---|")
    files = [(e, c) for e, c in ent_count.items() if RE_PATH.fullmatch(e) or RE_FILE.fullmatch(e)]
    for ent, cnt in sorted(files, key=lambda x: (-x[1], x[0]))[:120]:
        docs = ", ".join(dict.fromkeys(s.split(":")[0] for s in ent_sections[ent]))
        out.append(f"| `{ent}` | {docs} |")
    out.append("\n## Section map\n")
    per_doc = defaultdict(list)
    for n in nodes.values():
        if n["kind"] == "section":
            per_doc[n["file"]].append((n["line"], n["label"]))
    for doc in sorted(per_doc):
        out.append(f"\n### {doc}\n")
        for line, label in sorted(per_doc[doc])[:40]:
            out.append(f"- L{line} {label}")
    out.append("\n")
    (KG_DIR / "GRAPH.md").write_text("\n".join(out), encoding="utf-8")
    print(f"kg: {st}")
    print(f"wrote {KG_DIR / 'kg.json'}")
    print(f"wrote {KG_DIR / 'GRAPH.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
