"""Turn the `outside-record` blind spot into a work list.

Why: the file-select screen kept Japanese text that every gate called clean, because the string is not
inside any recognised record (0x1E record, marker-less body, 00-terminated UI string). It is classed
`outside-record` in build/tr/_audit_segments.tsv along with ~221k other byte runs (code, graphics, audio
decoded as text), so it can neither be swept blindly nor ignored.

How the filter works now (2026-11-30 rewrite)
---------------------------------------------
The old ranker counted particles as substrings and rewarded character variety, so alternations like
`のゅのれのおの` scored high. This version instead asks whether the characters form sequences that occur in
the *real in-game register*:

  * A character-bigram model is built from translated/owned game text, best source first:
    build/dialogue_msg_rec.tsv and build/messages_strict.tsv (0x1E records), then the shop strings in
    build/tr/extra_src.tsv, then owned marker-less/UI rows (status EN/JP/mixed, EN). Only text that is
    already owned goes into the model, so a candidate never vouches for itself.
  * score = fraction of the candidate's character bigrams that occur in that model (0.00-1.0000).
  * Hard rejects: any glyph repeated 4+ times in a row, or more than ~40% unseen bigrams (score < 0.6).
  * Ties at equal score are broken by information content (sum of -log p over the attested bigrams), so
    a long item description outranks a stock phrase. Rows with identical text are collapsed; `copies`
    keeps the number of offsets that carry that text.
  * Every surviving row is labelled with a `class` saying who already owns those bytes:
      record     -> inside a 0x1E record (build/messages_strict.tsv, [offset, offset+src_bytes))
      ui-string  -> inside a 00-terminated UI string (build/tr/ui_strings.tsv)
      markerless -> inside a marker-less slot (build/tr/markerless_enum.tsv, [offset, offset+slot_bytes))
      unowned    -> no owner found; the only class that is genuinely new work
    `owner` holds the start offset of the owning span, so the list stops double-booking work items.

In practice most high-scoring rows turn out to be classed markerless/record/ui-string: the old list was
re-listing slices of strings another lane already owns. `--unowned-only` gives just the new work.

Output columns: offset, src_bytes, hits, score, class, owner, copies, ja  (offset/src_bytes/hits/ja and
the meaning of `score` as "how much of the text is real register" are unchanged in spirit; the old score
was an unbounded particle*variety product).

Usage:
  python build/outside_record_work.py                          # -> build/tr/outside_record_work.tsv
  python build/outside_record_work.py --min-len 8 --min-hits 2 --out build/tr/x.tsv
  python build/outside_record_work.py --min-cov 0.75 --unowned-only --top 40
  python build/outside_record_work.py --selftest                # prove the filter on known-real rows
"""
from __future__ import annotations

import argparse
import collections
import math
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SEGMENTS = ROOT / 'build/tr/_audit_segments.tsv'
DEFAULT_OUT = ROOT / 'build/tr/outside_record_work.tsv'
MESSAGES = ROOT / 'build/messages_strict.tsv'
UI_STRINGS = ROOT / 'build/tr/ui_strings.tsv'
MARKERLESS = ROOT / 'build/tr/markerless_enum.tsv'

# Corpus sources, best first: (path, ja column, allowed status values or None for "all").
CORPUS_SOURCES = (
    (ROOT / 'build/dialogue_msg_rec.tsv', 'ja', None),
    (MESSAGES, 'ja', None),
    (ROOT / 'build/tr/extra_src.tsv', 'ja', None),
    (MARKERLESS, 'ja', ('EN', 'JP', 'mixed')),
    (UI_STRINGS, 'ja', ('EN',)),
)

# Particles and function words. No longer the ranker, but kept as a cheap pre-filter and reported in the
# `hits` column so old consumers keep working. Counted as substrings, exactly as before.
WORDS = ('の', 'は', 'が', 'を', 'に', 'です', 'ます', 'ください', 'して', 'する', 'ある', 'いる',
         'この', 'その', 'から', 'まで', 'こと', 'もの')

