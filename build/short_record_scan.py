"""The SHORT-RECORD class: `1E <body<=8 B> 00` lines that no ledger covers.

Found 2026-11-30 by walking to an NPC: the line on screen was `モーッ！ モーモー` at `0x8D8811`, byte-identical
to the JP track (untranslated) and absent from `messages_strict.tsv` even though that ledger has 18 records in
the same 4 KB window. The record scanner drops short bodies, so an entire class of NPC barks - greetings,
interjections, monster cries - was never gated or translated.

    python build/short_record_scan.py                    # report + write the ledger
    python build/short_record_scan.py --max-body 8
    python build/short_record_scan.py --work             # one row per DISTINCT text (translation queue)

Ledger columns: offset, bytes, status(EN|JP), ja, raw_hex
Work columns  : text_id, ja, copies, bytes_max, offset_sample

Only a record that lies inside ONE sector's 2048-byte user area is listed: a raw MODE1 sector is
16 B header + user data + 288 B EDC/ECC, and `0x3625046` (`1E 6E 72 54 00`, decodes as `わんふ`) is a
pattern inside sector 24138's P-parity field - its user data is all zeros. Bytes there are checksum,
not text, and `edcre` puts them back after any write, so proposing them is proposing an untranslatable
row (`short_record_apply.py` refuses it). `--include-junk` does not override this; the skip is counted.
"""
from __future__ import annotations

import argparse
import csv
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import decode as D  # noqa: E402

TRACK = ROOT / 'build/t2_en_disc.bin'
JP = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
LEDGER = ROOT / 'build/tr/short_records.tsv'
WORK = ROOT / 'build/tr/short_records_work.tsv'
TEXT_REGION = 0x800000          # below this is boot/code; the text lives above
SECTOR = 2352                   # raw MODE1 sector: 16 B header + 2048 B user data + 288 B EDC/ECC
USER_OFF = 16
USER = 2048


def in_user_area(off: int, span: int) -> bool:
    """True if [off, off+span) lies inside ONE sector's data area (never the EDC/ECC field)."""
    s = (off - USER_OFF) // SECTOR
    start = USER_OFF + s * SECTOR
    return off >= start and off + span <= start + USER

# This game's encoding turns ARBITRARY byte pairs into kana, so "it decodes to kana" proves nothing - the
# kana is the default rendering of data. A substring test against real interjections is the only test that
# held up: measured 2026-11-30, a "kana run of 2+" rule called 359 of 487 texts real and produced invented
# translations (`はヘこナ` -> "Hey!", `ヅギ` -> "Hi"); this list calls 6 real, and they are the ones you can
# actually see in play (animal cries, a greeting).
REAL_WORDS = ("モー", "わん", "ワン", "にゃ", "ニャ", "はーい", "あいよ", "うりゃ", "ほーい", "おーう",
              "ちょぅ", "ごめん", "ありがと", "どうも", "こんにち", "やあ", "こら", "だめ", "いいえ")


def looks_real(txt: str) -> bool:
    """True only for text containing a known interjection - everything else in this class is data."""
    t = re.sub(r'\{[0-9A-Fa-f]{2}\}', '', txt)
    return any(w in t for w in REAL_WORDS)


def plausible(txt: str) -> bool:
    """Every glyph must be kana, kanji or printable ASCII once markup is removed."""
    t = re.sub(r'\{[0-9A-Fa-f]{2}\}', '', txt)
    if not t:
        return False
    for c in t:
        if ('\u3040' <= c <= '\u30ff') or ('\u4e00' <= c <= '\u9fff') or (' ' <= c <= '~'):
            continue
        return False
    return True


def decode(raw: bytes) -> str:
    return ''.join(c for _, c, _ in D.Decoder(raw).decode_range(0, len(raw)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--track', default=str(TRACK))
    ap.add_argument('--jp', default=str(JP))
    ap.add_argument('--max-body', type=int, default=8)
    ap.add_argument('--min-glyphs', type=int, default=1)
    ap.add_argument('--include-junk', action='store_true',
                    help='also list bodies that merely decode as kana (99%% of them are data)')
    ap.add_argument('--work', action='store_true')
    a = ap.parse_args()

    cur = pathlib.Path(a.track).read_bytes()
    jp = pathlib.Path(a.jp).read_bytes()
    known = {int(r['offset'], 16) for r in
             csv.DictReader(open(ROOT / 'build/messages_strict.tsv', encoding='utf-8'), delimiter='\t')}

    rows, i, parity_skip = [], jp.find(b'\x1e'), 0
    while i >= 0:
        end = jp.find(b'\x00', i + 1, i + 1 + a.max_body + 1)
        if end > i + 1 and end - i - 1 <= a.max_body and i not in known and i >= TEXT_REGION:
            raw = jp[i:end]
            txt = decode(raw)
            if plausible(txt) and len(re.sub(r'\{[0-9A-Fa-f]{2}\}', '', txt)) >= a.min_glyphs:
                # default: only real interjections. Without this the class reports 610 "untranslated" rows of
                # which ~604 are data, and a translator invents English for noise (measured 2026-11-30).
                if not a.include_junk and not looks_real(txt):
                    i = jp.find(b'\x1e', i + 1)
                    continue
                # A pattern in a sector's EDC/ECC field is checksum, not text: edcre rewrites it after any
                # write, so a row there can never be translated (0x3625046 was exactly this). Counted, not
                # silently dropped, so the number stays visible.
                if not in_user_area(i, end - i + 1):
                    parity_skip += 1
                    i = jp.find(b'\x1e', i + 1)
                    continue
                status = 'EN' if cur[i:end] != raw else 'JP'
                rows.append((i, end - i - 1, status, txt, raw.hex(' ')))
        i = jp.find(b'\x1e', i + 1)

    with LEDGER.open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, delimiter='\t', lineterminator='\n')
        w.writerow(['offset', 'bytes', 'status', 'ja', 'raw_hex'])
        for o, n, st, txt, hx in rows:
            w.writerow([f'0x{o:06X}', n, st, txt, hx])

    jp_rows = [r for r in rows if r[2] == 'JP']
    print(f'short records: {len(rows):,}  (EN {len(rows)-len(jp_rows):,} / JP {len(jp_rows):,})')
    if parity_skip:
        print(f'skipped {parity_skip} match(es) inside a sector EDC/ECC field (checksum bytes, not text)')
    print(f'-> {LEDGER.relative_to(ROOT)}')

    by_text, maxb = {}, {}
    for o, n, st, txt, hx in jp_rows:
        by_text[txt] = by_text.get(txt, 0) + 1
        maxb[txt] = max(maxb.get(txt, 0), n)
    print(f'distinct untranslated texts: {len(by_text)}')
    for txt, c in sorted(by_text.items(), key=lambda kv: -kv[1])[:12]:
        print(f'   x{c:<4} {maxb[txt]:>2}B  {txt!r}')

    if a.work:
        with WORK.open('w', encoding='utf-8', newline='') as f:
            w = csv.writer(f, delimiter='\t', lineterminator='\n')
            w.writerow(['text_id', 'ja', 'copies', 'bytes_max', 'offset_sample'])
            for k, (txt, c) in enumerate(sorted(by_text.items(), key=lambda kv: -kv[1]), 1):
                first = next(o for o, n, st, t, _ in jp_rows if t == txt)
                w.writerow([f'S{k:04d}', txt, c, maxb[txt], f'0x{first:06X}'])
        print(f'-> {WORK.relative_to(ROOT)}  ({len(by_text)} rows)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
