"""System Card BIOS spec: derive the EX_ slot table from the card, and assert our documented map.

WHY
  On 2026-12-05 four BIOS facts were invented in the notes (slots $37/$3A/$3D/$40, and a non-existent
  `$E0A7 EX_SETRED`) because the slot numbers were inferred from entry-address spacing instead of read from a
  source. The official manual's OCR then appeared to disagree with the vendored reimplementation. Both were
  avoidable: the System Card carries the table in executable form.

WHERE THE TABLE LIVES
  `build/vendor/stocksys/syscard3.pce` is **bank-shifted**: the file begins with the fixed bank, so CPU
  `$E000` == file offset `0x0000`, and slot N's entry is a 3-byte `JMP abs` at `$E000 + 3*N`. Slot `$3A`
  therefore *must* sit at `$E0AE` — the arithmetic alone settles the disputed label.

HOW A SLOT IS IDENTIFIED
  Not by name, by behaviour: each EX_ routine loads a VDC register index into `$F7` and stores it to `$0000`
  (the VDC address port) before touching the data ports. `LDA #$00` -> MAWR (VRAM write address, `EX_SETWRT`),
  `LDA #$01` -> MARR (VRAM read address, `EX_SETRED`), `LDA #$10` -> SOUR (DMA source, `EX_SETDMA`).

MEASURED (this card, this file)
  slot $39 @ $E0AB -> $E42F   reg 1  (MARR)  = EX_SETRED
  slot $3A @ $E0AE -> $E446   reg 0  (MAWR)  = EX_SETWRT
  slot $3B @ $E0B1 -> $E45D   reg $10 (SOUR) = EX_SETDMA
  slot $3C @ $E0B4 -> $E621   (BCD conversion) = EX_BINBCD
  The `$3A` routine is `PHA / LDA #$00 / STA $F7 / STA $0000 / PLA / STA $0002 / STX $0003 / ...` — i.e.
  **A = low byte, X = high byte**, confirmed by the code rather than by convention.

  Verdict on the earlier conflict: the vendored reimplementation was RIGHT ($39/$3A/$3B/$3C) and the manual's
  OCR was one slot high (`[$3BJ` for SETWRT). Do not "reconcile" them again; this file is the spec.

USAGE
  python build/bios_spec.py                # print the derived table
  python build/bios_spec.py --ratchet      # assert the documented map (gate)
  python build/bios_spec.py --selftest     # prove the checks can fail
EXIT 0 = matches spec, 1 = drift (wrong card, wrong offset, or a doc claim that no longer holds).
"""
import argparse
import sys

CARD = 'build/vendor/stocksys/syscard3.pce'
BASE = 0xE000

# The map we document. If the card changes, this must be re-derived, not patched to fit.
EXPECTED = {
    0x39: ('EX_SETRED', 0xE42F, 0x01),
    0x3A: ('EX_SETWRT', 0xE446, 0x00),
    0x3B: ('EX_SETDMA', 0xE45D, 0x10),
    0x3C: ('EX_BINBCD', 0xE621, None),
}


def foff(addr):
    """CPU address -> file offset, for a bank-shifted card image (fixed bank first)."""
    if BASE <= addr <= 0xFFFF:
        return addr - BASE
    bank = addr >> 13
    return 0x2000 + bank * 0x2000 + (addr & 0x1FFF)


def entry(blob, slot):
    o = slot * 3
    if blob[o] != 0x4C:
        raise SystemExit(f'slot ${slot:02X}: expected JMP at offset 0x{o:X}, found {blob[o]:02X} '
                         f'(wrong card or wrong bank offset)')
    return blob[o + 2] << 8 | blob[o + 1]


def vdc_reg_index(blob, target):
    """The register index the routine selects: `LDA #imm / STA $F7 / STA $0000`."""
    i = foff(target)
    win = blob[i:i + 24]
    for k in range(len(win) - 6):
        if win[k] == 0xA9 and win[k + 2] == 0x85 and win[k + 3] == 0xF7:
            return win[k + 1]
    return None


def check(blob, expected=None):
    """-> list of (slot, name, target_ok, reg_ok, detail)."""
    expected = EXPECTED if expected is None else expected
    out = []
    for slot, (name, want_target, want_reg) in sorted(expected.items()):
        try:
            got = entry(blob, slot)
        except SystemExit as e:
            out.append((slot, name, False, False, str(e)))
            continue
        reg = vdc_reg_index(blob, got)
        target_ok = got == want_target
        reg_ok = want_reg is None or reg == want_reg
        out.append((slot, name, target_ok, reg_ok,
                    f'target=${got:04X} (want ${want_target:04X})  vdc_reg={reg if reg is None else hex(reg)} '
                    f'(want {want_reg if want_reg is None else hex(want_reg)})'))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--card', default=CARD)
    ap.add_argument('--ratchet', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    blob = open(a.card, 'rb').read()

    if a.selftest:
        ok = True
        # P1: the real card must pass
        real = check(blob)
        if not all(t and r for _, _, t, r, _ in real):
            print('FAIL selftest: real card does not match EXPECTED')
            ok = False
        # P2: a shifted card (as if the 512-byte .pce header were present) must fail, not silently pass
        shifted = b'\x00' * 0x200 + blob
        try:
            bad = check(shifted)
            caught = not all(t and r for _, _, t, r, _ in bad)
        except SystemExit:
            caught = True
        if not caught:
            print('FAIL selftest: a header-shifted card passed - the offset assumption is unchecked')
            ok = False
        # P3: a wrong expected map must be reported
        wrong = dict(EXPECTED); wrong[0x3A] = ('EX_SETWRT', 0xE42F, 0x00)
        if all(t and r for _, _, t, r, _ in check(blob, wrong)):
            print('FAIL selftest: a deliberately wrong slot map was accepted')
            ok = False
        print(f"{'ok  ' if ok else 'FAIL'} selftest: card matches, shifted card rejected, wrong map rejected")
        return 0 if ok else 1

    rows = check(blob)
    for slot, name, t_ok, r_ok, detail in rows:
        flag = 'OK  ' if (t_ok and r_ok) else 'FAIL'
        print(f'{flag} slot ${slot:02X} @ ${BASE + slot * 3:04X}  {name:<10} {detail}')

    if a.ratchet:
        bad = [r for r in rows if not (r[2] and r[3])]
        if bad:
            print(f'\nFAIL bios_spec: {len(bad)} slot(s) do not match the documented map')
            return 1
        print(f'\nbios_spec: {len(rows)} slots match the card')
        return 0
    return 0 if all(t and r for _, _, t, r, _ in rows) else 1


if __name__ == '__main__':
    sys.exit(main())
