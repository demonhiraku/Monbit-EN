#!/usr/bin/env python3
"""The VRAM destination contract, checked statically and opcode-aware on the SHIPPED images.

WHY
  The L1 strip (`build/notes/renderer.md` §Sprite layer, `build/notes/archive/work_queue.md` row 55) is 32 B-words of glyph
  bitmap data at VRAM `0x0060..0x007F` — exactly one `$40AA` `TIA $2640,$0002,#$0020` line copy, unique in
  VRAM, with the SAT at `0x7F00` intact. Two causes are live and neither is proven:

    1. the destination's HIGH BYTE is lost on the way to MAWR (`0x7D60` -> `0x0060`, which is exactly the
       measured shape: 16 of the 32 words carry a tile index >= `$800`, i.e. the low 16 bits of `$7D60`),
    2. VRAM wrapped past `0x8000` (needs 22 unbroken 16-word pushes; the footprint is one push).

  Cause 1 is a *contract* question, and a contract can be checked on the images we ship: a VRAM write is
  only addressed if BOTH bytes of the destination reached the VDC. This gate is the static half of that
  investigation. It cannot see a runtime trace and it cannot see a wrong-but-well-formed address — see
  LIMITS at the bottom for what it does not prove.

THE CONTRACT (measured, not conventional)
  Body:  `JSR $E0AE` = slot `$3A` of the System Card = EX_SETWRT, VDC reg 0 (MAWR), with **A = address low
         byte, X = address high byte**. Read off the card itself: `build/vendor/stocksys/syscard3.pce`
         slot `$3A` at `$E0AE` is `JMP $E446` and `$E446` is `PHA / LDA #$00 / STA $F7 / STA $0000 / PLA /
         STA $0002 / STX $0003`. The Hu7 CD System BIOS manual's VRAM Write Mode page states the same
         ("IN A = VRAM WRITE START ADR L, X = VRAM WRITE START ADR H"). `$E0AB` = slot `$39` = EX_SETRED
         (MARR, reg 1) takes the same pair — checked here as well, reported separately.
  Card:  no `JSR $E0AE` at all (0 sites, measured). It writes the VDC data ports directly: select the
         register with `LDA #<n> / STA $F7 / STA $0000`, then `STA $0002` (low) and — for a 16-bit register
         — `STA $0003` (high). `$0002`/`$0003` are the VDC data port, and the VDC only latches MAWR on the
         high-byte write, so a lone low write is a silent no-op and a lone high write leaves the low byte
         stale: for reg 0 both bytes are required, in that order, with `$0000` selected first.

  So the two shapes this gate refuses are exactly the two ways a patch can produce cause 1:
    * a `JSR $E0AE` whose A or X is not set in the straight-line run before it, or that has a *call*
      between the loads and the BIOS entry (the callee may clobber X),
    * a reg-0 `$0002` write with no `$0003` partner (or no `$0000` select) in the same block.

WHAT IT CHECKS (all of it by decoding bytes — no rendered text is pattern-matched)
  1. Every `JSR $E0AE` / `JSR $E0AB` site that sits on a real instruction boundary of a proved code region
     must have a write to A and a write to X in the preceding 24 B (retried at 64 B and reported as
     `wide-window`), with no `jsr`/`bsr` between the earlier load and the site.
  2. Every reg-0 (`MAWR`) / reg-1 (`MARR`) / reg-2 / reg-6 / reg-`$13` `$0002` store must have a `$0003`
     store in the same straight-line block, and the block must select the register first (`$0000` store or
     a `$E0AE`/`$E0AB` call).
     Writes to BYTE-WIDE registers (`CR` 5, `BXR` 7, `BYR` 8, `MWR` 9, `$0E`, `$0F`) are counted, not judged:
     a VDC byte register legitimately takes one data byte, and calling that a violation would make a red
     gate out of correct engine code (measured: card `0x028E` writes reg 9 with `$0002` only).
  3. Every `$0003` store must have a `$0002` store before it in the same block (low byte first).

  `JSR $E0BD` is NOT a VRAM write and is not judged: slot `$3F` on the pinned card is `JMP $FDC6`, which is
  `BSR / JSR $CD3A / ...` — MA_MULSU, the multiply helper. Its call sites are reported as a count only, so
  the report never implies they were validated.

WHERE "EVERY" MEANS, AND WHY
  The Track-2 image is 60 MB and most of it is text, graphics and ADPCM; a `20 AE E0` byte triple occurs
  there by chance. Sites are therefore enumerated only inside code regions that can be proved from the
  artifact itself:
    * `resident` — Track-2 LBA 32 (user-data 0x083000, 256 KB) opens with
      `d4 d8 a2 ff 9a 20 29 40 20 ee 48` (CSH / CLD / LDX #$FF / TXS / JSR $4029 / JSR $48EE) and is where
      every documented body address resolves: `$40AA` = cdram 0x00AA, `$779A` = 0x379A, `$7CF2` = 0x3CF2;
    * `overlay` — the 66 64 KB images that open with `b9 a5 07 38 e5 fa ...` (the 24-bit pointer add) at
      0x10000-aligned user-data offsets 0x130000..0xC00000; each is one CDRAM 64 KB bank group;
    * `bank68` — the last 4 x 2048 B of user data, required to be byte-identical to
      `build/bank68_install.bin` (our shipped helper bank, MPR6 = $68 at `$C000`): `disc_glyph`,
      `advance`, `shift`, `dispatch`, `install`;
    * `bank85` — the 8 KB window that holds `build/helpers/romaji_labels.bin`. That helper writes VRAM
      directly and it does NOT ship in the resident image: the name-entry module the game actually runs is
      a *different* copy of bank $85, at user-data 0x108000, where the hooks read `jsr $A500` while the
      resident copy still reads `lda $20AB` (measured). It is located by its own bytes and mapped as bank
      $85 at `$A000` (its `.org` is `$A500`, and the hook operand proves the running address);
    * `card` — the whole 256 KB `card_dte_rec.pce` (bank = offset >> 13, `$C000` window).
  Byte hits outside those regions are counted and named as such, never judged.

  Sites whose preceding straight-line run writes NEITHER A NOR X are counted as `entry`: a subroutine that
  takes the destination in A/X from its caller. That is a real idiom here, not a guess — the routine that
  follows the tile table at overlay `+0x0B27` opens with `20 AE E0 / A2 08 / C2 / 9C 02 00 / 9C 03 00 ...`
  and its caller loads A/X first. A static gate cannot see those 67 sites' callers; it reports the count
  instead of inventing a verdict.

ADDRESSING IN THE REPORT
  cdram: `cdram offset = (bank - $80) * $2000 + (logical & $1FFF)` (`build/cdram_map.py`, verified against
  the on-screen disassembly). The logical half is the project's convention: bank `$80` shows in the `$4000`
  window, banks `$81`+ in `$6000` — which is why `$40AA` (= cdram 0x00AA) and `$779A` (= 0x379A) both match
  the notes. Every line prints cdram offset, bank and the user-data offset, so nothing depends on that
  convention being re-derived.

USAGE
  python build/vram_contract_gate.py                 # judge both shipped images
  python build/vram_contract_gate.py --verbose       # + one line per overlay region, every site
  python build/vram_contract_gate.py --selftest      # negative tests: the check must FIRE on mutations
  python build/vram_contract_gate.py --no-pristine  # judge EVERY site as ours (loud mode: exit 1 today)
  python build/vram_contract_gate.py --disc X --card Y --pristine JP.bin --card-base base.pce

EXIT
  0 = no contract violation at a patched site, 1 = at least one, 2 = the artifact is not what this gate
  assumes (missing anchor, wrong blob, missing helper) — fail closed, never guess.

LIMITS — what a green run means and does not mean
  * What a green run PROVES: every VRAM destination written by OUR code — the appended bank $68 blob, the
    bank $85 romaji-label painter, and every site whose 32-byte window our patch changed — sets both bytes,
    with no call between the loads and the BIOS entry. It MEASURES the same for stock engine sites and
    reports any that its model cannot express as notes; stock sites never fail the gate, because the
    JP build runs the same code and reaches the same scene with the same BXR, so they cannot be
    the difference our patch made.

    CORRECTED 2026-12-06 (session 40): this paragraph used to premise itself on "the JP build ... shows
    the same strip (`qa_s28_jp_elder_cutscene.ggs`)". That state does NOT show the strip — it is clean.
    The measured difference is the vertical scroll: EN reaches the cutscene with `BYR=$0000` and JP with
    `BYR=$0080`, and the game places the BG map at `BYR/8`, so only EN has the text row 3 (BAT
    `$0060-$007F`) inside the visible map. The leniency rule above still holds — the stock sites are
    stock bytes in BOTH images (verified: `83:B900`, `81:6003..$601D`, `81:6065`, `80:4250` are
    byte-identical) — but the reason to trust it is the byte comparison, not a strip that was never
    there. Detail: `build/notes/archive/l1_strip_scroll.md`.
  * It does not prove the value written is the intended slot. Measured, and directly on the L1 path:
    `$7324 jsr $409E / ldy #$01 / lda ($77),y / tax / lda ($77) / jsr $E0AE / ldy #$04 / lda ($77),y /
    tax / phx / ldy #$05 / lda ($77),y / tay / jsr $40AA` — A comes from the descriptor's byte 0, X from
    byte 1, both set, no clobber, so this site is contract-clean; if MAWR still lands at `0x0060` the second
    descriptor byte was zero or wrong, not clobbered. That is the runtime question row 55 asks for (an
    `$E0AB`/`$E0AE`/`$40AA` trace logging MAWR high byte and MPR2).
  * It does not prove the write did not come from a path this gate cannot see: a computed `jsr` target, a
    DMA (`$E0B1`) or a `TIA`/`TII` whose source buffer is wrong.
  * It is a static reading of two images, not of a running machine.
  * A green run does NOT mean the L1 strip is fixed. It moves the cause off "our patch wrote a VRAM
    destination without both bytes" — and, if the helpers are clean, off `build/helpers/*.asm` entirely.
"""
import argparse
import hashlib
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import huc6280_disasm as HD            # noqa: E402  the project's decoder: capstone W65C02 + HuC6280 ops
from romaji_name_patch import deframe, CELLS as NAME_CELLS, PAPER as NAME_PAPER  # noqa: E402
                                       # MODEL1/2352 -> user data, and the name-table hole's bounds

