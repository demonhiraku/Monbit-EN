#!/usr/bin/env python3
"""Static xref: who reads and who writes the WRAM name buffers in build/t2_en_disc.bin.

WHY
    PA-1 (TASKS.md) needs worst-case names tested in the status panel, a shop and a message box.
    Before guessing which screen draws from which buffer, find every CPU absolute-operand reference
    to the six buffers and verify that each hit is a real instruction boundary rather than data that
    merely looks like one.

    The six targets are the raw name buffer ($36B0), the pump's expanded copy ($3695), the party
    record name ($190C), its WRAM mirror ($390C), a slot buffer ($154E) and the -0x2000 mirror of
    the raw buffer ($16B0). WRAM is 8 KB and mirrored, so each address also exists at +0x2000*k; an
    absolute-operand search MISSES every mirror, so a zero result is not proof of absence (see
    --mirrors and the CANNOT SEE section of build/notes/archive/s37_name_buffer_xref.md).

METHOD
    1. Deframe the 2352-byte sectors to the 2048-byte user-data stream (romaji_name_patch.deframe).
    2. Locate the five banks that can be anchored on bytes verified in this image. The bank->ud base
       is NOT a formula; each entry is anchored on a unique byte pattern whose CPU address is stated.
    3. Scan the whole user-data stream for the 13 absolute/indirect opcodes with the target operand.
    4. VERIFY every hit: decode a 16-byte window before it and 32 bytes after it with the project's
       huc6280_disasm (capstone W65C02 + the 22 HuC6280-only opcodes) and require an instruction
       boundary exactly on the candidate. Reject data that is not a valid instruction stream.
       This is a boundary check, not a code map: a data blob that happens to decode validly for 48
       bytes still passes. Each hit also carries a dataish flag (density of the 1-byte HuC-only
       opcodes that data tables love) and a dup flag (the 16-byte before-window occurs twice in the
       image, the signature of a duplicated data blob). Neither flag is a proof; both are shown so
       the reader can separate real leads from table noise.
    5. Report trusted and rejected counts separately, with the rejection reason.

USAGE
    python build/name_buffer_xref.py
    python build/name_buffer_xref.py --rejected
    python build/name_buffer_xref.py --mirrors
    python build/name_buffer_xref.py --selftest

CANNOT SEE (deliberate, documented in the note)
    * indirect addressing: STA ($F8),Y / LDA ($F8),Y / LDA ($F8),Y etc. - the operand is a ZP pointer,
      not the target, so the target never appears as an absolute operand. The pump and the entry
      screen both work this way.
    * indexed access where the index is a register: the target is still an absolute operand, so those
      ARE found; but a base+index computed at run time (LDA ($00),Y, or a base pointer loaded from a
      table) is not.
    * the VM/bytecode engine: script records such as `FC 0C 39 04` (push variable $390C) are data, not
      CPU instructions, so no opcode scan sees them. The 79 status-panel rows are this case.
    * mirrors: the search covers exactly the six listed operands. Code that uses $16B0 for $36B0 is
      found only by --mirrors, and even then only if it uses a 16-bit absolute operand.
    * banks whose ud base is not anchored: any hit outside the five pages is reported with bank "—".
      That is not a claim that the code is absent, only that this image's load map does not anchor it.
"""

import argparse
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
IMAGE = ROOT / 'build' / 't2_en_disc.bin'
sys.path.insert(0, str(ROOT / 'build'))

import huc6280_disasm as dis          # noqa: E402  (capstone wrapper)
import romaji_name_patch as rpn       # noqa: E402  (deframe)

SECTOR = 2352
DATA = 2048
HEADER = 16
PAGE = 0x2000          # the game's bank granularity: cdram (bank-$80)*$2000, per vram_contract_gate

