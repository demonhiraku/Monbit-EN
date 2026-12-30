"""VRAM write attribution from a Geargrafx trace: WHO wrote each VRAM word, in what order.

A VRAM breakpoint says that a word changed, never who wrote it or when relative to the other writers.
The trace has both halves on separate lines: CPU instruction lines carry `bank:PC`, VDC lines carry the
register write. This pairs every VRAM data write with the CPU instruction that issued it, keeps the VDC
address latch (MAWR + the CR increment width), expands VRAM-to-VRAM DMA into a block, and answers
"what was the LAST write to these VRAM words before the first palette write" (the hook site for
NAME-BANNER-1 / NAME-FADE-1, `tr/vdc_write_attr_s50.md`).

Trace lines it reads (Geargrafx 1.8.9, as exported; a 6-digit sequence number and/or an
`@cycles [+delta]` prefix may lead the line; CRLF is fine):
    000001 80:4513  A:04 X:01 Y:00 S:F5  nvtbdIzC  LDA $2678                AD 78 26
      [MPR]   TAM     Mask:$10  MPR4:$82->$82  Logical:$8000-$9FFF  Physical:$104000
      [VDC1]  REG       MAWR($00) LSB:$12  Value:$0212
      [VDC1]  REG       VWR($02) MSB:$01  Value:$01EA          <- the MSB write commits the word
      [VDC1]  REG       CR($05) MSB:$08  Value:$088C          <- bits 11-12 = increment 1/32/64/128
      [VDC1]  VRAM DMA  START  Src:$1000  Dst:$2000  Words:256  DCR:$0000
      [VCE]  COLOR    Addr:$001  Value:$1FF

  python build/tr/vdc_write_attr.py TRACE.txt                                   # summary of every writer
  python build/tr/vdc_write_attr.py TRACE.txt --range 0108-0117 --until vce-nonblack
  python build/tr/vdc_write_attr.py TRACE.txt --range 0108-0117 --range 19B0-1A4F --range 1000-100F \
        --until vce-nonblack --state build/states_in/jp_nameentry_pre.ggs --name banner_jp
  python build/tr/vdc_write_attr.py TRACE.txt --rows ...     # also print every in-range write
  python build/tr/vdc_write_attr.py --selftest

Ranges are VRAM WORD addresses (BAT words or pattern words), inclusive, hex. `--until` is
`vce-color` (first [VCE] COLOR line) or `vce-nonblack` (first one with a non-zero value). If the
boundary never appears the run FAILS (exit 2): the window was too short or the trace was truncated,
and "the last writer" would be a lie. With `--name N`, writes `tr/trace_attr/N.tsv` and `N.json`.

Limits, stated: bank/MPR come from `[MPR] TAM` lines; until the first one, MPR is `?` unless
`--state` (the state the trace started from) or `--mpr` supplies it. The call chain is rebuilt from
JSR/BSR/RTS/RTI lines and is best effort across interrupts. VRAM *reads* (VRR) only move the read
latch, which this ignores.
"""
import argparse
import collections
import json
import pathlib
import re
import struct
import sys

HERE = pathlib.Path(__file__).resolve().parent

PREFIX = re.compile(r'^\s*(?:@(?P<cyc>\d+)\s+(?:\+\d+\s+)?)?(?:(?P<seq>\d{4,})\s+)?')
CPU = re.compile(r'^(?P<bank>[0-9A-Fa-f]{2}):(?P<pc>[0-9A-Fa-f]{4})\s+A:(?P<a>[0-9A-Fa-f]{2})\s+X:[0-9A-Fa-f]{2}'
                 r'\s+Y:[0-9A-Fa-f]{2}\s+S:(?P<s>[0-9A-Fa-f]{2})\s+\S+\s+(?P<mn>[A-Z]{3})\b(?P<ops>[^\n]*)')