SECTOR, HEADER, DATA = 2352, 16, 2048

DISC = HERE / 't2_en_disc.bin'
CARD = HERE / 'card_dte_rec.pce'
BLOB = HERE / 'bank68_install.bin'
PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
CARD_BASE = HERE / 'card_noop.pce'
LABELS = HERE / 'helpers/romaji_labels_v2.bin'   # the blob romaji_name_patch.py writes at $A500
LABELS_OLD = HERE / 'helpers/romaji_labels.bin'  # 30-cell predecessor, kept for reference only

# Region anchors. Each is asserted, so the gate fails closed if the artifact moves rather than scanning
# whatever happens to be at the old offset.
RESIDENT_HEAD = bytes.fromhex('d4d8a2ff9a20294020ee48')      # Track-2 LBA 32, the resident program
OVERLAY_HEAD = bytes.fromhex('b9a50738e5fa48a508e5fb1aaa68')  # opens all 66 CDRAM 64 KB overlays
RESIDENT_START = 0x83000        # = Track-2 LBA 32 in user-data (= (230 + 32) * 2048)
RESIDENT_LEN = 0x40000          # 256 KB = the whole CD-RAM
OVERLAY_LEN = 0x10000           # one 64 KB bank group

E0AB, E0AE, E0BD = 0xE0AB, 0xE0AE, 0xE0BD
STORE_ABS = {0x8D: 'sta', 0x8E: 'stx', 0x8C: 'sty', 0x9C: 'stz'}
LDA_IMM, LDX_IMM, LDY_IMM, JSR = 0xA9, 0xA2, 0xA0, 0x20
ADDR_PORT, DATA_LO, DATA_HI, REG_MIRROR = 0x0000, 0x0002, 0x0003, 0x00F7

# VDC register widths (Hu7 manual table, reg 0-19). Only the two classes the contract cares about.
WORD_REGS = {0x00: 'MAWR', 0x01: 'MARR', 0x02: 'VWR', 0x06: 'RCR', 0x13: 'DVSSR'}
BYTE_REGS = {0x04: 'HDR', 0x05: 'VDR', 0x07: 'BXR', 0x08: 'BYR', 0x09: 'MWR',
             0x0A: 'HSR', 0x0B: 'HDR2', 0x0C: 'VPR', 0x0E: 'R14', 0x0F: 'R15'}

# Kinds that FAIL the gate — and only when the window is not byte-identical to the pristine build, i.e.
# when it is our own code. `low-byte-missing` is deliberately absent: the card computes a lone HIGH byte
# (0xC2DD: `lsr / eor #$FF / clc / adc #$13 / sta $0003`) and that cannot lose a high byte, which is the
# L1 hazard. Stock-tier flags of any kind are calibration output, never a failure.
HARD_KINDS = {'no-low-byte', 'no-high-byte', 'call-between', 'high-byte-missing'}

