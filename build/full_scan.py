"""Inventory EVERY message body in the track-2 image, not just the ones the corpus knows.

The 1,416-row corpus was built from a subset; scanning the image for `0x1E <body> 0x00` blocks that
decode cleanly in the game's hybrid encoding (single-byte kana + SJIS kanji + markup) finds thousands
more. This tool writes the complete list and marks which rows are already in the corpus.

Usage:
  python build/full_scan.py [--bin ...] [--out build/messages_full.tsv] [--min 6]
Output TSV: offset  src_bytes  in_corpus  ja
"""
import argparse
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).parent.parent
TABLE = json.loads((ROOT / 'build/table.json').read_text(encoding='utf-8'))

CODE = {}
for _grp in ('hiragana', 'katakana'):
    for _k, _v in TABLE[_grp].items():
        _c = int(_k, 16)
        if _v.get('char') and _c not in CODE:
            CODE[_c] = _v['char']
MARKUP = {0x0D: chr(92) + 'n', 0x1A: '{1A}', 0x1B: '{1B}', 0x1E: '{1E}',
          0x1C: '？', 0x1D: 'ー', 0x20: 'ぁ'}


def decode_body(body):
    """Hybrid decode; returns None if any byte is not kana / markup / a valid SJIS pair."""
    out, i, n = [], 0, len(body)
    while i < n:
        b = body[i]
        if 0x81 <= b <= 0x9F and i + 1 < n:
            try:
                out.append(body[i:i + 2].decode('shift_jis'))
                i += 2
                continue
            except Exception:
                return None
        if b in CODE:
            out.append(CODE[b])
            i += 1
            continue
        if b in MARKUP:
            out.append(MARKUP[b])
            i += 1
            continue
        return None
    return ''.join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin', default='Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin')
    ap.add_argument('--out', default='build/messages_full.tsv')
    ap.add_argument('--corpus', default='build/dialogue_msg.tsv')
    ap.add_argument('--min', type=int, default=6)
    a = ap.parse_args()

    img = pathlib.Path(a.bin).read_bytes()
    corpus = {}
    for ln in pathlib.Path(a.corpus).read_text(encoding='utf-8').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) > 3:
            corpus[int(f[0], 16)] = f[3]

    rows = []
    i = img.find(b'\x1e')
    while i >= 0:
        end = img.find(b'\x00', i + 1, i + 900)
        if end > 0:
            body = img[i + 1:end]
            txt = decode_body(body) if len(body) >= a.min else None
            if txt is not None:
                kana = sum(1 for ch in txt if '\u3040' <= ch <= '\u30ff' or '\u4e00' <= ch <= '\u9fff')
                # structure filter: a real message body ends with the 0x1B markup byte, or is a
                # multi-line block. Random data decodes as kana often enough that kana count alone
                # is not evidence (8-byte "ザんぜュカじドギ" is noise).
                structured = body[-1] == 0x1B or (body.count(0x0D) >= 2 and kana >= 10)
                if kana >= a.min and structured:
                    rows.append((i, len(body), 'yes' if i in corpus else 'no', txt))
                    i = img.find(b'\x1e', end + 1)   # resume at the NEXT marker, never mid-body
                    continue
        i = img.find(b'\x1e', i + 1)

    out = pathlib.Path(a.out)
    with open(out, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('offset\tsrc_bytes\tin_corpus\tja\n')
        for off, n, flag, txt in rows:
            fh.write(f'0x{off:06X}\t{n}\t{flag}\t{txt}\n')

    inside = sum(1 for r in rows if r[2] == 'yes')
    print(f'{len(rows)} message bodies; {inside} in the corpus, {len(rows) - inside} not')
    print(f'  bytes: {sum(r[1] for r in rows)} total, '
          f'{sum(r[1] for r in rows if r[2] == "no")} untranslated')
    print(f'-> {out}')

    # quick duplicate check: how many non-corpus rows repeat an identical body
    seen = {}
    for off, n, flag, txt in rows:
        if flag == 'no':
            seen[txt] = seen.get(txt, 0) + 1
    dupes = sum(c - 1 for c in seen.values() if c > 1)
    print(f'  non-corpus rows: {len(seen)} distinct texts, {dupes} repeated copies')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
