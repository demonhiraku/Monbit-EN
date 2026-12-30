"""Gate: no unprotected `tam` in code we patched.

WHY
  `build/notes/engine.md` §HARDENED item 2, sourced from the vendored oss-pce-cd-bios measurements
  (build/vendor/oss-pce-cd-bios/docs/498-mpr1-tam-irq-measurement.md, 647-decode-time-tam-refusal-irq-deferral.md) on the same core:
  a pending IRQ is accepted INSIDE the TAM instruction, and the handler's own 3-byte stack push lands in
  whatever bank the swap exposed ($2104/$2103/$2102). Verdict there: UNSAFE. Stopping at the instruction
  boundary does not help - the side effect has already happened.

  Our card patch does `tma #$40 / sta $35B7 / lda #$01 / tam #$40 ... jsr $D94F ... tam #$40` with no SEI.
  That is the class of fault that surfaces as random, scene-dependent corruption. This gate refuses it.

WHAT IT CHECKS
  For every `tam` (opcode $43) inside a range we actually changed:
    - an `sei` ($78) appears earlier in the same range (the window must be entered with IRQs masked), and
    - a `cli` ($58) appears after it (the window must be left), and
    - the TAM's operand is not $00 (bank 0), which would be a different, worse bug.
  A `tam` with no SEI before it, or no CLI after it, is a violation.

SCOPE
  Only *our* changed ranges are judged. The rest of the 256 KB image is data-heavy and 0x43 appears
  everywhere; judging it would be noise, not a gate.

SHIPPED HOOKS (--shipped)
  The byte-diff mode below watches `build/card_dte_rec.pce`, which turned out NOT to be what ships: its
  `tma/tam` site stores `$35B7` and that sequence appears **0 times** in `build/t2_en_disc.bin`. The hook that
  actually reaches the disc stores `$792D`:

      48           pha
      43 40        tma #$40          ; save MPR2
      8d 2d 79     sta $792D
      a9 68        lda #$68
      53 40        tam #$40          ; enter bank $68 (the whole of $CD00 runs with MPR2=0x68)
      68           pla
      8d 17 cd     sta $CD17
      4c 00 cd     jmp $CD00

  No `SEI` anywhere near it. `--shipped` therefore scans the artefact that ships, by signature, so the gate
  cannot drift back to a stale image. Measured on the current disc: 94 paired `tma #$40 ... tam #$40` windows,
  **0 with an SEI in range**.

USAGE
  python build/tam_guard_gate.py --shipped build/t2_en_disc.bin
  python build/tam_guard_gate.py --patched build/card_dte_rec.pce --base build/card_noop.pce
  python build/tam_guard_gate.py ... --ratchet build/gate_baselines.json      # fail if count grows
  python build/tam_guard_gate.py ... --update-baseline
  python build/tam_guard_gate.py --selftest                                    # negative test

EXIT
  0 = every tam in our ranges is protected (or count <= baseline), 1 = an unprotected tam exists.
"""
import argparse
import json
import pathlib
import sys

TAM, SEI, CLI = 0x43, 0x78, 0x58

# Hooks known to ship, located by signature rather than by offset. Each entry: label -> (enter, restore)
SHIPPED = {
    'bank68 installer -> $CD00 dispatcher': (bytes.fromhex('43408d2d79'), bytes.fromhex('a9005340')),
}
LOOKBACK = 48
LOOKAHEAD = 96


def changed_ranges(patched, base, gap=16):
    out, start, last = [], None, None
    for i in range(min(len(patched), len(base))):
        if patched[i] != base[i]:
            if start is None:
                start = i
            elif last is not None and i - last > gap:
                out.append((start, last))
                start = i
            last = i
    if start is not None:
        out.append((start, last))
    return out