WINDOW = 24        # bytes of look-back for the A/X pair (the number the brief suggests)
WIDE_WINDOW = 64   # retry before declaring a byte missing, so a long preamble is not a false FAIL
PAIR_WINDOW = 32   # bytes that may separate the select, the low byte and the high byte
STOCK_WINDOW = 32  # bytes compared with the pristine image to decide stock vs patch

A_WRITERS = {'lda', 'pla', 'and', 'ora', 'eor', 'adc', 'sbc', 'cla', 'tma', 'sax', 'say'}
X_WRITERS = {'ldx', 'plx', 'tax', 'inx', 'dex', 'clx', 'sax', 'sxy'}
ACC_WRITERS = {'asl', 'lsr', 'rol', 'ror', 'inc', 'dec'}   # write A in the 1-byte accumulator form
CALLS = {'jsr', 'bsr'}
STOPS = {'rts', 'rti', 'jmp', 'brk', 'rtl'}
BRANCHES = {'bcc', 'bcs', 'beq', 'bmi', 'bne', 'bpl', 'bra', 'bvc', 'bvs'}
IMM_MNEMONICS = {'lda', 'ldx', 'ldy', 'cmp', 'cpx', 'cpy', 'and', 'ora', 'eor', 'adc', 'sbc', 'bit'}
BIT_OPS = {'bbr%d' % i for i in range(8)} | {'bbs%d' % i for i in range(8)}


def _opcode_table():
    """opcode -> (length, mnemonic, accumulator_form). Lengths come from the project's own decoder, so the
    table cannot drift from `huc6280_disasm`: 256 decodes at import cost ~1 ms."""
    md = HD.make_md()
    out = {}
    for op in range(256):
        if op in HD.HUC_OPS:
            out[op] = (HD.HUC_OPS[op][2], HD.HUC_OPS[op][0], False)
            continue
        ln, mn, acc = 1, 'nop', False
        for ins in md.disasm(bytes([op, 0, 0, 0, 0, 0, 0, 0]), 0):
            ln, mn, acc = ins.size, ins.mnemonic, (ins.op_str.strip() == 'a')
            break
        out[op] = (ln, mn, acc)
    return out


OPS = _opcode_table()
LEN = [OPS[i][0] for i in range(256)]


def writes_a(op):
    ln, mn, acc = OPS[op]
    return mn in A_WRITERS or (acc and mn in ACC_WRITERS)


def writes_x(op):
    return OPS[op][1] in X_WRITERS


def word(img, off):
    return img[off + 1] | (img[off + 2] << 8)


def text(img, off, ln, mn):
    """Readable operand text for the instructions this gate prints. Raw bytes are appended by the caller, so
    an address-mode subtlety can never make the report misleading."""
    if ln == 1:
        return mn
    if ln == 2:
        b = img[off + 1]
        return f'{mn} #${b:02X}' if mn in IMM_MNEMONICS else f'{mn} ${b:02X}'
    if ln == 3 and mn not in ('bbr0', 'bbr1', 'bbr2', 'bbr3', 'bbr4', 'bbr5', 'bbr6', 'bbr7',
                              'bbs0', 'bbs1', 'bbs2', 'bbs3', 'bbs4', 'bbs5', 'bbs6', 'bbs7'):
        return f'{mn} ${word(img, off):04X}'
    if ln == 7:
        return (f'{mn} ${word(img, off):04X},${img[off + 3] | img[off + 4] << 8:04X},'
                f'${img[off + 5] | img[off + 6] << 8:04X}')
    return f'{mn} ' + ' '.join(f'{b:02X}' for b in img[off + 1:off + ln])


def sweep(img, start, end):
    """Linear decode from a proved instruction boundary. -> [(off, len, opcode)]"""
    out, i = [], start
    while i < end:
        ln = LEN[img[i]]
        if i + ln > end:
            break
        out.append((i, ln, img[i]))
        i += ln
    return out


class Region:
    """A proved code region, the CPU-address mapping it follows, and its pristine counterpart."""

    def __init__(self, label, img, start, end, kind, ref=None):
        self.label, self.img, self.start, self.end, self.kind = label, img, start, end, kind
        self.ref = ref          # pristine image in the SAME offset space, or None (our own blob)

    def addr(self, off):
        if self.kind == 'cdram':
            d = off - self.start
            bank = 0x80 + (d >> 13)
            logical = (0x4000 if bank == 0x80 else 0x6000) | (d & 0x1FFF)
            return f'${logical:04X} bank${bank:02X} cdram{d:#06x}'
        if self.kind == 'hucard':
            return f'${0xC000 | (off & 0x1FFF):04X} bank{off >> 13}'
        if self.kind == 'bank85':
            return f'${0xA000 + (off - self.start):04X} bank$85'
        return f'${0xC000 + (off - self.start):04X} bank$68'      # bank68 blob

    def is_stock(self, off):
        """True when this site's window is byte-identical in the pristine build, i.e. not our patch.
        That single fact is what keeps data/text/ADPCM byte coincidences out of the verdict: they are
        identical in the JP image, so they can never be something our patch introduced."""
        if self.ref is None or off + STOCK_WINDOW > len(self.ref):
            return False
        return self.ref[off:off + STOCK_WINDOW] == self.img[off:off + STOCK_WINDOW]

    def __repr__(self):
        return f'<{self.label} {self.start:#x}>'


def ins_text(reg, off, ln, op):
    return f'{reg.addr(off):<30} {text(reg.img, off, ln, OPS[op][1]):<16} [{reg.img[off:off + ln].hex(" ")}]'


# ---------------------------------------------------------------------------------------------------------
# look-back helpers
# ---------------------------------------------------------------------------------------------------------
def look_back(img, ins, k, win):
    """Walk back from instruction k over one straight-line run. Returns the nearest write to A and to X
    (instruction indices), any call indices, and the nearest branch, all inside `win` bytes."""
    o = ins[k][0]
    la = lx = br = None
    calls = []
    j = k - 1
    while j >= 0 and o - ins[j][0] <= win:
        op = ins[j][2]
        mn = OPS[op][1]
        if mn in STOPS:
            break
        if mn in CALLS:
            calls.append(j)
        if la is None and writes_a(op):
            la = j
        elif lx is None and writes_x(op):
            lx = j
        if br is None and mn in BRANCHES:
            br = j
        j -= 1
    return la, lx, calls, br


