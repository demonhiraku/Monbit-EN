#!/usr/bin/env python3
"""JP-baseline string census: every Japanese string on the PRISTINE Track 2, and whether we still ship it.

the maintainer (s57c): "use the jp as baseline and extract all strings and ui ... and make sure we have everything
translated". The coverage gate scores bytes on the SHIPPED disc, where our DTE English decodes as kana
and cannot be told from Japanese by bytes alone. This tool decides "is this Japanese text?" on the JP
disc only, where the decode is meaningful, then compares the shipped bytes at the same position:

  * the user-data stream is read in the LOADER'S LINEAR VIEW (sector walls skipped), split at 0x00;
  * a piece is text when its kana/kanji tokens form bigrams that real dialogue uses: the model is
    trained on the record bodies (tr/en_all_rec.tsv offsets, decoded on the JP disc), so random graphics
    bytes that happen to decode as kana score near 0 (s57c calibration: the token-density score passed
    `っもわゆふりゑ` tables at 1.00);
  * a text piece whose shipped bytes are IDENTICAL to JP is STILL JAPANESE on the disc we ship.

Writes build/tr/jp_string_census.tsv (one row per text piece) and prints the still-Japanese count.
  --fail       exit 1 when a still-Japanese piece is not in build/tr/jp_census_allow.tsv
"""
from __future__ import annotations

import argparse
import collections
import math
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'build'))
import decode as D            # noqa: E402
import linear_view as L       # noqa: E402

SECTOR, HEADER, DATA = 2352, 16, 2048
JP = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
EN = ROOT / 'build/t2_en_disc.bin'
ALLOW = ROOT / 'build/tr/jp_census_allow.tsv'
MARK = {'{1A}', '{1B}', '{1E}', '\\n', '\n', '{1F}', '{1C}', '{1D}'}
X86 = (0x08539E, 0x0A0000)                     # the shipped dev-tool fragment + its SJIS data (s57d:
                                               # 置換文字列 / コマンドバッファ / テキスト / ファイル up to 0x09xxxx)
TEXT_END = 0xE60000                            # past the last place title card (0xE4C6EC): ADPCM and
                                               # graphics only; every hit beyond it was kana-shaped noise
DIGITS = {f'·{b:02X}·' for b in range(0x10, 0x1A)}  # digit glyphs, part of the text


