#!/usr/bin/env python3
"""Gate: the status panel's compass must not be drawn from the resident font page's letter slots.

WHY (BUG-4, measured 2026-12-07 — `tr/renderer_findings_s46.md`)
    The panel record draws the compass as literal record bytes and `$6C50` maps `byte -> tile byte+$80`:

        row 1  A0 A1 A2 -> $120 $121 $122      row 2  A3 A4 A5 -> $123 $124 $125
        row 3  63 64 65 -> $0E3 $0E4 $0E5    <- ASCII `c d e`, i.e. the EN font's lowercase slots

    The JP page holds the compass's bottom row in those three cells; the EN build injects its alphabet
    into page cells `$61-$7A` and so overwrote them. The panel then shows `cde` under the name field
    (state `s45_panel_after_retarget.ggs`: BAT row 5, cols 23-25 = `$F0E3 $F0E4 $F0E5`).

WHAT THIS GATE CHECKS (all from images, never from a doc)
    1. RECORD      the compass row's three literals are no longer `63 64 65`;
    2. LEGAL       each replacement literal keeps `$6C50`'s mapping legal: no composer opcode
                   (`$F2 $F4 $F9 $FB $FC $FD $21`), no terminator (`$FE $FF`), and `byte + $80` is the
                   same three-tile run;
    3. ART         the destination page cells hold the JP compass art (compared byte-for-byte with the
                   JP track, so a blank destination cannot pass);
    4. FONT        the origin cells `$63-$65` still hold the injected lowercase `c d e` — the fix must
                   move the ART, never the text.

Exit 0 = PASS. Any failure prints the cell and the byte that broke, and exits 1.
"""
import argparse
import pathlib
import sys

SECTOR, HEADER, DATA = 2352, 16, 2048
PAGE = 0x93000
REC_OLD = bytes.fromhex('fcba3604fe' + '636465' + 'fe')
REC_NEW = bytes.fromhex('fcba3604fe' + 'eff0f1' + 'fe')
ART_SRC = (0x63, 0x64, 0x65)
ART_DST = (0xEF, 0xF0, 0xF1)
GLYPH_C = bytes.fromhex('00 00 00 00 00 00 78 00 CC 00 C0 00 CC 00 78 00' + '00' * 16)
GLYPH_D = bytes.fromhex('00 00 1C 00 0C 00 0C 00 7C 00 CC 00 CC 00 76 00' + '00' * 16)
GLYPH_E = bytes.fromhex('00 00 00 00 00 00 78 00 CC 00 FC 00 C0 00 78 00' + '00' * 16)
OPCODES = {0x21, 0xF2, 0xF4, 0xF9, 0xFB, 0xFC, 0xFD, 0xFE, 0xFF}


def deframe(raw: bytes) -> bytes:
    out = bytearray()
    for off in range(0, len(raw) - SECTOR + 1, SECTOR):
        out += raw[off + HEADER:off + HEADER + DATA]
    return bytes(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--disc', default='build/t2_en_disc.bin')
    ap.add_argument('--jp', default='Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin')
    a = ap.parse_args()
    root = pathlib.Path(__file__).resolve().parent.parent
    ud = deframe((root / a.disc).read_bytes())
    jpu = deframe((root / a.jp).read_bytes())
    fails = []

    def cell(buf, n):
        return buf[PAGE + n * 32:PAGE + n * 32 + 32]

    # 1. record
    # GATE-SPEED (s72): every (overlapping) start of the pattern, found with bytes.find instead of a
    # Python-level startswith at each of ~52M offsets (105M calls, 19 s). Same offsets, same order.
    def find_all(buf, pat):
        out, i = [], buf.find(pat)
        while i >= 0:
            out.append(i)
            i = buf.find(pat, i + 1)
        return out
    old = find_all(ud, REC_OLD)
    new = find_all(ud, REC_NEW)
    if old:
        fails.append(f'record still draws `63 64 65` ({len(old)} site(s), first ud 0x{old[0]:06X})')
    if len(new) != 1:
        fails.append(f'patched compass record occurs {len(new)} time(s), expected exactly 1')

    # 2. legal literals + the tile run
    if new:
        lits = ud[new[0] + 5:new[0] + 8]
        for b in lits:
            if b in OPCODES:
                fails.append(f'literal ${b:02X} is a composer opcode/terminator')
        tiles = [b + 0x80 for b in lits]
        if any(tiles[i + 1] - tiles[i] != 1 for i in range(2)):
            fails.append(f'tiles {[hex(t) for t in tiles]} are not one run')

    # 3. art moved, 4. font intact
    art = b''.join(cell(jpu, n) for n in ART_SRC)
    if not any(art):
        fails.append('the JP source cells $63-$65 are blank - nothing to move')
    for i, n in enumerate(ART_DST):
        got = cell(ud, n)
        want = art[i * 32:(i + 1) * 32]
        if got != want:
            fails.append(f'page cell ${n:02X} (tile ${n + 0x80:03X}) does not hold the JP art')
    for n, want in zip(ART_SRC, (GLYPH_C, GLYPH_D, GLYPH_E)):
        if cell(ud, n) != want:
            fails.append(f'font cell ${n:02X} (tile ${n + 0x80:03X}) is no longer our lowercase glyph')

    if fails:
        for f in fails:
            print(f'  FAIL {f}')
        print(f'compass_slot: FAIL ({len(fails)} problem(s))')
        return 1
    print(f'compass_slot: PASS - record `EF F0 F1` -> tiles $16F-$171 holding the JP art; '
          f'font cells $63-$65 still `c d e`')
    return 0


if __name__ == '__main__':
    sys.exit(main())