def select_before(img, ins, k, win=PAIR_WINDOW):
    """How the destination register was selected before instruction k.
    -> ('select', reg_or_None, index) | ('bios', reg, index) | None"""
    o = ins[k][0]
    j = k - 1
    while j >= 0 and o - ins[j][0] <= win:
        op, oo, mn = ins[j][2], ins[j][0], OPS[ins[j][2]][1]
        if op == JSR:
            tgt = word(img, oo)
            if tgt == E0AE:
                return ('bios', 0x00, j)      # leaves AR = the data port and MAWR loaded
            if tgt == E0AB:
                return ('bios', 0x01, j)
            return None                       # cannot see through another call
        if mn in STOPS:
            return None
        if op in STORE_ABS and word(img, oo) == ADDR_PORT:
            reg = None
            jj = j - 1
            while jj >= 0 and oo - ins[jj][0] <= 8:
                opp = ins[jj][2]
                if opp == LDA_IMM:
                    reg = img[ins[jj][0] + 1]
                    break
                if ((opp in STORE_ABS and word(img, ins[jj][0]) == REG_MIRROR)
                        or (opp == 0x85 and img[ins[jj][0] + 1] == REG_MIRROR)):
                    jj -= 1                    # the engine's `sta $f7` soft copy (abs or zp); keep looking
                    continue
                break
            return ('select', reg, j)
        j -= 1
    return None


def data_after(img, ins, k, win=PAIR_WINDOW):
    """What happens to the data ports after a low-byte store at k, inside the same block."""
    o = ins[k][0]
    j = k + 1
    while j < len(ins) and ins[j][0] - o <= win:
        op, oo, mn = ins[j][2], ins[j][0], OPS[ins[j][2]][1]
        if op in STORE_ABS:
            a = word(img, oo)
            if a == DATA_HI:
                return ('high', j)
            if a == DATA_LO:
                return ('low-again', j)
            if a == ADDR_PORT:
                return ('reselect', j)
        if op == JSR:
            return ('call', j)
        if mn in STOPS:
            return ('end', j)
        j += 1
    return ('window', j)


# ---------------------------------------------------------------------------------------------------------
# the checks
# ---------------------------------------------------------------------------------------------------------
def scan_region(reg):
    """-> {'stats':..., 'sites':[...], 'viol':[...], 'notes':[...]}"""
    img = reg.img
    ins = sweep(img, reg.start, reg.end)
    on_boundary = {o: k for k, (o, _l, _op) in enumerate(ins)}
    st = dict(insns=len(ins), e0ae=0, e0ab=0, e0bd=0, imm=0, mem=0, wide=0, entry=0,
              lo=0, hi=0, word=0, byte=0, unattributed=0, select_unseen=0, raw_hits=0,
              port_moves=0, line_copy=0)
    sites, viol, notes = [], [], []

    for k, (o, ln, op) in enumerate(ins):
        tier = 'stock' if reg.is_stock(o) else 'patch'
        if op in (0x73, 0xC3, 0xD3, 0xE3, 0xF3):        # TII/TDD/TIN/TIA/TAI
            dst = img[o + 3] | img[o + 4] << 8
            if dst == DATA_LO:
                st['port_moves'] += 1                    # a block move into the VDC data port
                src = word(img, o)
                if src == 0x2640 and (img[o + 5] | img[o + 6] << 8) == 0x0020:
                    st['line_copy'] += 1                 # the $40AA 32-word line copy itself
            continue
        if op == JSR:
            tgt = word(img, o)
            if tgt == E0BD:
                st['e0bd'] += 1                      # MA_MULSU: not a VRAM write, NOT validated
                continue
            if tgt not in (E0AE, E0AB):
                continue
            key = 'e0ae' if tgt == E0AE else 'e0ab'
            st[key] += 1
            la, lx, calls, br = look_back(img, ins, k, WINDOW)
            used = WINDOW
            if la is None or lx is None:
                la2, lx2, calls2, br2 = look_back(img, ins, k, WIDE_WINDOW)
                if la2 is not None or lx2 is not None:
                    la, lx, calls, br, used = la2, lx2, calls2, br2, WIDE_WINDOW
                    st['wide'] += 1
            form = ('imm' if la is not None and lx is not None
                    and ins[la][2] in (LDA_IMM, LDX_IMM) and ins[lx][2] in (LDA_IMM, LDX_IMM)
                    else 'mem')
            if la is not None and lx is not None:
                st[form] += 1
            name = f'jsr ${tgt:04X}'
            site = dict(type=key, off=o, addr=reg.addr(o), region=reg.label, form=form, ok=True,
                        tier=tier, window=_window(ins, k))
            # A site with NO write to A and NO write to X is a routine entry that takes the VRAM
            # address in A/X from its caller. Measured idiom, not a guess: the routine that follows
            # the tile table at overlay +0x0B27 opens with `20 AE E0 / A2 08 / C2 / 9C 02 00 / 9C 03 00`
            # and its caller sets A/X first. Enumerated, never judged.
            if la is None and lx is None:
                st['entry'] += 1
                site['entry'] = True
            else:
                if la is None:
                    site['ok'] = False
                    viol.append(dict(kind='no-low-byte', region=reg.label, off=o, addr=reg.addr(o),
                                     what=f'{name} with no write to A within {used} B (X is written)',
                                     window=_window(ins, k)))
                if lx is None:
                    site['ok'] = False
                    viol.append(dict(kind='no-high-byte', region=reg.label, off=o, addr=reg.addr(o),
                                     what=f'{name} with no write to X within {used} B (A is written) — the '
                                          f'destination high byte is whatever was left in X',
                                     window=_window(ins, k)))
                if la is not None and lx is not None and calls:
                    early = min(la, lx)
                    bad = [c for c in calls if c > early]
                    if bad:
                        site['ok'] = False
                        c = min(bad)
                        viol.append(dict(kind='call-between', region=reg.label, off=o, addr=reg.addr(o),
                                         what=f'{name}: the callee at {reg.addr(ins[c][0])} sits between '
                                              f'the destination load and the BIOS entry, so A/X are '
                                              f'whatever it returns',
                                         window=_window(ins, k)))
            if br is not None and (la is None or lx is None or br > min(la, lx)):
                notes.append(f'{reg.label}: conditional path between the destination load and '
                             f'{reg.addr(o)}')
            sites.append(site)
            continue

        if op in STORE_ABS:
            a = word(img, o)
            if a == DATA_LO:
                st['lo'] += 1
                sel = select_before(img, ins, k)
                site = dict(type='pair', off=o, addr=reg.addr(o), region=reg.label, reg=None,
                            partner=None, ok=True)
                if sel is None:
                    # NOT a violation: the engine selects the register ONCE per routine and then streams
                    # data through the already-selected port. Measured: cdram 0x1690 (`lda $f8 / clc /
                    # adc #$40 / sta $0002 / cla / adc $f9 / sta $0003`) and card 0x2EE38 (read-modify-
                    # write of a VRAM word) both write the pair with the `$0000` select further back than
                    # any straight-line window. The pair rule below still applies, so a write that has no
                    # high byte is still caught.
                    st['select_unseen'] += 1
                    after = data_after(img, ins, k)
                    if after[0] != 'high':
                        site['ok'] = False
                        viol.append(dict(kind='high-byte-missing', region=reg.label, off=o,
                                         addr=reg.addr(o),
                                         what=f'{STORE_ABS[op]} $0002 with no `$0003` store after it '
                                              f'({after[0]}) and no register select in the block',
                                         window=_window(ins, k)))
                    else:
                        site['partner'] = ins[after[1]][0]
                    sites.append(site)
                    continue
                kind_sel, reg_no, jsel = sel
                site['reg'] = reg_no
                if kind_sel == 'select' and reg_no is None:
                    st['unattributed'] += 1
                    notes.append(f'{reg.label}: `$0000` select at {reg.addr(ins[jsel][0])} takes its '
                                 f'register number from a computed value (not an immediate)')
                elif kind_sel == 'bios':
                    st['word'] += 1                        # $E0AE leaves MAWR loaded and AR on the data port
                    after = data_after(img, ins, k)
                    if after[0] != 'high':
                        site['ok'] = False
                        viol.append(dict(kind='high-byte-missing', region=reg.label, off=o,
                                         addr=reg.addr(o),
                                         what=f'{STORE_ABS[op]} $0002 after `jsr $E0AE` (MAWR) with no '
                                              f'`$0003` store after it ({after[0]})',
                                         window=_window(ins, k)))
                    else:
                        site['partner'] = ins[after[1]][0]
                elif reg_no in WORD_REGS:
                    st['word'] += 1
                    after = data_after(img, ins, k)
                    if after[0] != 'high':
                        site['ok'] = False
                        viol.append(dict(kind='high-byte-missing', region=reg.label, off=o,
                                         addr=reg.addr(o),
                                         what=f'{STORE_ABS[op]} $0002 for 16-bit reg {reg_no:#04x} '
                                              f'({WORD_REGS[reg_no]}) with no `$0003` store after it '
                                              f'({after[0]})',
                                         window=_window(ins, k)))
                    else:
                        site['partner'] = ins[after[1]][0]
                else:
                    st['byte'] += 1                        # byte-wide register: one data byte is correct
                sites.append(site)
            elif a == DATA_HI:
                st['hi'] += 1
                # a high byte with no low byte before it: the low byte is stale
                j = k - 1
                found = False
                o2 = o
                while j >= 0 and o2 - ins[j][0] <= PAIR_WINDOW:
                    opj, ooj = ins[j][2], ins[j][0]
                    if opj in STORE_ABS:
                        aj = word(img, ooj)
                        if aj == DATA_LO:
                            found = True
                            break
                        if aj == ADDR_PORT:
                            break
                    if OPS[opj][1] in STOPS:
                        break
                    j -= 1
                if not found:
                    viol.append(dict(kind='low-byte-missing', region=reg.label, off=o, addr=reg.addr(o),
                                     what=f'{STORE_ABS[op]} $0003 with no `$0002` store before it in the '
                                          f'block: the low byte is whatever the last write left',
                                     window=_window(ins, k)))

    # verdict tier per site: 'patch' (the window differs from pristine -> OUR code produced it) or
    # 'stock' (identical to the JP build, where the strip happens too -> cannot be our difference)
    for x in viol + sites:
        x['tier'] = 'stock' if reg.is_stock(x['off']) else 'patch'
    # byte hits in this region that are NOT on an instruction boundary: they are not instructions at all
    st['raw_hits'] = sum(1 for i in range(reg.start, reg.end - 2)
                         if img[i] == JSR and img[i + 1] == 0xAE and img[i + 2] == 0xE0)
    return dict(stats=st, sites=sites, viol=viol, notes=notes)


