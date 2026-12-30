#!/usr/bin/env python3
"""wrap_phase_gate.py - two s56 box-layout fixes, read off the BUILT disc so neither can quietly revert.

WRAP-PHASE-1  Every drawn line starts at pen 3 (tramp.asm `indent`, $7934: lda #$03 / sta $7b / jmp $775B).
              The auto-wrap in helper_adv.asm used `stz $7b / jsr $775b`, so a wrapped line started 3 px
              left of every CR line ("bad indent.state", 2026-12-11). Checked: the advance helper at
              bank $68 $C7B0 calls $7934, and the pen-0 pair `64 7B 20 5B 77` occurs nowhere in bank $68.

JOIN-BREAK-1  A continuation record whose JP predecessor ends its last line with a CR must start its own
              line in English. 0x2333A1 ("...5 evil kings.") ends without one, so 0x233500 ("The people
              all fear.") joined line 3 after the slot's pad spaces, ran past 192 px and broke "al|l".
              The break lives at the START of 0x233500 (draft_manual_zz_elder.tsv), so the predecessor's
              pad spaces trail line 3 instead of indenting line 4. Checked in the frozen corpus and on disc.

Usage:  python build/wrap_phase_gate.py [--selftest]
"""
import pathlib
import sys

B = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(B))
from voice_subs_gate import tail_banks   # noqa: E402  (bank $68 = the 4 records before bank $69's)

DISC = B / 't2_en_disc.bin'
CORPUS = B / 'tr' / 'corpus.tsv'
ADVANCE = 0xC7B0 - 0xC000          # helper_adv.asm `advance`
WRAP_CALL = bytes.fromhex('203479eaea')   # jsr $7934 / nop / nop  (replaces stz $7b / jsr $775b)
PEN0_PAIR = bytes.fromhex('647b205b77')   # stz $7b / jsr $775b
JOIN_BREAKS = {0x233500: b'\x0d'}  # record offset -> the first byte it must carry


def check(raw, corpus_text):
    errs = []
    b68, _, _ = tail_banks(raw)
    adv = b68[ADVANCE:ADVANCE + 0x12]
    if WRAP_CALL not in adv:
        errs.append(f'helper_adv $C7B0 does not wrap through indent: {adv.hex(" ")}')
    if PEN0_PAIR in b68:
        errs.append(f'bank $68 still holds `stz $7b / jsr $775b` at ${0xC000 + b68.find(PEN0_PAIR):04X}')
    rows = {}
    for ln in corpus_text.splitlines()[1:]:
        f = ln.split('\t')
        if len(f) >= 3:
            rows[int(f[0], 16)] = f[2]
    for off, first in JOIN_BREAKS.items():
        en = rows.get(off)
        if en is None or not en.startswith('\\n'):
            errs.append(f'corpus row 0x{off:X} does not start with \\n: {en!r}')
        if raw[off:off + len(first)] != first:
            errs.append(f'disc record 0x{off:X} starts {raw[off:off + 4].hex(" ")}, expected {first.hex()}')
    return errs


def main():
    raw = DISC.read_bytes()
    corpus = CORPUS.read_text(encoding='utf-8')
    errs = check(raw, corpus)
    if '--selftest' in sys.argv[1:]:
        bad = bytearray(raw)
        n = len(bad) // 2352
        rec = (n - 8) * 2352 + 16 + ADVANCE          # bank $68 record 0, the advance helper
        i = bytes(bad[rec:rec + 0x12]).find(WRAP_CALL)
        if i >= 0:
            bad[rec + i:rec + i + 5] = PEN0_PAIR
        for off in JOIN_BREAKS:
            bad[off] = 0x54
        mut = check(bytes(bad), corpus.replace('\t\\nThe people all fear.', '\tThe people all fear.'))
        if len(mut) < 3:
            errs.append(f'selftest: the mutated disc/corpus raised only {len(mut)} of 3+ errors: {mut}')
    for e in errs:
        print('FAIL', e)
    if errs:
        return 1
    print(f'PASS wrap_phase: auto-wrap starts at pen 3 via $7934; {len(JOIN_BREAKS)} join break(s) on disc')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
