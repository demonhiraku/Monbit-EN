"""T2 — make a full-width digit pair draw as ONE cell in the message pump (draw-side).

Read `build/tr/t2_fix_plan.md` first: it carries the disassembly, the free-run survey and the
argument for why this cannot misfire.  Short version, because the naive model of this bug is wrong:

  * The engine does NOT draw the `$82` lead byte as a glyph and the `$50` as `P`.  The pen is fed a
    *pair* ($F9/$F8) and the disc-only glyph fetch at bank-$68 `$C800` ALREADY maps
    `$82 $4F..$58` -> `$30..$39` (`$C83A: c9 4f / 90 / c9 59 / b0 / sec / sbc #$4f / clc / adc
    #$30`).  Cell 1 of the value therefore renders ASCII `1`.
  * The second glyph is the *stride*: the pump advances the text pointer by `$352E` once per cell
    (`$7441 lda $352E / jsr $7919` -> dispatcher index 6 -> advstride `$C960`), and while a
    `81 97` splice is live (`$352D != 0`) advstride hard-codes 1 ("one ASCII byte per glyph",
    build/helpers/romaji_stride.asm).  A 2-byte SJIS digit consumed 1 byte at a time draws the lead
    pair as `1`, then draws the low byte `$50` alone as `P`.  Three digits -> six glyphs.

So the write-side widening loop at `$4392` is left alone (it also feeds other UIs) and the slot keeps
its `82 4F..82 58` bytes.  The patch is one routine body:

    $C960  advstride ($C960, dispatcher index 6, 15 B)
        lda ($79) / cmp #$82 / bne splice / ldy #1 / lda ($79),y / cmp #$4f / bcc splice
        / cmp #$59 / bcs splice / lda #$02 / bra go / splice: lda $352d / beq msg
        / lda #$01 / go: jmp $7598
        msg: lda $352e / jmp $7598                                         (38 B)

    v3 NOTE (session 27): the first shipped body tested `$F9`/`$F8` and never fired. Those are NOT
    the source pair - the pump stores the decoder's OUTPUT in `$F9` at `$7419` and only the next
    stream byte in `$F8` (measured live: drawing `A` = `$41` left `$F9/$F8` = `76 78`). The pair
    must be read from the pointer, which still addresses the lead byte at this call site.

Everything else in the routine is byte-identical to stock, and the 21 new bytes live in the installer
bank's zero tail (`$C96F..$C983`, part of a 145-byte run that is `$00` in the image and in all 61
states and is not a branch target anywhere in the bank).  No hook, no MPR register, no CDRAM run:
the routine is already dispatched with MPR6 = `$68`, which is why `$3A8E`, `$352D` and `$7598` are all
reachable from it.

Sites are found by unique byte patterns over the de-framed user-data stream (2352-byte sectors mean
file offsets drift), never by file arithmetic.  `--check` prints every write and touches nothing;
`--state` runs the offline assertion on a Geargrafx `.ggs` (installer bank lives in CARD RAM at
`0x1801D`, the slot lives in WRAM at `0x155E`).

Usage:
  python build/t2_fix.py build/t2_en_disc.bin --check
  python build/t2_fix.py build/t2_en_disc.bin
  python build/t2_fix.py --state build/scratch/qa_t1_fix_battle_msg.ggs
"""
import argparse
import hashlib
import pathlib
import sys

# --- the user-data stream (identical convention to build/romaji_name_patch.py) ---------------------
SECTOR = 2352
DATA = 2048
HEADER = 16

# --- installer-bank layout (bank $68 is copied to $C000-$DFFF at boot; blob offset = cpu - $C000) ---
BLOCK = 0x2000
LOAD = 0xC000           # the 8 KB blob is bank $68 installed at $C000-$DFFF
DEC = 0x710             # `cmp #$80 / bcc` — the DTE decoder, the base anchor
NAMESTRIDE = 0x950      # the retired name-marker stride helper, untouched by this patch
ADVSTRIDE = 0x960       # the pump's per-cell advance helper — THE site
GLYPH_DIGIT = 0x83A     # `cmp #$4f ... cmp #$59 ... adc #$30` in the glyph fetch at $C800
FREE_TAIL = 0x96F       # first byte after the stock advstride body; `$00` in image + all 61 states
DISPATCH = 0xD00        # the PCL&$0F dispatcher (its table entry for index 6 points at $C960-1)
TGT_TABLE = 0xD1E       # tgtTbl: two bytes per index, each ENTRY-1 because RTS adds 1

