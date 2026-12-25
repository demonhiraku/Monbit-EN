"""T1 gate — the DTE decoder's half-pair flag must not share an address with name slot 0.

Background: the decoder used `$353E` as its half-pair flag, and `$353E` is entry 0 of the marker
slot table (`$7658` = `3E 35 4E 35 5E 35 …`). Every expand therefore zeroed the first byte of the
name that slot 0 pointed at. The flag first moved to `$35B5`, but `$35B5-$35BA` turned out to be a stock string buffer (a copy from
`$38BC` of up to five characters plus a terminator), so it now lives at `$C670` — a byte of OUR bank
`$68`, which stock never maps. This gate is what makes that a BUILD rule instead of a probe fact.

Checks, on the assembled bank-$68 blob (offset `0x710`, i.e. `$C710`, the layout the shell asserts
byte-for-byte at stage 4):

  1. the five operands are `AD/EE/9C/9C/9C` on the SAME address, that address is not `$353E` or any
     other slot-table entry (`$354E/$355E/$356E/$357E/$3695…`), and it is NOT in BaseRAM at all
     (`$0000-$3FFF`): every byte we found there by measurement later turned out to belong to the
     game, so the rule is now "in our own bank or it does not ship";
  2. no `3E 35` operand survives anywhere in the 58-byte decoder;
  3. `bank68.bin` and `bank68_install.bin` carry the identical decoder — a stale install blob is a
     build that ships the old flag while the source looks right.

`--disc build/t2_en_disc.bin` additionally locates the decoder inside the built image's de-framed
user data and re-checks (2), so "the blob was right but never reached the disc" cannot pass.

Exit 0 = the build may ship this decoder. Exit 1 = FAIL with the offending byte offsets.
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

DEC_IN_BLOB = 0x710                 # bank-$68 $C710, blob loads at $C000
DEC_LEN = 0x3A
DEC_SIG = bytes.fromhex("c9 80 90 25 c9 a0 90 2a 38 e9 a0 0a aa")
FLAG_LOW = (0x0E, 0x16, 0x21, 0x2A, 0x33)
FLAG_OPS = (0xAD, 0xEE, 0x9C, 0x9C, 0x9C)      # LDA / INC / STZ / STZ / STZ
OLD_FLAG = 0x353E
NEW_FLAG = 0xC670

# $7658 table, measured: slot addresses whose first byte the flag must never alias
SLOT_ADDRS = {0x353E, 0x354E, 0x355E, 0x356E, 0x357E, 0x3695, 0x369E, 0x36A7}


def deframe(raw):
    """User data only — reuse the repo's de-framer so offsets cannot drift (pregap sectors are
    sync-less by design; `romaji_name_patch.deframe` trusts the 2352/0x10/2048 geometry)."""
    sys.path.insert(0, str(ROOT / "build"))
    import romaji_name_patch as R
    return R.deframe(raw)


def check_decoder(dec, where):
    bad = []
    if dec[:len(DEC_SIG)] != DEC_SIG:
        return [f"{where}: decoder signature missing (found {dec[:12].hex(' ')})"]
    addrs = set()
    for rel, op in zip(FLAG_LOW, FLAG_OPS):
        site = rel - 1
        got = dec[site:site + 3]
        addr = got[1] | (got[2] << 8)
        if got[0] != op:
            bad.append(f"{where}+0x{rel:02X}: opcode {got[0]:02X}, expected {op:02X}")
        elif addr == OLD_FLAG:
            bad.append(f"{where}+0x{rel:02X}: operand still $353E (name slot 0)")
        elif addr in SLOT_ADDRS:
            bad.append(f"{where}+0x{rel:02X}: operand ${addr:04X} is a slot-table address")
        addrs.add(addr)
    if len(addrs) > 1:
        bad.append(f"{where}: the five operands disagree — {[hex(a) for a in sorted(addrs)]}")
    if NEW_FLAG not in addrs:
        bad.append(f"{where}: flag is not ${NEW_FLAG:04X} (got {[hex(a) for a in sorted(addrs)]})")
    for a in sorted(addrs):
        if a < 0xC000:
            bad.append(f"{where}: flag ${a:04X} is BaseRAM — stock owns that space by default "
                       f"($35B5-$35BA is a stock string buffer); keep it in bank $68")
    n = dec.count(OLD_FLAG.to_bytes(2, "little"))
    if n:
        bad.append(f"{where}: {n} surviving '3E 35' operand(s) inside the decoder")
    return bad


def check_zero_state(blob, where):
    """The flag and advance bytes must ship as 00: that zero is the only thing 'starts clear at
    power-on' rests on (bank $68 is not covered by the game's own RAM clear, and the installer writes
    this blob before anything runs; see claude_answers_s56_final.md §2)."""
    bad = []
    for addr, what in ((0xC670, "flag"), (0xC671, "advance")):
        v = blob[addr - 0xC000]
        if v:
            bad.append(f"{where}: ${addr:04X} ({what}) ships as {v:02X}, must be 00 — a stale phase "
                       f"byte would survive a reset and eat the first half of the next DTE pair")
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--disc", help="also verify this built image's de-framed user data")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    blob_p = ROOT / "build" / "bank68_install.bin"
    b68_p = ROOT / "build" / "bank68.bin"
    for p in (blob_p, b68_p):
        if not p.exists():
            print(f"FAIL: {p} missing — run `bash build/helpers/build.sh` first")
            return 1
    blob, b68 = blob_p.read_bytes(), b68_p.read_bytes()

    problems = []
    dec_blob = blob[DEC_IN_BLOB:DEC_IN_BLOB + DEC_LEN]
    dec_b68 = b68[DEC_IN_BLOB:DEC_IN_BLOB + DEC_LEN]
    problems += check_decoder(dec_blob, "bank68_install.bin@0x710")
    problems += check_zero_state(blob, "bank68_install.bin")
    problems += check_zero_state(b68, "bank68.bin")
    if dec_blob != dec_b68:
        problems.append("bank68_install.bin and bank68.bin disagree on the decoder — "
                        "stale install blob; rebuild (disc_only.py) instead of shipping it")

    disc_dec = None
    if a.disc:
        raw = pathlib.Path(a.disc).read_bytes()
        ud = deframe(raw)
        i = ud.find(DEC_SIG)
        if i < 0:
            problems.append(f"{a.disc}: decoder signature not found in the maintainer data")
        else:
            # DEC_SIG is the decoder's first instruction (`CMP #$80`), so the decoder starts at i
            problems += check_decoder(ud[i:i + DEC_LEN], f"{a.disc}@ud 0x{i:X}")
            # same two bytes, located relative to the blob base inside the built image
            base = i - DEC_IN_BLOB
            problems += check_zero_state(ud[base:base + 0x2000], f"{a.disc}@blob")

    if problems:
        print("FAIL: T1 gate — the decoder still aliases the name slot")
        for p in problems:
            print("  " + p)
        return 1
    flag = dec_blob[FLAG_LOW[0] - 1 + 1] | (dec_blob[FLAG_LOW[0] - 1 + 2] << 8)
    if not a.quiet:
        where = f" and {a.disc}" if a.disc else ""
        print(f"PASS: decoder flag is ${flag:04X}" + (f" in bank68_install.bin and bank68.bin{where}" if a.disc
                                                    else " in bank68_install.bin/bank68.bin")
              + " — no $353E operand, no slot-table alias; $C670/$C671 ship as 00")
    return 0


if __name__ == "__main__":
    sys.exit(main())