TAM = re.compile(r'\[MPR\]\s+TAM\s+Mask:\$(?P<mask>[0-9A-Fa-f]{2})\s+(?P<body>.*)')
TAM_SET = re.compile(r'MPR(?P<i>\d):\$[0-9A-Fa-f]{2}->\$(?P<v>[0-9A-Fa-f]{2})')
VREG = re.compile(r'\[(?P<vdc>VDC\d?)\]\s+REG\s+(?P<name>\w+)\(\$(?P<r>[0-9A-Fa-f]{2})\)\s+(?P<half>LSB|MSB|Write):'
                  r'\$(?P<b>[0-9A-Fa-f]{2})\s+Value:\$(?P<v>[0-9A-Fa-f]{4})')
VDMA = re.compile(r'\[(?P<vdc>VDC\d?)\]\s+VRAM DMA\s+START\s+Src:\$(?P<src>[0-9A-Fa-f]+)\s+Dst:\$(?P<dst>[0-9A-Fa-f]+)'
                  r'\s+Words:(?P<n>\d+)(?:\s+DCR:\$(?P<dcr>[0-9A-Fa-f]+))?')
VCE = re.compile(r'\[VCE\]\s+COLOR\s+Addr:\$(?P<a>[0-9A-Fa-f]+)\s+Value:\$(?P<v>[0-9A-Fa-f]+)')
INC = {0: 1, 1: 32, 2: 64, 3: 128}
GUARD = bytes.fromhex('C2A9B085F8')          # $A255 in bank $85 = the name-entry buffer clear


def parse_range(s):
    a, _, b = s.partition('-')
    lo = int(a, 16)
    return lo, int(b, 16) if b else lo


class Attr:
    def __init__(self, ranges=(), mpr=None):
        self.ranges = list(ranges)
        self.mpr = list(mpr) if mpr else [None] * 8
        self.cpu = None                 # (seq, bank, pc, mnemonic)
        self.stack = []                 # best-effort return chain: [(bank, pc)]
        self.vdc = collections.defaultdict(lambda: {'mawr': 0, 'cr': 0, 'src': 0, 'dst': 0})
        self.writes = []                # every VRAM word write (all addresses)
        self.boundary = {}              # 'vce-color' / 'vce-nonblack' -> seq
        self.lines = 0
        self.last_seq = None

    def in_range(self, addr):
        return not self.ranges or any(lo <= addr <= hi for lo, hi in self.ranges)

    def ctx(self):
        c = self.cpu or (None, None, None, None)
        top = self.stack[-1] if self.stack else None
        return {'pc_seq': c[0], 'bank': c[1], 'pc': c[2],
                'routine': ('%04X' % top[2]) if top and top[2] is not None else None,
                'mpr': ['%02X' % m if m is not None else '?' for m in self.mpr],
                'chain': ['%02X:%04X' % b[:2] for b in self.stack[-4:]][::-1]}

    def emit(self, seq, cyc, addr, value, kind, vdc):
        rec = {'seq': seq, 'cycles': cyc, 'vram': addr & 0xFFFF, 'value': value, 'kind': kind, 'vdc': vdc}
        rec.update(self.ctx())
        self.writes.append(rec)

    def feed(self, raw, n):
        self.lines += 1
        line = raw.rstrip('\r\n')
        m = PREFIX.match(line)
        seq = int(m.group('seq')) if m.group('seq') else n
        cyc = int(m.group('cyc')) if m.group('cyc') else None
        body = line[m.end():].strip()
        self.last_seq = seq
        c = CPU.match(body)
        if c:
            bank, pc, mn = int(c.group('bank'), 16), int(c.group('pc'), 16), c.group('mn')
            self.cpu = (seq, bank, pc, mn)
            if mn in ('JSR', 'BSR'):
                tg = re.search(r'\$([0-9A-Fa-f]{4})', c.group('ops'))
                self.stack.append((bank, pc, int(tg.group(1), 16) if tg else None))
                del self.stack[:-64]
            elif mn in ('RTS', 'RTI') and self.stack:
                self.stack.pop()
            return
        t = TAM.search(body)
        if t:
            for s in TAM_SET.finditer(t.group('body')):
                self.mpr[int(s.group('i'))] = int(s.group('v'), 16)
            return
        r = VREG.search(body)
        if r:
            st = self.vdc[r.group('vdc')]
            reg, half, val = int(r.group('r'), 16), r.group('half'), int(r.group('v'), 16)
            if reg == 0x00:
                st['mawr'] = val
            elif reg == 0x05:
                st['cr'] = val
            elif reg == 0x10:
                st['src'] = val
            elif reg == 0x11:
                st['dst'] = val
            elif reg == 0x02 and half in ('MSB', 'Write'):
                self.emit(seq, cyc, st['mawr'], val, 'word', r.group('vdc'))
                st['mawr'] = (st['mawr'] + INC[(st['cr'] >> 11) & 3]) & 0xFFFF
            return
        d = VDMA.search(body)
        if d:
            dst, nwords = int(d.group('dst'), 16), int(d.group('n'))
            dcr = int(d.group('dcr') or '0', 16)
            step = -1 if dcr & 0x08 else 1          # DCR bit 3 = destination decrement
            for i in range(nwords):
                self.emit(seq, cyc, dst + step * i, None, 'dma', d.group('vdc'))
            return
        v = VCE.search(body)
        if v:
            self.boundary.setdefault('vce-color', seq)
            if int(v.group('v'), 16) != 0:
                self.boundary.setdefault('vce-nonblack', seq)


