"""Shipped-patch gate — the built IMAGE carries T2 (digit stride) and R1 (item columns), and the
STOCK shapes are gone.

Why: `build/t2_fix.py` and `build/r1_fix.py` are the only two writers in `disc_only_assemble.sh` whose
fix is INVISIBLE to every text gate — T2 is 36 bytes of bank-$68 code and R1 is a 10-byte data table
repeated 77 times, and neither changes a message body, a slot, or a record. The build could skip both
(a stage reordered, an `|| true`, a writer that ran on the wrong image) and every existing gate would
stay green; the screen would just draw `1P` again and the item menu would paint one name over another.
`t1_gate.py` is the model: it asserts on the assembled blob AND (with `--disc`) on the built image,
because "the source looked right" and "the disc carries it" are different claims.

Checks, all on the de-framed user data of the image (`romaji_name_patch.deframe` — 2352-byte sectors,
so a file offset drifts; never arithmetic on file positions):

  T2  the installer bank ($68) is located by two independent anchors (`$C710` decoder, `$C950` name
      stride) that must agree on one base; then
        1. the dispatcher at `$CD00` is the stock prologue and its index-6 entry still reads `5f c9`
           (`$C960-1`, RTS adds 1) — the pump's advance must still be routed to the site;
        2. `$C83A` still holds the glyph-fetch record that maps `$82 $4F..$58` -> `$30..$39`; without
           it a 2-byte advance would draw the digit BLANK, so the stride fix is only valid with it;
        3. `$DE00` holds the 96-code DTE table (pins the far end of the same 8 KB block);
        4. the 36 bytes at `$C960` are the digit stride — its digit test (`lda $f9 / cmp #$82 /
           lda $f8 / cmp #$4f / cmp #$59`), both `jmp $7598` exits and the non-splice `lda $352e`
           path are asserted separately so a wrong byte names itself;
        5. the 15-byte STOCK body does not occur anywhere in the maintainer data.

  R1  the position table is anchored on its own data, exactly as `r1_fix.py` finds it: the 13-byte
      `$9000` prologue (77 copies, one per scene bank), the 11-byte window record at `$90AF` that is
      identical in all 77, and the 10-byte table at `+0xA5`; then
        6. every prologue is a site, every site's table is the PIXEL-UNIT table
           `(96,0) (8,1) (96,1) (8,2) (96,2)` — cells 1 and 12 of the EN renderer, which reads X as
           pixels (`$78E5 lsr x3`), not the JP's `(3*X)>>1` cells;
        7. every site's record guard still matches (a table written next to a different window record
           is a table written into the wrong bank);
        8. the JP-unit table does not occur anywhere in the maintainer data, and no table of either kind
           exists outside an anchored site.

  `--poison` self-proof: mutate a scratch COPY of the image (six mutations: revert the stride, break
  its digit range, revert one R1 copy, corrupt the record guard, repoint the dispatcher, break the
  glyph map) and require the gate to fail on each, for the stated reason. A gate that cannot fail is
  not a gate, and this is the repo's convention (`state_gate --poison`, `t1_gate`'s poisoned operand).
  The copy defaults to `build/_prov/gate_scratch.bin` (`--scratch`); `build/t2_en_disc.bin` is a
  shipping artifact and this tool only ever READS it — the source path is refused as a scratch target.

Importable: `check_image(path=None)` -> (ok, detail) is what `build/selftest_build_tools.py` calls
(same (ok, detail) convention as every other check there; it is a pure read).

Usage
  python build/patches_gate.py                       # build/t2_en_disc.bin
  python build/patches_gate.py --disc build/t2_en_disc.bin
  python build/patches_gate.py --poison              # prove each check can fail (scratch copy)

Exit 0 = the image carries both fixes and neither stock shape. Exit 1 = FAIL, with the byte offsets.
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_DISC = ROOT / "build" / "t2_en_disc.bin"

# --- installer-bank layout (bank $68 is copied to $C000-$DFFF at boot; ud offset = base + cpu - $C000)
DEC = 0x710              # `cmp #$80 / bcc` — the DTE decoder
NAMESTRIDE = 0x950       # the retired name-marker stride helper (independent second anchor)
GLYPH = 0x83A            # LEGACY address of the glyph map; it MOVED to blob+0x856 when the
                         # $81A5 marker branch was added - locate it via ANCHOR_GLYPH, never use this
ADV = 0x960              # advstride — the T2 site
DISPATCH = 0xD00         # `tsx / lda $2101,x` — the PCL&$0F dispatcher
TGT_IDX6 = 0xD1E + 12    # tgtTbl entry for index 6, each entry stored as target-1
DTE = 0x1E00             # the 96-code DTE table at $DE00

# Anchors: none of these bytes is written by either patch (t2_fix.py refuses if any moved).
ANCHOR_DEC = bytes.fromhex('c9809025c9a0902a38e9a00aaa')        # $C710
ANCHOR_NAMESTRIDE = bytes.fromhex('da5aee2d35a9018d2e357afa60')  # $C950
ANCHOR_DISPATCH = bytes.fromhex('babd0121')                       # $CD00
ANCHOR_GLYPH = bytes.fromhex('c94f902cc959b00838e94f1869308023')  # $C83A
ANCHOR_DTE = bytes.fromhex('6520742074686f757320696e')            # $DE00

STOCK_ADV = bytes.fromhex('ad2d35f004a9018003ad2e354c9875')      # 15 B, as shipped
# 38 B digit stride (build/tr/t2_fix_plan.md §4). Pinned as a literal on purpose: this gate must not
# agree with the patcher because it imports the patcher's constant, but because the bytes are right.
# v3 (session 27): the digit test reads the SOURCE pair at ($79),($79),1 — $F9/$F8 hold the decoder's
# output plus the next stream byte, so the v2 test could never match (measured live; printed `2Q`).
# s59 LV3-CRASH-1: an 11-byte PREFIX now leads the body - index 6 is shared with the string pump's hook
# (bank $84 $CFE4 -> jsr $7919), and a caller whose PCH is $CF is sent to the name copier at $DF40
# (`tsx / lda $2104,x / cmp #$cf / bne +3 / jmp $df40`). The body after it is unchanged.
ADV_PREFIX = bytes.fromhex('babd0421c9cfd0034c40df')
P = len(ADV_PREFIX)
EXPECT_ADV = ADV_PREFIX + bytes.fromhex('b279c982d010a001b179c94f9008c959b004a9028007ad2d35f005a9014c9875'
                                        'ad2e354c9875')
# The two instruction fragments that carry the whole meaning: the digit test and the exits.
ADV_DIGIT_TEST = bytes.fromhex('b279c982d010a001b179c94f9008c959b004')
ADV_DIGIT_HIT = bytes.fromhex('a9028007ad2d35')    # lda #2 / bra +7 / splice: lda $352d
ADV_EXITS = (P + 29, P + 35)                       # `4c 98 75` -> jmp $7598, both paths
ADV_NONSPLICE = bytes.fromhex('ad2e35')            # msg: lda $352e (stock stride)

# --- R1: $9000 prologue (+0xA5 table, +0xAF window record) ---------------------------------------
PROLOGUE = bytes.fromhex('9c5e389c8e35204d90a9afa290')           # 13 B, 77 copies
RECORD = bytes.fromhex('406609151606081418080e')                 # $90AF, 11 B, identical in all 77
TABLE_OFF = 0xA5
RECORD_OFF = 0xAF
OLD_TABLE = bytes.fromhex('08000101080101020802')   # (8,0) (1,1) (8,1) (1,2) (8,2) — JP cells
NEW_TABLE = bytes.fromhex('60000801600108026002')   # (96,0) (8,1) (96,1) (8,2) (96,2) — px; slot 0 is JP cell 12
EXPECT_COPIES = 77                                  # one per scene bank (both images: 77)
SECTOR, DATA, HEADER = 2352, 2048, 16


def deframe(raw):
    """User data only, through the repo's de-framer so an offset here means what it means in
    `t2_fix.py`/`r1_fix.py`/`t1_gate.py` (2352/16/2048 geometry; a file offset would drift)."""
    sys.path.insert(0, str(ROOT / "build"))
    import romaji_name_patch as R
    return R.deframe(raw)


def find_all(stream, pat):
    hits, i = [], stream.find(pat)
    while i >= 0:
        hits.append(i)
        i = stream.find(pat, i + 1)
    return hits


def audit(ud):
    """Return (problems, facts). `problems` is the verdict; `facts` is what passed, for the log."""
    problems, facts = [], []

    # ---------------- T2 ---------------------------------------------------------------------------
    hits_dec = find_all(ud, ANCHOR_DEC)
    if len(hits_dec) != 1:
        problems.append(f'T2: the $C710 decoder anchor has {len(hits_dec)} hit(s), expected 1 '
                        f'({[hex(h) for h in hits_dec[:3]]}) — the installer bank moved')
        base = None
    else:
        base = hits_dec[0] - DEC
    if base is not None:
        hits_ns = find_all(ud, ANCHOR_NAMESTRIDE)
        if len(hits_ns) != 1:
            problems.append(f'T2: the $C950 name-stride anchor has {len(hits_ns)} hit(s), expected 1')
        elif hits_ns[0] - NAMESTRIDE != base:
            problems.append(f'T2: the two anchors disagree on the blob base ({base:#x} vs '
                            f'{hits_ns[0] - NAMESTRIDE:#x})')
        if ud[base + DISPATCH:base + DISPATCH + len(ANCHOR_DISPATCH)] != ANCHOR_DISPATCH:
            problems.append(f'T2: $CD00 is not the dispatcher prologue '
                            f'({ud[base + DISPATCH:base + DISPATCH + 4].hex(" ")})')
        else:
            ent = ud[base + TGT_IDX6:base + TGT_IDX6 + 2]
            tgt = (ent[0] | ent[1] << 8) + 1 if len(ent) == 2 else None
            if tgt != 0xC000 + ADV:
                problems.append(f'T2: dispatcher index 6 points at '
                                f'{"$%04X" % tgt if tgt else "?"}, not $C960 — the pump advance no '
                                f'longer routes to the site')
            else:
                facts.append(f'T2  dispatcher $CD00 index 6 -> $C960 (entry ud '
                             f'{base + TGT_IDX6:#x} = {ent.hex(" ")})')
        if ud[base + DTE:base + DTE + len(ANCHOR_DTE)] != ANCHOR_DTE:
            problems.append(f'T2: the $DE00 DTE table is not at blob+0x1E00 '
                            f'({ud[base + DTE:base + DTE + 12].hex(" ")}) — the 8 KB block is not '
                            f'where this gate thinks it is')
        hits_glyph = find_all(ud, ANCHOR_GLYPH)
        # The address is LOCATED, not assumed: `disc_glyph.asm` gained the $81A5 next-page-marker
        # branch on 2026-12-06, which moved every record after it +28 B (the map used to sit at
        # Requiring the old offset turned a correct new blob into a failure; requiring "exactly one
        # hit, inside the GLYPH SLOT" is the same strength without the stale constant. The slot is
        # $C800-$C94F: its neighbour is the dialogue name stride at $C950 (336 B). The old bound was
        # blob+0x1500 ($CFFF), which would have accepted a hit inside the stride or the installer at
        # $CA00 as "the glyph blob" — the same loose-window bug as the assembler's (fixed s46c).
        if len(hits_glyph) != 1:
            problems.append(f'T2: the glyph map has {len(hits_glyph)} hit(s), expected 1')
        elif not (base + 0x800 <= hits_glyph[0] < base + 0x950):
            problems.append(f'T2: the glyph map is at ud {hits_glyph[0]:#x}, outside the glyph slot '
                            f'(blob+0x800..blob+0x94F; its neighbour is the stride at $C950)')
        else:
            facts.append(f'T2  glyph map intact at ud {hits_glyph[0]:#x} '
                         f'(bank-$68 ${0xC000 + hits_glyph[0] - base:04X}, '
                         f'{ANCHOR_GLYPH.hex(" ")}): $82 $4F..$58 -> $30..$39')

        site = base + ADV
        body = ud[site:site + len(EXPECT_ADV)]
        if body == EXPECT_ADV:
            facts.append(f'T2  digit stride at ud {site:#x} ($C960): {len(EXPECT_ADV)} B, '
                         f'a full-width digit advances ONE cell')
        elif body == STOCK_ADV + bytes(len(EXPECT_ADV) - len(STOCK_ADV)):
            problems.append(f'T2: $C960 (ud {site:#x}) is the STOCK body + zeros — the disc does not '
                            f'carry the digit stride (build/t2_fix.py never ran, or ran on another '
                            f'image)')
        else:
            problems.append(f'T2: $C960 (ud {site:#x}) is neither stock nor this patch: '
                            f'{body.hex(" ")}')
            if body[:P] != ADV_PREFIX:
                problems.append('T2: the $CFxx -> namecopy prefix is missing at $C960 (s59 LV3-CRASH-1: '
                                'the pump hook would run the digit stride instead of the name copier)')
            if body[P:P + len(ADV_DIGIT_TEST)] != ADV_DIGIT_TEST:
                problems.append('T2: the digit range test ($82 $4F..$58) is missing at $C960 '
                                '(it runs first since 2026-12-05)')
            for rel in ADV_EXITS:
                if body[rel:rel + 3] != bytes.fromhex('4c9875'):
                    problems.append(f'T2: no jmp $7598 exit at $C960+{rel}')
            if body[P + 30:P + 33] != ADV_NONSPLICE:
                problems.append(f'T2: the non-splice path (lda $352e) is missing at $C960+{P + 30}')
        hits_new = find_all(ud, EXPECT_ADV)
        if len(hits_new) != 1:
            problems.append(f'T2: the 36-byte stride body occurs {len(hits_new)} time(s) in the maintainer '
                            f'data, expected exactly 1 ({[hex(h) for h in hits_new[:3]]})')
        elif hits_new[0] != site:
            problems.append(f'T2: the stride body sits at ud {hits_new[0]:#x}, not at $C960 '
                            f'(ud {site:#x})')
        n_stock = len(find_all(ud, STOCK_ADV))
        if n_stock:
            problems.append(f'T2: the STOCK advstride body still occurs {n_stock} time(s) in the maintainer '
                            f'data — a stock shape shipped')
        else:
            facts.append('T2  stock advstride body (15 B) absent from the whole user-data stream')

    # ---------------- R1 ---------------------------------------------------------------------------
    pro = find_all(ud, PROLOGUE)
    if not pro:
        problems.append('R1: no $9000 prologue in the user-data stream — the item-menu window this '
                        'table belongs to is not in the image')
        return problems, facts
    if len(pro) != EXPECT_COPIES:
        problems.append(f'R1: {len(pro)} $9000 prologue(s) found, expected {EXPECT_COPIES} — the '
                        f'scene-bank count changed; re-derive EXPECT_COPIES before trusting the '
                        f'copy count')
    n_old = n_new = 0
    sites = set()
    for i in pro:
        if i % DATA:
            problems.append(f'R1: prologue at ud {i:#x} is not 2048-B user-data aligned — a table at '
                            f'+0xA5 could straddle two sectors and the patch could land half-written')
            continue
        rec = ud[i + RECORD_OFF:i + RECORD_OFF + len(RECORD)]
        if rec != RECORD:
            problems.append(f'R1: the window record $90AF at ud {i + RECORD_OFF:#x} is {rec.hex()}, '
                            f'expected {RECORD.hex()} — this prologue opens a different window')
            continue
        tbl = ud[i + TABLE_OFF:i + TABLE_OFF + len(OLD_TABLE)]
        sites.add(i + TABLE_OFF)
        if tbl == NEW_TABLE:
            n_new += 1
        elif tbl == OLD_TABLE:
            n_old += 1
            if n_old <= 3:
                problems.append(f'R1: ud {i + TABLE_OFF:#x} still holds the JP-unit table '
                                f'{(8, 0), (1, 1), (8, 1), (1, 2), (8, 2)} — pixels needed')
        else:
            problems.append(f'R1: table $90A5 at ud {i + TABLE_OFF:#x} is neither the JP-unit table '
                            f'nor this patch: {tbl.hex()}')
    if n_new and not n_old and len(pro) == EXPECT_COPIES:
        facts.append(f'R1  table $90A5 = {NEW_TABLE.hex()} in {n_new}/{len(pro)} copies '
                     f'(96,0) (8,1) (96,1) (8,2) (96,2): cells 1 and 12')
        facts.append(f'R1  window record $90AF ({RECORD.hex()}) matches in all {len(pro)} copies')
    if n_old > 3:
        problems.append(f'R1: ... {n_old - 3} more copy(ies) still JP-unit ({n_old}/{len(pro)})')

    # every occurrence of either table anywhere in the stream must be one of the anchored sites
    for pat, label in ((OLD_TABLE, 'JP-unit'), (NEW_TABLE, 'pixel-unit')):
        stray = [h for h in find_all(ud, pat) if h not in sites]
        if stray:
            problems.append(f'R1: the {label} table occurs at {len(stray)} unanchored offset(s), '
                            f'e.g. ud {stray[0]:#x} — a table outside a $9000 site')
    if not find_all(ud, OLD_TABLE):
        facts.append(f'R1  JP-unit table {OLD_TABLE.hex()} absent from the whole user-data stream')

    return problems, facts


def check_image(path=None):
    """(ok, detail) — the import hook for `build/selftest_build_tools.py`. Pure read."""
    p = pathlib.Path(path) if path else DEFAULT_DISC
    if not p.exists():
        return False, f'{p} missing — there is no built image to gate'
    try:
        ud = deframe(p.read_bytes())
    except Exception as ex:                                  # not whole sectors, unreadable, ...
        return False, f'{p.name}: cannot de-frame ({type(ex).__name__}: {ex})'
    problems, facts = audit(ud)
    if problems:
        return False, f'{len(problems)} problem(s): ' + ' | '.join(problems[:2])
    return True, (f'T2 {len(EXPECT_ADV)} B digit stride at $C960 + R1 pixel table in '
                  f'{EXPECT_COPIES}/{EXPECT_COPIES} copies; stock shapes absent')


# ---------------------------------------------------------------------------------------------------
def _write_ud(blob, ud_off, data):
    """Write into a framed (2352-byte) copy at a user-data offset, refusing a boundary straddle."""
    if (ud_off % DATA) + len(data) > DATA:
        raise SystemExit(f'{len(data)} B at ud {ud_off:#x} crosses a user-data boundary')
    fo = (ud_off // DATA) * SECTOR + HEADER + (ud_off % DATA)
    blob[fo:fo + len(data)] = data


def poison(disc, scratch=None):
    """Mutate a scratch copy six ways; each mutation must make the gate FAIL, for its stated reason.

    Proves both directions: the gate reads the image (not a cached constant) and each check has teeth.

    SAFETY: the image under test is a SHIPPING artifact and is only ever READ here. The mutations go
    into a separate copy (`--scratch`, default `build/_prov/gate_scratch.bin`), which is created or
    overwritten in place; the source path is refused as a scratch target so a typo can never write back
    over the disc (2026-12-04: a copy-over during a run cost a rebuild's worth of work once).
    """
    src = pathlib.Path(disc)
    dst = pathlib.Path(scratch) if scratch else ROOT / 'build' / '_prov' / 'gate_scratch.bin'
    if dst.resolve() == src.resolve():
        print(f'FAIL: --scratch {dst} is the image under test — refusing to mutate the shipping disc')
        return 2
    raw = src.read_bytes()
    ud = deframe(raw)
    problems, _ = audit(ud)
    if problems:
        print(f'FAIL: --poison needs a PASSING image to mutate, and {src} already fails:')
        for p in problems[:4]:
            print('  ' + p)
        return 1

    base = find_all(ud, ANCHOR_DEC)[0] - DEC
    pro = find_all(ud, PROLOGUE)
    site = base + ADV

    def mutate_stride(b):                       # revert the routine to stock + zeros
        _write_ud(b, site, STOCK_ADV + bytes(len(EXPECT_ADV) - len(STOCK_ADV)))

    def mutate_digit_range(b):                  # `cmp #$82` -> `cmp #$83`: the guard now misses digits
        _write_ud(b, site + P + 3, bytes([0x83]))   # the `cmp #$82` operand, after the prefix

    def mutate_one_copy(b):                     # one of 77 copies back to the JP-unit table
        _write_ud(b, pro[40] + TABLE_OFF, OLD_TABLE)

    def mutate_record(b):                       # the window record next to a copy: wrong window
        _write_ud(b, pro[7] + RECORD_OFF, bytes.fromhex('996609151606081418080e'))

    def mutate_dispatch(b):                     # index 6 -> $C95F (one byte below the routine)
        _write_ud(b, base + TGT_IDX6, bytes.fromhex('5ec9'))

    def mutate_glyph(b):                        # the map the 2-byte advance depends on
        # LOCATE the anchor - never hardcode the old blob+0x83A. The $81A5 marker branch moved the
        # map to blob+0x856, so writing at base+GLYPH+1 poisoned a byte that is no longer part of the
        # map and the case silently stopped firing (audit 2026-12-06: 5/6 mutations caught).
        i = bytes(b).find(ANCHOR_GLYPH)
        if i < 0:
            raise SystemExit('poison: the glyph-map anchor is not in this image')
        b[i + 1] = 0x50

    cases = [
        ('revert $C960 to the stock body', mutate_stride, 'STOCK body'),
        ('break the digit range test at $C968', mutate_digit_range, 'neither stock nor this patch'),
        ('revert R1 copy #40 to the JP-unit table', mutate_one_copy, 'still holds the JP-unit table'),
        ('corrupt one $90AF window record', mutate_record, 'expected 4066'),
        ('repoint dispatcher index 6 at $C95F', mutate_dispatch, 'not $C960'),
        ('flip a byte inside the located glyph map', mutate_glyph, 'glyph map'),
    ]
    bad = 0
    dst.parent.mkdir(parents=True, exist_ok=True)
    for i, (what, fn, needle) in enumerate(cases, 1):
        blob = bytearray(raw)
        fn(blob)
        dst.write_bytes(bytes(blob))
        ok, detail = check_image(dst)
        caught = (not ok) and needle in detail
        print(f'{"PASS" if caught else "FAIL"}  poison {i}/6 {what:42s} '
              f'{detail if not ok else "NOT DETECTED"}')
        if not caught:
            bad += 1
            if not ok:
                print(f'        (failed, but not for "{needle}")')
    print(f'\npoison: {len(cases) - bad}/{len(cases)} mutation(s) caught — the gate can fail.'
          f'\n  mutated copy: {dst}  (the image under test is only read)')
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description='T2 + R1 shipped-patch gate on the built disc image')
    ap.add_argument('--disc', default=str(DEFAULT_DISC), help='2352-framed image (default: the build)')
    ap.add_argument('--poison', action='store_true', help='mutate a scratch copy; every mutation '
                                                         'must be caught')
    ap.add_argument('--scratch', help='mutable copy used by --poison (default: '
                                      'build/_prov/gate_scratch.bin); the --disc image is never written')
    a = ap.parse_args()

    if a.poison:
        return poison(a.disc, a.scratch)
    p = pathlib.Path(a.disc)
    if not p.exists():
        print(f'FAIL: {p} missing — nothing to gate')
        return 1
    ud = deframe(p.read_bytes())
    problems, facts = audit(ud)
    for f in facts:
        print(f'  {f}')
    if problems:
        print(f'FAIL: {p.name} does not carry both fixes ({len(problems)} problem(s))')
        for prob in problems:
            print('  ' + prob)
        return 1
    print(f'PASS: {p.name} carries T2 ($C960 digit stride, {len(EXPECT_ADV)} B) and '
          f'R1 ($90A5 pixel table, {EXPECT_COPIES}/{EXPECT_COPIES} copies); stock shapes absent')
    return 0


if __name__ == '__main__':
    sys.exit(main())