# ---------------------------------------------------------------------------
# Bank anchors.  (bank, ud_base, cpu_base, anchor_cpu, anchor_bytes, description)
# ud_base is the user-data offset of the bank's first byte; cpu_base is the CPU
# address that first byte has in the window where the anchor was measured.
# The ud bases are measured, not derived; the cpu bases are fixed by the anchors.
# ---------------------------------------------------------------------------
ANCHORS = (
    (0x80, 0x0083000, 0x4000, 0x5B69, 'ad9c30',
     '$5B69 LDA $309C in the VDC upload loop'),
    (0x81, 0x0085000, 0x6000, 0x75EE,
     '5ac8b17985f9c8b17985f8', '$75EE dialogue name handler tail'),
    (0x82, 0x0087000, 0x8000, 0x807F, '20ee84',
     '$807F JSR $84EE, the caller the runtime trace shows'),
    (0x84, 0x0090800, 0xC000, 0xCFE4, '201979c9fff027',
     '$CFE4 the string pump hook -> jsr $7919 (s59: the copier moved to bank $68 $DF40, namecopy.bin)'),
    (0x85, 0x0108000, 0xA000, 0xA255, 'c2a9b085f8a93685f9',
     '$A255 the name-entry module prologue'),
)

# opcode, mnemonic, access.  'w' write, 'r' read, 'c' control transfer (no data access).
ABS_OPS = (
    (0x8D, 'STA', 'w'),
    (0xAD, 'LDA', 'r'),
    (0x9D, 'STA,X', 'w'),
    (0xBD, 'LDA,X', 'r'),
    (0x99, 'STA,Y', 'w'),
    (0xB9, 'LDA,Y', 'r'),
    (0x8E, 'STX', 'w'),
    (0xAE, 'LDX', 'r'),
    (0x8C, 'STY', 'w'),
    (0xAC, 'LDY', 'r'),
    (0x20, 'JSR', 'c'),
    (0x4C, 'JMP', 'c'),
    (0x6C, 'JMP(ind)', 'c'),
)

TARGETS = (0x36B0, 0x3695, 0x190C, 0x390C, 0x154E, 0x16B0)

# 1-byte HuC6280-only opcodes.  They are real instructions, but data tables are full of them and
# they make a "valid instruction stream" much less meaningful.  Reported as a density flag only.
DATAISH = {
    0x02, 0x03, 0x13, 0x22, 0x23, 0x33, 0x42, 0x43, 0x53, 0x62, 0x63,
    0x73, 0x82, 0x83, 0x93, 0xA3, 0xB3, 0xC2, 0xD3, 0xF3,
}
# The 7-byte TII/TTD/TIN/TIA/TAI forms: never valid inside a 48-byte code window.
HUC7 = {0x73, 0xC3, 0xD3, 0xE3, 0xF3}
# Capstone's W65C02 backend also decodes the undocumented RMB/SMB/BBR/BBS forms.  Those are not
# instructions the game's assembler emits and they are the main way a data blob fakes a stream.
FAKE_6502 = re.compile(r'^(RMB|SMB|BBR|BBS)\d', re.I)


def deframe(raw):
    """2352-byte MODEL1/2 sectors -> the 2048-byte user-data stream."""
    if len(raw) % SECTOR:
        raise SystemExit(f'image is not a whole number of {SECTOR}-byte sectors')
    return rpn.deframe(raw)


def load_image(path=IMAGE):
    return deframe(pathlib.Path(path).read_bytes())


def verify_anchors(ud):
    """Return [(bank, ud_base, cpu_base, anchor_cpu, ok, where, want, got)]."""
    out = []
    for bank, ud_base, cpu_base, anchor_cpu, pat, desc in ANCHORS:
        want = bytes.fromhex(pat)
        off = ud_base + (anchor_cpu - cpu_base)
        got = ud[off:off + len(want)]
        out.append((bank, ud_base, cpu_base, anchor_cpu, got == want,
                    off, want, got))
    return out


def bank_of(off):
    """(bank, ud_base, cpu_base) if off is inside an anchored page, else None."""
    for bank, ud_base, cpu_base, _ac, _pat, _desc in ANCHORS:
        if ud_base <= off < ud_base + PAGE:
            return bank, ud_base, cpu_base
    return None


