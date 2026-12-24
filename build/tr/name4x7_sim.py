#!/usr/bin/env python3
"""name4x7_sim — run the ASSEMBLED panel packer (build/helpers/name4x7.bin) and compare its output.

Why: `build/tr/name_pack4.py` is the spec of the 128-byte tile payload and `name4x7.asm` is the code
that must produce it. Two implementations are not allowed to disagree silently, so this runs the
real linked bytes in `cpu_sim` and diffs the payload against `pack()`.

The contract under test is the one in `tr/renderer_placement_s45_answer.md`:
    NAME is the dispatcher's index-8 target, run with MPR6 = $68, entered with the game's X/Y
    stashed in SAVE_X/SAVE_Y. It returns C=1 having written four tile words at $311E,X (X += 8),
    or C=0 with $07/$08/Y exactly as the stock prologue at $6D86-$6D92 leaves them.

What is faked (and what that means):
  * `$4250` (the game's VRAM writer) records its arguments and copies nothing, so the upload
    destination is checked but not the real VDC traffic;
  * the mapper is not modelled: the blob's absolute addresses are placed as-is, which is what the
    code sees once `boot` has mapped bank $68 at $C000-$DFFF;
  * C is read from the CPU afterwards, not from a real ret2 round-trip.

Usage
    python build/tr/name4x7_sim.py [--verbose]
Exit 0 = the assembled code reproduces the Python packer for every case.
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / 'build'))
sys.path.insert(0, str(ROOT / 'build/tr'))
from cpu_sim import CPU                      # noqa: E402
import name_pack4 as P                       # noqa: E402

BLOB = ROOT / 'build/helpers/name4x7.bin'
BASE = 0xDAC1              # first byte of the blob = PRE (the vars above it are .DEFINEs)
PRE = 0xDAC1               # the 9-byte X/Y save + jmp $CD00
NAME = 0xDC80              # the dispatcher's index-8 target
SAVEX, SAVEY = 0xDAB0, 0xDAB1
STREAM = 0x32D7            # the $32D7 record stream the $FC handler walks
NAMEBUF = 0x36B0           # the 6-cell player-name store
PAL = 0x3414               # palette nibble; the word's high byte is $F0 from the $6BEB fill
STAGE = 0x311E             # the tile-word staging buffer
FLUSHLEN = 0x33DA          # how many bytes $6A79 flushes from $311E
SCRATCH = 0xDEC0           # n4_scratch
FAKE_WRITER = 0x4250
FAKE_DISP = 0xCD00
COPIER = ROOT / 'build/helpers/namecopy.bin'
# operand the panel asks for -> (first tile, where the six letters are); Marble is a constant in namecopy.bin
PARTY = {0x36B0: (0x09C, 0x36B0), 0x36B5: (0x108, None), 0x36BA: (0x168, 0x36B9)}
SELECTED = 0x387A          # rows with count 6 name the selected member
FLAGS = 0x36BF             # the story flags start here


def build_image(name, operand=NAMEBUF, opcode_index=1, flush=8, stage_x=0, count=4, sel=0):
    mem = bytearray(0x10000)
    blob = BLOB.read_bytes()
    mem[BASE:BASE + len(blob)] = blob
    copier = COPIER.read_bytes()
    mem[0xDF40:0xDF40 + len(copier)] = copier
    code = bytes([
        0x85, 0x0E,              # sta $0E              ; byte count
        0xA5, 0x05, 0x85, 0x10,  # lda $05 / sta $10    ; source lo
        0xA5, 0x06, 0x85, 0x11,  # lda $06 / sta $11    ; source hi
        0xA5, 0x07, 0x85, 0x12,  # lda $07 / sta $12    ; dest word lo
        0xA5, 0x08, 0x85, 0x13,  # lda $08 / sta $13    ; dest word hi
        0x60,                    # rts
    ])
    mem[FAKE_WRITER:FAKE_WRITER + len(code)] = code
    mem[FAKE_DISP] = 0x60
    # the record stream: <opcode> <lo> <hi> <count>, the $FC opcode at `opcode_index`
    mem[STREAM + opcode_index] = 0xFC
    mem[STREAM + opcode_index + 1] = operand & 0xFF
    mem[STREAM + opcode_index + 2] = (operand >> 8) & 0xFF
    mem[STREAM + opcode_index + 3] = count
    mem[SELECTED] = sel
    mem[STREAM + opcode_index + 4] = 0x60
    # the name store, exactly as romaji_name leaves it
    who = [0x36B0, 0x36B5, 0x36BA][sel] if count == 6 else operand
    src = PARTY.get(who, (0, NAMEBUF))[1]
    for i in range(0x36B0, FLAGS):                 # no $FF anywhere: what a six-letter save looks like
        mem[i] = 0x1A
    mem[FLAGS] = 0xDD
    if src:
        for i, ch in enumerate(name):
            mem[src + i] = ord(ch)
    mem[PAL] = 0xD0                                # measured at the live hit
    mem[FLUSHLEN] = flush
    for i in range(0, 0x50, 2):                    # the $6BEB fill: 40 words of $F0A0
        mem[STAGE + i] = 0xA0
        mem[STAGE + i + 1] = 0xF0
    mem[0x2012] = 0x11                             # $12/$13 must come back unchanged
    mem[0x2013] = 0x22
    return mem


def run_name(name, operand=NAMEBUF, opcode_index=1, flush=8, stage_x=0, verbose=False, count=4, sel=0):
    mem = build_image(name, operand, opcode_index, flush, stage_x, count, sel)
    who = [0x36B0, 0x36B5, 0x36BA][sel] if count == 6 else operand
    mem[SAVEX] = stage_x
    mem[SAVEY] = opcode_index
    cpu = CPU(mem)
    cpu.run(NAME)
    ok = True

    def check(cond, msg):
        nonlocal ok
        if not cond:
            print(f'  FAIL {name!r} operand ${operand:04X}: {msg}')
            ok = False

    lo_i = opcode_index + 1
    if operand in PARTY and stage_x // 2 + 4 <= flush:
        tile = PARTY[who][0]
        check(cpu.c == 1, 'C flag not set on the pack path')
        words = [mem[STAGE + stage_x + 2 * i] | (mem[STAGE + stage_x + 2 * i + 1] << 8)
                 for i in range(4)]
        want = [(0xF0 << 8) | (tile + i) for i in range(4)]
        check(not any(mem[STAGE + stage_x + 9 + i] != 0xF0 for i in range(0, 0x30, 2)), 'wrote past its four cells')
        check(words == want, f'tile words {[hex(w) for w in words]} != {[hex(w) for w in want]}')
        check(cpu.x == stage_x + 8, f'X after pack = {hex(cpu.x)}, want {hex(stage_x + 8)}')
        check(cpu.y == lo_i + 2, f'Y after pack = {hex(cpu.y)}, want {hex(lo_i + 2)} '
                                 '(the walker resumes after the count byte, as the stock `ply` leaves it)')
        # $4250's A is a WORD count: 128 B payload = 64 words. Passing $80 (bytes) made it write the
        # payload and then 64 words of zeros back over the same 64-word VDC row - a blank name (s46).
        check(mem[0x200E] == 0x40, f'writer WORD count {mem[0x200E]:#04x}, want $40 (= 128 B / 2)')
        src = mem[0x2010] | (mem[0x2011] << 8)
        check(src == SCRATCH, f'writer source ${src:04X}, want ${SCRATCH:04X}')
        check(mem[0x2012] == 0x11 and mem[0x2013] == 0x22,
              f'$12/$13 not restored: {mem[0x2012]:#04x}/{mem[0x2013]:#04x}')
        dest = mem[0x2007] | (mem[0x2008] << 8)
        check(dest == tile * 16, f'upload address ${dest:04X}, want ${tile * 16:04X}')
        check(mem[FLAGS] == 0xDD, 'the story flags were touched')
        shown = 'Marble' if who == 0x36B5 else name
        want_payload, _ = P.pack(shown, palette=0x0F)
        got = bytes(mem[SCRATCH:SCRATCH + 128])
        if got != want_payload:
            bad = [i for i in range(128) if got[i] != want_payload[i]]
            print(f'  FAIL {name!r}: payload differs at {len(bad)} byte(s): '
                  + ', '.join('%d:%02X!=%02X' % (i, got[i], want_payload[i]) for i in bad[:8]))
            if verbose:
                for a, b in zip(P.proof(got), P.proof(want_payload)):
                    print('    got %s   want %s' % (a, b))
            ok = False
        elif ok:
            print(f'  ok   {name!r}: packed, payload matches pack() (128 B), '
                  f'tile words {[hex(w) for w in words]}, X={hex(cpu.x)}')
    else:
        check(cpu.c == 0, 'C flag set on a path that must fall back to the stock loop')
        check(mem[0x2007] == (operand & 0xFF), f'$07 = {mem[0x2007]:#04x}, want ${operand & 0xFF:02x}')
        check(mem[0x2008] == (operand >> 8), f'$08 = {mem[0x2008]:#04x}, want ${operand >> 8:02x}')
        check(cpu.y == lo_i + 2, f'Y = {cpu.y:#04x}, want {lo_i + 2:#04x} (lo index + 2)')
        check(cpu.x == stage_x, f'X = {cpu.x:#04x}, want {stage_x:#04x} (untouched)')
        if ok:
            print(f'  ok   operand ${operand:04X} (flush {flush}, X {stage_x}): stock path, '
                  f'C=0, $07/$08 right, Y={hex(cpu.y)}')
    return ok


def run_pre():
    """PRE must stash the game's X/Y and jump to the dispatcher."""
    mem = bytearray(0x10000)
    blob = BLOB.read_bytes()
    mem[BASE:BASE + len(blob)] = blob
    mem[FAKE_DISP] = 0x60
    cpu = CPU(mem)
    cpu.x, cpu.y = 0x06, 0x0B
    cpu.run(PRE)
    ok = mem[SAVEX] == 0x06 and mem[SAVEY] == 0x0B
    print(f'  {"ok  " if ok else "FAIL"} PRE: SAVE_X={mem[SAVEX]:#04x} SAVE_Y={mem[SAVEY]:#04x} '
          f'(want 06/0B)')
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--verbose', action='store_true')
    a = ap.parse_args()
    if not BLOB.exists():
        print(f'FAIL: {BLOB} missing - assemble build/helpers/name4x7.asm first')
        return 2
    print(f'blob: {BLOB.name} {BLOB.stat().st_size} B at ${BASE:04X}, '
          f'PRE ${PRE:04X}, NAME ${NAME:04X}')
    ok = run_pre()
    for name in ['user', 'A', 'AB', 'ABCDEF', 'MW', '', 'Zz9', "O'NEIL", 'A-9,']:
        ok = run_name(name, verbose=a.verbose) and ok
    ok = run_name('user', stage_x=4) and ok        # starts at cell 2 of an 8-cell row: fits
    ok = run_name('user', stage_x=8) and ok        # the PANEL row: compass 3 + space 1 = X 8
    ok = run_name('user', stage_x=8, flush=8) and ok
    ok = run_name('user', stage_x=8, opcode_index=19) and ok   # the real panel row: `FC` at index 19
    #   (the $FC sits 19 bytes into the row record; only this case can tell a restored Y from the
    #   4-tile loop's leftover Y=4 -- with opcode_index=1 both happen to be $04)
    ok = run_name('user', stage_x=10) and ok       # cell 5 + 4 > 8 -> falls back
    ok = run_name('user', flush=7) and ok
    for nm in ('Jerry', 'Dragon', 'A'):             # Marble's and the dragon's own rows, at the panel row's place
        for op in (0x36B5, 0x36BA):
            ok = run_name(nm, operand=op, stage_x=8, opcode_index=19) and ok
        for sel in (0, 1, 2):                       # Stats/Equip: count 6 = the selected member
            ok = run_name(nm, count=6, sel=sel) and ok
    for op in (0x390C, 0x36B1, 0xD843, 0x309E):     # every other $FC operand: stock path
        ok = run_name('user', operand=op) and ok
    print('PASS: assembled packer matches the Python spec in every case' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