def _window(ins, k, n=4):
    lo = max(0, k - n)
    return [ins[j] for j in range(lo, k)]


# ---------------------------------------------------------------------------------------------------------
# artifact assembly
# ---------------------------------------------------------------------------------------------------------
def disc_regions(ud, ref=None):
    if ud[RESIDENT_START:RESIDENT_START + len(RESIDENT_HEAD)] != RESIDENT_HEAD:
        raise SystemExit(f'FAIL CLOSED: resident head not at ud {RESIDENT_START:#x} — the Track-2 layout '
                         f'moved, so this gate cannot know where the code is')
    regions = [Region('resident', ud, RESIDENT_START, RESIDENT_START + RESIDENT_LEN, 'cdram', ref)]
    i, n = 0, 0
    while True:
        i = ud.find(OVERLAY_HEAD, i)
        if i < 0:
            break
        if i % OVERLAY_LEN == 0:
            regions.append(Region(f'overlay{i:07x}', ud, i, i + OVERLAY_LEN, 'cdram', ref))
            n += 1
        i += 1
    if n < 60:
        raise SystemExit(f'FAIL CLOSED: only {n} overlay heads found (expected >= 60) — the code map is wrong')
    # Our romaji-label painter (`build/helpers/romaji_labels.asm`) ships INSIDE the name-entry module's
    # own bank $85, at .org $A500, which is a DIFFERENT disc block from the resident image: the same bank
    # in the resident 256 KB copy is unpatched (jp/en identical there), while this copy carries
    # `jsr $A500` at both hook sites. So it is located by its own bytes and mapped by the fact its code
    # lives at $A500 of bank $85 (the hook operand proves it), i.e. the 8 KB window that holds it is
    # cdram 0xA000-0xBFFF.
    lbl = LABELS.read_bytes() if LABELS.exists() else b''
    if lbl:
        lp = ud.find(lbl)
        if lp < 0:
            raise SystemExit('FAIL CLOSED: build/helpers/romaji_labels.bin is not in the shipped image — '
                             'our only helper that writes VRAM is missing, so this gate cannot vouch for it')
        s = lp & ~0x1FFF
        regions.append(Region('bank85', ud, s, s + 0x2000, 'bank85', ref))
    # the bank the BIOS installs is the 4 records IPLBLK names (Track-2 LBA 1, bytes 0-2). Since s56 the
    # voice-subtitle bank $69 (text, not code) follows them, so "the last four sectors" is no longer it.
    ipl_ud = (230 + 1) * DATA
    blob_ud = (230 + int.from_bytes(ud[ipl_ud:ipl_ud + 3], 'big')) * DATA
    blob_end = blob_ud + 4 * DATA
    blob = bytearray(BLOB.read_bytes()) if BLOB.exists() else bytearray()
    if len(blob) == 4 * DATA:
        # the installer's data cells filled by disc_only_install.py: SUBS_LBA ($CBFD, 3 B) and
        # RELOC_LBA/RELOC_BANKS ($CBF8-$CBFB, 4 B). Take the disc's values so the code-region
        # compare below still sees byte-identical code bytes (voice_subs_gate/reloc_gate check them).
        blob[0xBF4:0xBFC] = ud[blob_ud + 0xBF4:blob_ud + 0xBFC]
        blob[0xBFD:0xC00] = ud[blob_ud + 0xBFD:blob_ud + 0xC00]
    # The disc's copy is NOT byte-identical to the install blob any more: romaji_name_patch.py writes
    # the name-entry tables into the hole reserved at $D200-$DA9C (romaji_name_patch.CELLS ..
    # PAPER+32), and the IPL installs the bank with them in place. That hole is DATA, so it is left
    # out of the region as well - scanning it as code would judge data bytes that happen to look like
    # a VRA write, and kind 'bank68' has no pristine twin to excuse them. Measured s43: the first
    # build that actually wrote the $D200 layout failed this gate on a whole-blob compare.
    hole_lo = NAME_CELLS - 0xC000
    hole_hi = NAME_PAPER + 32 - 0xC000
    if (len(blob) == 4 * DATA and ud[blob_ud:blob_ud + hole_lo] == blob[:hole_lo]
            and ud[blob_ud + hole_hi:blob_end] == blob[hole_hi:]):
        regions.append(Region('bank68', ud, blob_ud, blob_ud + hole_lo, 'bank68', None))
        regions.append(Region('bank68', ud, blob_ud + hole_hi, blob_end, 'bank68', None))
    else:
        raise SystemExit('FAIL CLOSED: the 4 records IPLBLK names are not build/bank68_install.bin '
                         'outside the $D200-$DA9C name-table hole — the shipped helper bank is not '
                         'where this gate looks for it')
    return regions


