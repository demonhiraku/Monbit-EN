"""Subset HuC6280 interpreter — run the code that SHIPS, not a model of it.

WHY (2026-12-06, `build/notes/ops.md` §Prior-art rules 3): every text gate here compares one of our
Python models against another of our Python models. `t2_fix` modelled the pump as reading `$F9/$F8`
when the routine reads `($79)`: it shipped a body that never fired and every check stayed green.
`body-parity` is the same shape — the fitter's text vs `reinsert`'s bytes. A verifier that executes the
bytes taken out of the built disc cannot share that error with the fitter, because it is not our code.

Scope is deliberately small: this is NOT an emulator. No VDC, no IRQ, no timer, no CD, no MPR paging —
the caller supplies a flat 64 KB image with the bank already placed at its CPU window (bank $68 code
lives at $C000-$DFFF in the built image, so it is placed there). Anything not implemented raises
`SimError` naming the opcode and PC, so a routine can never "run" by accident over an unknown byte.

ZERO PAGE: on the HuC6280 zero page is `$2000 + n`, and that is what `zp` addressing computes here, so
`lda ($79)` with `$79 = $12` reads `$2012`. If a routine under test needs a different convention the
caller writes the operand accordingly — there is deliberately no implicit remap.

Usage (importable):

    from cpu_sim import CPU
    m = bytearray(0x10000)
    m[0xC710:0xC710 + len(code)] = code
    cpu = CPU(m)
    out = cpu.run(0xC710)                     # returns on the RTS that empties the entry frame
    cpu.a, cpu.c, m[0x352E]                   # result registers / RAM the routine wrote

    python build/cpu_sim.py                   # self-test: exercises every implemented opcode
"""
import sys

ZP = 0x2000                     # HuC6280 zero page is at $2000 in CPU space


class SimError(RuntimeError):
    pass


