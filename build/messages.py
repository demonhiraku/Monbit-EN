"""Extract message-structured dialogue from a RAM region (CDRAM) or the disc.

A message is 0x1E <body> 0x1B (box-start ... end); 0x00 terminates, 0x0D = newline,
0x1A = speaker/tag markup, 0x20 = '、'. This keeps byte budgets intact so a
translation can be reinserted in place.

Usage:
  python build/messages.py --state build/state_auto.raw --out build/dialogue_cdram.tsv
  python build/messages.py --bin "Games/...Track 2.bin" --start 0x22BF5E --end 0x22C49F --out build/dialogue_block.tsv
"""
import argparse
import pathlib
import struct
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import decode as D  # noqa: E402


def var_region(blob: bytes, name: str):
    """Pull a named var out of a mednafen savestate stream."""
    pos = 0
    while pos < len(blob) - 6:
        ln = blob[pos]
        nm = blob[pos + 1:pos + 1 + ln]
        if 1 <= ln <= 64 and all(32 <= c < 127 for c in nm):
            sz = struct.unpack("<I", blob[pos + 1 + ln:pos + 5 + ln])[0]
            if sz and pos + 5 + ln + sz <= len(blob):
                if nm.decode() == name:
                    return blob[pos + 5 + ln:pos + 5 + ln + sz]
                pos += 5 + ln + sz
                continue
        pos += 1
    raise SystemExit(f"var {name} not found")


def messages(data: bytes, base_off: int = 0, start: int = 0, end: int = None):
    end = len(data) if end is None else end
    dec = D.Decoder(data)
    i = start
    while i < end:
        s = data.find(b"\x1e", i, end)
        if s < 0:
            break
        e = data.find(b"\x1b", s + 1, end)
        if e < 0:
            break
        body = data[s + 1:e]
        # a plausible message: printable, bounded, no long control-free garbage
        if 0 < len(body) <= 400 and all(b not in (0x00,) for b in body):
            text = D.to_text(dec.decode_range(s + 1, e))
            # reject binary regions: real text is almost entirely decoded kana/kanji
            bad = text.count("⟨") + text.count("·")
            good = sum(1 for ch in text if "\u3040" <= ch <= "\u30ff" or "\u4e00" <= ch <= "\u9fff"
                       or ch in "、。…！？ー\n ")
            if good >= 0.7 * max(1, good + bad) and good >= 4:
                yield base_off + s, body, text
        i = e + 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state")
    ap.add_argument("--var", default="CDRAM")
    ap.add_argument("--bin")
    ap.add_argument("--start", default="0")
    ap.add_argument("--end", default=None)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    if a.state:
        blob = pathlib.Path(a.state).read_bytes()
        data = var_region(blob, a.var)
        base = 0
    else:
        data = pathlib.Path(a.bin).read_bytes()
        base = 0
    start = int(a.start, 0)
    end = int(a.end, 0) if a.end else None

    rows = []
    for off, body, text in messages(data, base, start, end):
        rows.append((off, body, text))
    out = pathlib.Path(a.out)
    with out.open("w", encoding="utf-8") as f:
        f.write("offset\tsrc_bytes\tlines\tja\tja_clean\n")
        for off, body, text in rows:
            lines = text.count("\n") + 1
            clean = text.replace("\n", " / ")
            f.write(f"0x{off:06X}\t{len(body)}\t{lines}\t{text!r}\t{clean}\n")
    kana = sum(1 for r in rows for ch in r[2] if "\u3040" <= ch <= "\u30ff")
    print(f"{len(rows)} messages -> {out}")
    print(f"total body bytes {sum(len(b) for _, b, _ in rows)}, kana chars {kana}")
    print(f"mean line count {sum(t.count(chr(10))+1 for _,_,t in rows)/max(1,len(rows)):.1f}")
    for off, body, text in rows[:5]:
        print(f"  0x{off:06X} ({len(body):3d}B) {text.replace(chr(10),' / ')[:60]}")


if __name__ == "__main__":
    main()