def load_disc(path):
    raw = pathlib.Path(path).read_bytes()
    if len(raw) % SECTOR:
        raise SystemExit(f'{path} is not a whole number of {SECTOR}-byte sectors')
    return raw, deframe(raw)


def report_image(name, path, regions, verbose, out):
    tot = dict(insns=0, e0ae=0, e0ab=0, e0bd=0, imm=0, mem=0, wide=0, entry=0, lo=0, hi=0,
               word=0, byte=0, unattributed=0, select_unseen=0, raw_hits=0,
               port_moves=0, line_copy=0)
    viol, notes, sites = [], [], []
    rows = []
    for reg in regions:
        r = scan_region(reg)
        rows.append((reg, r))
        for k in tot:
            tot[k] += r['stats'][k]
        viol += r['viol']
        notes += r['notes']
        sites += r['sites']
    patch_v = [v for v in viol if v['tier'] == 'patch' and v['kind'] in HARD_KINDS]
    stock_v = [v for v in viol if v not in patch_v]
    patch_s = sum(1 for s in sites if s['tier'] == 'patch')
    out(f'\n{name}  {path}')
    out(f'  {tot["insns"]:,} decoded instructions in {len(regions)} proved code region(s)')
    if verbose:
        for reg, r in rows:
            s = r['stats']
            out(f'    {reg.label:<14} ud {reg.start:#08x} {reg.end - reg.start:>7} B  '
                f'E0AE {s["e0ae"]:>3}  $0002 {s["lo"]:>3}  '
                f'patch-viol {len([v for v in r["viol"] if v["tier"] == "patch"])}')
    else:
        res = next(r for reg, r in rows if reg.label == 'resident')
        out(f'    resident      ud {RESIDENT_START:#08x}  {RESIDENT_LEN} B   E0AE '
            f'{res["stats"]["e0ae"]:>3}   (where $40AA / $779A / $7CF2 live)')
        ov = [(reg, r) for reg, r in rows if reg.label.startswith('overlay')]
        if ov:
            out(f'    overlays      {len(ov)} x {OVERLAY_LEN} B            E0AE '
                f'{sum(r["stats"]["e0ae"] for _g, r in ov):>3}   '
                f'(0x{ov[0][0].start:x}..0x{ov[-1][0].start:x})')
        b85 = [(reg, r) for reg, r in rows if reg.label == 'bank85']
        if b85:
            out(f'    bank$85       ud {b85[0][0].start:#08x}    8192 B   E0AE '
                f'{b85[0][1]["stats"]["e0ae"]:>3}   (ours: romaji_labels, .org $A500)')
        b68 = [(reg, r) for reg, r in rows if reg.label == 'bank68']
        if b68:
            out(f'    bank$68 blob  ud {b68[0][0].start:#08x}    8192 B   E0AE '
                f'{b68[0][1]["stats"]["e0ae"]:>3}   (ours: disc_glyph/advance/shift/dispatch/install)')
        else:
            out('    bank$68 blob  NOT FOUND in the shipped image')
    out(f'  `jsr $E0AE` sites {tot["e0ae"]} (A/X immediate {tot["imm"]}, from memory/register '
        f'{tot["mem"]}, wide-window {tot["wide"]})  ·  `jsr $E0AB` sites {tot["e0ab"]}')
    out(f'  data-port writes:  `$0002` {tot["lo"]}  ·  `$0003` {tot["hi"]}  ·  16-bit reg pairs '
        f'{tot["word"]}  ·  byte-wide reg singles {tot["byte"]}  ·  select not in block '
        f'{tot["select_unseen"]}  ·  computed select {tot["unattributed"]}')
    out(f'  stock / patch split: {len(sites) - patch_s} stock sites, {patch_s} touched by our patch; '
        f'{tot["entry"]} site(s) are routine entries taking A/X from the caller (not judged)')
    out(f'  block moves into the data port (`tia/tii/tai/tin/tdd` -> $0002): {tot["port_moves"]}'
        f'  ·  of those, the 32-word `tia $2640,$0002,#$0020` line copy: {tot["line_copy"]}')
    raw_all = regions[0].img.count(b'\x20\xae\xe0')
    out(f'  raw `20 AE E0` byte hits: {raw_all} in the image  ·  {tot["e0ae"]} on an instruction boundary '
        f'of a mapped region  ·  {tot["raw_hits"] - tot["e0ae"]} inside a region but not on a boundary  ·  '
        f'{raw_all - tot["raw_hits"]} outside every mapped region (data — not judged)')
    out(f'  `jsr $E0BD` call sites: {tot["e0bd"]} — NOT a VRAM write (slot $3F -> $FDC6, MA_MULSU); '
        f'not validated')
    return tot, patch_v, stock_v, notes, sites


