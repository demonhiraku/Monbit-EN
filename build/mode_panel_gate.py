"""MODE panel + seal list + name presets: every `21 FB lo hi` record must DRAW exactly its intended label (s59).

Why: the old gates checked the bytes each patcher wrote, not what the record reads. Three defects shipped
that way, all visible in the maintainer's `build/label resizeevidence*.state`:
  * `Slow` was written at 0x0B6CF1, but its record reads from 0x0B6CF3, so it drew "ow".
  * `Item` was written over `Fast`'s terminator, so the Fast row drew "Fast  Item".
  * the seal list (header `Signet`) shipped DTE codes. `$FB` rows do not expand them, so it drew "Sigt".
And `Normal` (6 glyphs) overflowed the 48 px speed canvas, which holds 5 (pen at about x12, ~7 px/glyph).

The check: read each record's pointer from the BUILT disc and map it with the sector's file<-CPU delta
(`-0xA91B0`, proven by the records themselves and by mode_item_patch). Read the string up to `00`, strip one
leading JP fullwidth space `81 40` (the JP's own indent, drawn blank) and trailing spaces. It must equal the
intended label, carry no byte >= $80, and fit the canvas where its capacity is measured.

    python build/mode_panel_gate.py [--bin build/t2_en_disc.bin]
"""
import argparse
import pathlib
import sys

DELTA = 0xA91B0
# record file offset -> (intended label, max glyphs or None when the canvas is unmeasured)
RECORDS = {
    0x0B6C70: ('Item', None),        # MODE row 0 (repointed by mode_item_patch)
    0x0B6C76: ('Mag', None),
    0x0B6C7C: ('Message', None),
    0x0B6C88: ('WorldMap', None),
    0x0B6CC8: ('Slow', 5),           # speed rows: 48 px canvas, 5 glyphs (measured s59)
    0x0B6CD8: ('Mid', 5),
    0x0B6CE8: ('Fast', 5),
    0x0B6A79: ('Signet', None),      # orb/seal list header (ev3) and its five rows
    0x0B6A87: ("Yua's Seal", None),
    0x0B6A93: ('Karia Seal', None),
    0x0B6A9F: ('Shia Seal', None),
    0x0B6AAB: ('Ameri Seal', None),
    0x0B6AB7: ("Aus's Seal", None),
}


def drawn(img, rec):
    if img[rec] != 0x21 or img[rec + 1] != 0xFB:
        return None, f'no 21 FB record at 0x{rec:06X} ({img[rec:rec + 2].hex(" ")})'
    tgt = (img[rec + 2] | img[rec + 3] << 8) + DELTA
    end = img.find(b'\x00', tgt)
    if end < 0 or end - tgt > 40:
        return None, f'no terminator within 40 B of 0x{tgt:06X}'
    return (tgt, bytes(img[tgt:end])), None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin', default='build/t2_en_disc.bin')
    a = ap.parse_args()
    img = pathlib.Path(a.bin).read_bytes()
    bad = 0
    for rec, (want, cap) in RECORDS.items():
        got, err = drawn(img, rec)
        if err:
            print(f'FAIL {want!r:14} {err}')
            bad += 1
            continue
        tgt, body = got
        text = body[2:] if body.startswith(b'\x81\x40') else body
        text = text.rstrip(b' ')
        why = []
        if any(b >= 0x80 for b in text):
            why.append('byte >= $80 (a DTE code or SJIS: $FB draws it as garbage)')
        if text != want.encode('ascii'):
            why.append(f'draws {text!r}')
        if cap is not None and len(text) > cap:
            why.append(f'{len(text)} glyphs > canvas {cap}')
        print(f'{"FAIL" if why else "ok  "} {want!r:14} record 0x{rec:06X} -> 0x{tgt:06X} {body!r}'
              + ('  <- ' + '; '.join(why) if why else ''))
        bad += bool(why)
    print(f'{"FAIL" if bad else "PASS"}: {len(RECORDS) - bad}/{len(RECORDS)} $FB records draw their label')
    bad += presets(img)
    return 1 if bad else 0


PRESETS = ['Abe', 'Waka', 'Uri', 'Oka', 'Naga', 'San', 'Yon', 'Gon']   # s59, the maintainer: no "-chan"
PRESET_COPIES = 77


def presets(img):
    """The 8 x 15-byte name-preset table, 77 copies: each entry plain ASCII, space-padded, 00 at byte 15.
    Entry 0 comes from name_list_patch.py, 1-7 from the corpus (tr/qa_cleanup.py) - two writers, one table."""
    ud = b''.join(img[s * 2352 + 16:s * 2352 + 16 + 2048] for s in range(len(img) // 2352))
    block = b''.join(n.encode('ascii') + b' ' * (14 - len(n)) + b'\x00' for n in PRESETS)
    n = ud.count(block)
    chan = ud.count(b'-chan')
    ok = n == PRESET_COPIES and chan == 0
    print(f'{"PASS" if ok else "FAIL"}: name presets {PRESETS} - {n}/{PRESET_COPIES} copies exact, '
          f'"-chan" left on the disc: {chan}')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