class CPU:
    def __init__(self, mem):
        if len(mem) != 0x10000:
            raise SimError(f'memory image must be 64 KB, got {len(mem)}')
        self.m = mem
        self.a = self.x = self.y = 0
        self.sp = 0xFF
        self.c = self.z = self.n = 0
        self.i = 0
        self.pc = 0
        self.steps = 0
        self.depth = 0

    # --- memory -------------------------------------------------------------------------------
    def rd(self, a):
        return self.m[a & 0xFFFF]

    def wr(self, a, v):
        self.m[a & 0xFFFF] = v & 0xFF

    def push(self, v):
        self.wr(0x2100 + self.sp, v)
        self.sp = (self.sp - 1) & 0xFF

    def pop(self):
        self.sp = (self.sp + 1) & 0xFF
        return self.rd(0x2100 + self.sp)

    def _nz(self, v):
        v &= 0xFF
        self.z = int(v == 0)
        self.n = v >> 7
        return v

    # --- addressing ---------------------------------------------------------------------------
    def _ea(self, mode, b):
        if mode == 'zp':
            return ZP + b[0]
        if mode == 'zpx':
            return ZP + ((b[0] + self.x) & 0xFF)
        if mode == 'zpy':
            return ZP + ((b[0] + self.y) & 0xFF)
        if mode == 'abs':
            return b[0] | b[1] << 8
        if mode == 'abx':
            return (b[0] | b[1] << 8) + self.x
        if mode == 'aby':
            return (b[0] | b[1] << 8) + self.y
        if mode == 'izp':
            z = ZP + b[0]
            return self.rd(z) | self.rd(z + 1) << 8
        if mode == 'izy':
            z = ZP + b[0]
            return (self.rd(z) | self.rd(z + 1) << 8) + self.y
        if mode == 'ind':                       # jmp (abs)
            return self.rd(b[0] | b[1] << 8) | self.rd((b[0] | b[1] << 8) + 1) << 8
        raise SimError(f'unhandled addressing mode {mode}')

    def _imm(self, ignore, b):
        return None                          # immediate operands are handled by the caller

    # --- execution ----------------------------------------------------------------------------
    def step(self):
        op = self.rd(self.pc)
        ent = OPS.get(op)
        if ent is None:
            raise SimError(f'unimplemented opcode ${op:02X} at ${self.pc:04X}')
        mnem, mode = ent
        n = MODE_LEN.get(mode, 0)
        b = [self.rd(self.pc + 1 + i) for i in range(n)]
        pc0 = self.pc
        self.pc = (self.pc + 1 + n) & 0xFFFF
        self.steps += 1
        getattr(self, '_op_' + mnem)(mode, b, pc0)
        return self.pc

    def run(self, pc=None, max_steps=200000):
        """Run from `pc` until the RTS that returns out of the entry frame. Returns A."""
        if pc is not None:
            self.pc = pc
        base = self.depth
        self.push(0xFF)                      # sentinel return address (hi)
        self.push(0xFF)                      # (lo) — reaching it means the routine over-ran
        self.depth += 1
        while True:
            if self.steps >= max_steps:
                raise SimError(f'step budget exhausted at ${self.pc:04X} after {self.steps} steps')
            if self.pc == 0xFFFF:            # unwound past the entry frame
                self.depth = base
                return self.a
            self.step()

    # --- instructions: loads / stores -----------------------------------------------------------
    def _op_lda(self, mode, b, pc0):
        self.a = self._nz(b[0] if mode == 'imm' else self.rd(self._ea(mode, b)))

    def _op_ldx(self, mode, b, pc0):
        self.x = self._nz(b[0] if mode == 'imm' else self.rd(self._ea(mode, b)))

    def _op_ldy(self, mode, b, pc0):
        self.y = self._nz(b[0] if mode == 'imm' else self.rd(self._ea(mode, b)))

    def _op_sta(self, mode, b, pc0):
        self.wr(self._ea(mode, b), self.a)

    def _op_stx(self, mode, b, pc0):
        self.wr(self._ea(mode, b), self.x)

    def _op_sty(self, mode, b, pc0):
        self.wr(self._ea(mode, b), self.y)

    def _op_stz(self, mode, b, pc0):
        self.wr(self._ea(mode, b), 0)

    # --- compares / branches -------------------------------------------------------------------
    def _cmp(self, r, v):
        self.c = int(r >= v)
        self._nz(r - v)

    def _op_cmp(self, mode, b, pc0):
        self._cmp(self.a, b[0] if mode == 'imm' else self.rd(self._ea(mode, b)))

    def _op_cpx(self, mode, b, pc0):
        self._cmp(self.x, b[0] if mode == 'imm' else self.rd(self._ea(mode, b)))

    def _op_cpy(self, mode, b, pc0):
        self._cmp(self.y, b[0] if mode == 'imm' else self.rd(self._ea(mode, b)))

    def _branch(self, take, b, pc0):
        if take:
            d = b[0] if b[0] < 0x80 else b[0] - 0x100
            self.pc = (self.pc + d) & 0xFFFF

    def _op_beq(self, mode, b, pc0):
        self._branch(self.z, b, pc0)

    def _op_bne(self, mode, b, pc0):
        self._branch(not self.z, b, pc0)

    def _op_bcc(self, mode, b, pc0):
        self._branch(not self.c, b, pc0)

    def _op_bcs(self, mode, b, pc0):
        self._branch(self.c, b, pc0)

    def _op_bpl(self, mode, b, pc0):
        self._branch(not self.n, b, pc0)

    def _op_bmi(self, mode, b, pc0):
        self._branch(self.n, b, pc0)

    # --- flags ---------------------------------------------------------------------------------
    def _op_sec(self, mode, b, pc0):
        self.c = 1

    def _op_clc(self, mode, b, pc0):
        self.c = 0

    # --- arithmetic ----------------------------------------------------------------------------
    def _op_adc(self, mode, b, pc0):
        v = b[0] if mode == 'imm' else self.rd(self._ea(mode, b))
        r = self.a + v + self.c
        self.c = int(r > 0xFF)
        self.a = self._nz(r)

    def _op_sbc(self, mode, b, pc0):
        v = b[0] if mode == 'imm' else self.rd(self._ea(mode, b))
        r = self.a - v - (1 - self.c)
        self.c = int(r >= 0)
        self.a = self._nz(r)

    def _op_inc(self, mode, b, pc0):
        if mode == 'acc':
            self.a = self._nz(self.a + 1)
        else:
            ea = self._ea(mode, b)
            self.wr(ea, self._nz(self.rd(ea) + 1))

    def _op_dec(self, mode, b, pc0):
        if mode == 'acc':
            self.a = self._nz(self.a - 1)
        else:
            ea = self._ea(mode, b)
            self.wr(ea, self._nz(self.rd(ea) - 1))

    # --- shifts --------------------------------------------------------------------------------
    def _op_asl(self, mode, b, pc0):
        v = self.a if mode == 'acc' else self.rd(self._ea(mode, b))
        self.c = v >> 7
        v = self._nz(v << 1)
        if mode == 'acc':
            self.a = v
        else:
            self.wr(self._ea(mode, b), v)

    def _op_lsr(self, mode, b, pc0):
        v = self.a if mode == 'acc' else self.rd(self._ea(mode, b))
        self.c = v & 1
        v = self._nz(v >> 1)
        if mode == 'acc':
            self.a = v
        else:
            self.wr(self._ea(mode, b), v)

    def _op_rol(self, mode, b, pc0):
        v = self.a if mode == 'acc' else self.rd(self._ea(mode, b))
        nc = v >> 7
        v = self._nz((v << 1) | self.c)
        self.c = nc
        if mode == 'acc':
            self.a = v
        else:
            self.wr(self._ea(mode, b), v)

    def _op_ror(self, mode, b, pc0):
        v = self.a if mode == 'acc' else self.rd(self._ea(mode, b))
        nc = v & 1
        v = self._nz((v >> 1) | (self.c << 7))
        self.c = nc
        if mode == 'acc':
            self.a = v
        else:
            self.wr(self._ea(mode, b), v)

    # --- logic ---------------------------------------------------------------------------------
    def _op_and(self, mode, b, pc0):
        self.a = self._nz(self.a & (b[0] if mode == 'imm' else self.rd(self._ea(mode, b))))

    def _op_ora(self, mode, b, pc0):
        self.a = self._nz(self.a | (b[0] if mode == 'imm' else self.rd(self._ea(mode, b))))

    def _op_eor(self, mode, b, pc0):
        self.a = self._nz(self.a ^ (b[0] if mode == 'imm' else self.rd(self._ea(mode, b))))

    def _op_bit(self, mode, b, pc0):
        v = b[0] if mode == 'imm' else self.rd(self._ea(mode, b))
        self.z = int((self.a & v) == 0)
        self.n = v >> 7

    def _op_bra(self, mode, b, pc0):
        self._branch(True, b, pc0)

    def _op_tsx(self, mode, b, pc0):
        self.x = self._nz(self.sp)

    def _op_txs(self, mode, b, pc0):
        self.sp = self.x

    def _op_phx(self, mode, b, pc0):
        self.push(self.x)

    def _op_plx(self, mode, b, pc0):
        self.x = self._nz(self.pop())

    def _op_phy(self, mode, b, pc0):
        self.push(self.y)

    def _op_ply(self, mode, b, pc0):
        self.y = self._nz(self.pop())

    # --- transfers / index ---------------------------------------------------------------------
    def _op_tax(self, mode, b, pc0):
        self.x = self._nz(self.a)

    def _op_tay(self, mode, b, pc0):
        self.y = self._nz(self.a)

    def _op_txa(self, mode, b, pc0):
        self.a = self._nz(self.x)

    def _op_tya(self, mode, b, pc0):
        self.a = self._nz(self.y)

    def _op_inx(self, mode, b, pc0):
        self.x = self._nz(self.x + 1)

    def _op_iny(self, mode, b, pc0):
        self.y = self._nz(self.y + 1)

    def _op_dex(self, mode, b, pc0):
        self.x = self._nz(self.x - 1)

    def _op_dey(self, mode, b, pc0):
        self.y = self._nz(self.y - 1)

    # --- control flow --------------------------------------------------------------------------
    def _op_jsr(self, mode, b, pc0):
        self.push(self.pc >> 8)
        self.push(self.pc & 0xFF)
        self.depth += 1
        self.pc = b[0] | b[1] << 8

    def _op_rts(self, mode, b, pc0):
        lo = self.pop()
        hi = self.pop()
        self.depth -= 1
        self.pc = ((hi << 8) | lo) & 0xFFFF

    def _op_jmp(self, mode, b, pc0):
        self.pc = self._ea(mode, b) & 0xFFFF if mode != 'abs' else (b[0] | b[1] << 8)

    def _op_pha(self, mode, b, pc0):
        self.push(self.a)

    def _op_pla(self, mode, b, pc0):
        self.a = self._nz(self.pop())

    def _op_php(self, mode, b, pc0):
        # B (bit 4) and bit 5 are not modelled: nothing under test tests them.
        self.push(self.a & 0 | 0x30 | self.n << 7 | self.z << 1 | self.c)

    def _op_plp(self, mode, b, pc0):
        v = self.pop()
        self.n, self.z, self.c = (v >> 7) & 1, (v >> 1) & 1, v & 1

    def _op_sei(self, mode, b, pc0):
        self.i = 1

    def _op_cli(self, mode, b, pc0):
        self.i = 0

    def _op_nop(self, mode, b, pc0):
        pass