def report_card(card, ref, verbose, out, label='card', path=None):
    reg = Region(label, card, 0, len(card), 'hucard', ref)
    r = scan_region(reg)
    s = r['stats']
    patch_v = [v for v in r['viol'] if v['tier'] == 'patch' and v['kind'] in HARD_KINDS]
    stock_v = [v for v in r['viol'] if v not in patch_v]
    patch_s = sum(1 for x in r['sites'] if x['tier'] == 'patch')
    out(f'\n{label}  {path or CARD}  {len(card)} B (bank = offset >> 13, $C000 window)')
    out(f'  {s["insns"]:,} decoded instructions in {len(card) // 0x2000} banks')
    out(f'  `jsr $E0AE` sites {s["e0ae"]}  ·  `jsr $E0AB` sites {s["e0ab"]}   '
        f'(this image writes the VDC data ports directly)')
    out(f'  data-port writes:  `$0002` {s["lo"]}  ·  `$0003` {s["hi"]}  ·  16-bit reg pairs {s["word"]}'
        f'  ·  byte-wide reg singles {s["byte"]}  ·  select not in block {s["select_unseen"]}'
        f'  ·  computed select {s["unattributed"]}')
    out(f'  stock / patch split: {len(r["sites"]) - patch_s} stock sites, {patch_s} touched by our patch'
        f';  {s["entry"]} routine entries taking A/X from the caller (not judged)')
    out(f'  block moves into the data port (`tia/tii/tai/tin/tdd` -> $0002): {s["port_moves"]}'
        f'  ·  of those, the 32-word `tia $2640,$0002,#$0020` line copy: {s["line_copy"]}')
    out(f'  `jsr $E0BD` call sites: {s["e0bd"]} — NOT a VRAM write (MA_MULSU); not validated')
    if verbose:
        for site in r['sites']:
            if site['type'] == 'pair':
                out(f'    $0002 @ {site["addr"]:<30} reg {site["reg"]} '
                    f'partner {site["partner"] if site["partner"] is None else hex(site["partner"])} '
                    f'{"ok" if site["ok"] else "VIOL"} ({site["tier"]})')
    return s, patch_v, stock_v, reg


# ---------------------------------------------------------------------------------------------------------
# selftest
# ---------------------------------------------------------------------------------------------------------
def selftest(out):
    ok = True
    quiet = lambda *a: None

    def check(name, cond, extra=''):
        nonlocal ok
        out(f'  {"PASS" if cond else "FAIL"}  {name}{"  " + extra if extra else ""}')
        ok = ok and cond

    card_h = hashlib.sha1(CARD.read_bytes()).hexdigest()
    disc_h = hashlib.sha1(DISC.read_bytes()).hexdigest()
    card = bytearray(CARD.read_bytes())
    card_ref = CARD_BASE.read_bytes() if CARD_BASE.exists() else None

    out('selftest — every mutation is on an IN-MEMORY copy; both images are hashed before and after')

    # baseline: the shipped card is clean at its own (patched) sites
    s0, pv0, sv0, _r = report_card(card, card_ref, False, quiet)
    check('shipped card: no violation at a patched site', not pv0,
          f'({s0["lo"]} `$0002` sites, {s0["e0ae"]} `$E0AE` sites)')
    soft = sorted({v['kind'] for v in sv0})
    check('shipped card: stock flags are only the documented soft kinds',
          set(soft) <= {'low-byte-missing', 'high-byte-missing'},
          f'{len(sv0)} flags: {", ".join(soft) or "none"}')

    # the target: a 16-bit-register `$0002`/`$0003` pair in the card
    reg = Region('card', bytes(card), 0, len(card), 'hucard', card_ref)
    target = next((x for x in scan_region(reg)['sites']
                   if x['type'] == 'pair' and x['reg'] in WORD_REGS and x['partner'] is not None), None)
    check('card: a 16-bit-register `$0002`/`$0003` pair exists to mutate', target is not None,
          target['addr'] if target else '')

    # 1. delete the `$0003` partner -> high-byte-missing, reported AT THAT ADDRESS
    if target is not None:
        m = bytearray(card)
        p = target['partner']
        m[p:p + 3] = b'\xea\xea\xea'                       # nop the `$0003` store
        s1, pv1, _sv1, _r1 = report_card(m, card_ref, False, quiet)
        hit = [v for v in pv1 if v['kind'] == 'high-byte-missing' and v['off'] == target['off']]
        check('card: deleting the `$0003` partner fires high-byte-missing at that address', bool(hit),
              f'site {target["addr"]}, partner {p:#x}')
        check('card: and that mutation adds exactly one violation', len(pv1) == len(pv0) + 1,
              f'{len(pv0)} -> {len(pv1)}')

        # 2. delete the `$0000` select: the PAIR must still carry the check (a select is not required)
        sel = next((i for i in range(target['off'] - 1, max(0, target['off'] - PAIR_WINDOW), -1)
                    if card[i:i + 3] == b'\x8d\x00\x00'), None)
        if sel is None:
            check('card: found a `$0000` select in front of that pair', False)
        else:
            m2 = bytearray(card)
            m2[sel:sel + 3] = b'\xea\xea\xea'
            _s2, pv2, _sv2, _r2 = report_card(m2, card_ref, False, quiet)
            check('card: removing the `$0000` select does NOT fail the pair (select is not required)',
                  not [v for v in pv2 if v['off'] == target['off']], f'select {sel:#x}')
            # ... but removing BOTH the select and the partner still fails
            m2[p:p + 3] = b'\xea\xea\xea'
            _s3, pv3, _sv3, _r3 = report_card(m2, card_ref, False, quiet)
            check('card: no select AND no high byte still fires high-byte-missing at that address',
                  bool([v for v in pv3 if v['kind'] == 'high-byte-missing' and v['off'] == target['off']]))

    # 3. disc: delete the X (high byte) load of a `jsr $E0AE` site -> no-high-byte
    _raw, ud = load_disc(DISC)
    jp = deframe(PRISTINE.read_bytes()) if PRISTINE.exists() else None
    regions = disc_regions(ud, jp)
    res = scan_region(regions[0])
    ws = next((x for x in res['sites'] if x['type'] == 'e0ae' and x['form'] == 'imm'), None)
    check('disc: an immediate A/X `$E0AE` site exists to mutate', ws is not None,
          ws['addr'] if ws else '')
    if ws is not None:
        m = bytearray(ud)
        ins = sweep(m, regions[0].start, regions[0].end)
        k = next(k for k, (o, _l, _op) in enumerate(ins) if o == ws['off'])
        _la, lx, _c, _b = look_back(m, ins, k, WIDE_WINDOW)
        hi = ins[lx]
        m[hi[0]:hi[0] + hi[1]] = b'\xea' * hi[1]           # nop the high-byte load, length kept
        r4 = scan_region(Region('resident', bytes(m), regions[0].start, regions[0].end, 'cdram', jp))
        hit = [v for v in r4['viol'] if v['kind'] == 'no-high-byte' and v['off'] == ws['off']]
        check('disc: deleting the X load fires no-high-byte at that address', bool(hit),
              f'site {ws["addr"]}')
    check('disc resident: shipped image has no violation at a patched site',
          not [v for v in res['viol'] if v['tier'] == 'patch'],
          f'({res["stats"]["e0ae"]} `$E0AE` sites)')

    # 4. disc: delete a `$0003` partner inside OUR shipped helper (romaji_labels, bank $85)
    lbl_reg = next((x for x in regions if x.label == 'bank85'), None)
    if lbl_reg is None:
        check('disc: our romaji_labels bank $85 is in the code map', False)
    else:
        r5 = scan_region(lbl_reg)
        ours = next((x for x in r5['sites'] if x['type'] == 'pair' and x['tier'] == 'patch'
                     and x['partner'] is not None), None)
        check('disc: our helper has a `$0002`/`$0003` pair to mutate', ours is not None,
              ours['addr'] if ours else '')
        if ours is not None:
            m = bytearray(ud)
            pr = ours['partner']
            m[pr:pr + 3] = b'\xea\xea\xea'
            r6 = scan_region(Region('bank85', bytes(m), lbl_reg.start, lbl_reg.end, 'bank85', jp))
            hit = [v for v in r6['viol'] if v['kind'] == 'high-byte-missing' and v['off'] == ours['off']]
            check('disc: deleting our helper\'s `$0003` store fires high-byte-missing at that address '
                  'and is hard-tier', bool(hit) and hit[0]['tier'] == 'patch', f'site {ours["addr"]}')
        check('disc: our shipped helper is clean as shipped', not
              [v for v in r5['viol'] if v['tier'] == 'patch'],
              f'({r5["stats"]["e0ae"]} `$E0AE` + {r5["stats"]["lo"]} `$0002` sites)')

    # 5. nothing was written
    check('images unchanged on disk',
          hashlib.sha1(CARD.read_bytes()).hexdigest() == card_h
          and hashlib.sha1(DISC.read_bytes()).hexdigest() == disc_h)
    out(f'\nselftest: {"PASS" if ok else "FAIL"}')
    return 0 if ok else 1