def cpu_of(off):
    b = bank_of(off)
    if b is None:
        return None, None, None
    bank, ud_base, cpu_base = b
    return bank, (off - ud_base) + cpu_base, ud_base


def scan(buf, target):
    """Every (ud_off, opcode, mnemonic, access) absolute-operand hit for target."""
    hits = []
    for op, mn, acc in ABS_OPS:
        pat = bytes([op, target & 0xFF, target >> 8])
        i = buf.find(pat)
        while i >= 0:
            hits.append((i, op, mn, acc))
            i = buf.find(pat, i + 1)
    hits.sort()
    return hits


def _decode_window(buf, start, end, md, exact=True):
    """Decode [start, end) linearly.  Returns (count, None) if the bytes form a valid instruction
    stream, else (None, reason).  With exact=True the stream must end precisely at `end`; the
    before-window needs that (it must land on the candidate), the after-window does not (it may
    stop mid-instruction at the edge).  Rejects 0x00/0xFF runs, the 7-byte TII/TID/TIN/TIA/TAI
    forms, and capstone's undocumented RMB/SMB/BBR/BBS decodes."""
    i = 0
    n = 0
    while i < end - start:
        op = buf[start + i]
        if op in (0x00, 0xFF):
            return None, f'0x{op:02X} padding/illegal at 0x{start + i:06X}'
        if op in HUC7:
            return None, f'7-byte TII/TID/TIN/TIA/TAI (0x{op:02X}) at 0x{start + i:06X}'
        text, ln = dis.decode_one(md, buf, start + i, start + i)
        if text is None:
            return None, f'undecodable at 0x{start + i:06X}'
        if FAKE_6502.match(text.split()[0]):
            return None, f'undocumented 65C02 {text.split()[0]} at 0x{start + i:06X}'
        i += max(1, ln)
        n += 1
    if exact and i != end - start:
        return None, f'misalign: last instruction ends {i - (end - start):+d} bytes past 0x{end:06X}'
    return n, None


def verify(buf, off, md, pre=16, post=32):
    """True iff `off` is an instruction boundary in a valid 16B-before / 32B-after window."""
    start = off - pre
    if start < 0:
        return False, 'window'
    n, why = _decode_window(buf, start, off, md, exact=True)
    if n is None:
        return False, why
    _n2, why2 = _decode_window(buf, off, off + post, md, exact=False)
    if _n2 is None:
        return False, why2
    return True, 'ok'


def flags(buf, off, md, pre=16, post=32):
    """Context flags.  Neither is a proof; both are reported beside every trusted hit."""
    start = max(0, off - pre)
    window = buf[start:off + post]
    dataish = sum(1 for b in window if b in DATAISH)
    try:
        dup = buf.count(buf[off - pre:off]) > 1
    except IndexError:
        dup = False
    return dataish, dup


def classify(acc, dataish, dup):
    if acc == 'c':
        return 'control'
    if dup:
        return 'dup-window'
    if dataish >= 8:
        return 'dataish'
    return 'lead'


def analyse(buf, targets=TARGETS, md=None, pre=16, post=32, rejected=False):
    md = md or dis.make_md()
    rows = []
    for t in targets:
        for off, op, mn, acc in scan(buf, t):
            ok, why = verify(buf, off, md, pre, post)
            dataish, dup = flags(buf, off, md, pre, post) if ok else (0, False)
            bank, cpu, _ub = cpu_of(off)
            rows.append({
                'target': t, 'ud': off, 'opcode': op, 'mnemonic': mn, 'access': acc,
                'trusted': ok, 'reason': why if not ok else 'ok',
                'dataish': dataish, 'dup': dup,
                'class': classify(acc, dataish, dup) if ok else 'rejected',
                'bank': bank, 'cpu': cpu,
                'bytes': buf[off:off + 3].hex(),
            })
    return rows


