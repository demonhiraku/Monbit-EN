"""Script-VM instruction set for Seiryuu Densetsu Monbit (PC Engine CD), recovered statically.

Everything here is derived from the game's own interpreter, which lives in CDRAM bank $82 at
CPU $8000-$85D4.  The bank is located in the disc image by anchoring on the dispatch chain
(see `bank82_base()`), not by a baked-in file offset: bank $82 changes position between the
"code" image and the message data, and the safe way to find it is the byte pattern.

Layout of the dispatcher (bank $82, dumped from the pristine Track 2 image):

    $8059  lda $9b / tam #$20        ; MPR5 = script bank (scripts+text live at $A000-$BFFF)
    $8065  ldy #1 / lda ($99)        ; opcode
    $8069  cmp #$E0 / bcs $80B6      ; 0xE0-0xFF  arithmetic / comparison
    $806D  cmp #$D0 / bcs $8093      ; 0xD0-0xDF  variable ops (2-byte address)
    $8071  cmp #$C0 / bcs $80D7      ; 0xC0-0xCF  push constant
    $8075  cmp #$B0 / beq $8084      ; 0xB0       return / end
    $8079  bcs $80AD                 ; 0xB1-0xBF  jump/branch
    $807B  cmp #$A0 / bcs $80CD      ; 0xA0-0xAF  call / bit ops
    $807F  jsr $84EE                 ; 0x00-0x9F  descriptor-table ops

The operand width of each family is proven by the handler that consumes the bytes, except for
0x00-0x7F, whose width is data in a descriptor table (see `descriptor_table()`), and 0xE0, whose
handler is a stub but whose width is proven by two independent measured blocks.

Usage
  python build/vm_isa.py --self-test
  python build/vm_isa.py --scan
  python build/vm_isa.py --dump                     # print the descriptor table
  python build/vm_isa.py --disasm --bank 0x85 --start 0xA1F0 --end 0xA270
  python build/vm_isa.py --disasm --file bank.bin --base 0xA000 --start 0xA20F --end 0xA260
"""
import argparse
import csv
import functools
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))

PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
ENUM = ROOT / 'build/tr/markerless_enum.tsv'
HEADS = ROOT / 'build/tr/markerless_heads.tsv'
TEXTSTART = ROOT / 'build/tr/quarantine_textstart.tsv'

SECTOR, HEADER, DATA = 2352, 16, 2048

# The dispatch chain at bank $82:$8065 -- an exact, unique 15-byte fingerprint in the pristine image.
DISPATCH = bytes.fromhex('c9e0b049c9d0b022c9c0b062c9b0f00bb032c9a0b04e')
DISPATCH_ADDR = 0x8069              # CPU address of the first byte of DISPATCH
OP_MINUS = 0xE0                     # descriptor base: $85D5 + 3*opcode, op = 0x00..0x7F
DESC_BASE = 0x85D5
DESC_STRIDE = 3
DESC_COUNT = 0x80                   # 0x80 entries * 3 B ends exactly at $8755 (code)


# --------------------------------------------------------------------------------------- image
def _user_linear(img, raw_off):
    """Raw file offset -> index into the sector-stripped user-data stream."""
    s, r = divmod(raw_off, SECTOR)
    return s * DATA + r - HEADER


def bank82_base():
    """Raw file offset of bank $82's CPU $8000, or None when the image is absent.

    The anchor is the dispatch chain; unique in the whole track.  Bank $82's window is 8 KB and
    starts at a sector's user area (verified: the anchor lands at $8000+$069 inside it).
    """
    if not PRISTINE.exists():
        return None
    img = PRISTINE.read_bytes()
    hits = []
    i = -1
    while True:
        i = img.find(DISPATCH, i + 1)
        if i < 0:
            break
        hits.append(i)
    if len(hits) != 1:
        raise RuntimeError(f'dispatch fingerprint found {len(hits)} times, expected 1')
    return hits[0] - (DISPATCH_ADDR - 0x8000)


