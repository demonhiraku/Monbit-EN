"""AUDIT-1 M1 — reachability classifier over a 64 KB CPU space.

Code is *reached*, never swept: a byte is `code` only if control flow from a
configured entry point decodes an instruction that covers it.  Everything else
stays unclassified (data / ambiguous) with a reason, which is the whole point of
this instrument — the linear sweep (`cdram_disasm.txt`) decoded data as code.

Wraps `build/huc6280_disasm.decode_one` (RULE 1: never re-implement a working
decoder).
"""
from __future__ import annotations

import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import huc6280_disasm as hd  # noqa: E402

# Control-flow classes for the HuC6280 / 65C02 subset this engine uses.
UNCOND = {"jmp", "bra", "bsr"}
COND = {"bcc", "bcs", "beq", "bmi", "bne", "bpl", "bvc", "bvs"}
BIT_BRANCH = {f"bbr{i}" for i in range(8)} | {f"bbs{i}" for i in range(8)}
STOP = {"rts", "rti", "brk", "stp", "wai"}
BLOCK_MOVE = {"tii", "tai", "tdd", "tin"}

ADDR_RE = re.compile(r"(?:\$([0-9A-Fa-f]{2,4})|\b0x([0-9A-Fa-f]{2,4}))")
MNEMONIC_RE = re.compile(r"^([a-z0-9]+)")


class CodeMap:
    def __init__(self, space):
        self.space = space
        self.code = bytearray(0x10000)
        self.start = bytearray(0x10000)      # first byte of an instruction
        self.insns = {}                      # addr -> (len, text)
        self.conflicts = []                  # (addr, existing_start, new_start)
        self.ambiguous = []                  # (addr, reason, text)
        self.table_refs = []                 # (src, dst, len, site)
        self.unreachable_entries = []
        self.origin = [""] * 0x10000         # "" | "reachable" | "declared"
        self.declared_stats = []             # per declared range: dict
        self.data_ranges = []                # (start, end, reason) data islands
        self.dispatch_refs = []              # (site, index, target) resolved via tgtTbl

    # -- queries -----------------------------------------------------------
    def is_code(self, addr):
        return 0 <= addr <= 0xFFFF and bool(self.code[addr])

    def covered(self, a, b):
        """Number of code bytes in [a, b]."""
        return sum(self.code[a:b + 1])

    def ranges(self):
        out, start = [], None
        for a in range(0x10000):
            if self.code[a] and start is None:
                start = a
            elif not self.code[a] and start is not None:
                out.append((start, a - 1))
                start = None
        if start is not None:
            out.append((start, 0xFFFF))
        return out


def _parse(text):
    mn = MNEMONIC_RE.match(text)
    mn = mn.group(1) if mn else ""
    toks = [int(a or b, 16) for a, b in ADDR_RE.findall(text)]
    return mn, toks


def successors(mnem, text, toks, addr, ln, space):
    """Return (targets, falls_through, ambiguous_reason)."""
    amb = None
    if mnem in BLOCK_MOVE:
        if len(toks) >= 3:
            src, dst, n = toks[0], toks[1], toks[2]
            return [], True, None
        return [], True, "block move without 3 operands"
    if mnem in STOP:
        return [], False, None
    if mnem == "jmp":
        if "(" in text:
            return [], False, "indirect jmp"
        return ([toks[-1]] if toks else []), False, None
    if mnem == "jsr":
        # a call: the target is code AND control continues after the call
        return ([toks[-1]] if toks else []), True, None
    if mnem == "bra":
        return ([toks[-1]] if toks else []), False, None
    if mnem == "bsr":
        # HuC6280 BSR is a subroutine call, not a branch
        return ([toks[-1]] if toks else []), True, None
    if mnem in COND:
        return ([toks[-1]] if toks else []), True, None
    if mnem in BIT_BRANCH:
        # operand order is (zp), target -> the branch target is the LAST address
        return ([toks[-1]] if len(toks) >= 2 else []), True, None
    if mnem in ("jmp",):
        return [], False, amb
    return [], True, amb


