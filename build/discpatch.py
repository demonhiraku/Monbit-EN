"""Apply the English-font code patch to the Track 2 image (persistent, disc-side).

Six sites, all in the code bank the game runs from:
    CPU $74B9  A9 7F -> A9 00   bias for text codes 0x20-0x72 -> $F9 = code = ASCII
    CPU $74D2  85 F8 -> 85 F9   tail stores the biased value in $F9
    CPU $74D7  85 F9 -> 85 F8
    CPU $74AD  A9 CD -> A9 00   bias for text codes 0x73-0x7F (the `s t u v w x y z` branch;
                                without it 0xCD+0x73 wraps to 0x40 and they draw as `@ A B C D E F G`)
    CPU $789F  A9 24 -> A9 26   glyph buffer $2624 -> $2626 (8x12 font is +0)
    CPU $78A7  A9 01 -> A9 03   $FF = 3 (8x12 ASCII set of the patched System Card)

Sites are found by byte pattern (never by address arithmetic).
Output: build/t2_en_code.bin (a copy, never the pristine Games/ image).

Usage: python build/discpatch.py [--in T2.bin] [--out build/t2_en_code.bin]
"""
import argparse
import pathlib
import subprocess

DEFAULT_IN = 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'

PATCHES = [
    (bytes.fromhex('a97f85fea98285ff800a'), bytes.fromhex('a90085fea98285ff800a'), None),
    (bytes.fromhex('a5fe1865f885f86265ff85f9'), bytes.fromhex('a5fe1865f885f96265ff85f8'), None),
    (bytes.fromhex('a92485faa92685fba90185ff2060e0'),
     bytes.fromhex('a92685faa92685fba90385ff2060e0'), None),
    # tag glyph table at $750C: six 2-byte SJIS codes ($8140, $8149, $8148, $815B, $8175, $8176)
    # used for 0x1A-0x1F.  The high byte ($F9) is what EX_GETFNT reads, and $81 is rejected in
    # ASCII mode, so the glyph buffer keeps stale bytes -> junk marks in the box.  Set $F9 = $20
    # (space) so tags draw nothing.
    (bytes.fromhex('814081498148815b81758176'), bytes.fromhex('204020492048205b20752076'), None),
    # $74AA branch: text codes 0x73-0x9F take the *second* bias.  $74A6 `cmp #$73 / bcc` sends
    # 0x20-0x72 to the branch above and 0x73-0x7F here, where `lda #$CD / sta $fe` still adds the
    # katakana base: 0xCD + 0x73 = 0x140 -> $F9 = 0x40, so `s t u v w x y z` drew as `@ A B C D E F G`
    # (measured: a box read `manF home@` for `many homes`).  Bias -> $00 makes them literal ASCII.
    (bytes.fromhex('85f8a9cd85fea98285ff8016'), bytes.fromhex('85f8a90085fea98285ff8016'), None),
]


def find_all(buf, pat, limit=8):
    out = []
    i = buf.find(pat)
    while i >= 0 and len(out) < limit:
        out.append(i)
        i = buf.find(pat, i + 1)
    return out


def apply(buf, verbose=True):
    buf = bytearray(buf)
    for old, new, _ in PATCHES:
        hits = find_all(buf, old)
        if len(hits) != 1:
            raise SystemExit(f'pattern {old.hex()} found {len(hits)}x - refusing to guess')
        off = hits[0]
        changed = [i for i in range(len(new)) if old[i] != new[i]]
        buf[off:off + len(new)] = new
        if verbose:
            print(f'  {hex(off)} (sector {off // 2352} +{off % 2352}): '
                  f'{len(changed)} byte(s) {[hex(c) for c in changed]}')
    return bytes(buf)


EDCRE = pathlib.Path(__file__).parent / 'vendor/edcre/edcre-v1.1.0-windows-x86_64-static/edcre.exe'


def fix_edc(path, start=230):
    """Recompute Mode-1 EDC/ECC for the changed sectors, then verify. edcre edits in place.

    `-k` keeps the existing MSF header (mandatory: the 230-sector pregap shifts the header vs
    edcre's LBA model, so without -k every sector reads as invalid). `-s 230` skips the pregap.
    """
    if not EDCRE.exists():
        raise SystemExit(f'edcre not found at {EDCRE} (download it, see AGENTS.md tooling)')
    args = [str(EDCRE), '-k', '-s', str(start), str(path)]
    r = subprocess.run(args, capture_output=True, text=True)
    out = (r.stdout or '') + (r.stderr or '')
    if r.returncode != 0 or 'Updated EDC/ECC' not in out:
        # edcre prints "Updated EDC/ECC in N sectors"; a run with nothing to fix is also fine below
        pass
    t = subprocess.run([str(EDCRE), '-t'] + args[1:], capture_output=True, text=True)
    tout = (t.stdout or '') + (t.stderr or '')
    ok = 'already contain valid ECC/EDC' in tout and 'Found invalid EDC/ECC' not in tout
    print(f'  edcre: {"PASS" if ok else "FAIL"} (updated: {"Updated EDC/ECC" in out})')
    if not ok:
        raise SystemExit('EDC/ECC verification failed on ' + str(path))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--in', dest='src', default=DEFAULT_IN)
    ap.add_argument('--out', default='build/t2_en_code.bin')
    ap.add_argument('--fix-edc', action=argparse.BooleanOptionalAction, default=True,
                    help='recompute Mode-1 EDC/ECC for changed sectors via edcre (default: on)')
    a = ap.parse_args()
    data = pathlib.Path(a.src).read_bytes()
    out = apply(data)
    pathlib.Path(a.out).write_bytes(out)
    n = sum(1 for x, y in zip(data, out) if x != y)
    print(f'{n} bytes changed -> {a.out}')
    if a.fix_edc:
        fix_edc(a.out)


if __name__ == '__main__':
    main()