@functools.lru_cache(maxsize=1)
def _image():
    return PRISTINE.read_bytes()


def _read_user_window(base, size=0x2000):
    """`size` bytes of user data starting at raw offset `base`, skipping sector headers.

    A raw offset that lands on the 16-byte header is advanced; a window that ends exactly on a
    sector boundary must step over the NEXT header (the old loop computed avail=0 there and
    truncated bank $82 to its first 2,048 bytes).
    """
    img = _image()
    out = bytearray()
    p = base
    while len(out) < size:
        _s, r = divmod(p, SECTOR)
        if r < HEADER:
            p += HEADER - r
            continue
        pos = r - HEADER
        if pos >= DATA:                       # inside the 304-byte EDC/ECC trailer
            p += SECTOR - r
            continue
        chunk = img[p:p + min(DATA - pos, size - len(out))]
        if not chunk:
            break
        out += chunk
        p += len(chunk)
    return bytes(out)


@functools.lru_cache(maxsize=1)
def bank82_bytes():
    base = bank82_base()
    if base is None:
        return None
    return _read_user_window(base)


# Banks whose window on the disc is anchored on an exact code sequence: (fingerprint, offset of
# the fingerprint inside the 8 KB window).  Both anchors were verified to start at a sector's user
# area (raw offset % 2352 == 16), which is how a bank window has to be laid out.
BANK_ANCHORS = {
    # bank $82: the script-VM dispatch chain at $8069
    0x82: (DISPATCH, DISPATCH_ADDR - 0x8000),
    # bank $85: the name-buffer clear at $A255 (cly / lda #$B0 / sta $F8 / lda #$36 / sta $F9).
    # First match in the track; the routine's siblings at $A279/$A2CC reuse the same prologue.
    0x85: (bytes.fromhex('c2a9b085f8a93685f9'), 0x255),
}


@functools.lru_cache(maxsize=8)
def bank_image(bank):
    """8 KB window of `bank` (CPU $8000-$9FFF / $A000-$BFFF) from the pristine Track 2, or None."""
    if bank not in BANK_ANCHORS:
        raise KeyError(f'no anchor for bank ${bank:02X}; known: '
                       + ', '.join(f'${b:02X}' for b in BANK_ANCHORS))
    fp, inside = BANK_ANCHORS[bank]
    img = _image()
    hit = img.find(fp)                       # first match: the routine the anchor was measured on
    if hit < 0:
        return None
    base = hit - inside
    if base % SECTOR != HEADER:
        raise RuntimeError(f'bank ${bank:02X} anchor lands at raw ${base:X} '
                           f'(r={base % SECTOR}), not a sector user area - anchor is wrong')
    if img[base + inside:base + inside + len(fp)] != fp:
        raise RuntimeError(f'bank ${bank:02X} anchor does not verify after the header skip')
    return _read_user_window(base)


@functools.lru_cache(maxsize=4)
def descriptor_table(bank=None):
    """[(handler_addr, flags)] for opcodes 0x00..0x7F, read from bank $82:$85D5.

    Entry layout (proven by the code at $850D-$8536):  lo, hi, flags.
      flags & 0x0F  -> bytes spent by the instruction, INCLUDING the opcode ($368B, added to the
                       program pointer at $8565); max(1, ...) is used because entry 0x03 carries 0.
      flags & 0x10  -> selects the handler bank class ($368A = 3 when set, else 5)
      flags & 0xE0  -> >>4 indexes the 8-entry dispatch table at $856C
    """
    if bank is None:
        bank = bank82_bytes()
    if bank is None:
        return None
    out = []
    for op in range(DESC_COUNT):
        o = DESC_BASE - 0x8000 + DESC_STRIDE * op
        lo, hi, fl = bank[o], bank[o + 1], bank[o + 2]
        out.append(((lo | (hi << 8)), fl))
    return out