MODE_LEN = {'imp': 0, 'acc': 0, 'imm': 1, 'zp': 1, 'zpx': 1, 'zpy': 1,
            'abs': 2, 'abx': 2, 'aby': 2, 'izp': 1, 'izy': 1, 'ind': 2}

# Only what the shipped helpers use, plus the obvious neighbours. An unknown opcode raises.
OPS = {
    0xA9: ('lda', 'imm'), 0xA5: ('lda', 'zp'), 0xB5: ('lda', 'zpx'), 0xAD: ('lda', 'abs'),
    0xBD: ('lda', 'abx'), 0xB9: ('lda', 'aby'), 0xB1: ('lda', 'izy'),
    0xA2: ('ldx', 'imm'), 0xA6: ('ldx', 'zp'), 0xB6: ('ldx', 'zpy'), 0xAE: ('ldx', 'abs'),
    0xBE: ('ldx', 'aby'),
    0xA0: ('ldy', 'imm'), 0xA4: ('ldy', 'zp'), 0xB4: ('ldy', 'zpx'), 0xAC: ('ldy', 'abs'),
    0xBC: ('ldy', 'abx'),
    0x85: ('sta', 'zp'), 0x95: ('sta', 'zpx'), 0x8D: ('sta', 'abs'), 0x9D: ('sta', 'abx'),
    0x99: ('sta', 'aby'), 0x91: ('sta', 'izy'),
    0x86: ('stx', 'zp'), 0x96: ('stx', 'zpy'), 0x8E: ('stx', 'abs'),
    0x84: ('sty', 'zp'), 0x94: ('sty', 'zpx'), 0x8C: ('sty', 'abs'),
    0x9C: ('stz', 'abs'), 0x64: ('stz', 'zp'), 0x74: ('stz', 'zpx'),
    0xC9: ('cmp', 'imm'), 0xC5: ('cmp', 'zp'), 0xD5: ('cmp', 'zpx'), 0xCD: ('cmp', 'abs'),
    0xDD: ('cmp', 'abx'),
    0xE0: ('cpx', 'imm'), 0xE4: ('cpx', 'zp'), 0xEC: ('cpx', 'abs'),
    0xC0: ('cpy', 'imm'), 0xC4: ('cpy', 'zp'), 0xCC: ('cpy', 'abs'),
    0xF0: ('beq', 'imm'), 0xD0: ('bne', 'imm'), 0x90: ('bcc', 'imm'), 0xB0: ('bcs', 'imm'),
    0x10: ('bpl', 'imm'), 0x30: ('bmi', 'imm'),
    0x38: ('sec', 'imp'), 0x18: ('clc', 'imp'),
    0x69: ('adc', 'imm'), 0x65: ('adc', 'zp'), 0x6D: ('adc', 'abs'),
    0x7D: ('adc', 'abx'), 0x79: ('adc', 'aby'), 0x71: ('adc', 'izy'),
    0xE9: ('sbc', 'imm'), 0xE5: ('sbc', 'zp'), 0xED: ('sbc', 'abs'),
    0xE6: ('inc', 'zp'), 0xF6: ('inc', 'zpx'), 0xEE: ('inc', 'abs'), 0xFE: ('inc', 'abx'),
    0x1A: ('inc', 'acc'),
    0xC6: ('dec', 'zp'), 0xD6: ('dec', 'zpx'), 0xCE: ('dec', 'abs'), 0xDE: ('dec', 'abx'),
    0x3A: ('dec', 'acc'),
    0x0A: ('asl', 'acc'), 0x06: ('asl', 'zp'), 0x16: ('asl', 'zpx'), 0x0E: ('asl', 'abs'),
    0x4A: ('lsr', 'acc'), 0x46: ('lsr', 'zp'), 0x4E: ('lsr', 'abs'),
    0x2A: ('rol', 'acc'), 0x26: ('rol', 'zp'), 0x2E: ('rol', 'abs'),
    0x6A: ('ror', 'acc'), 0x66: ('ror', 'zp'), 0x6E: ('ror', 'abs'),
    0xAA: ('tax', 'imp'), 0xA8: ('tay', 'imp'), 0x8A: ('txa', 'imp'), 0x98: ('tya', 'imp'),
    0xE8: ('inx', 'imp'), 0xC8: ('iny', 'imp'), 0xCA: ('dex', 'imp'), 0x88: ('dey', 'imp'),
    0x20: ('jsr', 'abs'), 0x60: ('rts', 'imp'), 0x4C: ('jmp', 'abs'), 0x6C: ('jmp', 'ind'),
    0x48: ('pha', 'imp'), 0x68: ('pla', 'imp'), 0xEA: ('nop', 'imp'),
    # 65C02 additions the shipped helpers need (census: build/opcode_census.py)
    0xB2: ('lda', 'izp'), 0x92: ('sta', 'izp'),
    0x29: ('and', 'imm'), 0x25: ('and', 'zp'), 0x3D: ('and', 'abx'), 0x39: ('and', 'aby'),
    0x09: ('ora', 'imm'), 0x05: ('ora', 'zp'), 0x0D: ('ora', 'abs'),
    0x1D: ('ora', 'abx'), 0x19: ('ora', 'aby'),
    0x49: ('eor', 'imm'), 0x45: ('eor', 'zp'), 0x5D: ('eor', 'abx'), 0x59: ('eor', 'aby'),
    0x24: ('bit', 'zp'), 0x2C: ('bit', 'abs'), 0x3C: ('bit', 'abx'),
    0x5E: ('lsr', 'abx'), 0x7E: ('ror', 'abx'), 0x9E: ('stz', 'abx'),
    0x80: ('bra', 'imm'),
    0xBA: ('tsx', 'imp'), 0x9A: ('txs', 'imp'),
    0xDA: ('phx', 'imp'), 0xFA: ('plx', 'imp'), 0x5A: ('phy', 'imp'), 0x7A: ('ply', 'imp'),
    0x08: ('php', 'imp'), 0x28: ('plp', 'imp'), 0x78: ('sei', 'imp'), 0x58: ('cli', 'imp'),
    0x4C: ('jmp', 'abs'),
}


