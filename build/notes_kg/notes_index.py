#!/usr/bin/env python3
"""Local notes index: header-aware chunks + SQLite FTS5 (BM25), no external services.

Adapted from coleam00/mcp-crawl4ai-rag's retrieval design (chunk by headers, keep a source
column for filtering, return top-k with sources). Its backends (Supabase/pgvector + OpenAI
embeddings + Crawl4AI) are replaced with SQLite FTS5 so it runs offline on this host.

Why no vectors yet: the local llama.cpp server has no /v1/embeddings (POST -> HTTP 400) and
fastembed is not installed. The `embedding` column is reserved; add a provider later and the
schema does not change.

Usage
  python build/notes_kg/notes_index.py index          # (re)build the index from the notes
  python build/notes_kg/notes_index.py query "name buffer" -k 5
  python build/notes_kg/notes_index.py stats
"""
from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "build" / "kg" / "notes.sqlite"
DOCS = ["BOOT.md", "NEXT.md", "AGENTS.md", "TASKS.md", "README.md", "CHANGELOG.md"]
MAX_CHUNK = 1500      # chars, the repo's default chunk_size
RE_HEAD = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")


def note_files() -> list[Path]:
    out = []
    seen = set()

    def add(p: Path):
        if p.exists() and p not in seen:
            seen.add(p)
            out.append(p)

    for n in DOCS:
        add(ROOT / n)
    for p in sorted((ROOT / "build" / "notes").rglob("*.md")):
        add(p)
    for p in sorted((ROOT / "build").glob("*.md")):
        add(p)
    for p in sorted((ROOT / "build" / "tr").glob("*.md")):
        add(p)
    if (ROOT / "build" / "tr" / "rewrite").is_dir():
        for p in sorted((ROOT / "build" / "tr" / "rewrite").glob("*.md")):
            add(p)
    if (ROOT / "docs").is_dir():
        for p in sorted((ROOT / "docs").rglob("*.md")):
            add(p)
    return out


def chunks(path: Path):
    """Yield (heading_path, start_line, text) split on headings, then capped at MAX_CHUNK."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    stack: list[tuple[int, str]] = []
    buf: list[str] = []
    start = 1

    def flush():
        nonlocal buf, start
        text = "\n".join(buf).strip()
        if not text:
            return
        head = " / ".join(t for _, t in stack) or "(top)"
        # cap long sections on blank-line boundaries, advancing the line counter
        while len(text) > MAX_CHUNK:
            cut = text.rfind("\n\n", 0, MAX_CHUNK)
            cut = cut if cut > 200 else MAX_CHUNK
            piece = text[:cut]
            yield head, start, piece.strip()
            start += piece.count("\n")
            text = text[cut:].strip()
        yield head, start, text

    for i, line in enumerate(lines, 1):
        m = RE_HEAD.match(line)
        if m:
            if buf:
                yield from flush()
            level, title = len(m.group(1)), m.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
            buf = []
            start = i
        else:
            buf.append(line)
    if buf:
        yield from flush()


def connect() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE IF NOT EXISTS chunks(
        id INTEGER PRIMARY KEY, source TEXT NOT NULL, heading TEXT, line INTEGER,
        text TEXT NOT NULL, embedding BLOB)""")
    con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, heading, source, content='chunks', content_rowid='id')")
    return con


def index() -> int:
    con = connect()
    con.execute("DELETE FROM chunks_fts")
    con.execute("DELETE FROM chunks")
    n = 0
    for path in note_files():
        rel = path.relative_to(ROOT).as_posix()
        for head, line, text in chunks(path):
            cur = con.execute(
                "INSERT INTO chunks(source,heading,line,text) VALUES(?,?,?,?)",
                (rel, head, line, text))
            con.execute("INSERT INTO chunks_fts(rowid,text,heading,source) VALUES(?,?,?,?)",
                        (cur.lastrowid, text, head, rel))
            n += 1
    con.commit()
    print(f"indexed {n} chunks from {len(note_files())} docs -> {DB.relative_to(ROOT)}")
    return n


def query(q: str, k: int = 5) -> int:
    con = connect()
    terms = [t for t in re.split(r"\W+", q) if len(t) > 1]
    fts = " OR ".join(f'"{t}"' for t in terms) or q
    rows = con.execute(
        """SELECT c.source, c.heading, c.line, substr(c.text,1,500), bm25(chunks_fts)
           FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid
           WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT ?""",
        (fts, k)).fetchall()
    for src, head, line, text, score in rows:
        print(f"\n[{src}:{line}] {head}   (bm25 {score:.2f})\n{text}\n{'—'*70}")
    if not rows:
        print("no match")
    return len(rows)


def stats() -> int:
    con = connect()
    n, = con.execute("SELECT count(*) FROM chunks").fetchone()
    docs, = con.execute("SELECT count(DISTINCT source) FROM chunks").fetchone()
    print(f"{n} chunks across {docs} docs ({DB.relative_to(ROOT)})")
    for src, c in con.execute("SELECT source,count(*) FROM chunks GROUP BY source ORDER BY 2 DESC LIMIT 10"):
        print(f"  {c:4d}  {src}")
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("index")
    qp = sub.add_parser("query"); qp.add_argument("text"); qp.add_argument("-k", type=int, default=5)
    sub.add_parser("stats")
    a = ap.parse_args()
    if a.cmd == "index":
        index(); return 0
    if a.cmd == "query":
        query(a.text, a.k); return 0
    stats(); return 0


if __name__ == "__main__":
    sys.exit(main())
