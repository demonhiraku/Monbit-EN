"""AUDIT-1 M2 — xref index, routine map and call graph over a classified code map.

Read-only. Every relationship is recorded as (site, text); nothing is a verdict.

Operand parsing is done on the text `decode_one` returns, with the two modes that
matter for a variable: an absolute operand (`lda 0x352d`, `sta 0x2834, x`) versus
an indirect one (`lda (0x60), y`, `jmp (0x8aff, x)`), which names a POINTER, not
the address. Immediates are excluded.
"""
from __future__ import annotations

import re

IMM_RE = re.compile(r"#\s*(?:\$|0x)?([0-9A-Fa-f]+)")
ABS_RE = re.compile(r"(?<![\w)])(\$([0-9A-Fa-f]{2,4})|0x([0-9A-Fa-f]{2,4}))")
IND_RE = re.compile(r"\(\s*(?:\$|0x)([0-9A-Fa-f]{2,4})\s*(?:,[a-z])?\s*\)")
WORD_RE = re.compile(r"^\s*([a-z0-9]+)\s*(.*)$")

WRITE_MNEM = {
    "sta", "stx", "sty", "stz", "inc", "dec", "asl", "lsr", "rol", "ror",
    "tsb", "trb", "rmb0", "rmb1", "rmb2", "rmb3", "rmb4", "rmb5", "rmb6", "rmb7",
    "smb0", "smb1", "smb2", "smb3", "smb4", "smb5", "smb6", "smb7",
    "tii", "tai", "tdd", "tin",
}
RMW_MNEM = {"inc", "dec", "asl", "lsr", "rol", "ror", "tsb", "trb"}


def split_insn(text):
    m = WORD_RE.match(text)
    if not m:
        return "", ""
    return m.group(1), m.group(2).strip()


def operands(text):
    """[(addr, mode)] for one instruction; mode in {abs, ind, imm}."""
    mn, ops = split_insn(text)
    if not ops:
        return []
    out = []
    for m in IND_RE.finditer(ops):
        out.append((int(m.group(1), 16), "ind"))
    # strip indirect + immediate spans before hunting absolute operands
    rest = IND_RE.sub(" ", ops)
    rest = IMM_RE.sub(" ", rest)
    for m in ABS_RE.finditer(rest):
        out.append((int(m.group(2) or m.group(3), 16), "abs"))
    return out


def build(cm, roots=()):
    reads = {}
    writes = {}
    calls = {}          # jsr/bsr target -> [(site, text)]
    jumps = {}          # jmp target -> [(site, text)]

    for a, (ln, text) in cm.insns.items():
        mn, ops = split_insn(text)
        opnds = operands(text)
        if mn in ("jsr", "bsr"):
            for t, mode in opnds:
                if mode == "abs":
                    calls.setdefault(t, []).append((a, text))
                    break
            continue
        if mn == "jmp":
            for t, mode in opnds:
                if mode == "abs":
                    jumps.setdefault(t, []).append((a, text))
                    break
            continue
        if mn in WRITE_MNEM and mn in ("tii", "tai", "tdd", "tin"):
            # block move: operand 2 is the destination
            if len(opnds) >= 2:
                writes.setdefault(opnds[1][0], []).append((a, text))
            if opnds:
                reads.setdefault(opnds[0][0], []).append((a, text))
            continue
        for t, mode in opnds:
            if mode == "ind":
                reads.setdefault(t, []).append((a, text))
                continue
            if mn in WRITE_MNEM:
                writes.setdefault(t, []).append((a, text))
                if mn in RMW_MNEM:
                    reads.setdefault(t, []).append((a, text))
            else:
                reads.setdefault(t, []).append((a, text))

    return Index(cm, reads, writes, calls, jumps, roots)


STOP_MNEM = {"rts", "rti", "jmp", "bra", "brk", "stp"}


class Index:
    def __init__(self, cm, reads, writes, calls, jumps, roots=()):
        self.cm = cm
        self.roots = [r for r in roots if r is not None]
        self.reads = reads
        self.writes = writes
        self.calls = calls
        self.jumps = jumps
        self._routines = None

    # -- routine approximation -------------------------------------------
    def routines(self):
        """Contiguous code runs split at call targets and after terminators.

        This is an APPROXIMATION and the report says so: the engine has no
        symbols, so a routine is 'the code between two boundaries'.
        """
        if self._routines is not None:
            return self._routines
        starts = set(self.calls) | set(self.roots)
        for r in self.cm.space.regions:
            starts.add(r.cpu_base)
        for a, (ln, text) in self.cm.insns.items():
            mn, _ = split_insn(text)
            if mn in STOP_MNEM:
                nxt = a + ln
                if self.cm.start[nxt]:
                    starts.add(nxt)
        if self.cm.insns:
            starts.add(min(self.cm.insns))
        self._routines = sorted(s for s in starts if s is not None)
        return self._routines

    def routine_of(self, addr):
        rs = self.routines()
        lo, hi = 0, len(rs) - 1
        best = None
        while lo <= hi:
            mid = (lo + hi) // 2
            if rs[mid] <= addr:
                best = rs[mid]
                lo = mid + 1
            else:
                hi = mid - 1
        return best

    def callers_of_routine(self, addr, depth=3):
        """[(level, routine_start, site, text)] — callers of the routine holding addr."""
        out = []
        frontier = {self.routine_of(addr)}
        seen = set(frontier)
        for level in range(1, depth + 1):
            nxt = set()
            for target in sorted(frontier):
                for site, text in self.calls.get(target, []):
                    r = self.routine_of(site)
                    out.append((level, r, site, text))
                    if r is not None and r not in seen:
                        seen.add(r)
                        nxt.add(r)
            frontier = nxt
            if not frontier:
                break
        return out

    def callers_of_site(self, site, depth=3):
        return self.callers_of_routine(site, depth)