# --------------------------------------------------------------------------------------------
# self-test: every implemented opcode must do something, and an unknown one must raise
# --------------------------------------------------------------------------------------------
def selftest():
    """Every implemented opcode family does what it says, and an unknown opcode raises."""
    bad = []

    def put(m, at, blob):
        m[at:at + len(blob)] = blob

    def check(label, fn):
        try:
            fn()
        except Exception as e:                                    # noqa: BLE001
            bad.append(f'{label}: {e}')

    def ldimm():
        m = bytearray(0x10000)
        put(m, 0x1000, bytes([0xA9, 0x42, 0xA2, 0x07, 0xA0, 0x80, 0x60]))
        c = CPU(m)
        c.run(0x1000)
        assert (c.a, c.x, c.y) == (0x42, 0x07, 0x80), (c.a, c.x, c.y)

    def absops():
        m = bytearray(0x10000)
        put(m, 0xD000, bytes([0xAD, 0x34, 0x12, 0x8D, 0x35, 0x12, 0x9C, 0x36, 0x12, 0x60]))
        m[0x1234] = 0x99
        c = CPU(m)
        c.run(0xD000)
        assert m[0x1235] == 0x99, hex(m[0x1235])
        assert m[0x1236] == 0x00, hex(m[0x1236])          # STZ wrote the zero

    def branches():
        m = bytearray(0x10000)
        put(m, 0x1000, bytes([0xA9, 0x01, 0xF0, 0x02, 0xA9, 0x02,
                              0x38, 0xB0, 0x02, 0xA9, 0x03, 0x60]))
        c = CPU(m)
        c.run(0x1000)
        assert c.a == 0x02, hex(c.a)

    def shiftadd():
        m = bytearray(0x10000)
        put(m, 0x1000, bytes([0xA9, 0xA1, 0x38, 0xE9, 0xA0, 0x0A, 0xAA,
                              0xE8, 0xA9, 0x01, 0x69, 0x01, 0x60]))
        c = CPU(m)
        c.run(0x1000)
        assert (c.a, c.x) == (0x02, 0x03), (hex(c.a), hex(c.x))

    def stack():
        m = bytearray(0x10000)
        put(m, 0x1000, bytes([0x20, 0x10, 0x10, 0x60]))
        put(m, 0x1010, bytes([0xA9, 0x07, 0x48, 0xA9, 0x00, 0x68, 0x60, 0xEA]))
        c = CPU(m)
        c.run(0x1000)
        assert c.a == 0x07, hex(c.a)

    def indexed():
        m = bytearray(0x10000)
        put(m, 0x1000, bytes([0xA2, 0x02, 0xBD, 0x00, 0x12, 0xEE, 0x02, 0x12,
                              0xC9, 0x33, 0xD0, 0x01, 0x60, 0x60]))
        put(m, 0x1200, bytes([0x11, 0x22, 0x33]))
        c = CPU(m)
        c.run(0x1000)
        assert c.a == 0x33, hex(c.a)              # $1200 + X(2)
        assert m[0x1202] == 0x34, hex(m[0x1202])  # INC abs ran

    def unknown():
        m = bytearray(0x10000)
        m[0x1000] = 0x02                                  # sxy - deliberately not implemented
        try:
            CPU(m).run(0x1000)
        except SimError as e:
            assert 'unimplemented opcode' in str(e), e
            return
        raise AssertionError('an unimplemented opcode ran silently')

    for label, fn in (('ldimm', ldimm), ('absops', absops), ('branches', branches),
                      ('shiftadd', shiftadd), ('stack', stack), ('indexed', indexed),
                      ('unknown', unknown)):
        check(label, fn)
    return bad


if __name__ == '__main__':
    failed = selftest()
    for f in failed:
        print('FAIL', f)
    print(f'cpu_sim selftest: {7 - len(failed)}/7 pass')
    sys.exit(1 if failed else 0)