# --- anchors: none of these bytes is written by this patch ----------------------------------------
# A1: bank-$68 decoder prologue, entry $C710 (unique over the user-data stream)
ANCHOR_DEC = bytes.fromhex('c9809025c9a0902a38e9a00aaa')
# A2: the name-marker stride helper $C950 (unique) — a second, independent base fix
ANCHOR_NAMESTRIDE = bytes.fromhex('da5aee2d35a9018d2e357afa60')
# A3: the stock advstride body $C960 (unique).  Absent after this patch — used as a cross-check only.
ANCHOR_ADV = bytes.fromhex('ad2d35f004a9018003ad2e354c9875')
# A4: the full-width digit branch of the glyph fetch $C83A (unique): the mapping this patch relies on
ANCHOR_GLYPH_DIGIT = bytes.fromhex('c94f902cc959b00838e94f1869308023')
# A5: the DTE table head at $DE00 ("e t thous in") — pins the 8 KB blob's far end
ANCHOR_DTE = bytes.fromhex('6520742074686f757320696e')

OLD_ADV = ANCHOR_ADV                       # 15 B: stock body, `lda #$01` on every splice cell


def advstride_body():
    """36-byte replacement for $C960.  Registers/flags it relies on, and why:

    in   A undefined, X untouched (stock advstride does not touch X either; $7598 does)
    out  A = pointer advance (1 or 2), which `$7598 ldx $3A / clc / adc $2834,x` consumes
    uses `($79)` / `($79),1` — THE SOURCE BYTES at the pump pointer (this is the fix's whole point)
         $352D (splice flag: set by the `81 97` handler at $75EB, cleared at $744C)
         $352E (stock per-cell stride, set to 2 at $7406 and to 1 by the literal path at $7467)

    NOT $F9/$F8.  Measured live on the running disc (session 27, BP on this site): while the cell
    being drawn was `A` (`$41`), `$F9/$F8` read `76 78` — the pump stores the DECODER'S OUTPUT in
    `$F9` at `$7419` and merely the *next* stream byte in `$F8`.  So the previous body's
    `lda $f9 / cmp #$82 / lda $f8 / cmp #$4f` test could never match, fell through to the latch,
    and printed `2Q` / `1P`.  The source pair must be read from the pointer, which still addresses
    the lead byte when this routine runs ($7598 is what advances it).

    The stock body returns 1 whenever $352D != 0; this one returns 2 only when the SOURCE stream
    holds `$82 $4F..$58` (SJIS full-width `0`-`9`), which the glyph fetch maps to its own ASCII
    digit glyph.  Every other pair — ASCII name bytes, `$83` katakana leads, `$82` hiragana — takes
    the stock decision, so the spliced-name path stays byte-identical.
    """
    # ORDER MATTERS AND WAS THE BUG: the digit test runs FIRST. The damage digits are drawn AFTER
    # the name splice has finished, so $352D is back to 0 by then (measured live, session 27: at
    # $C960 with $F8/$F9 = 76 78 the latch was 1 during the splice, while the failing frame has
    # $352D = 00 and slot 2 = $82 $51). Latch-first therefore sent the pair to $352E and printed `2Q`.
    b = bytearray()
    emit = b.extend
    # s59 LV3-CRASH-1 prefix: index 6 is shared with the string pump's hook (bank $84 $CFE4 -> jsr $7919,
    # $CFE6 & $0F = 6). A caller whose PCH is $CF goes to the ASCII name copier at $DF40 (namecopy.asm);
    # ours ($7444) is $74. Offsets below are relative to the body after this 11-byte prefix.
    emit([0xBA])                      # --  tsx
    emit([0xBD, 0x04, 0x21])          # --  lda $2104,x        the site's PCH
    emit([0xC9, 0xCF])                # --  cmp #$cf
    emit([0xD0, 0x03])                # --  bne body
    emit([0x4C, 0x40, 0xDF])          # --  jmp $df40          namecopy
    emit([0xB2, 0x79])                # 00  lda ($79)          THE SOURCE BYTE, not $f9
    emit([0xC9, 0x82])                # 02  cmp #$82
    emit([0xD0, 0x10])                # 04  bne splice          +16 -> 22
    emit([0xA0, 0x01])                # 06  ldy #1
    emit([0xB1, 0x79])                # 08  lda ($79),y        the pair's second byte
    emit([0xC9, 0x4F])                # 10  cmp #$4f
    emit([0x90, 0x08])                # 12  bcc splice          +8  -> 22
    emit([0xC9, 0x59])                # 14  cmp #$59
    emit([0xB0, 0x04])                # 16  bcs splice          +4  -> 22
    emit([0xA9, 0x02])                # 18  lda #$02           a full-width digit is one cell
    emit([0x80, 0x07])                # 20  bra go              +7  -> 29
    emit([0xAD, 0x2D, 0x35])          # 22  splice: lda $352d  splice flag
    emit([0xF0, 0x05])                # 25  beq msg             +5  -> 32
    emit([0xA9, 0x01])                # 27  lda #$01           one ASCII byte per glyph (the name)
    emit([0x4C, 0x98, 0x75])          # 29  go:  jmp $7598     accumulate the advance (returns at $7447)
    emit([0xAD, 0x2E, 0x35])          # 32  msg: lda $352e     not a splice: the stock per-cell stride
    emit([0x4C, 0x98, 0x75])          # 35  jmp $7598
    assert len(b) == 49, len(b)
    return bytes(b)