# ---------------------------------------------------------------------------------- instruction set
_FIXED = {}
for _op in range(0x00, 0x80):
    _FIXED[_op] = None                     # filled from the descriptor table when available
_FIXED[0x80] = None
for _op in range(0x81, 0xA0):
    _FIXED[_op] = None                     # no descriptor entry: out of table range
_FIXED.update({
    0xA0: 3,     # $8381: lda #4 / jsr $8340 -> skip 4 -> 3 operands (bank, addr lo, addr hi)
    0xA1: 1,     # $82FF: bsr $831E (reads ($99),y, skips 2) -> set bit
    0xA2: 1,     # $8309: same, EOR #$FF / AND -> clear bit
    0xA3: 1,     # $8315: same, AND -> test bit
    0xA4: 1,     # $83E1: lda ($99),y / ldy #2 / jsr $833f -> skip 2
    0xB0: 0,     # $8084: return / end of program
    0xB1: 2,     # $8164: reads ($99)+1,+2 into $99/$9a -> absolute jump (operand IS the pointer)
    0xB2: 1,     # $818A: signed 8-bit displacement, unconditional
    0xB3: 1,     # $817C: branch when the popped word == 0
    0xB4: 1,     # $8171: branch when the popped word != 0
    0xCE: 1,     # $80E5: push 1-byte constant
    0xCF: 2,     # $80E5..: push 2-byte constant
    0xE0: 2,     # proven by both measured blocks; handler is a stub -- see vm_isa.md
})
for _op in range(0xC0, 0xCE):
    _FIXED[_op] = 0                        # low nibble is the constant
for _op in range(0xD0, 0xD6):
    _FIXED[_op] = 2
for _op in range(0xD8, 0xDE):
    _FIXED[_op] = 2
for _op in range(0xE1, 0xF0):
    _FIXED[_op] = 0

CACHE = {}


def operand_size(op):
    """Operand bytes consumed after the opcode.  None = unknown / not implemented."""
    if op in CACHE:
        return CACHE[op]
    v = _FIXED.get(op)
    if v is None and 0 <= op < 0x80:
        tbl = descriptor_table()
        if tbl is not None:
            skip = tbl[op][1] & 0x0F
            v = max(1, skip) - 1
    return v


def _table():
    """Resolve every opcode once (descriptor table is read a single time)."""
    tbl = descriptor_table()
    for op in range(0x80):
        if op in CACHE:
            continue
        if tbl is not None:
            CACHE[op] = max(1, tbl[op][1] & 0x0F) - 1
        else:
            CACHE[op] = None
    return CACHE


def disasm(buf, start=0):
    """Yield (offset, op, operand_len) until the terminator 0xB0 or an unknown opcode.

    An unknown opcode is yielded with operand_len None and ends the walk.
    """
    _table()
    i = start
    n = len(buf)
    while i < n:
        op = buf[i]
        w = operand_size(op)
        if w is None:
            yield (i, op, None)
            return
        yield (i, op, w)
        i += 1 + w
        if op == 0xB0:
            return


def clean_split(buf):
    """(head, term_len): head = offset where the opcode stream ends on 0xB0, or (None, None)."""
    for off, op, w in disasm(buf):
        if w is None:
            return None, None
        if op == 0xB0:
            return off + 1, 1
    return None, None


# --------------------------------------------------------------------------------------- blocks
def body_at(raw_off, img=None, limit=1024):
    """Block bytes at a raw file offset: user data up to and including the 0x00 terminator."""
    img = img if img is not None else PRISTINE.read_bytes()
    s, r = divmod(raw_off, SECTOR)
    if r < HEADER:
        return b''
    p = raw_off
    out = bytearray()
    while len(out) < limit:
        s, r = divmod(p, SECTOR)
        if r < HEADER:
            p += HEADER - r
            continue
        b = img[p]
        out.append(b)
        p += 1
        if b == 0x00:
            break
        if (p % SECTOR) == 0:
            p += HEADER
    return bytes(out)


