"""Leftover-Japanese audit, per kana SEGMENT (not per unchanged run).

Every byte region that is unchanged from the pristine track is decoded with build/jp_left.tbl; each
maximal kana-rich segment inside it is reported with its offset and classified against the row set:

  in-corpus-row      we wrote this slot and it still decodes to Japanese  -> defect
  in-uncovered       one of the 17 records we know we cannot write        -> known
  outside-record     no 0x1E..0x00 record here: menus, name tables, a second copy of the script,
                     or data that happens to decode                        -> needs a human read
"""
import pathlib
import sys
import bisect

ROOT = pathlib.Path('C:/AIProject')
sys.path.insert(0, str(ROOT / 'build'))
import strict_scan as S

built = (ROOT / 'build/t2_en_dte_rec.bin').read_bytes()
prist = (ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin').read_bytes()
TEXT_END = 0xE10000
MIN_KANA = 6


def decode_map(body):
    """[(char, byte_off, byte_len)] so a segment can be mapped back to file offsets."""
    out, i = [], 0
    while i < len(body):
        b = body[i]
        if 0x81 <= b <= 0x9F and i + 1 < len(body):
            try:
                ch, n = body[i:i + 2].decode('shift_jis'), 2
            except Exception:
                ch, n = '\u9f8d', 2
        elif b in S.CODE:
            ch, n = S.CODE[b], 1
        elif b in S.MARKUP:
            ch, n = S.MARKUP[b], 1
        else:
            ch, n = '\u00b7', 1          # placeholder, never kana
        out.append((ch, i, n))
        i += n
    return out


def jp(ch):
    return '\u3040' <= ch <= '\u30ff' or '\u4e00' <= ch <= '\u9fff'


rows = [ln.split('\t') for ln in (ROOT / 'build/dialogue_msg_rec.tsv')
        .read_text(encoding='utf-8').replace('\r', '').splitlines()[1:] if ln.strip()]
spans = sorted((int(r[0], 16), int(r[0], 16) + 1 + int(r[1])) for r in rows)
starts = [x[0] for x in spans]
unc = []
p = ROOT / 'build/_audit_uncovered.tsv'
if p.exists():
    unc = sorted(int(ln.split('\t')[0], 16) for ln in
                 p.read_text(encoding='utf-8').replace('\r', '').splitlines()[1:] if ln.strip())


def status(s, e):
    k = bisect.bisect_right(starts, s) - 1
    for j in range(max(0, k - 2), min(len(spans), k + 2)):
        a, b2 = spans[j]
        if not (e <= a or s >= b2):
            return 'in-corpus-row'
    k = bisect.bisect_right(unc, s) - 1
    for j in range(max(0, k - 1), min(len(unc), k + 2)):
        if unc[j] <= s < unc[j] + 0x200:
            return 'in-uncovered'
    return 'outside-record'


hits = []
i = 0
while i < TEXT_END:
    if built[i] != prist[i]:
        i += 1
        continue
    j = i
    while j < TEXT_END and built[j] == prist[j]:
        j += 1
    cm = decode_map(built[i:j])
    seg = []
    for ch, off, n in cm + [('\u00b7', j - i, 1)]:
        if jp(ch):
            seg.append((ch, off, n))
            continue
        if len(seg) >= MIN_KANA:
            s = i + seg[0][1]
            e = i + seg[-1][1] + seg[-1][2]
            txt = ''.join(c for c, _o, _n in seg)
            hits.append((s, e, txt, status(s, e)))
        seg = []
    i = j

tot = {}
for s, e, txt, st in hits:
    tot.setdefault(st, [0, 0])
    tot[st][0] += 1
    tot[st][1] += e - s
print(f'{len(hits)} kana segments (>= {MIN_KANA} kana) inside text unchanged from the pristine track')
for st, (n, b) in sorted(tot.items()):
    print(f'  {st:<18}{n:5d} segments  {b:6d} B')

for st in ('in-corpus-row', 'in-uncovered', 'outside-record'):
    items = [(s, e, t) for s, e, t, k in hits if k == st]
    if not items:
        continue
    print(f'\n=== {st}: {len(items)} segments')
    for s, e, t in items[:40]:
        print(f'  0x{s:06X} {e - s:4d}B  {t[:58]}')
    if len(items) > 40:
        print(f'  ... {len(items) - 40} more')