def print_anchors(ud):
    print('BANK ANCHORS (each re-verified against the shipped bytes)')
    print('  bank  ud_base     cpu_base  anchor_cpu  anchor_bytes                     verified')
    for bank, ud_base, cpu_base, anchor_cpu, ok, off, want, got in verify_anchors(ud):
        print(f'  ${bank:02X}  0x{ud_base:06X}  0x{cpu_base:04X}   0x{anchor_cpu:04X}    '
              f'{want.hex():<32} {"OK" if ok else "MISMATCH " + got.hex()}')
    print()


def reason_category(why):
    if why == 'ok':
        return 'ok'
    if why.startswith('misalign'):
        return 'misalign'
    if 'padding/illegal' in why:
        return '0x00/0xFF padding or illegal'
    if '7-byte' in why:
        return '7-byte TII/TID/TIN/TIA/TAI'
    if 'undocumented 65C02' in why:
        return 'undocumented 65C02 (RMB/SMB/BBR/BBS)'
    if 'undecodable' in why:
        return 'undecodable'
    if why == 'window':
        return 'before start of image'
    return why


def print_summary(rows, rejected=False):
    trusted = [r for r in rows if r['trusted']]
    rejected_rows = [r for r in rows if not r['trusted']]
    print('SCAN (13 absolute/indirect opcodes, 6 targets, whole user-data stream)')
    print('  target   raw  trusted  rejected  trusted-in-anchored-banks')
    for t in TARGETS:
        tr = [r for r in rows if r['target'] == t]
        tk = [r for r in tr if r['trusted']]
        anchored = sum(1 for r in tk if r['bank'] is not None)
        print(f'  ${t:04X}   {len(tr):4d}  {len(tk):7d}  {len(tr) - len(tk):8d}  {anchored:24d}')
    print(f'  TOTAL    {len(rows):4d}  {len(trusted):7d}  {len(rejected_rows):8d}')
    print()

    print('TRUSTED (instruction boundary verified; 16B before / 32B after)')
    print('  target    ud_off     bank  cpu    access  mnemonic  opcode  dataish  dup  class')
    for r in sorted(trusted, key=lambda x: (x['target'], x['ud'])):
        bank = f"${r['bank']:02X}" if r['bank'] is not None else '—'
        cpu = f"${r['cpu']:04X}" if r['cpu'] is not None else '—'
        print(f"  ${r['target']:04X}  0x{r['ud']:06X}  {bank:>4}  {cpu:>5}  "
              f"{r['access']:>2}     {r['mnemonic']:<9} {r['opcode']:02X}     "
              f"{r['dataish']:2d}     {str(r['dup']):<5} {r['class']}")
    if not trusted:
        print('  (none)')
    print()

    if rejected_rows:
        print('REJECTED (not an instruction boundary, with reason)')
        counts = {}
        for r in rejected_rows:
            key = (r['target'], reason_category(r['reason']))
            counts[key] = counts.get(key, 0) + 1
        print('  target   category                           count')
        for (t, why), n in sorted(counts.items()):
            print(f'  ${t:04X}   {why:<34} {n:5d}')
        print(f'  TOTAL rejected: {len(rejected_rows)}')
        if rejected:
            print()
            print('  full rejected list:')
            print('    target    ud_off     opcode  bytes    reason')
            for r in sorted(rejected_rows, key=lambda x: (x['target'], x['ud'])):
                print(f"    ${r['target']:04X}  0x{r['ud']:06X}  {r['opcode']:02X}     "
                      f"{r['bytes']:<8} {r['reason']}")
        print()


def print_anchored_zero(ud):
    """The finding that matters: no raw hit at all inside any anchored bank page."""
    print('ANCHORED-BANK CHECK (raw hits, before verification)')
    any_hit = False
    for bank, ud_base, _cb, _ac, _p, _d in ANCHORS:
        n = 0
        for t in TARGETS:
            for op, _mn, _acc in ABS_OPS:
                n += len(_find(ud, bytes([op, t & 0xFF, t >> 8]), ud_base, ud_base + PAGE))
        if n:
            any_hit = True
        print(f'  bank ${bank:02X} 0x{ud_base:06X}-0x{ud_base + PAGE:06X}: {n} raw hit(s)')
    if not any_hit:
        print('  => zero raw references in all five anchored pages, for all six targets.')
    print()


