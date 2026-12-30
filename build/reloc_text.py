"""Relocate message-pump text records into the free card-RAM banks ($6A-$7F).

The source record stays at its original Track-2 offset as a 5-byte redirect stub:

    1E 02 <base> <ptr_lo> <ptr_hi>      then 20 up to slot_bytes

No byte of the slot may be 00.  The game finds message N of a scene by counting 00 terminators
(build/tr/s79_audit/earlier_stubs.json), so a 00 in the slot shifts every later message.

`subs_msg` (build/helpers/subs.asm) sees 1E 02 at message start, verifies a valid
base/pointer, then returns the new pointer with BASE=$65..$7A (MPR5 = bank $6A..$7F) instead of
BASE=$80 (bank $85).  The pump then reads the expanded text from the free card-RAM bank, which
the installer loads from the all-zero Track-2 block at LBA 25200 on boot.

Manifest: build/tr/rewrite/reloc.tsv (tab-separated; hex values with 0x are accepted)

    src_offset  slot_bytes  target_bank  target_offset  data_hex  [note]

  src_offset     raw Track-2 file offset of the record (the offset in messages_strict.tsv)
  slot_bytes     how many bytes at src_offset may be replaced (the original record body length)
  target_bank    card-RAM bank $6A..$7F
  target_offset  0..0x1FFF, relative to CPU $A000 (target pointer = $A000 + target_offset)
  data_hex       encoded text bytes (DTE/control stream) to place in the bank
  note           optional

The manifest is intentionally a small, auditable TSV; the rewrite tool can generate it when a
record is chosen for relocation.  An empty/absent manifest means no relocation and the installer
skips the extra CD_READ entirely.

Usage:
  python build/reloc_text.py --check
  python build/reloc_text.py --write     # -> build/reloc_banks.bin + build/reloc_meta.json
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = ROOT / "build" / "tr" / "rewrite" / "reloc.tsv"
DEFAULT_SRC = ROOT / "build" / "t2_en_dte_rec.bin"
DEFAULT_BANKS_OUT = ROOT / "build" / "reloc_banks.bin"
DEFAULT_META_OUT = ROOT / "build" / "reloc_meta.json"

SECTOR = 2352
HEADER = 16
DATA = 2048
TRACK_LBA0 = 230
RELOC_LBA = 25200          # inside the pristine all-zero Track-2 block LBA 22967..25308
BANK0 = 0x6A               # first free card-RAM bank (bank $68 = code, $69 = voice subtitles)
BANK_MAX = 0x7E            # bank $7F reserved for ITEM-NAMES-NARROW-1 (s86d)
BANK_BASE0 = 0x65          # pump BASE for bank $6A (BASE + 5 = MPR5 bank)
BANK_SIZE = 0x2000
CPU_WINDOW = 0xA000        # MPR5 maps the card-RAM bank at $A000-$BFFF
STUB_LEN = 5
STUB_MAGIC = (0x1E, 0x02)   # 1E 02 opens no record in the game or in the translation
SLOT_FILL = 0x20

REQUIRED_COLUMNS = ("src_offset", "slot_bytes", "target_bank", "target_offset", "data_hex")


class RelocError(Exception):
    pass


def _num(value: str, what: str) -> int:
    try:
        return int(value.strip(), 0)
    except (TypeError, ValueError) as exc:
        raise RelocError(f"{what}: bad integer {value!r}") from exc


def _hex(value: str, what: str) -> bytes:
    txt = re.sub(r"\s+", "", (value or "").strip())
    if not txt:
        raise RelocError(f"{what}: empty data_hex")
    try:
        return bytes.fromhex(txt)
    except ValueError as exc:
        raise RelocError(f"{what}: bad hex ({exc})") from exc


def load_manifest(path: pathlib.Path = DEFAULT_MANIFEST) -> list[dict]:
    """Parse and validate the relocation TSV.  Missing manifest = no relocations."""
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        if reader.fieldnames is None:
            raise RelocError(f"{path}: empty manifest")
        missing = [c for c in REQUIRED_COLUMNS if c not in reader.fieldnames]
        if missing:
            raise RelocError(f"{path}: missing column(s): {', '.join(missing)}")
        rows = []
        for lineno, raw in enumerate(reader, 2):
            if not any((v or "").strip() for k, v in raw.items() if k is not None):
                continue
            what = f"{path.name}:{lineno}"
            row = {
                "line": lineno,
                "src_offset": _num(raw["src_offset"], f"{what} src_offset"),
                "slot_bytes": _num(raw["slot_bytes"], f"{what} slot_bytes"),
                "target_bank": _num(raw["target_bank"], f"{what} target_bank"),
                "target_offset": _num(raw["target_offset"], f"{what} target_offset"),
                "note": (raw.get("note") or "").strip(),
            }
            row["data"] = _hex(raw["data_hex"], f"{what} data_hex")
            rows.append(row)
    return rows


def validate_rows(rows: list[dict], img_size: int | None = None) -> None:
    seen_src: list[tuple[int, int, int]] = []
    seen_dst: list[tuple[int, int, int, int]] = []
    shared: dict[tuple[int, int], bytes] = {}      # copies of one line may share one payload exactly
    for row in rows:
        line = row["line"]
        src, slot = row["src_offset"], row["slot_bytes"]
        bank, off, data = row["target_bank"], row["target_offset"], row["data"]
        if src < 0:
            raise RelocError(f"line {line}: negative src_offset")
        if slot < STUB_LEN:
            raise RelocError(f"line {line}: slot_bytes {slot} < {STUB_LEN} (no room for a redirect stub)")
        if img_size is not None and src + slot > img_size:
            raise RelocError(f"line {line}: src_offset+slot_bytes past the track image")
        if not (BANK0 <= bank <= BANK_MAX):
            raise RelocError(f"line {line}: target_bank ${bank:X} outside ${BANK0:X}-${BANK_MAX:X}")
        if not (0 <= off < BANK_SIZE):
            raise RelocError(f"line {line}: target_offset ${off:X} outside $0000-$1FFF")
        if off & 0xFF == 0:
            raise RelocError(f"line {line}: target_offset ${off:X} has a 00 low byte (a 00 in the stub "
                             f"shifts the scene's later messages)")
        if len(data) > BANK_SIZE - off:
            raise RelocError(f"line {line}: data is {len(data)} B, only {BANK_SIZE - off} B fit in bank ${bank:X}")
        # A relocated stream needs a terminating zero somewhere at/after the data.  Existing
        # records carry their 00 terminator just past slot_bytes; a new payload may include it
        # or rely on the zero-filled bank tail.
        if len(data) + off == BANK_SIZE and data and data[-1] != 0:
            raise RelocError(f"line {line}: data fills the bank and does not end in 00")
        for a, b, other in seen_src:
            if src < b and a < src + slot:
                raise RelocError(f"line {line}: source range overlaps line {other}")
        seen_src.append((src, src + slot, line))
        if shared.get((bank, off)) == data:
            continue
        shared[(bank, off)] = data
        for b, a0, n, other in seen_dst:
            if bank == b and off < a0 + n + 1 and a0 < off + len(data) + 1:   # +1: the 00 each needs
                raise RelocError(f"line {line}: target range overlaps line {other} in bank ${bank:X}")
        seen_dst.append((bank, off, len(data), line))


def _row_patch(row: dict) -> bytes:
    cpu = CPU_WINDOW + row["target_offset"]
    base = BANK_BASE0 + (row["target_bank"] - BANK0)
    patch = bytes([*STUB_MAGIC, base, cpu & 0xFF, cpu >> 8]) + bytes([SLOT_FILL]) * (row["slot_bytes"] - STUB_LEN)
    if 0 in patch:
        raise RelocError(f"line {row['line']}: stub contains 00")
    return patch


def build(manifest: pathlib.Path = DEFAULT_MANIFEST, img: bytes | None = None) -> dict:
    """Return patches + bank payload for the manifest; pure, no writes."""
    rows = load_manifest(manifest)
    validate_rows(rows, len(img) if img is not None else None)
    if not rows:
        return {"rows": rows, "patches": [], "payload": b"", "bank_count": 0,
                "lba": RELOC_LBA, "meta": []}
    max_bank = max(r["target_bank"] for r in rows)
    bank_count = max_bank - BANK0 + 1
    if bank_count > (BANK_MAX - BANK0 + 1):
        raise RelocError("too many banks")
    banks = [bytearray(BANK_SIZE) for _ in range(bank_count)]
    patches = []
    meta = []
    for row in rows:
        b = row["target_bank"] - BANK0
        off = row["target_offset"]
        data = row["data"]
        banks[b][off:off + len(data)] = data
        patch = _row_patch(row)
        patches.append((row["src_offset"], patch))
        meta.append({
            "line": row["line"], "src_offset": row["src_offset"],
            "slot_bytes": row["slot_bytes"], "target_bank": row["target_bank"],
            "target_offset": row["target_offset"], "target_cpu": CPU_WINDOW + off,
            "base": BANK_BASE0 + b, "data_bytes": len(data), "note": row["note"],
        })
    # patches must not overlap either
    patches.sort(key=lambda p: p[0])
    for (a, pa), (b, pb) in zip(patches, patches[1:]):
        if a + len(pa) > b:
            raise RelocError("source patch ranges overlap")
    payload = b"".join(bytes(b) for b in banks)
    if len(payload) % DATA:
        raise RelocError(f"payload {len(payload)} B is not a whole number of data sectors")
    return {"rows": rows, "patches": patches, "payload": payload,
            "bank_count": bank_count, "lba": RELOC_LBA, "meta": meta}


def apply_to_image(img: bytearray, built: dict) -> None:
    """Patch source records and write the bank payload into the zero LBA block, in memory."""
    if not built["patches"]:
        return
    for off, patch in built["patches"]:
        img[off:off + len(patch)] = patch
    payload = built["payload"]
    lba = built["lba"]
    nsec = len(payload) // DATA
    # The destination must still be untouched MODE1 zero sectors: a second run against an
    # already-patched source would otherwise silently hide a collision.
    for i in range(nsec):
        o = (TRACK_LBA0 + lba + i) * SECTOR
        sec = img[o:o + SECTOR]
        if len(sec) != SECTOR or sec[15] != 1:
            raise RelocError(f"relocation LBA {lba + i} is not a MODE1 sector")
        if any(sec[HEADER:HEADER + DATA]):
            raise RelocError(f"relocation LBA {lba + i} is not all-zero (free block damaged?)")
    for i in range(nsec):
        o = (TRACK_LBA0 + lba + i) * SECTOR
        img[o + HEADER:o + HEADER + DATA] = payload[i * DATA:(i + 1) * DATA]


def resolve(img: bytes, off: int) -> bytes | None:
    """The relocated record (1E ... up to its 00) that the stub at raw offset `off` leads to on a BUILT image.

    None when there is no valid stub. For gates: the bytes in the slot are an address, not text."""
    s = img[off:off + STUB_LEN]
    if len(s) < STUB_LEN or tuple(s[:2]) != STUB_MAGIC:
        return None
    bank, cpu = s[2] + 5, s[3] | s[4] << 8
    if not (BANK0 <= bank <= BANK_MAX and CPU_WINDOW <= cpu < CPU_WINDOW + BANK_SIZE):
        return None
    out = bytearray()
    at = (bank - BANK0) * BANK_SIZE + cpu - CPU_WINDOW
    while at < (bank - BANK0 + 1) * BANK_SIZE:
        b = img[(TRACK_LBA0 + RELOC_LBA + at // DATA) * SECTOR + HEADER + at % DATA]
        if b == 0:
            break
        out.append(b)
        at += 1
    return bytes(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    ap.add_argument("--src", default=str(DEFAULT_SRC))
    ap.add_argument("--check", action="store_true", help="validate manifest against the track image")
    ap.add_argument("--write", action="store_true", help="write build/reloc_banks.bin + meta")
    ap.add_argument("--out-banks", default=str(DEFAULT_BANKS_OUT))
    ap.add_argument("--out-meta", default=str(DEFAULT_META_OUT))
    a = ap.parse_args()
    img = pathlib.Path(a.src).read_bytes() if pathlib.Path(a.src).exists() else None
    try:
        built = build(pathlib.Path(a.manifest), img)
    except RelocError as exc:
        print(f"reloc_text: FAIL: {exc}", file=sys.stderr)
        return 1
    print(f"manifest: {a.manifest}")
    print(f"rows: {len(built['rows'])}  banks: {built['bank_count']}  "
          f"payload: {len(built['payload'])} B  LBA: {built['lba']}")
    for m in built["meta"]:
        print(f"  {m['src_offset']:#x} ({m['slot_bytes']} B) -> bank ${m['target_bank']:X} "
              f"${m['target_cpu']:04X} base ${m['base']:02X}, {m['data_bytes']} B  {m['note']}")
    if a.check:
        # Show whether the source bytes look like pristine records or already patched stubs.
        if img is not None:
            for off, patch in built["patches"]:
                cur = img[off:off + 5]
                state = "already-stub" if cur == patch[:5] else ("plain" if not any(cur) else "other")
                print(f"  source {off:#x}: {state} ({cur.hex(' ')})")
        print("OK")
    if a.write:
        pathlib.Path(a.out_banks).write_bytes(built["payload"])
        pathlib.Path(a.out_meta).write_text(json.dumps({
            "lba": built["lba"], "bank_count": built["bank_count"],
            "banks_first": BANK0, "banks_last": BANK0 + built["bank_count"] - 1,
            "sha256": hashlib.sha256(built["payload"]).hexdigest(),
            "rows": built["meta"],
        }, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {a.out_banks} ({len(built['payload'])} B) and {a.out_meta}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
