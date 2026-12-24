#!/usr/bin/env python3
"""compass_slot_patch — BUG-4: give the status panel's compass back its third row.

WHAT IS WRONG (measured, s46 — `tr/renderer_findings_s46.md` §1, `tr/renderer_question_s45_answer.md` §2)
    The panel record draws the compass as THREE ROWS OF LITERAL RECORD BYTES and `$6C50` maps a literal
    byte to a tile with `tile = byte + $80` (carry into the high byte, which is then OR'd with `$3414`):

        row 1  A0 A1 A2  -> tiles $120 $121 $122   (art, untouched)
        row 2  A3 A4 A5  -> tiles $123 $124 $125   (art, untouched)
        row 3  63 64 65  -> tiles $0E3 $0E4 $0E5   <- these are ASCII `c d e` + $80

    Tiles `$0E3-$0E5` are slots of the resident 256-glyph page (page cell `n` -> tile `n + $80`, source
    at ud `0x093000`). In the JP track those three cells hold the compass's bottom row; the EN build
    injects its lowercase font into `n = $61-$7A` and therefore overwrote them. Result: the panel shows
    `cde` where the rose's bottom row belongs (state `s45_panel_after_retarget.ggs`, BAT row 5 cols 23-25
    = `$F0E3 $F0E4 $F0E5`).

WHAT THIS WRITES (data only, no code, no hook)
    1. the JP art for page cells `$63/$64/$65` -> the blank cells `$EF/$F0/$F1` (tiles `$16F/$170/$171`;
       measured blank in the JP page, and `$11E/$11F` are the only other blanks but their literals are
       `$1E/$1F`, one of which is the page-break token)
    2. the record's three literal bytes `63 64 65` -> `EF F0 F1`  (`$EF + $80 = $16F` with carry 1)

    Bytes `$F2`, `$F4`, `$F9`, `$FB`, `$FC`, `$FD`, `$21` are opcodes to the composer and `$FE/$FF` end
    it, so `$EF/$F0/$F1` are the only legal literals in that run. Nothing else in the image draws those
    three bytes as literals: the record site is unique in the whole user data.

WHY THE ART IS EMBEDDED
    The JP track must never be modified and the patcher runs on the built image, so the 96 art bytes are
    constants taken from `Games/…(Track 2).bin` ud `0x93000 + n*32`. `--check` re-reads the JP track when
    it is present and refuses if the constants no longer match it.

USAGE
    python build/compass_slot_patch.py build/t2_en_disc.bin --check   # report only, exit 1 if wrong
    python build/compass_slot_patch.py build/t2_en_disc.bin --write
Idempotent: a patched image reports "already patched". Runs BEFORE edcre, like every disc-stage writer.
"""
import argparse
import pathlib
import sys

SECTOR, HEADER, DATA = 2352, 16, 2048

PAGE = 0x93000                     # the resident 256-glyph page in the user-data stream (s37, verified here)
JP_TRACK = pathlib.Path(__file__).resolve().parent.parent / 'Games' / \
    'Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'

# record anchor: the third party-name row, the end-of-row marker and the compass bottom row. Unique in
# the whole user data on both the JP and the EN track (measured: 1 hit each).
REC_OLD = bytes.fromhex('fcba3604fe' + '636465' + 'fe')
REC_NEW = bytes.fromhex('fcba3604fe' + 'eff0f1' + 'fe')

ART_SRC = (0x63, 0x64, 0x65)       # JP page cells holding the compass bottom row
ART_DST = (0xEF, 0xF0, 0xF1)       # blank JP page cells we move it to (<= $F4; $F2/$F4 are opcodes)
ART = bytes.fromhex(
    '0E 00 06 00 00 00 00 00 00 00 00 00 00 00 00 00 1E 10 0E 08 00 00 00 00 00 00 00 00 00 00 00 00'
    'FB F8 0B 08 F8 F8 00 00 00 00 00 00 00 00 00 00 03 00 03 00 00 00 00 00 00 00 00 00 00 00 00 00'
    '80 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 C0 40 80 80 00 00 00 00 00 00 00 00 00 00 00 00')
assert len(ART) == 96, len(ART)