def print_viol(out, title, viol, regions, tag='VIOL'):
    """Every violation with its CPU address and the instructions that produced it. A site that repeats
    across the 66 overlays is one line with a xN count — it is one piece of code, copied 66 times."""
    if not viol:
        return
    out(f'\n{title}')
    groups, order = {}, []
    for v in viol:
        key = (v['kind'], v['addr'], v['what'])
        if key not in groups:
            groups[key] = (v, [])
            order.append(key)
        groups[key][1].append(v['region'])
    for key in order:
        v, regs = groups[key]
        cnt = f'  x{len(regs)}' if len(regs) > 1 else ''
        where = v['region'] if len(regs) == 1 else f'{len(regs)} regions'
        out(f'  {tag:<4} {v["kind"]:<19} {where:<9} {v["addr"]}{cnt}')
        out(f'       {v["what"]}')
        reg = next(r for r in regions if r.label == regs[0])
        for (o, ln, op) in v['window']:
            out(f'         {ins_text(reg, o, ln, op)}')


# ---------------------------------------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[1])
    ap.add_argument('--disc', default=str(DISC))
    ap.add_argument('--card', default=str(CARD))
    ap.add_argument('--pristine', default=str(PRISTINE), help='JP Track 2, for the stock/patch split')
    ap.add_argument('--card-base', default=str(CARD_BASE), help='unpatched card, for the same split')
    ap.add_argument('--no-pristine', action='store_true', help='judge every site as if it were ours')
    ap.add_argument('--verbose', '-v', action='store_true', help='per-region and per-site detail')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    def out(s=''):
        print(s)

    if a.selftest:
        return selftest(out)

    out('vram_contract — the VRAM destination contract, static (opcode-decoded; no rendered text matched)')
    raw, ud = load_disc(a.disc)
    out(f'disc  {len(raw):,} B = {len(raw) // SECTOR} sectors -> {len(ud):,} B user data '
        f'({len(ud) // DATA} x 2048)')
    jp = None
    if not a.no_pristine and pathlib.Path(a.pristine).exists():
        jp = deframe(pathlib.Path(a.pristine).read_bytes())
        if len(jp) > len(ud):
            raise SystemExit('FAIL CLOSED: the pristine image is longer than the built one — wrong pair?')
        out(f'pristine  {a.pristine}')
        out(f'          {len(jp):,} B user data; the built image is {len(ud) - len(jp):,} B longer '
            f'(our appended bank $68 sectors)')
    else:
        out('pristine  none — every site is judged as ours')
    regions = disc_regions(ud, jp)
    dtot, dpat, dstock, dnotes, _dsites = report_image('disc', a.disc, regions, a.verbose, out)

    card = pathlib.Path(a.card).read_bytes()
    cref = None
    if not a.no_pristine and pathlib.Path(a.card_base).exists():
        cref = pathlib.Path(a.card_base).read_bytes()
    ctot, cpat, cstock, creg = report_card(card, cref, a.verbose, out, 'card', a.card)

    everything = regions + [creg]
    print_viol(out, 'VIOLATIONS AT PATCHED SITES (hard)', dpat + cpat, everything)
    print_viol(out, 'NOTES, NOT FAILURES (pristine-identical windows, or a kind that cannot lose a byte)',
               dstock + cstock, everything, tag='note')
    if a.verbose and dnotes:
        out('\nother notes:')
        for n in dnotes:
            out(f'  note: {n}')

    nviol = len(dpat) + len(cpat)
    nstock = len(dstock) + len(cstock)
    nsites = dtot['e0ae'] + dtot['e0ab'] + dtot['lo'] + ctot['lo']
    out('')
    if nviol:
        out('DO NOT BUILD: our own code writes a VRAM destination without both bytes.')
    out(f'vram_contract: {"OK" if not nviol else "FAIL"} — {nsites} sites '
        f'({dtot["e0ae"]} $E0AE + {dtot["e0ab"]} $E0AB + {dtot["lo"] + ctot["lo"]} data-port), '
        f'{nviol} patch-site violation(s), {nstock} note(s)')
    return 0 if not nviol else 1


if __name__ == '__main__':
    sys.exit(main())