def user_stream(data: bytes) -> bytes:
    return b''.join(data[s * SECTOR + HEADER:s * SECTOR + HEADER + DATA] for s in range(len(data) // SECTOR))


def raw_of(i: int) -> int:
    return (i // DATA) * SECTOR + HEADER + i % DATA


def is_content(t: str) -> bool:
    return len(t) == 1 and ('぀' <= t <= 'ヿ' or '一' <= t <= '鿿' or t in '＠ー…！？「」、。')


def tokens(raw: bytes) -> list[str]:
    return [c for _, c, _ in D.Decoder(raw).decode_range(0, len(raw)) if c not in MARK]


def subpieces(seg: bytes):
    """[(start, end)] of the runs between OPCODE bytes. Script lines sit inline after an opcode in the
    same 00-piece (`0c 1f 11 e0 b0 lo hi <text>`), so scoring the whole piece let the opcode bytes drown
    the line (s57d: トモホンが話しかけてきた, the 念波 tablet lines). A digit/variable byte (0x10-0x19)
    and the text markup (1A/1B/1E/0D) belong to the text and do not split it; 2+ other control bytes in
    a row do (a lone one, e.g. an 8C width code, stays inside)."""
    out, cur, last_end, run = [], None, 0, 0
    for pos, c, w in D.Decoder(seg).decode_range(0, len(seg)):
        ctrl = (c.startswith('·') and c not in DIGITS) or c.startswith('\u27e8')
        if ctrl:
            run += 1
            if run == 2 and cur is not None:          # two opcode bytes in a row: the text run ends
                out.append((cur, last_end))
                cur = None
            continue
        run = 0
        if cur is None:
            cur = pos
        last_end = pos + w
    if cur is not None:
        out.append((cur, last_end))
    return out


class Bigram:
    def __init__(self):
        self.c = collections.Counter()

    def train(self, toks):
        seq = ['^'] + [t for t in toks if is_content(t)] + ['$']
        self.c.update(zip(seq, seq[1:]))

    def score(self, toks) -> float:
        """Share of adjacent content pairs that dialogue uses at least twice (0..1), times density."""
        content = [t for t in toks if is_content(t)]
        if len(content) < 4 or any(t.startswith('⟨') for t in toks):
            return 0.0
        # 0x20 decodes as ぁ but is the UI's padding byte: ぁ-runs are fill, not text
        if len({t for t in content if t != 'ぁ'}) < 3:
            return 0.0
        ctrl = sum(1 for t in toks if t.startswith('·') and t not in DIGITS)
        if ctrl * 5 > len(toks):                   # real strings carry few raw control bytes
            return 0.0
        pairs = [p for p in zip(content, content[1:]) if 'ぁ' not in p]
        if len(pairs) < 3:
            return 0.0
        # a pair counts when dialogue uses it at least 5 times; a SHORT piece (graphics bytes that
        # happen to decode as 4-5 kana) must have every pair known and no control byte at all
        known = sum(1 for p in pairs if self.c[p] >= 5) / len(pairs)
        if len(content) < 6:                       # 4-5 kana: graphics/audio bytes do this by chance;
            return 0.0                             # short labels are ui_string_scan.py's (table runs)
        return known * len(content) / len(toks)


def model(jp: bytes, rows) -> Bigram:
    m = Bigram()
    for off, n in rows:
        m.train(tokens(L.linear(jp, off, n)))
    return m


def rec_rows():
    out = []
    for line in (ROOT / 'build/tr/en_all_rec.tsv').read_text(encoding='utf-8').split('\n')[1:]:
        f = line.split('\t')
        if len(f) >= 2 and f[1].isdigit():
            out.append((int(f[0], 16), int(f[1])))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--threshold', type=float, default=0.65)
    ap.add_argument('--out', default=str(ROOT / 'build/tr/jp_string_census.tsv'))
    ap.add_argument('--calibrate', action='store_true')
    ap.add_argument('--fail', action='store_true')
    a = ap.parse_args()

    jp_raw, en_raw = JP.read_bytes(), EN.read_bytes()
    rows = rec_rows()
    if a.calibrate:                                 # train on even rows, score odd rows (held out)
        m = model(jp_raw, rows[::2])
        held = sorted(m.score(tokens(L.linear(jp_raw, o, n))) for o, n in rows[1::2] if n >= 8)
        q = lambda p: held[int(p * (len(held) - 1))]
        print(f'held-out JP rows n={len(held)} p01={q(.01):.2f} p05={q(.05):.2f} p10={q(.10):.2f} p50={q(.5):.2f}')
        eng = sorted(m.score(tokens(L.linear(en_raw, o, n))) for o, n in rows[1::2][:4000] if n >= 8)
        print(f'our English at the same offsets: p50={eng[len(eng)//2]:.2f} p99={eng[int(.99*(len(eng)-1))]:.2f} max={eng[-1]:.2f}')
    m = model(jp_raw, rows)

    js, es = user_stream(jp_raw), user_stream(en_raw)
    pieces, i, n = [], 0, len(js)
    while i < n:
        j = js.find(b'\x00', i)
        j = n if j < 0 else j
        if 4 <= j - i <= 4096:
            seg = js[i:j]
            # cheap prefilter: a text piece has some kana-range bytes at all
            if sum(1 for b in seg if b >= 0x20) >= 4:
                for k0, k1 in subpieces(seg):
                    toks = tokens(seg[k0:k1])
                    sc = m.score(toks)
                    if sc >= a.threshold:
                        pieces.append((i + k0, k1 - k0, sc, ''.join(toks)))
        i = j + 1

    allow = set()
    if ALLOW.exists():
        for line in ALLOW.read_text(encoding='utf-8').split('\n')[1:]:
            if line.strip() and not line.startswith('#'):
                allow.add(int(line.split('\t')[0], 16))
    import protected as P                         # the System Card checks these at boot: never ours to change
    prot = [(int(e[0]), int(e[1])) for e in getattr(P, 'PROTECTED', [])]
    still, changed, partial = [], 0, 0
    with open(a.out, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('offset\tbytes\tscore\tstate\tja\n')
        for i0, ln, sc, txt in pieces:
            off = raw_of(i0)
            if X86[0] <= off < X86[1] or off >= TEXT_END or any(lo <= off < hi for lo, hi in prot):
                continue
            same = sum(1 for k in range(ln) if js[i0 + k] == es[i0 + k])
            state = 'JP' if same == ln else ('partial' if same * 2 > ln else 'changed')
            if state == 'JP':
                still.append((off, ln, txt))
            elif state == 'partial':
                partial += 1
            else:
                changed += 1
            fh.write(f'0x{off:06X}\t{ln}\t{sc:.2f}\t{state}\t{txt[:120]}\n')
    distinct = len({t for *_, t in still})
    print(f'JP text pieces: {len(pieces):,}  changed {changed:,}  partial {partial:,}  STILL JAPANESE {len(still):,}'
          f' ({distinct:,} distinct texts) -> {a.out}')
    new = [s for s in still if s[0] not in allow]
    for off, ln, txt in new[:25]:
        print(f'  0x{off:06X} {ln:4d}B {txt[:60]!r}')
    if a.fail and new:
        print(f'FAIL: {len(new)} still-Japanese piece(s) not in {ALLOW.name}')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
