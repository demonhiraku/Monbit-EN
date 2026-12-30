"""Gate: the NAME-FADE-1 call site at bank $80 $5C9C must hold our hook.

WHY (s51, `build/tr/fade_hook_dropped_s51.md`)
    The name-screen painter is reached early only through the 4 bytes at `$5C9C`, right after the
    stock 30-row BAT copy:

        stock    64 12 64 13        STZ $12 / STZ $13
        ours     EA 20 19 79        NOP / JSR $7919      (boot -> dispatcher index F -> $CD40)

    `romaji_name_patch.py` wrote that pair only when `BANNER_HOOK=1` was exported, and the build
    script never exports it. So a normal rebuild printed `SKIP`, shipped the stock pair, and the
    painter ran only from the late `$A25E` backstop - the name screen stayed kana through the fade
    instead of switching at the first lit frame. Nothing checked these bytes: `verify_outputs`
    39/39 and `gate_sweep` stayed green while the regression shipped.

WHAT THIS GATE CHECKS (all from the disc image, never from a doc)
    1. SITE      the `$5C9C` prelude `a9 80 85 12 a9 00 85 13` occurs exactly once (a moved site is
                 a failure, not a skip);
    2. HOOK      the 4 bytes at site+11 are `ea 20 19 79` - and the failure text names the stock pair
                 so a dropped hook is obvious;
    3. TABLE     bank $68 dispatcher index F (ud `0x31E253C`) is `3f cd` = `$CD40 - 1`;
    4. ROUTINE   bank $68 `$CD40` opens with `64 12 64 13` (the two STZs the routine re-runs), so the
                 index is not pointing at filler.

    Exit 0 = PASS, 1 = any check failed, 2 = image missing.

USAGE
    python build/fade_hook_gate.py                 # build/t2_en_disc.bin
    python build/fade_hook_gate.py --bin X.bin
    python build/fade_hook_gate.py --selftest      # poisons an in-memory copy, writes nothing
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DISC = ROOT / 'build/t2_en_disc.bin'

PRELUDE = bytes.fromhex('a9808512a9008513')   # unique in pristine and in every EN build measured
HOOK = bytes.fromhex('ea201979')              # NOP / JSR $7919 (boot, not the $7915 wrapper)
STOCK = bytes.fromhex('64126413')             # STZ $12 / STZ $13
SITE_CPU = 0x5C9C                             # bank $80, MPR2 ($4000-$5FFF)

BANK68_UD = 0x31E1800                         # card bank $68, CPU $C000
DISP_TABLE = BANK68_UD + (0xCD1E - 0xC000) + 0x0F * 2     # index F of the target table
DISP_WANT = bytes([0x3F, 0xCD])               # $CD40 - 1 (the dispatcher adds 1)
ROUTINE = BANK68_UD + (0xCD40 - 0xC000)


def ud_stream(raw):
    if len(raw) % 2352:
        raise SystemExit(f'not a whole number of 2352-byte sectors: {len(raw)}')
    return b''.join(raw[i + 16:i + 16 + 2048] for i in range(0, len(raw), 2352))


def check(ud, at_site=None):
    """Return a list of failure strings; empty means PASS."""
    bad = []
    hits = []
    i = ud.find(PRELUDE)
    while i >= 0:
        hits.append(i)
        i = ud.find(PRELUDE, i + 1)
    if len(hits) != 1:
        return [f'SITE: the $5C9C prelude occurs {len(hits)} times, want exactly 1 - the site moved']
    # the site is 3 bytes past the prelude: prelude, `jsr $4436` (20 36 44), then the pair
    site = hits[0] + 11
    have = ud[site:site + 4]
    if at_site is not None:                       # selftest hook: override the 4 bytes read
        have = at_site
    if have != HOOK:
        hint = ' (stock STZ $12 / STZ $13 - the hook is MISSING)' if have == STOCK else ''
        bad.append(f'HOOK: bank $80 ${SITE_CPU:04X} holds {have.hex(" ")}, want {HOOK.hex(" ")}{hint}')
    tbl = ud[DISP_TABLE:DISP_TABLE + 2]
    if tbl != DISP_WANT:
        bad.append(f'TABLE: dispatcher index F = {tbl.hex(" ")}, want {DISP_WANT.hex(" ")} '
                   f'(=$CD40-1) - rebuild helpers/dispatch.asm')
    head = ud[ROUTINE:ROUTINE + 4]
    if head != STOCK:
        bad.append(f'ROUTINE: bank $68 $CD40 opens {head.hex(" ")}, want {STOCK.hex(" ")} '
                   f'(the two STZs) - the index points at something else')
    return bad


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--bin', default=str(DISC))
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    p = pathlib.Path(a.bin)
    if not p.exists():
        print(f'STOP: {p} missing')
        return 2
    ud = ud_stream(p.read_bytes())

    if a.selftest:
        # Build the "clean" image from this one: put the hook in, whatever the disc currently holds,
        # so the selftest never depends on the state of the build.
        clean = bytearray(ud)
        hits = []
        i = clean.find(PRELUDE)
        while i >= 0:
            hits.append(i)
            i = clean.find(PRELUDE, i + 1)
        if len(hits) != 1:
            print(f'SELFTEST FAIL: prelude occurs {len(hits)} times in {p.name}')
            return 1
        site = hits[0] + 11
        clean[site:site + 4] = HOOK
        ok = True
        failures = check(bytes(clean))
        print(f'selftest: hook installed -> {failures or "PASS"}')
        ok &= not failures
        poisoned = check(bytes(clean), at_site=STOCK)   # the exact regression that shipped in s51
        print(f'selftest: hook back to stock -> {poisoned or "MISSED (gate bug)"}')
        ok &= bool(poisoned) and 'MISSING' in poisoned[0]
        moved = check(bytes(clean).replace(PRELUDE, b'\x00' * len(PRELUDE)))
        print(f'selftest: prelude destroyed -> {moved or "MISSED (gate bug)"}')
        ok &= bool(moved) and moved[0].startswith('SITE')
        if not ok:
            print('SELFTEST FAIL')
            return 1
        print('SELFTEST PASS: fails on the s51 regression and on a moved site')
        return 0

    bad = check(ud)
    for b in bad:
        print('  FAIL ' + b)
    print(('PASS' if not bad else 'FAIL') + f': $5C9C holds {HOOK.hex(" ")}, dispatcher F -> $CD40, '
          f'routine resident')
    return 0 if not bad else 1


if __name__ == '__main__':
    sys.exit(main())
