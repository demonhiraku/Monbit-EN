"""HuC6280 disassembler: capstone (W65C02 superset) + hand-decoded HuC6280-only opcodes.

capstone 5.0.7's MOS65XX backend has no HuC6280 mode, and in 6502/65C02 mode the
6280-only opcodes come back as `nop`/invalid. W65C02 mode does decode the 65C02 set
(BRA, STZ, PHX/PLX/PHY/PLY, TSB/TRB, (zp) modes) plus RMB/SMB/BBR/BBS, so this
wrapper only intercepts the 22 opcodes that are HuC6280-only:

    02 SXY      03 ST0 #i    13 ST1 #i    22 SAX      23 ST2 #i
    42 SAY      43 TMA #i    44 BSR rel   53 TAM #i    54 CSL
    62 CLA      63 (inv)     73 TII s,d,l 82 CLX      83 TST #i,zp
    93 TST #i,a  A3 TST #i,a,X  B3 TST #i,a,Y  C2 CLY  C3 TDD s,d,l
    D3 TIN s,d,l  D4 CSH    E3 TIA s,d,l  F3 TAI s,d,l

Usage:
  python build/huc6280_disasm.py --bin build/mem_render/CDRAM.bin --base 0x4000 \
      [--start 0x4000] [--end 0x4800] [--out build/cdram_disasm.txt]
  python build/huc6280_disasm.py --bin f.bin --base 0x4000 --at 0x4521 --lines 40
"""
import argparse
import pathlib
import re
import sys

import capstone

# opcode -> (mnemonic, operand form, total length)
HUC_OPS = {
    0x02: ("sxy", "", 1),
    0x03: ("st0", "#$%02X", 2),
    0x13: ("st1", "#$%02X", 2),
    0x22: ("sax", "", 1),
    0x23: ("st2", "#$%02X", 2),
    0x42: ("say", "", 1),
    0x43: ("tma", "#$%02X", 2),
    0x44: ("bsr", "rel", 2),
    0x53: ("tam", "#$%02X", 2),
    0x54: ("csl", "", 1),
    0x62: ("cla", "", 1),
    0x63: ("inv63", "", 1),
    0x73: ("tii", "$%04X,$%04X,$%04X", 7),
    0x82: ("clx", "", 1),
    0x83: ("tst", "#$%02X,$%02X", 3),
    0x93: ("tst", "#$%02X,$%04X", 4),
    0xA3: ("tst", "#$%02X,$%04X,x", 4),
    0xB3: ("tst", "#$%02X,$%04X,y", 4),
    0xC2: ("cly", "", 1),
    0xC3: ("tdd", "$%04X,$%04X,$%04X", 7),
    0xD3: ("tin", "$%04X,$%04X,$%04X", 7),
    0xD4: ("csh", "", 1),
    0xE3: ("tia", "$%04X,$%04X,$%04X", 7),
    0xF3: ("tai", "$%04X,$%04X,$%04X", 7),
}


def make_md():
    return capstone.Cs(capstone.CS_ARCH_MOS65XX, capstone.CS_MODE_MOS65XX_W65C02)


def decode_one(md, data, i, addr):
    """Decode the instruction at data[i:]. Returns (text, length)."""
    op = data[i]
    if op in HUC_OPS:
        mn, form, ln = HUC_OPS[op]
        if i + ln > len(data):
            return None, 1
        raw = data[i:i + ln]
        if mn in ("tii", "tdd", "tin", "tia", "tai"):
            src = raw[1] | raw[2] << 8
            dst = raw[3] | raw[4] << 8
            ln2 = raw[5] | raw[6] << 8
            return f"{mn:<5} ${src:04X},${dst:04X},${ln2:04X}", ln
        if mn == "bsr":
            rel = raw[1]
            tgt = (addr + 2 + (rel - 256 if rel > 127 else rel)) & 0xFFFF
            return f"bsr   ${tgt:04X}", ln
        if form == "#$%02X":
            return f"{mn:<5} #{raw[1]:02X}", ln
        if form == "#$%02X,$%02X":
            return f"{mn:<5} #{raw[1]:02X},${raw[2]:02X}", ln
        m = re.match(r"#\$%02X,\$%04X(,([xy]))?", form)
        if m:
            s = f"{mn:<5} #{raw[1]:02X},${raw[2] | raw[3] << 8:04X}"
            if m.group(2):
                s += "," + m.group(2)
            return s, ln
        return mn, ln
    for ins in md.disasm(bytes(data[i:i + 4]), addr):
        return f"{ins.mnemonic:<5} {ins.op_str}".rstrip(), ins.size
    return None, 1


def disasm(data, base, start=None, end=None, md=None):
    md = md or make_md()
    s = 0 if start is None else max(0, start - base)
    e = len(data) if end is None else min(len(data), end - base)
    out = []
    i = s
    while i < e:
        addr = (base + i) & 0xFFFF
        text, ln = decode_one(md, data, i, addr)
        raw = data[i:i + ln].hex()
        if text is None:
            out.append((addr, ln, f"${addr:04X}  {raw:<14}  .byte ${data[i]:02X}"))
            i += 1
            continue
        out.append((addr, ln, f"${addr:04X}  {raw:<14}  {text}"))
        i += max(1, ln)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bin", required=True)
    ap.add_argument("--base", default="0x4000", help="CPU address of file offset 0")
    ap.add_argument("--start", default=None)
    ap.add_argument("--end", default=None)
    ap.add_argument("--at", default=None, help="print this address (and --lines)")
    ap.add_argument("--lines", type=int, default=40)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    data = pathlib.Path(a.bin).read_bytes()
    base = int(a.base, 0)
    if a.at:
        addr = int(a.at, 0)
        i = (addr - base) % len(data)
        lines = disasm(data, base, addr, addr + a.lines * 4)
        for _, _, t in lines[:a.lines]:
            print(t)
        return
    lines = disasm(data, base,
                   int(a.start, 0) if a.start else None,
                   int(a.end, 0) if a.end else None)
    text = "\n".join(t for _, _, t in lines) + "\n"
    if a.out:
        pathlib.Path(a.out).write_text(text, encoding="utf-8")
        print(f"{len(lines)} instructions -> {a.out}")
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