# Regression anchors (--selftest). Real in-game lines recovered from outside-record runs; the noise offsets
# are the four rows that used to sit at ranks 2-8 of the old list and must never come back.
KNOWN_REAL = {
    '0X22C03E': 'elder report line',
    '0XA2B431': 'great-nature spirit line',
    '0X74B958': 'lake beyond the back mountain',
    '0X13240E': 'party defence item description',
    '0X12E819': 'recovered emblem text',
}
KNOWN_NOISE = ('0X097CE0', '0X29E6A2', '0X38FEA4', '0X558B91')

PAGE = 4096
_CTRL = re.compile(r'\{[0-9A-Fa-f]{2}\}')
_VAR = re.compile(r'＠·\d+·')


def read_tsv(path: pathlib.Path):
    """Return a list of dicts for a tab-separated file with a header row (tolerant of short rows)."""
    lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
    if not lines:
        return []
    hdr = [h.strip().lstrip('\ufeff') for h in lines[0].split('\t')]
    rows = []
    for ln in lines[1:]:
        if not ln.strip():
            continue
        parts = ln.split('\t')
        rows.append({h: (parts[i] if i < len(parts) else '') for i, h in enumerate(hdr)})
    return rows


def parse_offset(s: str):
    s = (s or '').strip()
    try:
        return int(s, 16) if s.lower().startswith('0x') else None
    except ValueError:
        return None


def clean_text(s: str) -> str:
    """Strip control/placeholder markup so only readable characters reach the model."""
    s = _CTRL.sub('', s)
    s = _VAR.sub('', s)
    s = s.replace('〈', '').replace('〉', '').replace('＠', '').replace('·', '')
    s = s.replace('\\n', '').replace('\n', '')
    return s


def is_kanji(ch: str) -> bool:
    return '\u4e00' <= ch <= '\u9fff'


def hits(text: str) -> int:
    return sum(text.count(w) for w in WORDS)


def max_run(text: str) -> int:
    """Longest run of one repeated character."""
    best = run = 1
    for i in range(1, len(text)):
        run = run + 1 if text[i] == text[i - 1] else 1
        if run > best:
            best = run
    return best if text else 0


class BigramModel:
    """Character-bigram statistics over the real in-game register."""

    def __init__(self, text: str):
        self.text = text
        self.bi = collections.Counter(text[i:i + 2] for i in range(len(text) - 1))
        self.uni = collections.Counter(text)
        self.tokens = max(0, len(text) - 1)

    def features(self, text: str):
        """(coverage, information): fraction of attested bigrams; sum of -log p over those bigrams.

        Coverage is the score. Information breaks ties between fully covered strings: it grows with both
        length and the rarity of the sequences, so real prose beats a stock greeting built from the same
        handful of very common bigrams.
        """
        bigrams = [text[i:i + 2] for i in range(len(text) - 1)]
        if not bigrams:
            return 0.0, 0.0
        seen = sum(1 for b in bigrams if self.bi.get(b, 0) > 0)
        info = sum(math.log((self.tokens + 1) / (self.bi.get(b, 0) + 1))
                   for b in bigrams if self.bi.get(b, 0) > 0)
        return seen / len(bigrams), info


def build_corpus(model_cls=BigramModel):
    """Load every available register source; missing files are skipped, not fatal."""
    chunks, stats = [], []
    for path, col, allow in CORPUS_SOURCES:
        if not path.exists():
            continue
        rows = read_tsv(path)
        if allow is not None:
            rows = [r for r in rows if (r.get('status') or '').strip() in allow]
        text = ''.join(clean_text(r.get(col, '')) for r in rows)
        if text:
            chunks.append(text)
            stats.append((path.name, len(rows), len(text)))
    return model_cls(''.join(chunks)), stats