NEW_ADV = advstride_body()
# pinned: any edit to the builder trips this before a byte is written
EXPECT_NEW = 'babd0421c9cfd0034c40dfb279c982d010a001b179c94f9008c959b004a9028007ad2d35f005a9014c9875ad2e354c9875'
assert NEW_ADV.hex() == EXPECT_NEW, NEW_ADV.hex()
# CROSS-CHECK (2026-12-05): the shipping source of this routine is helpers/romaji_stride.asm, which
# the installer blob carries. This builder must emit the identical 36 bytes or the image and the blob
# drift — the exact failure class the T1 gate exists for. The .bin's first byte is .org $C950.
_ASM_BIN = pathlib.Path(__file__).with_name('helpers') / 'romaji_stride.bin'
if _ASM_BIN.exists():
    _a = _ASM_BIN.read_bytes()[ADVSTRIDE - NAMESTRIDE:][:len(NEW_ADV)]
    assert _a == NEW_ADV, ('romaji_stride.bin and this builder disagree at $C960:\n'
                           f'  asm {_a.hex()}\n  py  {NEW_ADV.hex()}')

# the old body followed by the untouched zero tail — the only accepted "before" image
OLD_ADV_PLUS_PAD = OLD_ADV + bytes(len(NEW_ADV) - len(OLD_ADV))
assert len(OLD_ADV_PLUS_PAD) == len(NEW_ADV) == 49


