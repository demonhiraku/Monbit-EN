"""Triage the outside-record hits from audit_leftover_ja2: which decode as real prose?

Japanese dialogue is hiragana-heavy; data that merely decodes is a high-entropy mix of rare katakana
and kanji. Score every unchanged kana segment by its hiragana share and length, dump all of them to a
TSV, and list only the prose-like ones with whether a script marker sits nearby.
"""
import csv
import pathlib
import sys
import bisect

ROOT = pathlib.Path('C:/AIProject')
sys.path.insert(0, str(ROOT / 'build'))
import strict_scan as S
import map_claim_gate as MC     # the ONE tile-map rule (guard, enumerate, map_claim gate all use it)

built = (ROOT / 'build/t2_en_dte_rec.bin').read_bytes()
prist = (ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin').read_bytes()
TEXT_END = 0xE10000
MIN_KANA = 6

rows = [ln.split('\t') for ln in (ROOT / 'build/dialogue_msg_rec.tsv')
        .read_text(encoding='utf-8').replace('\r', '').splitlines()[1:] if ln.strip()]
spans = sorted((int(r[0], 16), int(r[0], 16) + 1 + int(r[1])) for r in rows)
starts = [x[0] for x in spans]


def load_catalogue(path, size_cols, extra=0, label=None):
    """(starts, spans, labels) for a TSV catalogue, sorted by offset.

    Built once: `status()` is called per segment, so the 60 MB image is never rescanned for a lookup.
    `size_cols` are tried left to right; the first non-empty one is the body length. `extra` widens the
    span (1 for a `0x1E` record, whose leading marker belongs to the record too).
    """
    out = []
    if path.exists():
        with open(path, encoding='utf-8') as fh:
            for r in csv.DictReader(fh, delimiter='\t'):
                n = 0
                for col in size_cols:
                    if (r.get(col) or '').strip():
                        n = int(r[col])
                        break
                if n <= 0:
                    continue
                o = int(r['offset'], 16)
                out.append((o, o + n + extra,
                            label(r) if label else path.stem))
    out.sort()
    return ([a for a, _b, _l in out], [(a, b) for a, b, _l in out],
            [l for _a, _b, l in out])


# Marker-less bodies: no `0x1E` anywhere, so `strict_scan` cannot see them. `slot_bytes` is the whole
# writable slot (head + text); `string_bytes` is the fallback for rows that only carry the text length.
ML = load_catalogue(ROOT / 'build/tr/markerless_enum.tsv', ('slot_bytes', 'string_bytes'),
                    label=lambda r: 'markerless-' + ((r.get('kind') or '').strip() or 'plain'))
# `00`-terminated UI strings packed in tables (menus, commands, error text).
UI = load_catalogue(ROOT / 'build/tr/ui_strings.tsv', ('src_bytes',),
                    label=lambda r: 'ui-string')
# The `0x1E` record set itself: anything left in one is a record, not "outside" a record.
REC = load_catalogue(ROOT / 'build/messages_strict.tsv', ('src_bytes',), extra=1,
                     label=lambda r: 'record')
# Evidenced non-text (code, tables, graphics): its bytes ship as the JP bytes on purpose (voice_pristine).
_nt = sorted((int(f[0], 16), int(f[0], 16) + int(f[1])) for f in
             (ln.split('\t') for ln in (ROOT / 'build/tr/nontext_records.tsv').read_text(encoding='utf-8').splitlines()
              if ln.strip() and not ln.startswith('#')))
NT = ([a for a, _b in _nt], _nt, ['non-text'] * len(_nt))


def _hit(cat, s, e):
    cstarts, cspans, labels = cat
    k = bisect.bisect_right(cstarts, s) - 1
    for j in range(max(0, k), min(len(cspans), k + 2)):
        a, b = cspans[j]
        if not (e <= a or s >= b):
            return labels[j]
    return None


def status(s, e):
    # Most specific catalogue first: a marker-less body / UI string is a body in its own right, and a
    # corpus row is a subset of the `0x1E` record set, so `record` must come after both.
    hit = _hit(NT, s, e)
    if hit:
        return hit
    hit = _hit(ML, s, e)
    if hit:
        return hit
    hit = _hit(UI, s, e)
    if hit:
        return hit
    k = bisect.bisect_right(starts, s) - 1
    for j in range(max(0, k - 2), min(len(spans), k + 2)):
        a, b2 = spans[j]
        if not (e <= a or s >= b2):
            return 'in-corpus-row'
    hit = _hit(REC, s, e)
    if hit:
        return hit
    return 'outside-record'


def decode_map(body):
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
            ch, n = '\u00b7', 1
        out.append((ch, i, n))
        i += n
    return out


def hib(ch):
    return '\u3041' <= ch <= '\u309f'


def jp(ch):
    return '\u3040' <= ch <= '\u30ff' or '\u4e00' <= ch <= '\u9fff'


hits, i = [], 0
while i < TEXT_END:
    if built[i] != prist[i]:
        i += 1
        continue
    j = i
    while j < TEXT_END and built[j] == prist[j]:
        j += 1
    seg = []
    for ch, off, n in decode_map(built[i:j]) + [('\u00b7', j - i, 1)]:
        if jp(ch):
            seg.append((ch, off, n))
            continue
        if len(seg) >= MIN_KANA:
            s = i + seg[0][1]
            e = i + seg[-1][1] + seg[-1][2]
            txt = ''.join(c for c, _o, _n in seg)
            # The elder scene's BG TILE MAP decodes as kana and is NOT text. Dropping it from the
            # ledger (S5) would otherwise re-book its row here as one more "outside-record" segment
            # (measured s43: C7 7043 -> 7044). Test the PINNED map region, not is_tile_map: a kana
            # SEGMENT is not a body, and the shape rule also matches 2,690 table segments whose
            # second lane is constant (measured) - using it here would silently shrink C7 by 2,691.
            usa, ueb = MC.raw2ud(s), MC.raw2ud(e - 1)
            in_map = (usa is not None and ueb is not None
                      and usa < MC.MAP_UD + MC.MAP_ROWS * MC.MAP_STRIDE and ueb >= MC.MAP_UD)
            # EDC/ECC and header bytes are not game data. They equal JP whenever the sector does, so restoring a
            # sector used to add "kana" here (2026-12-18: +3, all in the checksum area).
            in_frame = not any(16 <= x % 2352 < 2064 for x in range(s, e))
            if not in_map and not in_frame:
                hits.append((s, e, txt, status(s, e)))
        seg = []
    i = j

with open(ROOT / 'build/tr/_audit_segments.tsv', 'w', encoding='utf-8', newline='\n') as fh:
    fh.write('offset\tbytes\tstatus\ttext\n')
    for s, e, t, st in hits:
        fh.write(f'0x{s:06X}\t{e - s}\t{st}\t{t}\n')

out = [h for h in hits if h[3] == 'outside-record']
prose = []
for s, e, t, _st in out:
    hib_n = sum(1 for c in t if hib(c))
    frac = hib_n / len(t)
    near = built[max(0, s - 48):s].find(b'\x1e') >= 0 or built[e:e + 48].find(b'\x1e') >= 0
    if frac >= 0.6 and len(t) >= 12:
        prose.append((s, e, t, frac, near))
print(f'{len(out)} outside-record kana segments; {len(prose)} are hiragana-heavy prose (>=12 chars)')
print(f'{"addr":<11}{"len":>5}{"hib":>6}  {"script?":<8}text')
for s, e, t, frac, near in prose[:60]:
    print(f'0x{s:06X} {e - s:5d}{frac:6.2f}  {"yes" if near else "no":<8}{t[:56]}')
if len(prose) > 60:
    print(f'... {len(prose) - 60} more prose-like segments')
allhits = len(hits)
print(f'\n(all {allhits} segments dumped -> build/tr/_audit_segments.tsv)')
