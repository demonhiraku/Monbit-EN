"""AUDIT-1 M2 — A4 text audit: observed draws vs corpus.tsv.

Evidence-first on purpose. The pump's bank cannot be inferred from a paused
state reliably (MPR5 is whatever the last swap left, the pointer often lands
INSIDE a record, and every CDRAM bank contains kana-looking data), so this tool
does not guess one. You give it the observation the project has already
measured — `state + bank + CPU pointer` — and it answers the two questions A4
needs: where on the disc is that body, and is there a corpus row for it.

Wraps (RULE 1):
  build/ggs_state.py   .ggs field map (wram / cdrom_ram offsets)
  build/zp_text.py     DTE decode + its documented traps

Usage
  python build/audit/textaudit.py --state build/scratch/qa_s26_junk_msg.ggs \
         --bank 0x85 --ptr 0xB176
  python build/audit/textaudit.py --obs build/tr/observed_draws.tsv
  python build/audit/textaudit.py --state ... --ptr 0xB176 --scan   # show every bank

`--obs` file format (tab): state <TAB> bank <TAB> ptr <TAB> note
  bank/ptr accept `$85`/`0x85` and `$B176`.

Read-only.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
BUILD = HERE.parent
sys.path.insert(0, str(BUILD))
sys.path.insert(0, str(HERE))

import ggs_state            # noqa: E402
import zp_text              # noqa: E402
import load as L            # noqa: E402

DTE96 = BUILD / "tr" / "dte_dict_rec96.bin"


def addr(s):
    s = str(s).strip().lower().replace("$", "0x")
    return int(s, 0)


def user_flat(img):
    out = bytearray()
    for s in range(len(img) // 2352):
        out += img[s * 2352 + 16:s * 2352 + 2064]
    return bytes(out)


def user_to_raw(uoff):
    sec, rem = divmod(uoff, 2048)
    return sec * 2352 + 16 + rem


def user_to_user(roff):
    sec, rem = divmod(roff, 2352)
    return sec * 2048 + (rem - 16)


class Corpus:
    def __init__(self, path):
        self.rows = []
        for line in pathlib.Path(path).read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            try:
                off = int(parts[0].strip().replace("0X", "0x"), 16)
                n = int(parts[1])
            except ValueError:
                continue
            self.rows.append((off, n, parts[2]))

    def covering(self, off, slack=2):
        for o, n, text in self.rows:
            if o - slack <= off <= o + n + slack:
                return (o, n, text)
        return None


def cdram_of(state_path):
    blob = pathlib.Path(state_path).read_bytes()
    f = ggs_state.fields(blob)
    return blob, f["cdrom_ram"][0], f["cdrom_ram"][1]


def body_at(state_path, bank, ptr, length=96):
    """Read `length` bytes at bank:ptr from a .ggs CDRAM block."""
    blob, cb, cs = cdram_of(state_path)
    off = (bank - 0x80) * 0x2000 + (ptr & 0x1FFF)
    if off >= cs:
        return b""
    return blob[cb + off:cb + off + length]


def locate(uf, body, back=16):
    """Find the body on disc; returns (raw_offset or None, status).

    A body is often the tail of a record, so the 64-byte window is anchored
    `back` bytes earlier when the window is available.
    """
    hits, i = [], 0
    while len(hits) < 3:
        i = uf.find(body, i)
        if i < 0:
            break
        hits.append(i)
        i += 1
    if not hits:
        return None, "not-on-disc"
    if len(hits) > 1:
        return user_to_raw(hits[0]), f"ambiguous ({len(hits)}+ copies)"
    return user_to_raw(hits[0]), "unique"


def audit_one(state_path, bank, ptr, table, uf, corpus, scan=False):
    out = []
    banks = range(0x80, 0x88) if scan else [bank]
    for b in banks:
        body = body_at(state_path, b, ptr)
        n = body.find(b"\x00")
        cut = body if n < 0 else body[:n]
        txt = zp_text.decode(body, table).splitlines()
        preview = txt[0][:60] if txt else ""
        if len(cut) >= 8:
            raw, how = locate(uf, cut)
        else:
            # A short body is a placeholder record (the damage template is an
            # English row whose number slot is a 0x00). Locate the surrounding
            # block instead, and report the pointer's own offset inside it.
            window = body_at(state_path, b, ptr - 16, 48)
            wraw, whow = locate(uf, window)
            if wraw is None:
                raw, how = None, whow
            else:
                raw, how = user_to_raw(user_to_user(wraw) + 16), f"{whow} (window)"
        row = corpus.covering(raw) if raw is not None else None
        out.append({
            "bank": f"${b:02X}",
            "len": len(cut),
            "disc": f"0x{raw:06X}" if raw else "-",
            "how": how,
            "status": ("corpus" if row else "MISSING") if raw else how,
            "corpus_row": f"0x{row[0]:06X}" if row else "-",
            "preview": preview,
        })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state")
    ap.add_argument("--bank")
    ap.add_argument("--ptr")
    ap.add_argument("--obs")
    ap.add_argument("--scan", action="store_true", help="probe all eight CDRAM banks")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    cfg = L.load_config(HERE / "monbit.toml")
    root = pathlib.Path(cfg["project"]["root"])
    uf = user_flat((root / cfg["project"]["built_image"]).read_bytes())
    table = DTE96.read_bytes()
    corpus = Corpus(root / "build/tr/corpus.tsv")

    observations = []
    if a.obs:
        for line in pathlib.Path(a.obs).read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            if line.split("\t")[0].strip().lower() == "state":   # header row
                continue
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            observations.append((parts[0], addr(parts[1]), addr(parts[2]),
                                 parts[3] if len(parts) > 3 else ""))
    elif a.state and a.ptr:
        observations.append((a.state, addr(a.bank) if a.bank else 0x85, addr(a.ptr), ""))
    else:
        ap.error("give --state/--ptr or --obs")

    rows = []
    for state, bank, ptr, note in observations:
        if not pathlib.Path(state).exists():
            rows.append((state, f"${bank:02X}", f"${ptr:04X}", "-", "-", "missing-state", note))
            continue
        for r in audit_one(state, bank, ptr, table, uf, corpus, a.scan):
            rows.append((state, r["bank"], f"${ptr:04X}", r["disc"], r["status"],
                         f'{r["how"]} {r["corpus_row"]} len={r["len"]} {r["preview"]}', note))

    if a.out or a.obs:
        outp = pathlib.Path(a.out) if a.out else (HERE / "out" / "textaudit_observed.tsv")
        outp.parent.mkdir(parents=True, exist_ok=True)
        with outp.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write("state\tbank\tptr\tdisc_offset\tstatus\tevidence\tnote\n")
            for r in rows:
                fh.write("\t".join(str(x) for x in r) + "\n")
        print(f"-> {outp}")

    for r in rows:
        print(f"{r[0]:<42} {r[1]} {r[2]:>7} {r[3]:>10} {r[4]:<10} {r[5]}")
    miss = sum(1 for r in rows if r[4] == "MISSING")
    print(f"\n{len(rows)} observation(s), {miss} MISSING corpus row")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
