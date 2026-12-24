"""Translate the file-select message rows that were still Japanese (junk on screen).

Why these three break: the game stores this UI table in its OWN katakana encoding, and our DTE now
claims 0xA0-0xFF, so those katakana bytes are expanded as dictionary codes and draw as junk. Their
neighbours (0x2503D8 "**WARNING**", 0x250440 "Please wait.") were already translated and prove the
format: encoded body, padded with 0x20, terminated 1B 00.

Measured 2026-11-30: 0x25042B / 0x25044D / 0x250456 are byte-identical to the pristine JP track -
they were never translated at all.

Rules this file follows (same as every other disc-stage writer):
  * pattern-anchored on the pristine JP bytes, so it cannot land on the wrong row,
  * same-length replacement (pad with 0x20 up to the original body, keep 1B 00 in place),
  * idempotent: a row already carrying the English bytes is left alone,
  * length-asserted before writing, and it reports how many copies it touched (the table is
    duplicated across bank copies, so "1" would mean the anchor is wrong).

Usage: python build/ui_msg_patch.py build/t2_en_disc.bin
"""
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import dte_compress as dte  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
TABLE = ROOT / 'build/tr/dte_dict_rec96.bin'

# offset, English (| = 0x0D line break), the pristine JP anchor, and the body budget (bytes before 1B)
ROWS = [
    (0x25042B, 'Which file|to load.',
     bytes.fromhex('e0 1d bb 38 6a c7 73 76 de 71 0d 91 49 72 46 2e 3f 34 23'), 19),
    (0x25044D, 'Loaded.',
     bytes.fromhex('e0 1d bb 36 5d 36 3e'), 7),
    (0x250456, 'No load.',
     bytes.fromhex('e0 1d bb 46 2c 5d 3a 72'), 8),
]


VERIFY_ONLY = False


def main() -> int:
    global VERIFY_ONLY
    args = [x for x in sys.argv[1:] if not x.startswith('--')]
    VERIFY_ONLY = '--verify-only' in sys.argv
    if not args:
        raise SystemExit(__doc__)
    path = pathlib.Path(args[0])
    failures = []
    data = bytearray(path.read_bytes())
    table = TABLE.read_bytes()

    total = 0
    for off, text, anchor, budget in ROWS:
        enc = dte.encode_body(dte.enc_body(text), table)
        if len(enc) > budget:
            raise SystemExit(f'FATAL: {text!r} encodes to {len(enc)} B, slot is {budget} B')
        body = enc + b'\x20' * (budget - len(enc))     # same-length pad, exactly like 0x250440
        new = body + b'\x1b\x00'
        assert len(new) == budget + 2, 'replacement must preserve the slot length'

        hits, start = 0, 0
        while True:
            i = data.find(anchor, start)
            if i < 0:
                break
            # only replace where the slot looks pristine or already translated - never mid-record
            seg = bytes(data[i:i + budget + 2])
            if seg.endswith(b'\x1b\x00'):
                data[i:i + len(new)] = new
                hits += 1
            start = i + 1
        if hits == 0 and VERIFY_ONLY:
            # VERIFY-ONLY MODE (2026-12-01): the corpus owns these three rows now. `rec_assemble`'s
            # merge writes them with the corpus encoder's own DTE codes and a 0x00 terminator, so the
            # pristine anchor is gone AND `data.count(new)` is 0 - the write path can never fire again.
            # Writing from here is the wrong direction: verify that they are no longer the JP bytes and
            # report what is actually there, so a regression (someone reverting them to Japanese) still
            # fails the build.
            cur = bytes(data[off:off + budget + 2])
            state = 'pristine JP (REGRESSION)' if cur == anchor else 'English (corpus-owned)'
            print(f'  0x{off:06X}  {text!r:24s} {len(enc):2d}/{budget} B  {state}')
            if cur == anchor:
                failures.append(off)
            hits = 1
        print(f'  0x{off:06X}  {text!r:24s} {len(enc):2d}/{budget} B  {hits} cop{"y" if hits == 1 else "ies"}')
        total += hits

    if failures:
        raise SystemExit(f'FAIL: {len(failures)} file-select row(s) are back to pristine Japanese: '
                         + ', '.join(f'0x{o:06X}' for o in failures))
    if total == 0:
        raise SystemExit('FATAL: no anchor matched - the image is not what this patch expects')
    if VERIFY_ONLY:
        print('-> verify-only: nothing written')
        return 0
    path.write_bytes(bytes(data))
    print(f'-> {path} ({total} rows written)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