def _text_run():
    import markerless_enumerate as M
    return M.text_run


# -------------------------------------------------------------------------------------- self test
def self_test(verbose=True):
    rows = []
    for ln in HEADS.read_text(encoding='utf-8').replace('\r', '').splitlines():
        if not ln.strip() or ln.startswith('#'):
            continue
        f = ln.split('\t')
        if len(f) >= 2:
            rows.append((f[0].strip().lower(), int(f[1]), f[2] if len(f) > 2 else ''))
    if not rows:
        print('self-test: no measured rows in', HEADS)
        return 1
    tr = _text_run()
    ok = True
    for hexs, head, ev in rows:
        b = bytes.fromhex(hexs)
        split, _ = clean_split(b)
        got = split
        good = (got == head) and (b[head - 1] == 0xB0) and tr(b[head:])
        ok &= good
        if verbose:
            print(f'{"PASS" if good else "FAIL"}  head={head:2d} disasm_stop={got}  '
                  f'term=0x{b[head-1]:02X}  remainder_text={bool(tr(b[head:]))}  {ev}')
            print('      ' + ' | '.join(f'@{o:02X}:{op:02X}+{w}' if w is not None else f'@{o:02X}:{op:02X}+?'
                                        for o, op, w in disasm(b)))
    print('self-test:', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


# ------------------------------------------------------------------------------------------ scan
def _enum_rows(path=ENUM, kind='quarantine'):
    with open(path, newline='', encoding='utf-8') as fh:
        for r in csv.DictReader(fh, delimiter='\t'):
            if (r.get('kind') or '').strip() == kind:
                yield r


def scan(verbose=True, use_textstart=False, sample=0):
    """Walk quarantine blocks and report how many split into opcode head + text tail.

    A split is an instruction boundary `b` where
      * every byte of body[0:b] decodes as a whole instruction (the walk never hits an undefined
        opcode before b), and
      * the instruction ending at b is one that can precede an inline string -- 0xB0 (the script
        return that closes both measured blocks) or 0xE0 (the 2-byte text pointer) -- and
      * markerless_enumerate.text_run(body[b:]) accepts the remainder.

    `unique` = exactly one such boundary, `ambiguous` = more than one, `fail` = none.
    """
    img = PRISTINE.read_bytes()
    tr = _text_run()
    stats = dict(total=0, unique=0, ambiguous=0, fail=0, via_b0=0, via_e0=0)
    hits = []
    if use_textstart:
        with open(TEXTSTART, newline='', encoding='utf-8') as fh:
            src = [(r['offset'], r.get('head', '')) for r in csv.DictReader(fh, delimiter='\t')]
    else:
        src = [(r['offset'], r.get('head', '')) for r in _enum_rows()]
    for off_s, head_s in src:
        body = body_at(int(off_s, 0), img)
        if len(body) < 3:
            continue
        stats['total'] += 1
        cand = []
        for off, op, w in disasm(body):
            if w is None:
                break
            end = off + 1 + w
            if end < len(body) and op in (0xB0, 0xE0) and tr(body[end:]):
                cand.append((end, op))
            if op == 0xB0:
                break
        if not cand:
            stats['fail'] += 1
            continue
        if len(cand) > 1:
            stats['ambiguous'] += 1
            continue
        b, op = cand[0]
        stats['unique'] += 1
        stats['via_b0' if op == 0xB0 else 'via_e0'] += 1
        hits.append((off_s, b, op, head_s))
    if verbose:
        print(f'quarantine blocks scanned : {stats["total"]}')
        print(f'  unique split (head + text): {stats["unique"]}'
              f'   (closing op 0xB0: {stats["via_b0"]}, 0xE0: {stats["via_e0"]})')
        print(f'  ambiguous (>1 boundary)   : {stats["ambiguous"]}')
        print(f'  FAIL (no boundary)        : {stats["fail"]}')
        agree = sum(1 for _o, b, _op, h in hits if h and int(h) == b)
        withh = sum(1 for _o, _b, _op, h in hits if h)
        print(f'  same boundary as the self-marked head, where one exists: {agree}/{withh}')
    for row in hits[:sample]:
        print('   ', row)
    return stats, hits


def compare():
    """Cross-tab: ISA boundary vs the self-marked head in quarantine_textstart.tsv."""
    img = PRISTINE.read_bytes()
    tr = _text_run()
    with open(TEXTSTART, newline='', encoding='utf-8') as fh:
        rows = [r for r in csv.DictReader(fh, delimiter='\t')]
    marked = [r for r in rows if (r.get('head') or '').strip()]
    tab = dict(equal=0, isa_longer=0, isa_shorter=0, unresolved=0)
    kinds = {}
    for r in marked:
        h = int(r['head'])
        b = body_at(int(r['offset'], 0), img)
        cand = []
        for off, op, w in disasm(b):
            if w is None:
                break
            end = off + 1 + w
            if end < len(b) and op in (0xB0, 0xE0) and tr(b[end:]):
                cand.append((end, op))
            if op == 0xB0:
                break
        k = r.get('text_kind') or '?'
        kinds.setdefault(k, dict(equal=0, isa_longer=0, isa_shorter=0, unresolved=0, n=0))
        kinds[k]['n'] += 1
        if len(cand) != 1:
            tab['unresolved'] += 1
            kinds[k]['unresolved'] += 1
        elif cand[0][0] == h:
            tab['equal'] += 1
            kinds[k]['equal'] += 1
        elif cand[0][0] > h:
            tab['isa_longer'] += 1
            kinds[k]['isa_longer'] += 1
        else:
            tab['isa_shorter'] += 1
            kinds[k]['isa_shorter'] += 1
    print(f'self-marked blocks (head in quarantine_textstart.tsv): {len(marked)}')
    print(f'  ISA boundary == marked head : {tab["equal"]}')
    print(f'  ISA boundary later than it  : {tab["isa_longer"]}  (marker sits inside the head)')
    print(f'  ISA boundary earlier        : {tab["isa_shorter"]}  (would overwrite opcodes)')
    print(f'  ISA found no boundary       : {tab["unresolved"]}')
    for k, v in sorted(kinds.items()):
        print(f'    {k:16s} n={v["n"]:3d} eq={v["equal"]:3d} later={v["isa_longer"]:3d} '
              f'earlier={v["isa_shorter"]:3d} none={v["unresolved"]:3d}')
    return tab


def dump_table():
    tbl = descriptor_table()
    if tbl is None:
        print('image not found:', PRISTINE)
        return
    for op in range(0, 0x80, 4):
        cells = []
        for k in range(4):
            p, fl = tbl[op + k]
            w = max(1, fl & 0x0F)
            cells.append(f'{op+k:02X}  h=${p:04X} f=${fl:02X} w={w}')
        print('   '.join(cells))


# ------------------------------------------------------------------------------------ disassembly
# What we know about the meaning of a record opcode.  Everything else is printed with its
# descriptor handler so the reader can follow the handler in the bank-$82 dump.
_NOTE = {
    0x07: 'wait',
    0x0C: 'jump -> operand',
    0xA0: 'call bank:addr',
    0xB0: 'return / end of program',
    0xB1: 'jmp absolute',
    0xB2: 'branch (signed)',
    0xB3: 'branch if word == 0',
    0xB4: 'branch if word != 0',
    0x5E: 'fill 4 KB VRAM from ZP $10/$11 -> $4224',
    0xE0: 'inline text pointer',
}


def disasm_lines(buf, base=0, start=0, end=None, lenient=False):
    """Yield (addr, op, operand bytes, note) for the record stream in `buf` (CPU `base`).

    Stops after 0xB0 (a program return) unless the range ends first.  With `lenient`, an opcode
    whose width is not recovered is printed as a single byte and the walk continues.
    """
    _table()
    i = max(0, start - base)
    stop = len(buf) if end is None else min(len(buf), end - base)
    while i < stop:
        op = buf[i]
        w = operand_size(op)
        if w is None:
            yield (base + i, op, b'', 'width unknown' + ('' if lenient else ' - stop'))
            if not lenient:
                return
            w = 0
        ops = buf[i + 1:i + 1 + w]
        note = _NOTE.get(op, '')
        if not note and op < 0x80:
            tbl = descriptor_table()
            if tbl is not None:
                h, fl = tbl[op]
                note = f'h=${h:04X} f=${fl:02X}'
        yield (base + i, op, ops, note)
        i += 1 + w
        if op == 0xB0:
            return


def disassemble(bank=None, path=None, base=0, start=None, end=None, lenient=False, dump_bank=None):
    if path:
        buf = pathlib.Path(path).read_bytes()
        head = f'{path} (base ${base:04X})'
    else:
        buf = bank_image(bank)
        if buf is None:
            print(f'bank ${bank:02X}: image not found ({PRISTINE})')
            return 2
        base = 0x8000 if bank == 0x82 else 0xA000
        head = f'bank ${bank:02X} (CPU ${base:04X}-${base + len(buf) - 1:04X})'
    if dump_bank:
        pathlib.Path(dump_bank).write_bytes(buf)
        print(f'wrote {len(buf)} B of {head} to {dump_bank}')
    start = base if start is None else start
    print(f'{head}  start ${start:04X}'
          + (f'  end ${end:04X}' if end is not None else ''))
    n = 0
    for addr, op, ops, note in disasm_lines(buf, base, start, end, lenient):
        txt = ' '.join(f'{b:02X}' for b in ops)
        print(f'  ${addr:04X}: {op:02X} {txt:11s} {"; " + note if note else ""}')
        n += 1
    print(f'{n} record(s)')
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--self-test', action='store_true')
    ap.add_argument('--scan', action='store_true')
    ap.add_argument('--scan-textstart', action='store_true')
    ap.add_argument('--compare', action='store_true')
    ap.add_argument('--dump', action='store_true')
    ap.add_argument('--disasm', action='store_true',
                    help='disassemble a record stream (from a bank window or a .bin file)')
    ap.add_argument('--bank', type=lambda s: int(s, 0), default=None,
                    help='bank to read from the pristine Track 2 (0x82 dispatch, 0x85 name-entry script)')
    ap.add_argument('--file', default=None, help='bank image file instead of --bank')
    ap.add_argument('--base', type=lambda s: int(s, 0), default=None,
                    help='CPU address of byte 0 of --file (default: $8000 for $82, $A000 otherwise)')
    ap.add_argument('--start', type=lambda s: int(s, 0), default=None)
    ap.add_argument('--end', type=lambda s: int(s, 0), default=None)
    ap.add_argument('--lenient', action='store_true',
                    help='keep walking past an opcode whose width is unknown')
    ap.add_argument('--dump-bank', default=None, help='also write the bank window to this file')
    a = ap.parse_args()
    if a.disasm:
        if a.file is None and a.bank is None:
            ap.error('--disasm needs --bank (0x82 / 0x85) or --file')
        base = a.base if a.base is not None else (0x8000 if a.bank == 0x82 else 0xA000)
        return disassemble(bank=a.bank, path=a.file, base=base, start=a.start, end=a.end,
                           lenient=a.lenient, dump_bank=a.dump_bank)
    if a.dump:
        dump_table()
        return 0
    if a.self_test:
        return self_test()
    if a.compare:
        compare()
        return 0
    if a.scan or a.scan_textstart:
        scan(use_textstart=a.scan_textstart)
        return 0
    ap.print_help()
    return 2


if __name__ == '__main__':
    sys.exit(main())