# page anchors: the EN build's own font must be in place, or we are looking at the wrong page
GLYPH_A = bytes.fromhex('00 00 38 00 6C 00 C6 00 C6 00 FE 00 C6 00 C6 00' + '00' * 16)
GLYPH_C = bytes.fromhex('00 00 00 00 00 00 78 00 CC 00 C0 00 CC 00 78 00' + '00' * 16)


def deframe(raw: bytes) -> bytes:
    out = bytearray()
    for off in range(0, len(raw) - SECTOR + 1, SECTOR):
        out += raw[off + HEADER:off + HEADER + DATA]
    return bytes(out)


def ud_to_raw(off: int) -> int:
    return (off // DATA) * SECTOR + HEADER + (off % DATA)


def jp_track_art():
    """The 96 JP art bytes straight off the pristine track, or None when it is not beside the tree."""
    if not JP_TRACK.exists():
        return None
    ud = deframe(JP_TRACK.read_bytes())
    return b''.join(ud[PAGE + n * 32:PAGE + n * 32 + 32] for n in ART_SRC)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('disc')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--write', action='store_true')
    a = ap.parse_args()
    if not (a.check or a.write):
        raise SystemExit('pick --check or --write')

    p = pathlib.Path(a.disc)
    ud = deframe(p.read_bytes())

    # --- the page we are about to write must be the resident font page of THIS build -------------
    cells = {n: ud[PAGE + n * 32:PAGE + n * 32 + 32] for n in ART_SRC + ART_DST}
    if ud[PAGE + 0x41 * 32:PAGE + 0x41 * 32 + 32] != GLYPH_A or cells[0x63] != GLYPH_C:
        print(f'FAIL: ud 0x{PAGE:06X} is not the EN resident font page '
              f'(cell $41 / cell $63 do not hold the injected `A` / `c`) - the load map moved?')
        return 1

    rec_old = [i for i in range(len(ud)) if ud.startswith(REC_OLD, i)]
    rec_new = [i for i in range(len(ud)) if ud.startswith(REC_NEW, i)]
    art_in = all(cells[n] == ART[i * 32:(i + 1) * 32] for i, n in enumerate(ART_DST))

    jp = jp_track_art()
    if jp is not None and jp != ART:
        print('FAIL: the embedded art no longer matches Games/…(Track 2).bin ud '
              f'0x{PAGE:06X} cells {", ".join(hex(n) for n in ART_SRC)} - re-derive, do not guess')
        return 1
    print(f'JP art source: {"re-read from the JP track" if jp else "embedded constant (JP track absent)"}')
    print(f'page cells $63/$64/$65 -> $EF/$F0/$F1 at ud '
          + ', '.join(f'0x{PAGE + n * 32:06X}' for n in ART_DST))

    if not rec_old and rec_new and art_in:
        print(f'already patched: record at ud 0x{rec_new[0]:06X}, art in page cells $EF-$F1')
        return 0
    if len(rec_old) != 1 or rec_new:
        print(f'FAIL: the compass record occurs {len(rec_old)} time(s) as stock and {len(rec_new)} '
              'time(s) patched; expected exactly 1 stock - refusing to guess')
        return 1
    if not art_in and any(cells[n] != b'\x00' * 32 for n in ART_DST):
        print('FAIL: a destination page cell is neither blank nor our art - refusing to overwrite')
        return 1

    print(f'record at ud 0x{rec_old[0]:06X}: `63 64 65` -> `EF F0 F1` '
          f'(tiles $E3-$E5 -> $16F-$171); art 96 B into the page')
    if a.check:
        print('ready: the stock compass row and the blank page cells are exactly where they should be')
        return 0

    buf = bytearray(p.read_bytes())
    for i, n in enumerate(ART_DST):
        u = PAGE + n * 32
        r = ud_to_raw(u)
        buf[r:r + 32] = ART[i * 32:(i + 1) * 32]
    r = ud_to_raw(rec_old[0])
    buf[r:r + len(REC_NEW)] = REC_NEW
    p.write_bytes(bytes(buf))
    print(f'wrote 3 x 32 B of art + {len(REC_NEW)} B of record; edcre must run over this image afterwards')
    return 0


if __name__ == '__main__':
    sys.exit(main())
