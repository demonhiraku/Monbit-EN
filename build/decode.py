"""Decode the Monbit hybrid-encoding script and dump it with byte offsets.

Usage:
  python decode.py dump [start] [end]     # decode range (hex ok), write script_dump.txt
  python decode.py report [start] [end]   # show every undecoded code with context
  python decode.py probe <off> <n>        # decode n bytes around an offset (single line)

Decode rules:
  0x0D line break; 0x1A/0x1B/0x1E/0x00 markup; 0x1D = ー (long vowel).
  0x21-0x72 = hiragana single byte.
  0x93-0xE6 = katakana single byte, EXCEPT 0x93-0x9F followed by a valid SJIS
  trail byte -> kanji lead (kanji wins there; game text keeps its kanji leads).
  0x81-0x9F + valid trail = Shift-JIS kanji pair (leads 0x81-0x92 always kanji).
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from table import (  # noqa: E402
    HIRAGANA, KATAKANA, SPECIAL, HIRA_RANGE, KATA_RANGES, KANJI_LEAD, export_json,
)

TRACK2 = pathlib.Path(r"C:/AIProject/Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin")
DUMP = pathlib.Path(r"C:/AIProject/build/script_dump.txt")
TABLE_JSON = pathlib.Path(r"C:/AIProject/build/table.json")


def is_trail(b: int) -> bool:
    return 0x40 <= b <= 0xFC and b != 0x7F


class Decoder:
    def __init__(self, data: bytes):
        self.data = data
        self.unknown = {}  # code -> count

    def decode_range(self, start: int, end: int):
        """Return list of (offset, char, rawlen) tuples."""
        out = []
        i = start
        d = self.data
        while i < end:
            b = d[i]
            if b in SPECIAL:
                out.append((i, SPECIAL[b][0], 1))
                i += 1
                continue
            if HIRA_RANGE[0] <= b <= HIRA_RANGE[1]:
                if b in HIRAGANA and HIRAGANA[b][0]:
                    out.append((i, HIRAGANA[b][0], 1))
                else:
                    out.append((i, f"⟨{b:02X}⟩", 1))
                    self.unknown[b] = self.unknown.get(b, 0) + 1
                i += 1
                continue
            if any(lo <= b <= hi for lo, hi in KATA_RANGES):
                if b in KATAKANA and KATAKANA[b][0]:
                    out.append((i, KATAKANA[b][0], 1))
                else:
                    out.append((i, f"⟨{b:02X}⟩", 1))
                    self.unknown[b] = self.unknown.get(b, 0) + 1
                i += 1
                continue
            if KANJI_LEAD[0] <= b <= KANJI_LEAD[1] and i + 1 < end and is_trail(d[i + 1]):
                try:
                    out.append((i, d[i:i + 2].decode("shift_jis"), 2))
                except Exception:
                    out.append((i, f"⟨{b:02X}{d[i + 1]:02X}⟩", 2))
                i += 2
                continue
            out.append((i, f"·{b:02X}·", 1))
            i += 1
        return out


def to_text(tokens):
    return "".join(ch for _, ch, _ in tokens)


def find_block(data: bytes, anchor: int, max_scan: int = 0x100000) -> tuple[int, int]:
    """Find the dialogue text block around `anchor`.

    Text lines are short (<128 bytes between 0x0D). A 128+-byte window with no
    0x0D and no kanji lead marks the end of text (binary data starts).
    """
    n = len(data)
    # forward end: last byte before a long control-free run
    end = anchor
    last_cr = anchor
    i = anchor
    while i < min(n, anchor + max_scan):
        b = data[i]
        if b == 0x0D:
            last_cr = i
        elif i - last_cr > 128:
            end = last_cr + 1
            break
        i += 1
    else:
        end = n
    # backward start: first byte after a long control-free run
    start = anchor
    last_cr = anchor
    i = anchor
    while i > max(0, anchor - max_scan):
        b = data[i]
        if b == 0x0D:
            last_cr = i
        elif last_cr - i > 128:
            start = last_cr
            break
        i -= 1
    else:
        start = 0
    return start, end


def main() -> int:
    data = TRACK2.read_bytes()
    mode = sys.argv[1] if len(sys.argv) > 1 else "dump"
    dec = Decoder(data)

    if mode == "probe":
        off = int(sys.argv[2], 16)
        n = int(sys.argv[3])
        toks = dec.decode_range(off, off + n)
        print("".join(ch for _, ch, _ in toks))
        return 0

    anchor = 0x22C31D
    start, end = find_block(data, anchor)

    if len(sys.argv) > 2 and mode in ("dump", "report"):
        start = int(sys.argv[2], 16)
    if len(sys.argv) > 3 and mode in ("dump", "report"):
        end = int(sys.argv[3], 16)

    toks = dec.decode_range(start, end)

    if mode == "report":
        print(f"block 0x{start:X}..0x{end:X}\n")
        # contexts for each unknown code
        for code in sorted(dec.unknown):
            if code in SPECIAL or (HIRA_RANGE[0] <= code <= HIRA_RANGE[1] and code in HIRAGANA):
                continue
            print(f"--- code 0x{code:02X} (x{dec.unknown[code]}) ---")
            for j, (off, ch, _) in enumerate(toks):
                if ch == f"⟨{code:02X}⟩":
                    ctx = to_text(toks[max(0, j - 10):j + 11])
                    print(f"  0x{off:06X}  ...{ctx}...")
        return 0

    # dump mode
    lines = []
    cur = []
    line_start = start
    for off, ch, _ in toks:
        cur.append(ch)
        if ch == "\\n":
            lines.append((line_start, "".join(cur)))
            cur = []
            line_start = off + 1
    if cur:
        lines.append((line_start, "".join(cur)))

    out = []
    for off, text in lines:
        out.append(f"0x{off:06X}|{text}")
    DUMP.write_text("\n".join(out), encoding="utf-8")

    undecoded_lines = sum(1 for _, t in lines if "⟨" in t)
    n_unknown = sum(dec.unknown.values())
    n_lines = len(lines)
    total = end - start
    print(f"block: 0x{start:06X} .. 0x{end:06X}  ({total:,} bytes)")
    print(f"lines: {n_lines}   undecoded codes: {n_unknown} across {undecoded_lines} lines")
    print(f"wrote {DUMP}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