def _find(buf, pat, start, end):
    out = []
    i = buf.find(pat, start, end)
    while i >= 0:
        out.append(i)
        i = buf.find(pat, i + 1, end)
    return out


def run_mirrors(ud, md=None):
    """Extra: sweep every WRAM mirror of the three main buffers.  Not part of the six-target table."""
    md = md or dis.make_md()
    bases = (0x36B0, 0x3695, 0x190C, 0x154E)
    hits = []
    for base in bases:
        for k in range(-8, 9):
            m = base + 0x2000 * k
            if not (0 <= m <= 0xFFFF):
                continue
            for off, op, mn, acc in scan(ud, m):
                ok, _why = verify(ud, off, md)
                if ok:
                    hits.append((m, off, op, mn, acc, bank_of(off)))
    print('MIRROR SWEEP (extra, not part of the six-target table)')
    print(f'  mirrors of $36B0/$3695/$190C/$154E: {len(hits)} verified absolute hits')
    anchored = [h for h in hits if h[5] is not None]
    print(f'  of those, inside the five anchored bank pages: {len(anchored)}')
    for m, off, op, mn, acc, b in sorted(hits)[:20]:
        print(f'    mirror ${m:04X}  ud 0x{off:06X}  {mn:9s} {op:02X}  '
              f'bank={"—" if b is None else "${b:02X}"}')
    if len(hits) > 20:
        print(f'    ... {len(hits) - 20} more (the six-target --json rows do not include this sweep)')
    print()


def selftest():
    """Synthetic 8 KiB buffer: (a) STA $36B0 trusted, (b) $AD $B0 $36 inside a JSR operand
    rejected as misaligned, (c) JSR $36B0 trusted.  Assert trusted=2, rejected=1."""
    md = dis.make_md()
    buf = bytearray(b'\x60' * 0x2000)          # RTS fill: a valid stream everywhere
    buf[0x100:0x103] = bytes.fromhex('8db036')  # (a) STA $36B0
    buf[0x200:0x204] = bytes.fromhex('20adb036')  # JSR $B0AD; the 'AD B0 36' at 0x201 is its operand
    buf[0x300:0x303] = bytes.fromhex('20b036')  # (c) JSR $36B0

    hits = scan(buf, 0x36B0)
    rows = []
    for off, op, mn, acc in hits:
        ok, why = verify(buf, off, md)
        rows.append((off, op, mn, acc, ok, why))

    trusted = [r for r in rows if r[4]]
    rejected = [r for r in rows if not r[4]]
    print('SELFTEST (synthetic 8 KiB buffer, target $36B0)')
    for off, op, mn, acc, ok, why in sorted(rows):
        print(f'  0x{off:04X}  {mn:<9} {op:02X}  {"TRUSTED" if ok else "rejected: " + why}')
    ok = len(trusted) == 2 and len(rejected) == 1
    print(f'  trusted={len(trusted)} rejected={len(rejected)}  '
          f'{"PASS" if ok else "FAIL"}')
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description='Static xref of the WRAM name buffers in the Track 2 image.')
    ap.add_argument('--image', default=str(IMAGE))
    ap.add_argument('--rejected', action='store_true', help='print every rejected hit, not just counts')
    ap.add_argument('--mirrors', action='store_true', help='also sweep every WRAM mirror (extra)')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--json', action='store_true', help='machine-readable rows on stdout')
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    ud = load_image(a.image)
    md = dis.make_md()

    if a.json:
        rows = analyse(ud, md=md)
        print(__import__('json').dumps(rows, indent=1, default=str))
        return 0

    print_anchors(ud)
    rows = analyse(ud, md=md)
    print_summary(rows, rejected=a.rejected)
    print_anchored_zero(ud)

    if a.mirrors:
        run_mirrors(ud, md=md)

    trusted = sum(1 for r in rows if r['trusted'])
    print(f'done: {len(rows)} raw hit(s), {trusted} trusted, {len(rows) - trusted} rejected')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())