def blocks(writes):
    """Group consecutive writes from one writer into runs. A writer is the routine the innermost JSR
    entered (a stamp stores from four different PCs but is one routine) plus the write kind, so a DMA
    block never merges into the CPU writes before it."""
    out = []
    for w in writes:
        b = out[-1] if out else None
        key = (w['kind'], w['routine'] or fmt_pc(w))
        if b and b['key'] == key and w['seq'] - b['last_seq'] < 400:
            b['count'] += 1
            b['hi'] = max(b['hi'], w['vram'])
            b['lo'] = min(b['lo'], w['vram'])
            b['values'].add(w['value'])
            b['last_seq'] = w['seq']
        else:
            out.append({'key': key, 'routine': w['routine'], 'pc': w['pc'], 'bank': w['bank'],
                        'first_seq': w['seq'], 'last_seq': w['seq'],
                        'lo': w['vram'], 'hi': w['vram'], 'count': 1, 'values': {w['value']},
                        'chain': w['chain'], 'mpr': w['mpr'], 'kind': w['kind']})
    for b in out:
        nv = len(b['values'])
        b['shape'] = 'fill' if b['count'] > 8 and nv == 1 else ('dma' if b['kind'] == 'dma' else 'copy/stamp')
        b['values'] = nv
        b['key'] = list(b['key'])
    return out


def fmt_pc(r):
    if r.get('pc') is None:
        return '??:????'
    return '%02X:%04X' % (r['bank'], r['pc'])


def guard_bytes(state, mpr5):
    """Bytes at $A255 in CD-RAM bank MPR5, read from the state the trace started from."""
    if not state or mpr5 in (None, '?'):
        return None
    bank = int(mpr5, 16) if isinstance(mpr5, str) else mpr5
    if not 0x80 <= bank <= 0x87:
        return None
    b = pathlib.Path(state).read_bytes()
    o = 0x15 + 0x8000
    n = struct.unpack_from('<I', b, o)[0]
    cd = b[o + 4:o + 4 + n]
    p = (bank - 0x80) * 0x2000 + 0x255
    return cd[p:p + len(GUARD)]


