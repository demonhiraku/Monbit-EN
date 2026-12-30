"""Short menu labels must be PLAIN ASCII, not DTE-compressed.

Measured 2026-11-28: the menu/cook draw path ($6DCE / the $FB handler) does NOT expand dictionary
codes, while the message pump DOES. Every label this path draws was therefore missing its digraph
bytes and rendering as holes:

    "Mag"     stored 4D BB 20 20            -> drew "M"    (BB = "ag", invisible)
    "Message" stored 4D C5 73 BB 65         -> drew "Mse"  (C5 = "es", BB = "ag")
    "Flee"    stored 46 E4 65               -> drew "Fe"   (E4 = "le")

That is what looked like "clipping" in the battle menu and the MODE panel: the text was there and
correct, two of every few bytes just painted nothing.

These slots are short enough to hold the words literally (Mag 3/4 B, Message 7/10 B, WorldMap 8/8 B,
Normal 6/6 B), and a literal byte is correct in BOTH paths, so plain ASCII is never the wrong answer
here. Do not "fix" this by widening the menu instead: widening changes pixels, this changes bytes.

**NOT SUFFICIENT ON ITS OWN (measured 2026-11-28, after this patch was first shipped).** The same
drawer consumes TWO BYTES PER GLYPH and has no narrow mode, so with plain text it draws every other
character: `Mag` -> `Mg`, `Message` -> `Msae`. The remaining fix is draw-side — mirror the pump's
`advance2` rule in the `$FB`/menu advance (narrow to 1 byte per glyph only when the next two bytes are
both `< 0x80`; keep the 2-byte path for `0x81+` so untranslated rows in the same tables still render).
Keep this patch: plain bytes are exactly what a narrowing drawer needs. See
`build/dte_draw_paths_notes.md` (CORRECTION 2) and state
`build/states_captured/play_20261129_mode_panel.ggs`.

Usage:
  python build/plain_label_patch.py build/t2_en_disc.bin [--check]
"""
import argparse
import pathlib
import sys

# offset -> (english, expected_slot_bytes). The slot is the stored run length; the byte after it must
# be 0x00 and the bytes inside are space-padded, exactly as the translator left them.
LABELS = {
    # battle command table (loaded to CDRAM $A201); JP 魔法/逃げる/道具/影の戦士/防御
    0x0A45B1: ('Mag', 4),
    0x0A45B6: ('Flee', 6),
    0x0A45BD: ('Item', 4),
    0x0A45C2: ('Shadow', 8),
    0x0A45CB: ('Def', 4),
    # MODE panel (the screen with 魔法/メッセージ/世界地図 and the speed rows)
    0x0B6C98: ('Mag', 4),
    0x0B6C9D: ('Message', 10),
    0x0B6CA8: ('WorldMap', 8),
    # s59: the speed rows' $FB records point at 0x0B6CF3 / 0x0B6CFA / 0x0B6D01 (records at 0x0B6CC9/CD9/CE9,
    # identical in JP and EN). `Slow` used to be written at 0x0B6CF1 (8 B), 2 bytes BEFORE its record's
    # target: the drawer started at "ow" (the maintainer's `label resizeevidence.state`) and the JP `F6 7D` at
    # 0x0B6CF1 was overwritten. The speed canvas is 48 px with the pen at about x12 and ~7 px per glyph:
    # 5 glyphs fit, so `Normal` wrapped its "al" into the next canvas row. `Mid` reads as the middle speed.
    # Gate: build/mode_panel_gate.py (reads each record's drawn string off the built disc).
    0x0B6CF3: ('Slow', 6),
    0x0B6CFA: ('Mid', 6),
    0x0B6D01: ('Fast', 6),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('disc')
    ap.add_argument('--check', action='store_true', help='report only, write nothing')
    a = ap.parse_args()

    path = pathlib.Path(a.disc)
    data = bytearray(path.read_bytes())
    bad = 0
    for off, (text, slot) in sorted(LABELS.items()):
        raw = text.encode('ascii')
        if len(raw) > slot:
            print(f'  REFUSE 0x{off:06X}: {text!r} needs {len(raw)} B, slot is {slot}')
            bad += 1
            continue
        body = raw + b' ' * (slot - len(raw))
        if data[off + slot] != 0x00:
            print(f'  REFUSE 0x{off:06X}: no 0x00 terminator at +{slot} (found {data[off+slot]:#04x})')
            bad += 1
            continue
        if a.check:
            same = bytes(data[off:off + slot]) == body
            print(f'  {"ok  " if same else "DIFF"} 0x{off:06X} {slot}B {text!r}')
            continue
        data[off:off + slot] = body
        print(f'  wrote 0x{off:06X} {slot}B {text!r}')
    if bad:
        print(f'STOP: {bad} label(s) refused')
        return 1
    if not a.check:
        path.write_bytes(data)
        print(f'patched {len(LABELS)} labels into {path}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
