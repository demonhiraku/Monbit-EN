"""Find Japanese text embedded in code regions - the class the scanners cannot see.

Evidence (2026-11-30): `0x25036E` decodes to `ネロタ精ゅロゾ·18·デ＊＊{1A}警告{1B}{1B}{1A}＊＊\nバックアップ
ＲＡＭが\n初期化さ` - a real "Warning, backup RAM will be initialised" message, sitting inside a block of
opcode bytes with no `1E` record marker and no entry in any catalogue. Its translated twin sits at
`0x2503D8`. Every scanner we have walks `1E` records, marker-less bodies or 00-terminated UI tables, so text
like this is invisible: `audit_leftover_ja3.py` classes the whole region `outside-record` and the noise in
that bucket (208,826 rows) is what made the class useless.

Discriminator: consecutive KANJI. Random code, font glyphs and ECC bytes decode to kana runs all the time,
but two or more kanji in a row essentially never occur by chance - kanji lead bytes sit in `0x88-0x9F`,
which is also where opcode operands and address bytes live, yet the *pair* that decodes to a real kanji is
rare. Requiring >= 2 kanji in one 00-terminated run cuts 208k noise rows to a list a human can read.

    python build/code_embedded_scan.py                 # scan, report, write build/tr/code_embedded.tsv
    python build/code_embedded_scan.py --min-kanji 3
    python build/code_embedded_scan.py --around 0x25036E

Columns: offset, bytes, kanji, text, in_catalogue, note
"""
from __future__ import annotations

import argparse
import bisect
import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import decode as D  # noqa: E402

TRACK = ROOT / 'build/t2_en_disc.bin'
OUT = ROOT / 'build/tr/code_embedded.tsv'
TR = ROOT / 'build/tr'


def load_spans() -> list[tuple[int, int, str]]:
    """Catalogue spans that already own their bytes - a hit here is not a new find."""
    spans: list[tuple[int, int, str]] = []

    def add(path: pathlib.Path, off_col: str, len_col: str, label: str) -> None:
        if not path.exists():
            return
        for r in csv.DictReader(open(path, encoding='utf-8'), delimiter='\t'):
            try:
                off = int(r[off_col], 16)
            except (KeyError, ValueError):
                continue
            try:
                n = int(r.get(len_col) or 0)
            except ValueError:
                n = 0
            for alt in ('slot_bytes', 'src_bytes'):
                try:
                    n = max(n, int(r.get(alt) or 0))
                except ValueError:
                    pass
            if n:
                spans.append((off, off + n, label))

    add(TR / 'markerless_enum.tsv', 'offset', 'string_bytes', 'markerless')
    add(TR / 'ui_strings.tsv', 'offset', 'src_bytes', 'ui-string')
    add(ROOT / 'build/messages_strict.tsv', 'offset', 'src_bytes', 'record')
    spans.sort()
    return spans


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--track', default=str(TRACK))
    ap.add_argument('--out', default=str(OUT))
    ap.add_argument('--min-kanji', type=int, default=2)
    ap.add_argument('--min-len', type=int, default=3, help='minimum decoded characters')
    ap.add_argument('--max-len', type=int, default=512, help='cap on one run, in bytes')
    ap.add_argument('--around', default=None, help='print the run containing this hex offset')
    a = ap.parse_args()

    data = pathlib.Path(a.track).read_bytes()
    spans = load_spans()
    starts = [s for s, _, _ in spans]

    def owner(off: int) -> str:
        i = bisect.bisect_right(starts, off) - 1
        if i >= 0 and spans[i][0] <= off < spans[i][1]:
            return spans[i][2]
        return ''

    def decode_run(off: int) -> tuple[str, int]:
        end = data.find(b'\x00', off)
        if end < 0 or end == off or end - off > a.max_len:
            return '', 0
        raw = data[off:end]
        return ''.join(c for _, c, _ in D.Decoder(raw).decode_range(0, len(raw))), end - off

    KANJI = lambda ch: '\u4e00' <= ch <= '\u9fff'
    found = []
    off = 0
    n = len(data)
    while off < n:
        # a run starts right after a terminator (or at the start of the image)
        txt, blen = decode_run(off)
        if blen:
            k = sum(1 for c in txt if KANJI(c))
            if k >= a.min_kanji and len(txt) >= a.min_len and '{00}' not in txt:
                cat = owner(off)
                found.append((off, blen, k, txt, cat))
            off += blen + 1
        else:
            off += 1

    new = [f for f in found if not f[4]]
    owned = [f for f in found if f[4]]

    with pathlib.Path(a.out).open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, delimiter='\t', lineterminator='\n')
        w.writerow(['offset', 'bytes', 'kanji', 'text', 'in_catalogue', 'note'])
        for o, bl, k, txt, cat in found:
            w.writerow([f'0x{o:06X}', bl, k, txt, cat, 'already owned' if cat else 'UNOWNED'])

    print(f'runs with >= {a.min_kanji} kanji: {len(found)}  (owned {len(owned)}, UNOWNED {len(new)})')
    print(f'-> {pathlib.Path(a.out).relative_to(ROOT)}')

    if a.around:
        target = int(a.around, 16)
        hit = [f for f in found if f[0] <= target < f[0] + f[1]]
        print(f'\n-- around 0x{target:06X} --')
        for o, bl, k, txt, cat in hit or []:
            print(f'  0x{o:06X} {bl}B kanji={k} cat={cat or "UNOWNED"}')
            print(f'  {txt[:160]!r}')
        if not hit:
            print('  (no run found)')

    print('\ntop unowned by kanji count:')
    for o, bl, k, txt, cat in sorted(new, key=lambda r: (-r[2], -r[1]))[:15]:
        print(f'  0x{o:06X} {bl:>4}B kanji={k:<3} {txt[:64]!r}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