def analyse(path, ranges=(), until=None, mpr=None, state=None):
    if state and not mpr:
        mpr = list(pathlib.Path(state).read_bytes()[0x0D:0x15])
    a = Attr(ranges, mpr)
    with open(path, encoding='latin-1', errors='replace') as f:
        for n, raw in enumerate(f):
            a.feed(raw, n)
    sel = [w for w in a.writes if a.in_range(w['vram'])]
    res = {'trace': str(path), 'lines': a.lines, 'last_seq': a.last_seq,
           'ranges': ['%04X-%04X' % r for r in a.ranges], 'vram_writes_total': len(a.writes),
           'in_range': len(sel), 'boundary': a.boundary}
    per_pc = collections.Counter(fmt_pc(w) for w in sel)
    res['per_pc'] = dict(sorted(per_pc.items(), key=lambda kv: (-kv[1], kv[0])))
    res['first'] = sel[0] if sel else None
    res['last'] = sel[-1] if sel else None
    res['blocks'] = blocks(sel)
    if until:
        bseq = a.boundary.get(until)
        res['until'] = until
        if bseq is None:
            res['error'] = (f'no {until} line in the trace (last seq {a.last_seq}): the window is too short or '
                            f'the trace was truncated - no "last writer" can be claimed')
            return res, sel
        before = [w for w in sel if w['seq'] < bseq]
        res['boundary_seq'] = bseq
        res['last_before'] = before[-1] if before else None
        res['after_boundary'] = sum(1 for w in sel if w['seq'] > bseq)
        cands, seen = [], set()
        for w in reversed(before):
            k = fmt_pc(w)
            if k not in seen:
                seen.add(k)
                g = guard_bytes(state, w['mpr'][5])
                cands.append({'pc': k, 'routine': w['routine'], 'seq': w['seq'], 'vram': '%04X' % w['vram'], 'mpr5': w['mpr'][5],
                              'chain': w['chain'],
                              'a255': g.hex(' ') if g is not None else None,
                              'a255_is_name_entry': (g == GUARD) if g is not None else None})
            if len(cands) == 4:
                break
        res['candidates'] = cands
    return res, sel


def write_outputs(name, res, sel):
    out = HERE / 'trace_attr'
    out.mkdir(exist_ok=True)
    with open(out / f'{name}.tsv', 'w', encoding='utf-8', newline='\n') as f:
        f.write('seq\tcycles\tvram\tvalue\tkind\tpc\tchain\tmpr4\tmpr5\n')
        for w in sel:
            f.write(f"{w['seq']}\t{w['cycles'] if w['cycles'] is not None else ''}\t{w['vram']:04X}\t"
                    f"{'' if w['value'] is None else '%04X' % w['value']}\t{w['kind']}\t{fmt_pc(w)}\t"
                    f"{' '.join(w['chain'])}\t{w['mpr'][4]}\t{w['mpr'][5]}\n")
    (out / f'{name}.json').write_text(json.dumps(res, indent=1, sort_keys=True, default=str) + '\n',
                                      encoding='utf-8')
    return out / f'{name}.tsv', out / f'{name}.json'


def report(res, sel, rows=False):
    print(f"trace {res['trace']}: {res['lines']:,} lines, {res['vram_writes_total']:,} VRAM word writes, "
          f"{res['in_range']:,} in {', '.join(res['ranges']) or 'all VRAM'}")
    if rows:
        for w in sel:
            print(f"  {w['seq']:>9}  {w['vram']:04X}  {'----' if w['value'] is None else '%04X' % w['value']}"
                  f"  {w['kind']:4}  {fmt_pc(w)}  MPR4/5 {w['mpr'][4]}/{w['mpr'][5]}  {' < '.join(w['chain'])}")
    if not sel:
        print('  0 writes to the selected range in this trace.')
    print('writer runs (consecutive writes from one routine):')
    for b in res['blocks'][:40]:
        r = f"in ${b['routine']}" if b['routine'] else 'no caller'
        print(f"  seq {b['first_seq']:>9}-{b['last_seq']:<9} {('%02X:%04X' % (b['bank'], b['pc'])) if b['pc'] is not None else '??:????'} ({r})"
              f"  {b['count']:>5} words  {b['lo']:04X}-{b['hi']:04X}  {b['shape']:10}  via {' < '.join(b['chain'])}")
    if len(res['blocks']) > 40:
        print(f"  ... {len(res['blocks']) - 40} more runs (see --name output)")
    print('per PC:', ', '.join(f'{k} x{v}' for k, v in list(res['per_pc'].items())[:12]))
    if 'until' in res:
        if 'error' in res:
            print('FAIL:', res['error'])
            return
        lb = res['last_before']
        print(f"boundary {res['until']} at seq {res['boundary_seq']}; in-range writes after it: {res['after_boundary']}")
        if lb:
            print(f"LAST write before it: seq {lb['seq']}  VRAM {lb['vram']:04X}  PC {fmt_pc(lb)}  "
                  f"MPR4/5 {lb['mpr'][4]}/{lb['mpr'][5]}  via {' < '.join(lb['chain'])}")
        else:
            print('no in-range write before the boundary')
        for c in res['candidates']:
            g = '' if c['a255'] is None else (f"  $A255={c['a255']} ({'name-entry' if c['a255_is_name_entry'] else 'NOT name-entry'})")
            print(f"  candidate {c['pc']} in ${c['routine']} (seq {c['seq']}, VRAM {c['vram']}, MPR5 {c['mpr5']}) via {' < '.join(c['chain'])}{g}")


