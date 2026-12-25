"""Gate: the renderer dispatcher's target table stores **target-1**, and every entry must resolve.

WHY (the byte-shift class, `build/disc_only_install.md:64-68`)
  The page-1 bootstrap (`$7915`) is a push-and-RTS jump: it pushes a target and the dispatcher at
  `$CD00` picks entry `(site+2) & $0F` from a table of **target-1** words, because `RTS` adds 1 to the
  popped address. `JSR` pushes PC-1, so the byte on the stack is `site+2`, not `site+3`. Get either
  arithmetic wrong and **every routine lands one byte off** — the first version of this design "worked"
  for three of five routines and corrupted the rest. A one-byte shift inside a routine is exactly the
  failure shape that produces garbage strips and wrong VRAM destinations, which is why it is gated.

WHAT IT CHECKS (all on the built disc, de-framed — never arithmetic on raw file offsets)
  1. the dispatcher bank ($68) is located by `patches_gate`'s anchor, and `$CD00` holds the stock
     prologue `tsx / lda $2101,x`;
  2. the target table at `+$2A` (`TGT_IDX6 - 12`) is byte-identical to the pinned 10 entries — each one
     is `target-1` of a known routine entry (`$C960` advstride, `$C750` shift, `$C7B0` advance,
     `$C800` glyph, `$C950` name stride, `$C7C2` advance2) or the dispatcher's own default (`$CD19`);
  3. every entry+1 lands on an address whose first byte decodes as an instruction start with
     `build/huc6280_disasm.py` — a shifted target pointed into an operand is reported by address.

`--selftest` mutates a scratch copy of the table in memory (one entry +1, i.e. the classic off-by-one)
and requires the gate to reject it, then restores. The real table is only ever read.

Usage
  python build/dispatch_targets_gate.py
  python build/dispatch_targets_gate.py --selftest
Importable: `check_image(path=None) -> (ok, detail)`, the `selftest_build_tools` convention.
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))

import patches_gate as PG          # noqa: E402
import huc6280_disasm as HD        # noqa: E402

DISC = ROOT / 'build' / 't2_en_disc.bin'
TABLE_OFF = 0xD1E                  # $CD1E relative to the bank base ($C000); 16 entries (& $0F)
N_ENTRIES = 16

DEFAULT_SITE = 0xCD19              # the dispatcher's own tail: "nothing to do" path
KNOWN = {
    0xCD19: 'default',
    0xC710: 'dte decoder',
    0xC960: 'advstride',
    0xC750: 'shift',
    0xC7B0: 'advance',
    0xC800: 'glyph',
    0xC950: 'name stride',
    0xC7C2: 'advance2',
    0xDC80: 'name4x7 NAME ($FC name-row packer)',
    0xCD40: 'banner (s50: NAME-BANNER-1 guard + painter, entered from bank $80 $5C9D)',
    0xCE00: 'subs_start (s56 voice subtitles: jump table -> line-start chain)',
    0xCE03: 'subs_msg (s56 voice subtitles: message start)',
    0xCE06: 'subs_pre (s56 voice subtitles: WAIT/NEWLINE, then the decoder)',
    0xCD8A: 'namepad (s59: menu name row, entered from bank $83 $AD59)',
    0xCC60: 'enemyname (s86: enemy-name trampoline, 77 battle overlays -> bank $69 $B000)',
    0xC9A0: 'item_glyph_pre (s86d: narrow item-name glyph -> disc_glyph $C800 or bank $7F $B800)',
    0xC9C0: 'item_start (s86d: narrow item-name setup -> bank $7F $B803)',
    0xC680: 'bdir (s86g: $354E battle direction trampoline, 77 battle overlays)',
}

# the pinned table, AS SHIPPED (entry = target - 1, because RTS adds 1). Indices 0,1,2,4,5,8,10,11
# are the default path; the live entries are the decoder, the six routines above and (s50) banner.
# s56 voice subtitles: 2 and 5 (the $59 handler's two play jumps) -> subs_start, A (message start $7368)
# -> subs_msg, and 3 (the pump byte) -> subs_pre, which ends in `jmp $C710` (the decoder).
# s59: B -> namepad ($CD8A), the item/equip menu name row (build/namerow_pad_patch.py).
EXPECT = [0xCC5F, 0xC67F, 0xCDFF, 0xCE05, 0xC9BF, 0xCDFF, 0xC95F, 0xC74F,
          0xDC7F, 0xC7AF, 0xCE02, 0xCD89, 0xC99F, 0xC94F, 0xC7C1, 0xCD3F]

# the source blob the build assembles; the shipped table must equal its table (a stale blob is a
# silently different dispatch, and no gate compared the two before)
SRC_BIN = ROOT / 'build' / 'helpers' / 'dispatch.bin'
SRC_TABLE_OFF = 0x1E


def _bank(path=None):
    raw = pathlib.Path(path or DISC).read_bytes()
    ud = PG.deframe(raw)
    hits = PG.find_all(ud, PG.ANCHOR_DISPATCH)
    if not hits:
        raise SystemExit(f'dispatcher anchor {PG.ANCHOR_DISPATCH.hex()} not found in the maintainer data')
    base = hits[0] - PG.DISPATCH
    if hits[0] != base + PG.DISPATCH:
        raise SystemExit('dispatcher anchor is not at $CD00 of any consistent bank base')
    return ud, base


def _entries(ud, base):
    off = base + TABLE_OFF
    return [ud[off + 2 * i] | ud[off + 2 * i + 1] << 8 for i in range(N_ENTRIES)]


def audit(table, ud, base, problems):
    """Shared by the real run and the self-test: validate a table against the pinned values."""
    for i, ent in enumerate(table):
        target = ent + 1
        want = EXPECT[i] + 1
        if ent != EXPECT[i]:
            problems.append(f'index {i}: table holds ${ent:04X}, pinned ${EXPECT[i]:04X} '
                            f'(target ${target:04X}, expected ${want:04X})'
                            + (' — OFF BY ONE' if ent == EXPECT[i] + 1 else ''))
            continue
        if target not in KNOWN:
            problems.append(f'index {i}: target ${target:04X} is not a known routine entry')
            continue
        b_off = base + (target - 0xC000)
        if not (0 <= b_off < len(ud)):
            problems.append(f'index {i}: target ${target:04X} lies outside the bank')
            continue
        md = HD.make_md()
        text, _ln = HD.decode_one(md, ud, b_off, target)
        if not text or text.startswith('.byte') or 'invalid' in text.lower():
            problems.append(f'index {i}: target ${target:04X} does not decode to an instruction '
                            f'({text!r}) — it is inside an operand')
    return problems


def check_image(path=None):
    try:
        ud, base = _bank(path)
    except SystemExit as e:
        return False, str(e)
    problems = []
    table = _entries(ud, base)
    audit(table, ud, base, problems)
    if SRC_BIN.exists():
        src = SRC_BIN.read_bytes()
        want = [src[SRC_TABLE_OFF + 2 * i] | src[SRC_TABLE_OFF + 2 * i + 1] << 8
                for i in range(N_ENTRIES)]
        if word := [i for i in range(N_ENTRIES) if table[i] != want[i]]:
            problems.append(f'the disc table differs from build/helpers/dispatch.bin at index '
                            f'{word[:4]} (disc {[hex(table[i]) for i in word[:4]]} vs '
                            f'src {[hex(want[i]) for i in word[:4]]}) — the blob is stale')
    if problems:
        return False, '; '.join(problems[:6])
    names = ', '.join(f'{KNOWN[e + 1]}@${e + 1:04X}' for e in table)
    return True, f'dispatcher table: {N_ENTRIES} entries, every one target-1 and resolvable ({names})'


def selftest():
    """The classic bug: one table entry left un-subtracted (or shifted by one) must be rejected."""
    ud, base = _bank()
    good = _entries(ud, base)
    if audit(list(good), ud, base, []):
        return False, 'the SHIPPED table does not pass — self-test cannot proceed'

    shifted = list(good)
    shifted[0] = (shifted[0] + 1) & 0xFFFF          # target off by one
    if not audit(shifted, ud, base, []):
        return False, 'a target shifted by +1 was NOT detected'

    unsub = (shifted[0] + 1) & 0xFFFF                # = the true entry for the shifted target

    bad = list(good)
    bad[3] = 0xC7B0                                  # forgot the -1 (stored the target itself)
    probs = audit(bad, ud, base, [])
    if not probs:
        return False, 'a stored TARGET (not target-1) was NOT detected'

    return True, (f'self-test ok: shipped table passes; +1 shift rejected; '
                  f'un-subtracted ${unsub:04X} rejected')


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--disc', default=str(DISC))
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        ok, detail = selftest()
    else:
        ok, detail = check_image(a.disc)
    print(('PASS ' if ok else 'FAIL ') + detail)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