class SpanIndex:
    """Owner lookup: which already-owned span, if any, covers a candidate byte range."""

    def __init__(self):
        self.sources = []          # [(class name, spans)]
        self._pages = collections.defaultdict(list)

    def add(self, name: str, spans):
        spans = sorted({(s, e) for s, e in spans if e > s})
        idx = len(self.sources)
        self.sources.append((name, spans))
        for s, e in spans:
            for p in range(s // PAGE, (e - 1) // PAGE + 1):
                self._pages[p].append((s, e, idx))

    def classify(self, start: int, nbytes: int):
        """Return (class, owner_offset). Largest overlap wins; ties prefer the more specific class."""
        if not nbytes:
            return 'unowned', None
        end = start + nbytes
        best = ('unowned', 0, None)   # (class, overlap, owner start)
        seen = set()
        for p in range(start // PAGE, (end - 1) // PAGE + 1):
            for s, e, idx in self._pages.get(p, ()):
                key = (s, e, idx)
                if key in seen:
                    continue
                seen.add(key)
                ov = min(end, e) - max(start, s)
                if ov <= 0:
                    continue
                if ov > best[1]:      # strict '>' keeps the most specific class (record first) on ties
                    best = (self.sources[idx][0], ov, s)
        return best[0], best[2]


def owned_spans():
    """Build the owner index from the three owned-span tables."""
    idx = SpanIndex()

    def load(path, len_col):
        out = []
        if not path.exists():
            return out
        for r in read_tsv(path):
            off = parse_offset(r.get('offset', ''))
            if off is None:
                continue
            raw = (r.get(len_col, '') or '').strip()
            n = int(raw) if raw.isdigit() else 0
            if n > 0:
                out.append((off, off + n))
        return out

    idx.add('record', load(MESSAGES, 'src_bytes'))
    idx.add('ui-string', load(UI_STRINGS, 'src_bytes'))
    idx.add('markerless', load(MARKERLESS, 'slot_bytes'))
    return idx


def collect(path: pathlib.Path):
    rows = []
    for ln in path.read_text(errors='replace').splitlines():
        parts = ln.split('\t')
        if len(parts) < 4 or parts[2] != 'outside-record':
            continue
        rows.append((parts[0], parts[1], parts[3]))
    return rows


def run(segments, out_path, min_len, min_hits, min_cov, max_repeat, top, unowned_only):
    model, corpus_stats = build_corpus()
    if model.tokens <= 0:
        raise SystemExit('FATAL: corpus model is empty - check build/dialogue_msg_rec.tsv')
    owners = owned_spans()

    rows = collect(pathlib.Path(segments))
    if not rows:
        raise SystemExit(f'FATAL: no outside-record rows in {segments} - wrong file?')

    kept, seen = [], set()
    n_repeat = n_unseen = 0
    for off, nbytes, txt in rows:
        if not txt or '<' in txt or '⟨' in txt:
            continue
        if len(txt) < min_len:
            continue
        if hits(txt) < min_hits or not any(is_kanji(c) for c in txt):
            continue
        key = (off.upper(), txt)
        if key in seen:
            continue
        seen.add(key)
        if max_run(txt) > max_repeat:
            n_repeat += 1
            continue
        cov, info = model.features(txt)
        if cov < min_cov:
            n_unseen += 1
            continue
        start = parse_offset(off)
        try:
            nbytes_i = int(nbytes)
        except (TypeError, ValueError):
            continue
        if start is None:
            continue
        cls, owner = owners.classify(start, nbytes_i)
        if unowned_only and cls != 'unowned':
            continue
        kept.append([off, nbytes, hits(txt), cov, info, cls, owner, txt, 1])

    kept.sort(key=lambda r: (-r[3], -r[4], -len(r[7])))

    # Collapse identical text: one work item, with the number of offsets that carry it.
    merged, by_text = [], {}
    for r in kept:
        dst = by_text.get(r[7])
        if dst is None:
            by_text[r[7]] = r
            merged.append(r)
            continue
        dst[8] += 1
        if dst[5] != 'unowned' and r[5] == 'unowned':   # keep the actionable offset as the representative
            dst[0:7] = r[0:7]

    out = pathlib.Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    cls_counts = collections.Counter()
    with out.open('w', encoding='utf-8') as f:
        f.write('offset\tsrc_bytes\thits\tscore\tclass\towner\tcopies\tja\n')
        for off, nbytes, h, cov, info, cls, owner, txt, copies in merged:
            cls_counts[cls] += 1
            owner_s = f'0x{owner:06X}' if owner is not None else ''
            f.write(f'{off}\t{nbytes}\t{h}\t{cov:.4f}\t{cls}\t{owner_s}\t{copies}\t{txt}\n')

    print(f'corpus: {model.tokens} bigrams, {len(model.bi)} types '
          f'({", ".join(f"{n} {c}b" for n, _, c in corpus_stats)})')
    print(f'scanned {len(rows)} outside-record segments -> {len(kept)} rows '
          f'-> {len(merged)} distinct strings')
    print(f'  rejected: {n_repeat} repeated-glyph runs (>{max_repeat}), '
          f'{n_unseen} with >{100 * (1 - min_cov):.0f}% unseen bigrams')
    print('  by owner class: ' + ', '.join(f'{k}={v}' for k, v in
                                          sorted(cls_counts.items(), key=lambda kv: -kv[1])))
    print(f'-> {out}')
    for i, (off, nbytes, h, cov, info, cls, owner, txt, copies) in enumerate(merged[:top], 1):
        print(f'  {i:2d} {off}  {nbytes:>3}B  h={h:2d} score={cov:.2f} {cls:<10} x{copies:<3} {txt[:36]!r}')
    return merged, owners, model


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--segments', default=str(SEGMENTS))
    ap.add_argument('--out', default=str(DEFAULT_OUT))
    ap.add_argument('--min-len', type=int, default=6,
                    help='minimum characters (6 keeps the recovered emblem text アメリの印は)')
    ap.add_argument('--min-hits', type=int, default=1)
    ap.add_argument('--min-cov', type=float, default=0.6,
                    help='minimum fraction of bigrams attested in the corpus (default 0.6)')
    ap.add_argument('--max-repeat', type=int, default=3,
                    help='reject runs of one glyph longer than this (default 3)')
    ap.add_argument('--unowned-only', action='store_true',
                    help='drop rows already inside a record/UI/marker-less span')
    ap.add_argument('--top', type=int, default=12)
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    merged, owners, model = run(a.segments, a.out, a.min_len, a.min_hits, a.min_cov,
                                a.max_repeat, a.top, a.unowned_only)

    if a.selftest:
        rank = {r[0].upper(): i + 1 for i, r in enumerate(merged)}
        pool = {o.upper() for o, _, _ in collect(pathlib.Path(a.segments))}
        bad = []
        print('\nknown-real anchors (rank is informational: many rows tie at score 1.0000):')
        for off, label in KNOWN_REAL.items():
            if off not in pool:
                print(f'  {off}  not outside-record in this segments file - skipped')
            elif off not in rank:
                bad.append((off, 'rejected'))
                print(f'  {off}  REJECTED  ({label})')
            else:
                r = merged[rank[off] - 1]
                print(f'  {off}  rank {rank[off]:>4}  score={r[3]:.4f}  {r[5]:<10} {label}')
        noise = [o for o in KNOWN_NOISE if o.upper() in rank]
        if noise:
            bad.append(('noise survived', noise))
        print(f'\nnoise rows (0x097CE0 0x29E6A2 0x38FEA4 0x558B91): '
              f'{"STILL PRESENT " + str(noise) if noise else "all rejected"}')
        print('selftest:', 'PASS' if not bad else f'FAIL - {bad}')
        return 0 if not bad else 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