SAMPLE = """000000 80:4224  A:00 X:00 Y:00 S:F0  nvtbdIzc  STA $0000                8D 00 00
000001   [VDC1]  REG       CR($05) MSB:$00  Value:$0000
000002   [VDC1]  REG       MAWR($00) LSB:$00  Value:$0000
000003   [VDC1]  REG       MAWR($00) MSB:$00  Value:$0000
{fill}
@000000001000 +12 {s0} 80:4250  A:00 X:00 Y:00 S:F0  nvtbdIzc  STA $0000                8D 00 00
{s1}   [VDC1]  REG       MAWR($00) LSB:$08  Value:$0108
{s2}   [VDC1]  REG       MAWR($00) MSB:$01  Value:$0108
{copy}
{s3}   [MPR]   TAM     Mask:$20  MPR5:$83->$85  Logical:$A000-$BFFF  Physical:$10A000
{s4} 80:5600  A:00 X:00 Y:00 S:F0  nvtbdIzc  JSR $565F                20 5F 56
{s5}   [VDC1]  REG       MAWR($00) LSB:$B0  Value:$19B0
{stamp}
{s6}   [VDC1]  VRAM DMA  START  Src:$3000  Dst:$1000  Words:16  DCR:$0000
{s7}   [VCE]  COLOR    Addr:$000  Value:$000
{s8}   [VCE]  COLOR    Addr:$001  Value:$1FF
{s9}   [VDC1]  REG       MAWR($00) LSB:$15  Value:$0115
{s10} 80:6000  A:00 X:00 Y:00 S:F0  nvtbdIzc  STA $0003                8D 03 00
{s11}   [VDC1]  REG       VWR($02) MSB:$01  Value:$0100
"""


def _sample():
    lines, seq = [], [4]

    def nx():
        seq[0] += 1
        return '%06d' % seq[0]
    fill = []
    for i in range(2048):
        fill.append(f'{nx()} 80:4240  A:00 X:00 Y:00 S:F0  nvtbdIzc  STA $0003                8D 03 00')
        fill.append(f'{nx()}   [VDC1]  REG       VWR($02) MSB:$01  Value:$0180')
    sub = {'fill': '\n'.join(fill)}
    sub['s0'] = nx()
    sub['s1'], sub['s2'] = nx(), nx()
    copy = []
    for i in range(16):
        copy.append(f'{nx()} 80:42C0  A:00 X:00 Y:00 S:F0  nvtbdIzc  STA $0003                8D 03 00')
        copy.append(f'{nx()}   [VDC1]  REG       VWR($02) MSB:$F1  Value:$F1{0x40 + i:02X}')
    sub['copy'] = '\n'.join(copy)
    sub['s3'], sub['s4'], sub['s5'] = nx(), nx(), nx()
    stamp = []
    for i in range(4):
        stamp.append(f'{nx()} 80:56D7  A:00 X:00 Y:00 S:F0  nvtbdIzc  STA $0003                8D 03 00')
        stamp.append(f'{nx()}   [VDC1]  REG       VWR($02) MSB:$00  Value:$00{i:02X}')
    sub['stamp'] = '\n'.join(stamp)
    for k in ('s6', 's7', 's8', 's9', 's10', 's11'):
        sub[k] = nx()
    return SAMPLE.format(**sub).replace('\n', '\r\n')


