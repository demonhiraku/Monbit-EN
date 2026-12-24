"""vm_operand gate (OPERAND-GUARD-1): no writer may change a UI-VM pointer operand or the script bytes in front of
the text it points at.

WHY (s59 FIELD-CAST-1, 2026-12-15): corpus row 0X12B4EF (the pig line) was claimed 1 byte early and overwrote the
HIGH byte of `E0 B0 30 AA` at bank $85 $AA2C. That operand is the base of the field-magic message table
(`82:84A1` walks N strings from `($94)`), so it became $4130 and every field cast message drew bank $80 code
(`tr/s59_cast/field_cast_for_hermes.md`). `claim_target`'s opcode class only looks at a claim's FIRST pristine
byte, and that byte here was the operand ($AA), so nothing caught it. BUG-5 part 1 (s58, 0x135942) was the same
class: a body that started on a `b0` call's pointer operand.

THE ANCHOR (s61, closes the open question in tr/operand_guard_s60.md). A backward "is the byte before an opcode"
test flags 94% of real rows (Hermes s60), because kana bytes overlap the opcode ranges. What a text-follows pointer
has that noise does not: CD loads are SECTOR-aligned (2,048 B), so a real pointer's low 11 bits equal the low 11
bits of its target's position in the user-data stream. Measured: `$AA30` -> ud 0x104A30 (pig), `$AB77` -> ud
0x105B77 (pig copy 2), `$A928` -> ud 0x10D928 (BUG-5 spy). An anchor is a `B0 lo hi` with
  * hi in $A0-$BF (the MPR5 window the VM runs from),
  * the call shape before it: `E0 B0`, `AA B0`, or `E0 A4 nn B0` (the only prefixes above the noise floor in the
    distance histogram; noise is ~flat at ~14 per distance over 24),
  * a target t in p+3..p+26 with t & 0x7FF == V & 0x7FF,
  * no 0x1E record marker in [p+3, t) (a marker there is a proven record start; the "target" is then chance).
That gives 141 anchors in the pristine stream. For each one the TEXT START IS PROVEN: it is t.

Checks, on the de-framed user-data stream:
  A (built disc)  every `E0 B0` instruction whose opcode bytes ship unchanged ships its operand unchanged (scanned
                  with the pointer test, so an operand that itself reads `e0 b0` is not taken for an opcode).
  B (claims)      no row in en_all_rec.tsv starts inside an E0 B0 operand.
  C (built disc)  for every anchor, the bytes from the `B0` opcode up to t ship pristine: the opcode, the pointer
                  and any operand bytes between are script, the text starts at t. This is what caught the three
                  E0-headed rows s61 moved (0X12D11D, 0X133F53, 0X1375F5): their English had overwritten the
                  whole instruction, which A/B (and claim_target, which only counts them) let through.
Poison self-test: re-applies the pig byte (0x41 at ud 0x104A2F) and requires A and C to fire.

Exit 0 = clean, 1 = a hit, 2 = self-test failed. HARD: the count must be 0.

  python build/vm_operand_gate.py [build/t2_en_disc.bin]
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import enemy_names_patch as E  # noqa: E402  (deframe + the pristine track path)

SECTOR, HEAD, USER = 2352, 16, 2048
WINDOW = 24
PIG = 0x104A2F                      # ud of the operand byte FIELD-CAST-1 overwrote


def ud_of(raw):
    s, r = divmod(raw, SECTOR)
    return s * USER + (r - HEAD)


def raw_of(ud):
    return (ud // USER) * SECTOR + HEAD + ud % USER


def instructions(jp):
    """`E0 B0 lo hi` whose operand is a plausible pointer (hi in $A0-$BF). `e0 b0` is common in data (7,776 hits)
    and an operand can itself read `e0 b0` (ud 0x48CB7A: `e0 b0 e0 b0`); the pointer test keeps both out."""
    out, i = [], jp.find(b'\xe0\xb0')
    while i >= 0:
        if 0xA0 <= jp[i + 3] <= 0xBF:
            out.append(i)
        i = jp.find(b'\xe0\xb0', i + 1)
    return out


def anchors(jp):
    """(p, V, t): a `B0 lo hi` call whose pointer V provably targets ud t (see the module docstring)."""
    out = []
    for m in re.finditer(rb'\xb0', jp):
        p = m.start()
        if p < 3 or p + 3 >= len(jp):
            continue
        hi = jp[p + 2]
        if not (0xA0 <= hi <= 0xBF):
            continue
        if not (jp[p - 1] in (0xE0, 0xAA) or jp[p - 3:p - 1] == b'\xe0\xa4'):
            continue
        v = jp[p + 1] | hi << 8
        for t in range(p + 3, p + 3 + WINDOW):
            if (t & 0x7FF) == (v & 0x7FF):
                if 0x1E not in jp[p + 3:t]:
                    out.append((p, v, t))
                break
    return out


def measure(jp, en, ops, anch, claims):
    a = [p for p in ops if en[p:p + 2] == jp[p:p + 2] and en[p + 2:p + 4] != jp[p + 2:p + 4]]
    starts = {q for p in ops for q in (p + 2, p + 3)}
    b = [(k, u, txt) for k, u, txt in claims if u in starts]
    c = [(p, v, t) for p, v, t in anch if en[p:t] != jp[p:t]]
    return a, b, c


def main():
    built_path = sys.argv[1] if len(sys.argv) > 1 else 'build/t2_en_disc.bin'
    jp = bytes(E.deframe(E.JP))
    en = bytes(E.deframe(str(ROOT / built_path)))
    ops, anch = instructions(jp), anchors(jp)
    claims = []
    for line in (ROOT / 'build/tr/en_all_rec.tsv').read_text(encoding='utf-8').splitlines():
        f = line.split('\t')
        if f and f[0].upper().startswith('0X'):
            claims.append((f[0], ud_of(int(f[0], 16)), f[2][:40] if len(f) > 2 else ''))

    poison = bytearray(en)
    poison[PIG] = 0x41
    pa, _, pc = measure(jp, bytes(poison), ops, anch, [])
    if not pa or not pc:
        print(f'vm_operand: SELF-TEST FAILED - the FIELD-CAST-1 poison byte was not caught (A {len(pa)}, C {len(pc)})')
        return 2

    a, b, c = measure(jp, en, ops, anch, claims)
    for p in a:
        print(f'  A ud 0x{p:X}: operand {jp[p + 2:p + 4].hex(" ")} -> {en[p + 2:p + 4].hex(" ")} (opcode kept)')
    for off, u, en_txt in b:
        print(f'  B row {off} (ud 0x{u:X}) starts inside an E0 B0 operand: {en_txt!r}')
    for p, v, t in c:
        print(f'  C ud 0x{p:X} (raw 0x{raw_of(p):X}): script {jp[p:t].hex(" ")} -> {en[p:t].hex(" ")}; '
              f'pointer ${v:04X} = text at raw 0x{raw_of(t):X}')
    bad = len(a) + len(b) + len(c)
    print(f'vm_operand: {"FAIL" if bad else "PASS"} - {len(ops)} E0 B0 instructions, {len(anch)} anchored pointers; '
          f'A {len(a)} operand(s) changed, B {len(b)} claim(s) in an operand, C {len(c)} anchored script span(s) '
          f'changed; poison self-test OK')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