def classify(space, entries, declared=(), data_ref_max=64, dispatch=None, max_insns=200000,
             _depth=0):
    cm = CodeMap(space)
    work = list(entries)
    for e in entries:
        if not space.valid[e]:
            cm.unreachable_entries.append(e)
    seen_insns = set()

    while work:
        a = work.pop()
        if a in seen_insns:
            continue
        if not space.span_ok(a, 1):
            continue
        if len(seen_insns) > max_insns:
            cm.ambiguous.append((a, "instruction budget exhausted", ""))
            break
        text, ln = hd.decode_one(hd.make_md(), space.mem, a, a)
        if text is None or ln <= 0:
            cm.ambiguous.append((a, "undecodable byte", f"{space.mem[a]:02X}"))
            continue
        if not space.span_ok(a, ln):
            cm.ambiguous.append((a, "instruction runs past loaded region", text))
            continue
        # overlap test: an instruction must not start inside an existing one
        clash = None
        for k in range(ln):
            if cm.code[a + k] and not cm.start[a + k]:
                clash = a + k
                break
        if clash is not None:
            cm.conflicts.append((a, clash, text))
            continue

        seen_insns.add(a)
        cm.insns[a] = (ln, text)
        cm.start[a] = 1
        for k in range(ln):
            cm.code[a + k] = 1
            cm.origin[a + k] = "reachable"

        mnem, toks = _parse(text)
        if mnem in BLOCK_MOVE and len(toks) >= 3:
            cm.table_refs.append((toks[0], toks[1], toks[2], a))

        targets, falls, amb = successors(mnem, text, toks, a, ln, space)


        if amb:
            cm.ambiguous.append((a, amb, text))
        for t in targets:
            if space.valid[t] if 0 <= t <= 0xFFFF else False:
                work.append(t)
            else:
                cm.ambiguous.append((t, f"branch target outside loaded space (from ${a:04X})", text))
        if falls:
            nxt = (a + ln) & 0xFFFF
            if space.valid[nxt]:
                work.append(nxt)

    # Declared code ranges: the project asserts these byte ranges ARE code (with
    # file:line evidence in the config). Decode them linearly and label every
    # instruction `declared`. This is NOT a blind sweep: a range is only declared
    # by a human-measured fact, and a range that fails to decode cleanly is
    # reported as a failure, not silently accepted.
    for spec in declared:
        a, b = spec
        cm.declared_stats.append(_declare_range(cm, space, a, b))

    # FOLLOW THE DISPATCHER (fixed point). Every bank-swap call is `jsr $7919`;
    # the trampoline switches MPR6 to the renderer and jumps to $CD00, which
    # indexes tgtTbl by the pushed PCL: (site+2) & $0F, value = target-1 (RTS
    # adds 1). One call site therefore resolves to exactly ONE target. Newly
    # resolved targets are fed back into reachability because the sites live in
    # the declared ranges, which decode without following branches.
    if dispatch and _depth < 4:
        seen = {(s, i) for s, i, _ in cm.dispatch_refs}
        extra = []
        for a in sorted(cm.insns):
            mnem, toks = _parse(cm.insns[a][1])
            if not (mnem in ("jsr", "jmp") and toks and toks[-1] == dispatch["trampoline"]):
                continue
            idx = (a + 2) & 0x0F
            if (a, idx) in seen:
                continue
            tbl = dispatch["table"] + idx * dispatch["stride"]
            if not space.span_ok(tbl, dispatch["stride"]):
                continue
            val = space.mem[tbl] | (space.mem[tbl + 1] << 8)
            tgt = (val + dispatch["bias"]) & 0xFFFF
            cm.dispatch_refs.append((a, idx, tgt))
            if space.valid[tgt] and tgt not in cm.insns and tgt not in extra:
                extra.append(tgt)
        if extra:
            return classify(space, list(entries) + extra, declared, data_ref_max,
                            dispatch, max_insns, _depth + 1)
    return cm


def _declare_range(cm, space, a, b):
    md = hd.make_md()
    i = a
    insns = undecodable = conflicts = 0
    while i <= b:
        skip = next((d for d in cm.data_ranges if d[0] <= i <= d[1]), None)
        if skip is not None:
            i = skip[1] + 1
            continue
        text, ln = hd.decode_one(md, space.mem, i, i)
        if text is None or ln <= 0:
            undecodable += 1
            i += 1
            continue
        # A reachable instruction boundary inside this speculative instruction
        # wins: a measured path outranks a linear decode (this is what makes a
        # walk through an inline literal resync instead of desyncing).
        snap = next((j for j in range(i + 1, i + ln) if cm.start[j]), None)
        if snap is not None:
            i = snap
            continue
        if i + ln - 1 > b:
            cm.ambiguous.append((i, f"declared instruction crosses range end ${b:04X}", text))
            break
        if i in cm.insns:
            # already decoded (reachable path agreed on the boundary): nothing to do
            insns += 1
            i += cm.insns[i][0]
            continue
        clash = None
        for k in range(ln):
            if cm.code[i + k] and not cm.start[i + k]:
                clash = i + k
                break
        if clash is not None:
            conflicts += 1
            cm.conflicts.append((i, clash, text))
            i += ln
            continue
        if i not in cm.insns:
            cm.insns[i] = (ln, text)
            cm.start[i] = 1
            for k in range(ln):
                cm.code[i + k] = 1
                if not cm.origin[i + k]:
                    cm.origin[i + k] = "declared"
        insns += 1
        i += ln
    return {"start": a, "end": b, "insns": insns,
            "undecodable": undecodable, "conflicts": conflicts}