def selftest():
    import tempfile
    ok = True

    def check(cond, msg):
        nonlocal ok
        print(('PASS ' if cond else 'FAIL ') + msg)
        ok &= bool(cond)
    with tempfile.TemporaryDirectory() as td:
        p = pathlib.Path(td) / 't.txt'
        p.write_text(_sample(), encoding='latin-1', newline='')
        res, sel = analyse(p)
        b = res['blocks']
        check(b[0]['count'] == 2048 and b[0]['shape'] == 'fill' and b[0]['lo'] == 0 and b[0]['hi'] == 0x7FF
              and b[0]['pc'] == 0x4240, 'fill: 2,048 words from one PC at MAWR 0, one value')
        check(b[1]['count'] == 16 and b[1]['lo'] == 0x108 and b[1]['hi'] == 0x117 and b[1]['shape'] == 'copy/stamp',
              'row copy: 16 words $0108-$0117 with MAWR auto-increment')
        check(b[2]['count'] == 4 and b[2]['lo'] == 0x19B0 and b[2]['mpr'][5] == '85', 'stamp: 4 words at $19B0, MPR5 $85 from TAM')
        check(b[3]['kind'] == 'dma' and b[3]['count'] == 16 and b[3]['lo'] == 0x1000, 'VRAM DMA expands to its 16 words')
        check(sel[2048 + 16]['cycles'] is None and any(w['cycles'] is None for w in sel), 'cycle prefix optional')
        res2, _ = analyse(p, [parse_range('0108-0117')], until='vce-nonblack')
        check(res2['last_before']['vram'] == 0x117 and res2['last_before']['pc'] == 0x42C0,
              'boundary: last in-range writer before the first non-black colour = the row copy')
        check(res2['after_boundary'] == 1, 'the write after the boundary is counted, not used')
        res3, _ = analyse(p, [parse_range('0108-0117')], until='vce-color')
        check(res3['boundary_seq'] < res2['boundary_seq'], 'vce-color stops at the first COLOR line (black)')
        res4, sel4 = analyse(p, [parse_range('7000-70FF')])
        check(res4['in_range'] == 0 and sel4 == [], 'negative: an unwritten range reports 0 writes')
        t2 = pathlib.Path(td) / 'trunc.txt'
        t2.write_text(_sample().split('[VCE]')[0].rsplit('\n', 1)[0], encoding='latin-1')
        res5, _ = analyse(t2, [parse_range('0108-0117')], until='vce-nonblack')
        check('error' in res5, 'truncated trace (no boundary) FAILS instead of naming a last writer')
        j1 = json.dumps(analyse(p, [parse_range('0108-0117')], until='vce-nonblack')[0], sort_keys=True, default=str)
        j2 = json.dumps(analyse(p, [parse_range('0108-0117')], until='vce-nonblack')[0], sort_keys=True, default=str)
        check(j1 == j2, 'deterministic JSON')
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('trace', nargs='?')
    ap.add_argument('--range', action='append', default=[], help='VRAM word range, hex, e.g. 0108-0117')
    ap.add_argument('--until', choices=('vce-color', 'vce-nonblack'))
    ap.add_argument('--state', help='the .ggs the trace started from (initial MPR + $A255 guard bytes)')
    ap.add_argument('--mpr', help='initial MPR0-7 as 8 hex bytes, e.g. "FF F8 80 81 82 85 86 00"')
    ap.add_argument('--name', help='write tr/trace_attr/NAME.tsv + .json')
    ap.add_argument('--rows', action='store_true', help='print every in-range write')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.trace:
        ap.error('a trace file is required')
    mpr = [int(x, 16) for x in a.mpr.split()] if a.mpr else None
    res, sel = analyse(a.trace, [parse_range(r) for r in a.range], a.until, mpr, a.state)
    report(res, sel, a.rows)
    if a.name:
        for p in write_outputs(a.name, res, sel):
            print('wrote', p)
    return 2 if 'error' in res else 0


if __name__ == '__main__':
    sys.exit(main())
