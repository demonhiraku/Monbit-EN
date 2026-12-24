"""Classify a marker-less 'quarantine' block by whether its TEXT START is self-marking.

Why this exists
---------------
469 blocks are quarantined because their "head" (how many leading bytes are VM opcodes) has never been
measured. Reversing the VM for every block is expensive and was tried: an opcode-width walk to a `B0`
terminator decodes both measured controls exactly (heads 14 and 6, `markerless_heads.tsv`), but `0xB0`
is ALSO a katakana glyph code, so the walk terminates inside text — 87 of 469 "resolved" heads were
mostly junk-prefixed and unusable.

The cheaper question is whether the text start marks ITSELF:

  * a `0x1E` box marker  -> the block holds an ordinary record; the prefix before it is left untouched
                            and the existing record writer applies (no head needed)
  * an `81 97` name call -> marker-less text whose first byte is the call; body = to the `0x00`

Only blocks with neither in their first 64 bytes are true unknowns.  Measured 2026-11-30: 136 `1E`,
27 `81 97`, 306 unknown.

A hit is structural evidence, NOT proof the text is drawn — screen-check a sample before translating.

Usage
  python build/vm_head_scan.py                     # report -> build/tr/quarantine_textstart.tsv
  python build/vm_head_scan.py --self-test         # the two measured controls must resolve
"""
import argparse
import csv
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import strict_scan as S  # noqa: E402

PRISTINE = 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
LEDGER = 'build/tr/markerless_enum.tsv'
CJK = re.compile(r'[\u3040-\u30ff\u4e00-\u9fff]')


def good_tail(body, need_markup=True):
    """A message body: ends `1B` (or `00`), decodes, and holds real kana/kanji (>=4 glyphs)."""
    if not body:
        return False
    if body.endswith(b'\x1b'):
        core = body[:-1]
    elif body.endswith(b'\x00'):
        core = body[:-1]
    else:
        return False
    dec = S.decode_body(core)
    if not dec:
        return False
    return len(CJK.findall(dec)) >= 4


def find_text_start(src, off, window=64):
    """(start_offset, kind) of a self-marking text start, or (None, None)."""
    # 1) an ordinary 0x1E record inside the block
    for i in range(window):
        p = off + i
        if src[p] != 0x1E:
            continue
        end = src.find(b'\x00', p + 1, p + 200)
        if end > 0 and good_tail(src[p + 1:end]):
            return p, '1E-record'
    # 2) a marker-less body that opens with the name/entity call
    for i in range(min(window, 32)):
        p = off + i
        if src[p] == 0x81 and src[p + 1] == 0x97:
            end = src.find(b'\x00', p, p + 200)
            if end > 0 and good_tail(src[p:end]):
                return p, 'markerless-call'
    return None, None


def self_test(src):
    """The two blocks with MEASURED heads must resolve at exactly that offset."""
    cases = [(0x231AE7, 14), (0x231C16, 6)]
    bad = 0
    for off, want in cases:
        p, kind = find_text_start(src, off)
        ok = p is not None and (p - off) == want
        print(f'  {"PASS" if ok else "FAIL"}  0x{off:06X} want head {want}, got '
              f'{None if p is None else p - off} ({kind})')
        bad += not ok
    print(f'self-test: {len(cases) - bad}/{len(cases)}')
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ledger', default=LEDGER)
    ap.add_argument('--src', default=PRISTINE)
    ap.add_argument('--out', default='build/tr/quarantine_textstart.tsv')
    ap.add_argument('--self-test', action='store_true')
    a = ap.parse_args()

    src = (ROOT / a.src).read_bytes()
    if a.self_test:
        raise SystemExit(self_test(src))

    rows, seen = [], set()
    for r in csv.DictReader(open(ROOT / a.ledger, encoding='utf-8'), delimiter='\t'):
        if r['kind'] != 'quarantine':
            continue
        off = int(r['offset'], 16)
        if off in seen:
            continue
        seen.add(off)
        p, kind = find_text_start(src, off)
        entry = dict(offset=off, block_kind='quarantine', text_at='', text_kind='none',
                     head='', body_bytes='', ja='', note='no self-marking start in 64 B')
        if p is not None:
            end = src.find(b'\x00', p + 1 if kind == '1E-record' else p, p + 200)
            body = src[(p + 1 if kind == '1E-record' else p):end]
            entry.update(text_at='0x%06X' % p, text_kind=kind or '', head=p - off,
                         body_bytes=len(body),
                         ja=S.decode_body(body[:-1] if body.endswith(b'\x1b') else body) or '',
                         note='writable as ' + ('a record (prefix untouched)' if kind == '1E-record'
                                                else 'marker-less text'))
        rows.append(entry)

    out = ROOT / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, delimiter='\t', lineterminator='\n')
        w.writerow(['offset', 'block_kind', 'text_at', 'text_kind', 'head', 'body_bytes', 'ja', 'note'])
        for e in rows:
            w.writerow([('0x%06X' % e['offset']) if isinstance(e['offset'], int) else e['offset'],
                        e['block_kind'], e['text_at'], e['text_kind'], e['head'], e['body_bytes'],
                        e['ja'], e['note']])
    tally = {}
    for e in rows:
        tally[e['text_kind']] = tally.get(e['text_kind'], 0) + 1
    print(f'{len(rows)} quarantine blocks -> {tally}')
    print(f'  writable without a VM head: {tally.get("1E-record", 0) + tally.get("markerless-call", 0)}')
    print(f'  true unknowns (no self-marking start): {tally.get("none", 0)}')
    print(f'  report -> {a.out}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
