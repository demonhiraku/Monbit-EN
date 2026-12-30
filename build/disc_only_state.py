"""Prove the disc-only renderer BEFORE solving the boot install: inject it into a savestate.

The state carries both memories we need, so the whole stack can be tested with a STOCK System Card:

  bank $68  = var "SysCardRAM" offset 0            <- build/bank68.bin (2,144 B of 192 KB)
  BaseRAM   = var "BaseRAM"   offset 0x19CA        <- build/baseram.bin (100 B of the 461 B gap)

Then re-point the four renderer sites + the pump hook inside the state's CD-RAM code. Site patterns
are the CARD-build forms (jsr $FF0A + NOP fill + RTS, etc.), which are unique; a bare `jsr $FF0A`
appears 21 times in the image because the bytes occur in data too — never patch by opcode alone.

Usage: python build/disc_only_state.py [--state build/t_shop.state] [--out build/disc_only.state]
"""
import argparse
import pathlib
import struct
import sys

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import disc_only as DO        # noqa: E402  (addresses)


def var_offsets(b):
    pos, out = 0, {}
    while pos < len(b) - 6:
        ln = b[pos]
        nm = b[pos + 1:pos + 1 + ln]
        if 1 <= ln <= 64 and all(32 <= c < 127 for c in nm):
            sz = struct.unpack('<I', b[pos + 1 + ln:pos + 5 + ln])[0]
            if sz and pos + 5 + ln + sz <= len(b):
                out[nm.decode()] = (pos + 5 + ln, sz)
                pos += 5 + ln + sz
                continue
        pos += 1
    return out


def once(buf, pat, label):
    i = buf.find(pat)
    if i < 0:
        raise SystemExit(f'{label}: pattern not found')
    if buf.find(pat, i + 1) >= 0:
        raise SystemExit(f'{label}: pattern is not unique — refusing to guess')
    return i


def jsr_stub(target, n):
    return bytes([0x20, target & 0xFF, target >> 8]) + b'\xEA' * (n - 4) + b'\x60'


def jmp_stub(target, n):
    return bytes([0x4C, target & 0xFF, target >> 8]) + b'\xEA' * (n - 3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--state', default='build/t_shop.state')
    ap.add_argument('--out', default='build/disc_only.state')
    a = ap.parse_args()

    st = bytearray(pathlib.Path(a.state).read_bytes())

    # The savestates are the maintainer's PRISTINE captures: apply the same font/VWF/dispatcher patches the
    # card build applies (they land pointing at card addresses), then re-point those at our stubs.
    import vwf_patch as V
    V.patch_code(st, stage='vwf', where='state')
    print('applied vwf_patch stage=vwf (dispatcher + VWF sites + 8x16 call), card targets for now')

    R = var_offsets(st)
    bank68 = (ROOT / 'build/bank68.bin').read_bytes()

    at, sz = R['SysCardRAM']
    if len(bank68) > sz:
        raise SystemExit('bank68 image larger than SysCardRAM')
    st[at:at + len(bank68)] = bank68
    print(f'bank $68 <- {len(bank68)} B of bank68.bin (SysCardRAM, the game leaves it zero)')

    # NOTE: no work-RAM stubs any more. The five trampolines used to live at $39CA, but that arena
    # is live game RAM; the page-1 bootstrap ($7915) + bank-$68 dispatcher ($CD00) replace them, and
    # both are written by the site patches below / by bank68.bin above.

    cd_at, cd_sz = R['CDRAM']
    cd = st[cd_at:cd_at + cd_sz]

    # line-break phase (continuation lines start at the box origin). The card build's helper lives at
    # $FF5A in the patched card; a stock card has BIOS ROM there, so ours is the 7-byte helper at
    # $7934 inside the page-1 bootstrap block — same bytes the installer writes at $7506/$7755.
    import indent_patch as I
    cd = I.patch_one(cd, 'state', helper_addr=0x7934)

    # the card-build forms, each unique; the replacements are exactly what the boot installer
    # writes (build/disc_only.py new_bytes()), so a state proves the same code the disc installs.
    NEW = DO.new_bytes()
    sites = [
        ('shift',    bytes([0x20, 0x0A, 0xFF]) + b'\xEA' * (len(V.SHIFT_ROUTINE) - 4) + b'\x60',
         NEW[0:38]),
        ('advance',  bytes([0x4C, 0x6A, 0xFF, 0xEA, 0xEA, 0xEA]), NEW[38:44]),

        ('glyph',    bytes.fromhex('a92085faa92685fba90285ff2060e0'),
         bytes.fromhex('a92085faa92685fba90285ff') + NEW[48:51]),
    ]
    # pump byte dispatch: the pristine form, or the card-hooked form if this state was patched before
    pump_new = NEW[51:59]
    for pat in (bytes.fromhex('20b0ff90554c1974'), bytes.fromhex('c980904fc9a0b04b')):
        if cd.count(pat) == 1:
            sites.append(('pump', pat, pump_new))
            break
    else:
        raise SystemExit('pump hook: neither the card-hooked nor the pristine form found once')

    for label, pat, new in sites:
        i = once(cd, pat, label)
        cd[i:i + len(pat)] = new
        print(f'  {label:8s} at CDRAM 0x{i:04X} ({len(pat)} B) -> jsr $7919 (bootstrap)')

    # advance2 is either form, depending on how old the state is: the card build's `jsr $FF8A + RTS`,
    # or the STOCK loop's `inc $7b / lda #$02` (a state captured before that patch was applied —
    # boxjustopened_msg.raw is one, and the doc's command line was silently leaving the site stock,
    # so the 12-check gate was exercising the code of the state's own era). The stock form is patched
    # through a 5-byte context prefix because `e6 7b a9 02` alone is not unique in CD RAM.
    for pat, skip in ((bytes.fromhex('208affea'), 0),        # card build, fixed form (jsr + NOP)
                      (bytes.fromhex('208aff60'), 0),        # card build, older form (jsr + RTS)
                      (bytes.fromhex('a47c209077e67ba902'), 5)):   # stock loop, before any patch
        i = cd.find(pat)
        if i >= 0 and cd.find(pat, i + 1) < 0:
            at = i + skip
            cd[at:at + 4] = NEW[44:48]
            print(f'  advance2 at CDRAM 0x{i + skip:04X} (form {"card" if not skip else "stock"}, '
                  f'{len(pat)} B match) -> jsr $7919 + NOP')
            break
    else:
        raise SystemExit('advance2 site: neither the card nor the stock form found exactly once')
    st[cd_at:cd_at + cd_sz] = cd

    pathlib.Path(a.out).write_bytes(bytes(st))
    print(f'-> {a.out}')
    print('run with: python build/pceharness.py --state %s --content build/monbit_rec.cue '
          '--sysdir build/vendor/sysdir --frames 600 --press A:10,A:150 --ram build/ram_disc.bin'
          % a.out)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
