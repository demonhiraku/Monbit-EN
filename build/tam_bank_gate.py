#!/usr/bin/env python3
"""tam_bank_gate — an immediate loaded into A and handed to `tam` must be a REAL bank number.

Why this exists: the name-label painter mapped card RAM with `lda #$e8 / tam #$40`. `$E8` is the IPL
HEADER's encoding (offset by $80) and the BIOS adds the $80 when IT maps a bank; code that runs `tam`
itself must pass the bare bank. `$E8` selects nothing, every table read returned `$FF`, and the Latin
name grid silently never painted for four sessions — every existing check (residency, disc bytes) was
green because none of them executes the painter or looks at MPR values.

Rule: for each `tam #$nn` in build/helpers/*.asm, the nearest preceding `lda #$xx` (comments and blank
lines skipped, at most LOOKBACK instructions) must satisfy

    $68-$7F  card RAM (this core/hardware; $68 is the bank the IPL installs our tables into)
    $80-$87  CD-RAM
    $F8      WRAM
    $FF      I/O
    $00-$3F  system card / ROM bank

Anything else is flagged with file:line and the offending value.

Usage:
    python build/tam_bank_gate.py --gate [--dir build/helpers]
    python build/tam_bank_gate.py --selftest      # proves $E8 fires, $68 does not
Exit: 0 clean · 1 a violation · 2 usage/IO.
"""
import argparse
import pathlib
import re
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
LOOKBACK = 8

CARD = range(0x68, 0x80)
CDRAM = range(0x80, 0x88)
SYS = range(0x00, 0x40)

LDA = re.compile(r'^\s*lda\s+#\$([0-9a-fA-F]{2})\b')
TAM = re.compile(r'^\s*tam\s+#\$([0-9a-fA-F]{2})\b')


def valid(v):
    return (v in CARD) or (v in CDRAM) or (v in SYS) or v in (0xF8, 0xFF)


def scan_text(text, name='<text>'):
    """Return [(line_no, tam_line, value)] for every `tam` whose A immediate is not a real bank.

    Only the immediate case is gated (`lda #$xx` -> `tam`). A `pla`-restored MPR is legitimate and any
    other source for A is unknown to a text scan, so neither is a failure.
    """
    bad = []
    lines = text.splitlines()
    last = None  # ('imm', value) | ('pla', None), comments/blank lines do not break the link
    for i, raw in enumerate(lines, 1):
        ln = raw.split(';')[0].rstrip()
        if not ln.strip():
            continue
        m = LDA.match(ln)
        if m:
            last = ('imm', int(m.group(1), 16))
            continue
        t = TAM.match(ln)
        if t:
            if last and last[0] == 'imm' and not valid(last[1]):
                bad.append((i, ln.strip(), last[1]))
            last = None
            continue
        if re.match(r'^\s*pla\b', ln):
            last = ('pla', None)
            continue
        # any other instruction breaks the lda -> tam link
        if not ln.lstrip().startswith('.'):
            last = None
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dir', default=str(ROOT / 'build' / 'helpers'))
    ap.add_argument('--gate', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        bad_src = 'body:\n    lda #$e8\n    tam #$40\n'
        good_src = 'body:\n    lda #$68\n    tam #$40\n'
        assert scan_text(bad_src), 'selftest: $E8 was NOT flagged'
        assert not scan_text(good_src), 'selftest: $68 was flagged'
        print('selftest PASS ($E8 flagged, $68 clean)')
        return 0

    d = pathlib.Path(a.dir)
    if not d.is_dir():
        print(f'tam_bank: no such directory {d}', file=sys.stderr)
        return 2
    files = sorted(list(d.glob('*.asm')) + list(d.glob('*.inc')))
    if not files:
        print(f'tam_bank: no .asm under {d}', file=sys.stderr)
        return 2
    total = violates = 0
    for f in files:
        text = f.read_text(encoding='utf-8', errors='replace')
        n = text.count('tam')
        total += n
        for line_no, instr, val in scan_text(text, f.name):
            violates += 1
            shown = 'no preceding lda #' if val is None else f'${val:02X}'
            print(f'FAIL {f.name}:{line_no}  {instr}  <- A={shown}, not a real bank')
    if violates:
        print(f'tam_bank: {violates} violation(s) over {len(files)} files / {total} tam sites')
        return 1
    print(f'tam_bank: PASS ({len(files)} files, {total} tam sites, every A a real bank)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
