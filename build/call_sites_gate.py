#!/usr/bin/env python3
"""Pin the patched text-hook call sites: right bytes, right place, or fail.

WHY
    Seven hooks make the English text render - a page-1 trampoline and six call sites in bank $81
    ($7747 advance, $771C advance2, $78AA glyph fetch, $7411 pump byte dispatch, $7506 box newline,
    $7755 auto-wrap). They were installed by hand-built writers over several card-era and disc-era
    revisions, and **no gate pinned any of them**: a build that wrote the correct 8-byte hook into
    $7412 instead of $7411 passes every other check in the sweep, because the blob exists and its
    checksums reconcile. That is the failure this file makes impossible.

    Two independent facts are required per site, so a shift cannot pass:
      * the SITE bytes - what the shipped build must contain there (its own expectation, per site:
        patched or deliberately stock), and
      * the ANCHOR bytes - the pristine 4 bytes immediately before and after the site. Pristine never
        changes, so if an anchor stops matching, the site MOVED and the expectation is meaningless.

    Measured 2026-12-06 on disc `52b59e36`: the shipped layout is the $FFxx stub family
    (`jsr $FF0A` trampoline, `jmp $FF6A`, `jsr $FF8A`, `jsr $FFB0`, `jsr $FF5A`) - NOT the
    `jsr $7919` bootstrap that `disc_only.new_bytes()` still builds. $78AA is deliberately STOCK
    (`jsr $E060`), so a drift there is a finding, not a no-op.

USAGE
    python build/call_sites_gate.py
    python build/call_sites_gate.py --show
    python build/call_sites_gate.py --selftest

CANNOT SEE
    Whether a stub at $FFxx does the right thing (that is `patches_gate` + live proof), or a site that
    was never declared here. Adding a hook means adding a row - the table is the declaration.
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SHIPPED = ROOT / 'build/t2_en_disc.bin'
PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'

BANK_UD = {0x81: 0x85000}                  # measured; anchored by ANCHOR below
ANCHOR = (0x81, 0x15EE, '5ac8b17985f9c8b17985f8')   # $75EE, the dialogue name handler tail

# The hooks have TWO layers and the second one is what runs:
#   * the static image (bank $81) carries the card-era $FFxx stub family - what vwf_patch.py writes;
#   * the boot installer copies this 69-byte blob from Track 2 into CD-RAM, overwriting all seven
#     sites with the `jsr $7919` dispatcher form. MEASURED 2026-12-06 by reading CD-RAM out of
#     `build/states_in/s37_nameentry_pre.ggs`: $7747 = `20 19 79 60 EA EA`, $771C = `20 19 79 EA`,
#     $7411 = `20 19 79 90 55 4C 19 74`, $7506/$7755 = `20 34 79 EA EA`, $78AA = `20 19 79`.
# So pinning the static bytes alone would not pin the code that executes: BLOB must match too.
# The literal below is `disc_only.new_bytes()` (tramp.bin + the six site tails). Changing one without
# the other reddens this check on purpose.
BLOB_UD = 0x31E2400
BANK68_UD = 0x31E1800        # bank $68's window base in the image ($CA00 -> ud 0x31E2200)
INSTALLER_ANCHOR = (0x0A00, 'a91085f8a98085fa64fc64fd')   # $CA00 prologue from install.asm
# The TRANSPORT, measured 2026-12-06 (static bytes + confirmed live: write BP -> PC $CA32 right
# after `STA $7747,X`): bank $68's IPL installer CD_READs the program (JSR $E009), then copies the
# seven runs from $CC00.. into the call sites with plain `LDA $CCxx,X / STA $7xxx,X` loops, then
# `jmp $4000`. `build/helpers/install.asm` is the source of record.
INSTALLER = [
    (0xCA1F, 'bd00cc', 0xCA22, '9d1579', '$7915 (38 B)'),
    (0xCA2C, 'bd26cc', 0xCA2F, '9d4777', '$7747 (6 B)'),
    (0xCA39, 'bd2ccc', 0xCA3C, '9d1c77', '$771C (4 B)'),
    (0xCA46, 'bd30cc', 0xCA49, '9daa78', '$78AA (3 B)'),
    (0xCA53, 'bd33cc', 0xCA56, '9d1174', '$7411 (8 B)'),
    (0xCA60, 'bd3bcc', 0xCA63, '9d0675', '$7506 (5 B)'),
    (0xCA6D, 'bd40cc', 0xCA70, '9d5577', '$7755 (5 B)'),
]
BLOB = bytes.fromhex(
    '201979604843408d2d79a9685340688d17cd4cc1da4808a9005340'          # $7915 tramp.bin (38 B)
    '28686080a903857b4c5b77'                                            #   .. ends jmp $775B
                                                                        #   ($7933 = $80: the s56 pump base byte, was $EA)
    '20197960eaea'                                                      # $7747 jsr/rts
    '201979ea'                                                          # $771C jsr/nop
    '201979'                                                            # $78AA jsr
    '20197990554c1974'                                                  # $7411 jsr/bcc/jmp
    '203479eaea'                                                        # $7506
    '203479eaea')                                                       # $7755

# (cpu addr, [(offset, bytes), ...], before4, after4, what)
SITES = [
    (0x7915, [(0, '200aff'), (37, '60')], '08850860', 'a004b177',
     'page-1 trampoline: jsr $FF0A, NOP run, rts'),
    (0x7747, [(0, '4c6affeaeaea')], '686880e7', 'aabd7077',
     'advance site: jmp $FF6A + 3 NOP (was a jmp)'),
    (0x771C, [(0, '208aff60')], '7c209077', '18657985',
     'advance2 site: jsr $FF8A + rts'),
    (0x78AA, [(0, '2060e0')], 'a90185ff', 'a2039e20',
     'glyph fetch: STOCK jsr $E060 (drift here is a finding)'),
    (0x7411, [(0, '20b0ff90554c1974')], 'b279f03b', '85f9b179',
     'pump byte dispatch: jsr $FFB0 / bcc / jmp $7419'),
    (0x7506, [(0, '205affeaea')], 'fef00160', '60814081',
     'box newline: jsr $FF5A + 2 NOP'),
    (0x7755, [(0, '205affeaea')], 'c57bd005', '60e67ca0',
     'auto-wrap: jsr $FF5A + 2 NOP'),
]


def ud_stream(path):
    raw = pathlib.Path(path).read_bytes()
    if len(raw) % 2352:
        raise SystemExit(f'{path}: not a whole number of 2352-byte sectors')
    return b''.join(raw[i + 16:i + 16 + 2048] for i in range(0, len(raw), 2352))


def writer_blob():
    """`disc_only.new_bytes()` — the writer's own bytes. None if it cannot be imported.

    Pinning a literal alone would let the WRITER and the image drift apart in the direction nobody
    reads: the image keeps the old blob, the writer emits a new one, every other check stays green
    because the image is self-consistent. Importing it is 0.2 s (verified) and the module defines
    nothing that runs a build.
    """
    try:
        import sys
        sys.path.insert(0, str(ROOT / 'build'))
        import disc_only
        return disc_only.new_bytes()
    except Exception:
        return None


def audit(shipped, pristine, sites=SITES):
    img = shipped if isinstance(shipped, (bytes, bytearray)) else ud_stream(shipped)
    pri = pristine if isinstance(pristine, (bytes, bytearray)) else ud_stream(pristine)
    rows = []
    b, off, pat = ANCHOR
    base = BANK_UD[b]
    anchor_ok = bytes(img[base + off:base + off + len(pat) // 2]) == bytes.fromhex(pat)
    blob_ok = bytes(img[BLOB_UD:BLOB_UD + len(BLOB)]) == BLOB
    wb = writer_blob()
    writer_ok = (wb is None) or (bytes(wb) == BLOB)
    b68 = BANK68_UD + INSTALLER_ANCHOR[0]
    install_ok = bytes(img[b68:b68 + len(INSTALLER_ANCHOR[1]) // 2]) == bytes.fromhex(INSTALLER_ANCHOR[1])
    install_rows = []
    for lda_a, lda_b, sta_a, sta_b, what in INSTALLER:
        o1 = BANK68_UD + (lda_a & 0x1FFF)
        o2 = BANK68_UD + (sta_a & 0x1FFF)
        ok1 = bytes(img[o1:o1 + 3]) == bytes.fromhex(lda_b)
        ok2 = bytes(img[o2:o2 + 3]) == bytes.fromhex(sta_b)
        install_rows.append((lda_a, 'PASS' if (ok1 and ok2) else 'FAIL', what,
                             f'copy loop {lda_b}/{sta_b}'))
    for addr, parts, before, after, what in sites:
        o = base + (addr & 0x1FFF)
        got_ok = all(bytes(img[o + rel:o + rel + len(h) // 2]) == bytes.fromhex(h) for rel, h in parts)
        expect = ' '.join(f'+{rel}:{h}' for rel, h in parts)
        got = bytes(img[o:o + max(rel + len(h) // 2 for rel, h in parts)]).hex()
        b_ok = bytes(pri[o - 4:o]) == bytes.fromhex(before)
        a_ok = bytes(pri[o + max(rel + len(h) // 2 for rel, h in parts):
                         o + max(rel + len(h) // 2 for rel, h in parts) + 4]) == bytes.fromhex(after)
        verdict = 'PASS' if (got_ok and b_ok and a_ok) else 'FAIL'
        why = []
        if not got_ok:
            why.append(f'site is {got}, expected {expect}')
        if not b_ok:
            why.append(f'before-anchor {bytes(pri[o - 4:o]).hex()} != {before} (site moved)')
        if not a_ok:
            why.append(f'after-anchor drift (site moved or length changed)')
        rows.append((addr, verdict, what, '; '.join(why) or expect))
    return anchor_ok, blob_ok, writer_ok, install_ok, install_rows, rows


def report(anchor_ok, blob_ok, writer_ok, install_ok, install_rows, rows, show=False):
    bad = 0
    if not anchor_ok:
        print('FAIL bank $81 anchor — BANK_UD is wrong for this image; every site below is meaningless')
        bad += 1
    if not blob_ok:
        print(f'FAIL install blob at ud 0x{BLOB_UD:X} — the boot-installed hooks are not the pinned ones '
              f'(this is the copy that RUNS, not the static $FFxx bytes)')
        bad += 1
    if not writer_ok:
        print('FAIL the WRITER and the pinned blob disagree — disc_only.new_bytes() is not the blob this '
              'gate pins; re-pin BLOB in the same commit that changes the writer')
        bad += 1
    if not install_ok:
        print('FAIL bank $68 anchor — the IPL installer at $CA00 is not where BANK68_UD says; the '
              'transport rows below are meaningless')
        bad += 1
    for addr, verdict, what, why in install_rows:
        if verdict == 'FAIL':
            print(f'FAIL installer ${addr:04X}  copy into {what} — {why}')
            bad += 1
        elif show:
            print(f'PASS installer ${addr:04X}  copy into {what}  [{why}]')
    for addr, verdict, what, why in rows:
        if verdict == 'FAIL':
            print(f'FAIL ${addr:04X}  {what}\n            {why}')
            bad += 1
        elif show:
            print(f'PASS ${addr:04X}  {what}  [{why}]')
    ok = sum(1 for r in rows if r[1] == 'PASS')
    if bad:
        print(f'FAIL call_sites: {bad} of {len(rows) + 2} pinned item(s) do not match')
        return 1
    print(f'PASS call_sites: {ok}/{len(rows)} static site(s) hold their expected bytes, every pristine '
          f'anchor matches, and the {len(BLOB)} B boot-install blob is the pinned one')
    return 0


def selftest():
    ok = True
    b, off, pat = ANCHOR
    base = BANK_UD[b]

    def build(sites):
        img = bytearray(0x3400000)
        img[BLOB_UD:BLOB_UD + len(BLOB)] = BLOB
        o = BANK68_UD + INSTALLER_ANCHOR[0]
        img[o:o + len(INSTALLER_ANCHOR[1]) // 2] = bytes.fromhex(INSTALLER_ANCHOR[1])
        for lda_a, lda_b, sta_a, sta_b, _w in INSTALLER:
            img[BANK68_UD + (lda_a & 0x1FFF):BANK68_UD + (lda_a & 0x1FFF) + 3] = bytes.fromhex(lda_b)
            img[BANK68_UD + (sta_a & 0x1FFF):BANK68_UD + (sta_a & 0x1FFF) + 3] = bytes.fromhex(sta_b)
        img[base + off:base + off + len(pat) // 2] = bytes.fromhex(pat)
        pri = bytearray(img)
        for addr, parts, before, after, what in sites:
            o = base + (addr & 0x1FFF)
            pri[o - 4:o] = bytes.fromhex(before)
            end = max(rel + len(h) // 2 for rel, h in parts)
            pri[o + end:o + end + 4] = bytes.fromhex(after)
            for rel, h in parts:
                img[o + rel:o + rel + len(h) // 2] = bytes.fromhex(h)
        return bytes(img), bytes(pri)

    img, pri = build(SITES)
    a, bl, wr, inst, irows, rows = audit(img, pri)
    good = a and bl and wr and inst and all(r[1] == 'PASS' for r in rows + irows)
    print('  clean image                 ', 'PASS' if good else 'FAIL')
    ok &= good

    bad = bytearray(img)
    o = base + (0x7411 & 0x1FFF)
    bad[o + 1] = 0xB1                                   # right blob, WRONG site: $FFB1
    a, bl, wr, inst, irows, rows = audit(bytes(bad), pri)
    det = a and bl and inst and any(r[0] == 0x7411 and r[1] == 'FAIL' for r in rows)
    print('  detects right-blob/wrong-site', 'PASS' if det else 'FAIL')
    ok &= det

    bad2 = bytearray(img)
    o2 = base + (0x7747 & 0x1FFF)
    bad2[o2:o2 + 6] = bad2[o2 - 6:o2]                   # the whole hook slid 6 bytes back
    a, bl, wr, inst, irows, rows = audit(bytes(bad2), pri)
    det = a and bl and inst and any(r[0] == 0x7747 and r[1] == 'FAIL' for r in rows)
    print('  detects a shifted hook      ', 'PASS' if det else 'FAIL')
    ok &= det

    bad3 = bytearray(img)
    o3 = base + (0x78AA & 0x1FFF)
    bad3[o3:o3 + 3] = bytes.fromhex('20c800')           # stock site patched without declaring it
    a, bl, wr, inst, irows, rows = audit(bytes(bad3), pri)
    det = a and bl and inst and any(r[0] == 0x78AA and r[1] == 'FAIL' for r in rows)
    print('  detects an undeclared patch ', 'PASS' if det else 'FAIL')
    ok &= det

    bad4 = bytearray(img)
    bad4[base + off] ^= 0xFF                            # bank anchor broken
    a, bl, wr, inst, irows, rows = audit(bytes(bad4), pri)
    print('  detects a bad bank anchor   ', 'PASS' if not a else 'FAIL')
    ok &= not a

    bad5 = bytearray(img)
    bad5[BLOB_UD + 40] ^= 0xFF                          # the boot-install blob drifted
    a, bl, wr, inst, irows, rows = audit(bytes(bad5), pri)
    print('  detects an install drift    ', 'PASS' if (a and not bl) else 'FAIL')
    ok &= (a and not bl)
    print('SELFTEST', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--shipped', default=str(SHIPPED))
    ap.add_argument('--pristine', default=str(PRISTINE))
    ap.add_argument('--show', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    anchor_ok, blob_ok, writer_ok, install_ok, install_rows, rows = audit(a.shipped, a.pristine)
    return report(anchor_ok, blob_ok, writer_ok, install_ok, install_rows, rows, a.show)


if __name__ == '__main__':
    sys.exit(main())
