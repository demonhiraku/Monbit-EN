"""L1 gate — the message box may never ask for a sixth line.

Why this exists (2026-12-04): the 邪帝ギール cutscene's top strip is a text-box overrun. The writer is
descriptor-driven, and the message-box descriptor at body `0x862A4` (raw Track 2 `0x9B2B4`, CPU
`$72A4`) holds **H = 6** rows at field +5 while only five slots fit: slot 6 (`0x7D5..0x7EF`) is aliased
by the cutscene's mask band. Two 16-cell pattern pushes then land at BAT word `0x60` (row 1, cols
32..63) and paint the strip (`build/tr/l1_strip_writer.md`).

Nothing in the build chain noticed, because the corpus gate counts lines per `{1E}` page and the
descriptor is code, not text. This gate reads the descriptor itself.

  H <= 5                     the box fits the pool; the strip cannot be drawn
  H == 6                     today's defect ("known"), reported and ratcheted, not fatal
  H >  6 or a missing/moved  FAIL — the descriptor drifted, or the pattern is no longer unique

The ratchet is what makes it useful before the fix: any change that makes the overrun worse fails the
build, and when the fix lands (H 6 -> 5, or a `$7C` reset in the `0x1E` handler) flip `--max-height 5`
and it becomes the regression test.

Usage
  python build/l1_gate.py                 # report + ratchet at 6
  python build/l1_gate.py --max-height 5  # blocking form (after the fix)
  python build/l1_gate.py --quiet         # exit code only
"""
import argparse
import sys
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "build"))

BODY = ROOT / "build" / "t2_en_dte_rec.bin"
DESC = bytes.fromhex("e0 74 04 15 1b 06 02 14 1e 08 11")   # $74E0, x=4, y=21, W=27, H=6, frame+wrap
H_OFFSET = 5                                               # +5 = height in rows
TARGET = 5                                                 # slot 6 is the band


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-height", type=int, default=6,
                    help="ratchet: fail above this (default 6 = today's known defect)")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    raw = BODY.read_bytes()
    import romaji_name_patch as R
    ud = R.deframe(raw)
    hits = []
    i = ud.find(DESC)
    while i >= 0:
        hits.append(i)
        i = ud.find(DESC, i + 1)
    if len(hits) != 1:
        print(f"FAIL: the box descriptor pattern has {len(hits)} hit(s) in the body — it must be unique "
              f"(the writer's constants moved)")
        return 1
    at = hits[0]
    h = ud[at + H_OFFSET]
    if h > a.max_height:
        print(f"FAIL: box descriptor at ud 0x{at:X} asks for H={h} rows (ratchet {a.max_height}, "
              f"target {TARGET}) — lines beyond 5 write slot 6 and paint the 邪帝ギール strip")
        return 1
    if not a.quiet:
        state = "OK" if h <= TARGET else f"KNOWN DEFECT (target {TARGET})"
        print(f"PASS: box descriptor ud 0x{at:X} H={h} rows — {state}; ratchet {a.max_height}. "
              f"See build/tr/l1_strip_writer.md for the two pushes that land at BAT 0x60.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