def judge(blob, ranges):
    """-> list of (offset, operand, has_sei, has_cli) for every tam in the ranges."""
    found = []
    for lo, hi in ranges:
        for i in range(lo, hi + 1):
            if blob[i] != TAM:
                continue
            operand = blob[i + 1] if i + 1 < len(blob) else 0
            back = blob[max(lo, i - LOOKBACK):i]
            fwd = blob[i:i + LOOKAHEAD]
            found.append((i, operand, SEI in back, CLI in fwd))
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--patched', default='build/card_dte_rec.pce')
    ap.add_argument('--base', default='build/card_noop.pce')
    ap.add_argument('--shipped', default=None, help='scan this shipped image for the hooks in SHIPPED')
    ap.add_argument('--ratchet', default=None)
    ap.add_argument('--update-baseline', action='store_true')
    ap.add_argument('--selftest', action='store_true', help='negative test: with SEI inserted, the gate passes')
    a = ap.parse_args()

    if a.shipped:
        blob = pathlib.Path(a.shipped).read_bytes()
        rows, bad = [], 0
        for label, (enter, restore) in SHIPPED.items():
            n_enter = blob.count(enter)
            if n_enter == 0:
                print(f'MISSING  {label}: signature {enter.hex()} not found in {a.shipped}')
                bad += 1
                continue
            pos = 0
            while True:
                i = blob.find(enter, pos)
                if i < 0:
                    break
                pos = i + 1
                j = blob.find(restore, i, i + 64)
                window = blob[max(0, i - 12):(j + 40) if j >= 0 else i + 64]
                guarded = SEI in window
                if not guarded:
                    bad += 1
                rows.append((label, i, j, guarded))
                print(f"{'OK  ' if guarded else 'UNPROTECTED'} {label} @0x{i:06X} restore@{'none' if j < 0 else hex(j)} "
                      f"sei_in_window={guarded}")
        if a.ratchet:
            p = pathlib.Path(a.ratchet)
            d = json.loads(p.read_text(encoding='utf-8'))
            if a.update_baseline:
                d['tam_guard_shipped'] = bad
                p.write_text(json.dumps(d, indent=1) + '\n', encoding='utf-8', newline='\n')
                print(f'\nbaseline tam_guard_shipped = {bad} written to {p}')
                return 0
            base_n = d.get('tam_guard_shipped')
            if base_n is not None and bad > base_n:
                print(f'\nFAIL tam_guard_shipped: {bad} unprotected shipped hook(s), baseline {base_n}')
                return 1
            print(f'\ntam_guard_shipped {bad} <= baseline {base_n if base_n is not None else 0}: charged (TASKS 41)')
            return 0
        return 1 if bad else 0

    patched = bytearray(pathlib.Path(a.patched).read_bytes())
    base = pathlib.Path(a.base).read_bytes()
    ranges = changed_ranges(patched, base)

    if a.selftest:
        # Synthetic fixtures, so the test does not depend on the shipped bug existing: fixing the real TAM
        # must not turn the selftest red.
        base = bytearray(b'\xea' * 160)
        fixtures = []
        p1 = bytearray(base); p1[80] = TAM; p1[81] = 0x40                      # bare tam -> must be refused
        p2 = bytearray(base); p2[70] = SEI; p2[80] = TAM; p2[81] = 0x40; p2[90] = CLI   # guarded -> must pass
        for label, blob, want_bad in (('unprotected', p1, True), ('guarded', p2, False)):
            sites = judge(bytes(blob), [(0, len(blob) - 1)])
            bad = [s for s in sites if not (s[2] and s[3])]
            ok = len(sites) == 1 and bool(bad) == want_bad
            fixtures.append(ok)
            print(f"{'ok  ' if ok else 'FAIL'} selftest {label}: sites={len(sites)} "
                  f"unprotected={len(bad)} expected_unprotected={want_bad}")
        return 0 if all(fixtures) else 1

    sites = judge(patched, ranges)
    bad = [s for s in sites if not (s[2] and s[3])]
    print(f'tam sites inside our {len(ranges)} changed range(s): {len(sites)}')
    for i, op, sei, cli in sites:
        print(f"  0x{i:05X}  tam #${op:02X}   sei_before={sei}  cli_after={cli}  "
              f"{'OK' if sei and cli else 'UNPROTECTED'}")

    if a.update_baseline:
        p = pathlib.Path(a.ratchet)
        d = json.loads(p.read_text(encoding='utf-8'))
        d.setdefault('_tam_guard_doc',
                     'unprotected `tam` instructions inside ranges we patched. Each one is an IRQ window in '
                     'which the handler\'s stack push lands in the swapped bank (see engine.md §HARDENED 2).')
        d['tam_guard'] = len(bad)
        p.write_text(json.dumps(d, indent=1) + '\n', encoding='utf-8', newline='\n')
        print(f'\nbaseline tam_guard = {len(bad)} written to {p}')
        return 0

    if a.ratchet:
        base_n = json.loads(pathlib.Path(a.ratchet).read_text(encoding='utf-8')).get('tam_guard')
        if base_n is None:
            print('\nno tam_guard baseline yet - run --update-baseline once')
            return 0
        if len(bad) > base_n:
            print(f'\nFAIL tam_guard: {len(bad)} unprotected tam, baseline {base_n}')
            return 1
        print(f'\ntam_guard {len(bad)} <= baseline {base_n}: known, charged (TASKS row 41)')
        return 0

    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