# ---------------------------------------------------------------------------------------------------
# image plumbing (same shape as build/l1_fix.py)
def deframe(raw):
    """MODEL1/2352 -> the 2048-byte user-data stream the CD BIOS actually reads."""
    if len(raw) % SECTOR:
        raise SystemExit(f'image is not a whole number of {SECTOR}-byte sectors')
    out = bytearray()
    for i in range(len(raw) // SECTOR):
        base = i * SECTOR + HEADER
        out += raw[base:base + DATA]
    return bytes(out)


def to_file(ud_off, n):
    if (ud_off % DATA) + n > DATA:
        raise SystemExit(f'{n} B at ud {ud_off:#x} crosses a 2048-byte user-data boundary')
    return (ud_off // DATA) * SECTOR + HEADER + (ud_off % DATA)


def read_ud(raw, ud_off, n):
    out = bytearray()
    while n:
        take = min(n, DATA - (ud_off % DATA))
        fo = to_file(ud_off, take)
        out += raw[fo:fo + take]
        ud_off += take
        n -= take
    return bytes(out)



def glyph_map_off(ud, base=None):
    """Offset of the single glyph-map record, or -1/raise. The map MOVED on 2026-12-06 (the
    `disc_glyph.asm` $81A5 next-page-marker branch inserted +32 B ahead of it), so the address is
    located, never assumed: exactly one hit, inside the GLYPH SLOT $C800-$C94F (its neighbour is the
    dialogue name stride at $C950; the old bound was $CFFF, which would have accepted the stride)."""
    hits = find_hits(ud, ANCHOR_GLYPH_DIGIT)
    if len(hits) != 1:
        return -1, f'{len(hits)} hit(s), expected exactly 1'
    off = hits[0]
    if base is not None and not (base + 0x800 <= off < base + 0x950):
        return -1, f'at ud {off:#06x}, outside the glyph slot (blob+0x800..blob+0x94F)'
    return off, ''

def find_hits(ud, pat):
    hits, i = [], ud.find(pat)
    while i >= 0:
        hits.append(i)
        i = ud.find(pat, i + 1)
    return hits


def find(ud, pat, what, expect=1):
    hits = find_hits(ud, pat)
    if len(hits) != expect:
        raise SystemExit(f'{what}: pattern {pat.hex()} has {len(hits)} hits, expected {expect}'
                         f' — the image moved; re-derive before patching')
    return hits[0]


class Writer:
    def __init__(self, raw, check):
        self.raw = bytearray(raw)
        self.check = check
        self.n_written = 0
        self.n_would = 0

    def put(self, ud_off, want, what, accept=()):
        have = read_ud(self.raw, ud_off, len(want))
        if have == want:
            print(f'  already  ${ud_off:06X}  {what}')
            return False
        if have not in accept:
            detail = ''
            for i, (a, b) in enumerate(zip(have, accept[0] if accept else have)):
                if a != b:
                    detail = f' (first difference at +{i:#04x}: {a:02x}, expected {b:02x})'
                    break
            raise SystemExit(f'  REFUSE   ${ud_off:06X}  {what}: found {have.hex(" ")}{detail}')
        if self.check:
            self.n_would += 1
            print(f'  WOULD    ${ud_off:06X}  {len(want):3d} B  {what}')
            print(f'           {have.hex(" ")}')
            print(f'        -> {want.hex(" ")}')
            return True
        off, rest = ud_off, bytes(want)
        while rest:
            take = min(len(rest), DATA - (off % DATA))
            fo = to_file(off, take)
            self.raw[fo:fo + take] = rest[:take]
            off += take
            rest = rest[take:]
        self.n_written += 1
        print(f'  wrote    ${ud_off:06X}  {len(want):3d} B  {what}')
        print(f'           {have.hex(" ")}')
        print(f'        -> {want.hex(" ")}')
        return True


# ---------------------------------------------------------------------------------------------------
# self-test: interpret the 36 bytes (pure Python, no emulator) so a wrong branch displacement cannot
# reach a disc.  Only the eight instruction forms the body uses are modelled, and the run stops at
# `jmp $7598` (the exit) with A = the advance the pump's `$7598` would consume.
def selftest(verbose=True):
    """Run the 38 bytes over a table of (cell byte 0, cell byte 1, $352D) and check the advance in A.

    The routine reads the CELL THROUGH THE `($79)` POINTER (`b2 79` / `a0 01 / b1 79`), so the model
    supplies `$79:$7A` -> a two-byte cell, not the `$F9`/`$F8` pair an older body used. That stale
    model is why this selftest sat broken ("unmodelled opcode $B2 at +0") and nobody noticed: it was
    one of twelve gate selftests that `selftest_build_tools` never ran. A detector that cannot be run
    is not a detector.

    Models only the forms the body uses (lda/cmp/branches/jmp) with real C and Z, so a wrong relative
    displacement or a swapped bcc/bcs shows up here instead of on a disc.
    """
    CASES = [
        # byte0, byte1, $352D, want A, meaning
        (0x82, 0x4F, 0x01, 0x02, 'full-width "0" -> ONE cell (2 bytes)'),
        (0x82, 0x50, 0x01, 0x02, 'full-width "1"'),
        (0x82, 0x58, 0x01, 0x02, 'full-width "9"'),
        (0x82, 0x50, 0x00, 0x02, 'digit pair with the splice flag off: same answer'),
        (0x82, 0x50, 0x02, 0x02, 'any non-zero $352D behaves the same'),
        (0x82, 0x4E, 0x01, 0x01, 'lead $82, trail just BELOW the digit range -> stock 1'),
        (0x82, 0x59, 0x01, 0x01, 'lead $82, trail just ABOVE -> stock 1'),
        (0x82, 0x9F, 0x01, 0x01, '$82 hiragana lead (a JP name) -> stock 1'),
        (0x83, 0x58, 0x01, 0x01, '$83 kanji lead (an enemy name) -> stock 1'),
        (0x43, 0x82, 0x01, 0x01, 'ASCII cell ("C") -> stock 1'),
        (0x30, 0x30, 0x01, 0x01, 'ASCII digits as literals -> stock 1'),
        (0x43, 0x82, 0x00, 0x02, 'no splice: the stock $352E advance (2)'),
        (0x43, 0x82, 0x01, 'NC', 'caller PCH $CF (the pump hook $CFE4) -> namecopy $DF40'),
    ]
    ok = True
    for b0, b1, flag, want, what in CASES:
        CELL = 0x2000
        S = 0xE8
        mem = {0x352D: flag, 0x352E: 0x02, 0x79: CELL & 0xFF, 0x7A: CELL >> 8, CELL: b0, CELL + 1: b1,
               0x2104 + S: 0xCF if want == 'NC' else 0x74}
        a, x, y, c, z, pc = 0, 0, 0, False, False, 0
        for _ in range(64):
            op = NEW_ADV[pc]
            if op == 0xB2:                                     # lda ($79): the cell's first byte
                a = mem.get(mem[0x79] | mem[0x7A] << 8, 0)
                z, pc = a == 0, pc + 2
            elif op == 0xB1:                                   # lda ($79),y: the second byte
                a = mem.get((mem[0x79] | mem[0x7A] << 8) + y, 0)
                z, pc = a == 0, pc + 2
            elif op == 0xBA:                                   # tsx
                x, pc = S, pc + 1
            elif op == 0xBD:                                   # lda abs,x: the caller's PCH
                a = mem.get((NEW_ADV[pc + 1] | NEW_ADV[pc + 2] << 8) + x, 0)
                z, pc = a == 0, pc + 3
            elif op == 0xA0:                                   # ldy #imm
                y = NEW_ADV[pc + 1]
                z, pc = y == 0, pc + 2
            elif op == 0xAD:                                   # lda abs
                a = mem.get(NEW_ADV[pc + 1] | NEW_ADV[pc + 2] << 8, 0)
                z, pc = a == 0, pc + 3
            elif op == 0xA5:                                   # lda zp
                a = mem.get(NEW_ADV[pc + 1], 0)
                z, pc = a == 0, pc + 2
            elif op == 0xA9:                                   # lda #imm
                a = NEW_ADV[pc + 1]
                z, pc = a == 0, pc + 2
            elif op == 0xC9:                                   # cmp #imm (A unchanged)
                imm = NEW_ADV[pc + 1]
                c, z, pc = a >= imm, a == imm, pc + 2
            elif op in (0xF0, 0xD0, 0x90, 0xB0, 0x80):         # beq/bne/bcc/bcs/bra
                taken = {0xF0: z, 0xD0: not z, 0x90: not c, 0xB0: c, 0x80: True}[op]
                d = NEW_ADV[pc + 1]
                pc += 2
                if taken:
                    pc += d - 256 if d > 127 else d
            elif op == 0x4C:                                   # jmp $7598 -> exit, A = advance
                if NEW_ADV[pc + 1:pc + 3] == bytes([0x40, 0xDF]):
                    a = 'NC'                                   # jmp $df40: handed to namecopy
                break
            else:
                raise SystemExit(f'selftest hit unmodelled opcode ${op:02X} at +{pc}')
        if a != want:
            print(f'  SELFTEST FAIL  cell ${b0:02X}${b1:02X} $352D={flag:02X}: A={a}, want {want}')
            ok = False
        elif verbose:
            print(f'  ok  cell ${b0:02X}${b1:02X} $352D={flag:02X} -> A={a}   ({what})')
    return ok



# ---------------------------------------------------------------------------------------------------
def patch_image(path, check):
    raw = path.read_bytes()
    ud = deframe(raw)
    print(f'{path.name}: {len(raw)} B, {len(ud) // DATA} sectors of user data')

    hit_dec = find(ud, ANCHOR_DEC, 'bank-$68 DTE decoder $C710')
    base = hit_dec - DEC
    hit_ns = find(ud, ANCHOR_NAMESTRIDE, 'name-marker stride helper $C950')
    if hit_ns - NAMESTRIDE != base:
        raise SystemExit(f'the two anchors disagree on the block base '
                         f'({base:#x} vs {hit_ns - NAMESTRIDE:#x}) — refusing')
    if ud[base + DISPATCH:base + DISPATCH + 4] != bytes.fromhex('babd0121'):
        raise SystemExit(f'$CD00 is not the dispatcher prologue (tsx / lda $2101,x): '
                         f'{ud[base + DISPATCH:base + DISPATCH + 4].hex(" ")} — refusing')
    if ud[base + 0x1E00:base + 0x1E00 + len(ANCHOR_DTE)] != ANCHOR_DTE:
        raise SystemExit('the $DE00 DTE table is not where the 8 KB blob says it is — refusing')
    t_off = base + ADVSTRIDE
    g_off, g_why = glyph_map_off(ud, base)
    if g_off < 0:
        raise SystemExit(
            'the glyph fetch no longer maps `$82 $4F..$58` -> `$30..$39` (' + g_why + '). This '
            'patch only fixes the STRIDE; without that mapping a 2-byte advance would draw the '
            'digit blank. Re-derive the fix (plan §1/§2); refusing')

    if base + BLOCK > len(ud):
        raise SystemExit('the blob base runs past the user-data stream — refusing')
    grow = len(NEW_ADV) - len(OLD_ADV)
    have = ud[t_off:t_off + len(NEW_ADV)]
    if have != NEW_ADV and ud[base + FREE_TAIL:base + FREE_TAIL + grow] != bytes(grow):
        raise SystemExit(f'the {grow} bytes this patch grows into (${LOAD + FREE_TAIL:04X}..'
                         f'${LOAD + FREE_TAIL + grow - 1:04X}) are not free: '
                         f'{ud[base + FREE_TAIL:base + FREE_TAIL + grow].hex(" ")} — refusing')
    ent = ud[base + TGT_TABLE + 12:base + TGT_TABLE + 14]
    want_ent = bytes([(LOAD + ADVSTRIDE - 1) & 0xFF, (LOAD + ADVSTRIDE - 1) >> 8])
    if ent != want_ent:
        raise SystemExit(f'dispatcher index 6 points at ${ent[0] | ent[1] << 8:04X}, not '
                         f'${LOAD + ADVSTRIDE - 1:04X} — the pump advance no longer routes to '
                         f'$C960; refusing')
    print(f'  blob base ud ${base:06X} = bank $68 $C000   (blob offset = cpu - $C000)')
    print(f'  decoder   $C710 -> ud ${base + DEC:06X}      advstride $C960 -> ud ${t_off:06X}')
    print(f'  dispatcher $CD00 -> ud ${base + DISPATCH:06X}  index 6 entry '
          f'${base + TGT_TABLE + 12:06X} = {ent.hex(" ")} -> $C960')
    print(f'  glyph map -> ud ${g_off:06X} (bank $68 ${0xC000 + g_off - base:04X})  '
          f'{ANCHOR_GLYPH_DIGIT.hex(" ")}')
    if have == OLD_ADV_PLUS_PAD:
        tail = 'stock body + 21 free bytes'
    elif have == NEW_ADV:
        tail = 'already patched'
    else:
        # say exactly which byte is wrong, because "the image moved" and "the free run is in use"
        # are different problems with different fixes
        bad = [(i, a, b) for i, (a, b) in enumerate(zip(have, OLD_ADV_PLUS_PAD)) if a != b]
        where = ', '.join(f'+{i:#04x} {a:02x}!={b:02x}' for i, a, b in bad[:4])
        raise SystemExit(f'$C960 is neither the stock body (+free tail) nor this patch: {where} — '
                         f'the free run at $C96F is in use; re-derive (plan §3)')
    print(f'  $C960..${LOAD + ADVSTRIDE + len(NEW_ADV) - 1:04X}: {tail}')

    w = Writer(raw, check)
    print('\nS   pump advance stride ($C960 -> $7598): a full-width digit is ONE cell')
    print(f'    before: {OLD_ADV.hex(" ")}  (+{len(NEW_ADV) - len(OLD_ADV)} zero bytes)')
    print(f'    after : {NEW_ADV.hex(" ")}')
    w.put(t_off, NEW_ADV, '$C960 advstride: 1-byte splice stride, 2 for $82 $4F..$58',
          accept=(OLD_ADV_PLUS_PAD, NEW_ADV))

    if check:
        print(f'\ncheck only: {w.n_would} write(s) would be made; nothing written')
        return 0
    if len(w.raw) != len(raw):
        raise SystemExit('length changed — refusing to write')
    out_ud = deframe(bytes(w.raw))
    if out_ud[t_off:t_off + len(NEW_ADV)] != NEW_ADV:
        raise SystemExit('post-write verification failed at $C960')
    path.write_bytes(bytes(w.raw))
    print(f'\n-> {path.name}  {w.n_written} write(s) of {len(NEW_ADV)} B  sha1 '
          f'{hashlib.sha1(bytes(w.raw)).hexdigest()[:8]}  ({len(w.raw)} B; edcre still has to run)')
    return 0


# ---------------------------------------------------------------------------------------------------
# offline assertions — pure reads on a Geargrafx .ggs (block map: build/tr/state_format.md)
WRAM, CARD = 0x15, 0x1801D
CARD_SIZE = 0x30000
SLOTS = (0x153E, 0x154E, 0x155E, 0x156E, 0x157E)     # $353E, $354E, $355E, $356E, $357E


def check_state(state_path):
    blob = pathlib.Path(state_path).read_bytes()
    wram = blob[WRAM:WRAM + 0x8000]
    card = blob[CARD:CARD + CARD_SIZE]
    mpr = blob[0x0D:0x15]

    print(f'state   {pathlib.Path(state_path).name}')
    print(f'  MPR[0..7] = {mpr.hex(" ")}   (MPR6 = ${mpr[6]:02X} -> $C000; the installer is bank $68)')
    body = card[ADVSTRIDE:ADVSTRIDE + len(NEW_ADV)]
    ok = True
    if body == NEW_ADV:
        print(f'  PASS  bank-$68 $C960 holds the digit stride ({len(NEW_ADV)} B)')
    elif body == OLD_ADV_PLUS_PAD:
        print('  FAIL  bank-$68 $C960 is the STOCK body: this state was not captured on a patched disc'
              ' (or the installer never ran)')
        ok = False
    else:
        print(f'  FAIL  bank-$68 $C960 is neither: {body.hex(" ")}')
        ok = False
    c_off, c_why = glyph_map_off(card)
    if c_off >= 0:
        print(f'  PASS  glyph fetch at bank-$68 ${0xC000 + c_off:04X} maps $82 $4F..$58 -> $30..$39 '
              f'(the digit is ASCII)')
    else:
        print(f'  FAIL  glyph fetch not locatable in the card block: {c_why}')
        ok = False

    for s in SLOTS:
        raw = wram[s:s + 12]
        txt = ' '.join(f'{b:02X}' for b in raw[:6])
        print(f'  slot ${s | 0x2000:04X} (WRAM ${s:04X}) = {txt}')
    print('  note  the slot still holds SJIS full-width digits BY DESIGN: this fix is draw-side, so'
          ' WRAM $155E is NOT ASCII after it. Assert the drawn cell or this routine, not the slot.')
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('disc', nargs='?', help='MODEL1/2352 Track 02 image (e.g. build/t2_en_disc.bin)')
    ap.add_argument('--check', action='store_true', help='report only, write nothing')
    ap.add_argument('--state', help='assert on a .ggs (read-only)')
    ap.add_argument('--selftest', action='store_true', help='run the 36 bytes over the case table')
    a = ap.parse_args()

    rc = 0
    if a.selftest:
        rc |= 0 if selftest() else 1
    if a.state:
        rc |= check_state(a.state)
    if a.disc:
        rc |= patch_image(pathlib.Path(a.disc), a.check)
    elif not (a.state or a.selftest):
        ap.error('nothing to do: give a disc image, --state or --selftest')
    return rc


if __name__ == '__main__':
    sys.exit(main())
