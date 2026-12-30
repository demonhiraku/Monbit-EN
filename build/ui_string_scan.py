"""Enumerate `00`-TERMINATED text tables - the UI string class (menus, commands, system labels).

Why a third scanner: the corpus walks `1E <body> 00` records, and `markerless_enumerate.py` walks
`1B 00`-terminated bodies. A menu string is neither: it is a bare `00`-terminated string, usually packed
in a table of them, drawn by the same pump (`$76FE`) with no message structure at all. Measured in a
battle (2026-11-29), loaded at CDRAM `$83:$A201` and present on disc at `0x0A45B1`:

    魔法\\0逃げる\\0道具\\0影の戦士\\0防御\\0  ...

and the system menu at `0x0B6C98`: `道具\\0魔法\\0メッセージ\\0世界地図\\0 …`

Both are invisible to every existing metric - so is every other string of this shape - which is why the
gate could report "no Japanese left" while the menus were entirely Japanese.

What counts as a table: a run of `min-run` or more consecutive `00`-terminated strings, each a PURE text
run under the pump's own dispatch table (no opcode bytes, no graphics), all inside one sector's user
area. Byte shape over-generates badly in this encoding, so the run length is the precision filter: a
single `00`-terminated kana run is common in graphics, three in a row that all decode is not.

Usage
  python build/ui_string_scan.py                          # summary + the biggest tables
  python build/ui_string_scan.py --out build/tr/ui_strings.tsv
  python build/ui_string_scan.py --work build/tr/ui_work.tsv --status JP
  python build/ui_string_scan.py --grep 魔法               # find one string

`--out` is the per-ENTRY ledger the build gate walks (`untranslated_scan.py` third record kind):
offset, src_bytes, copies, status, table, ja. `--work` is the translation work list (one row per distinct
text, with its byte budget) - the writer treats an entry exactly like a marker-less row, because
`reinsert.slot_spec` derives the slot as "up to the first 0x00" whenever `data[off] != 0x1E`.
"""
import argparse
import collections
import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import rec_work as W                                  # noqa: E402
import protected                                      # noqa: E402  (boot-sector ranges)
import region_classify as RC                          # noqa: E402  (named regions)
from markerless_enumerate import text_run             # noqa: E402  (the pump's text test)

PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
BUILT = ROOT / 'build/t2_en_dte_rec.bin'
TEXT_END = 0xE10000
SECTOR, HEADER, DATA = 2352, 16, 2048
INVALID = frozenset([*range(0x01, 0x0D), 0x0E, 0x0F, 0x80, *range(0xE7, 0x100)])


def user_spans(img_len):
    """(start, end) of every sector's 2048-byte user area in a raw MODE1 track."""
    out = []
    for s in range(img_len // SECTOR + 1):
        a = HEADER + s * SECTOR
        if a >= img_len:
            break
        out.append((a, min(a + DATA, img_len)))
    return out


def load_spans(paths):
    """Byte spans owned by the OTHER record kinds: an entry inside one is not a UI string.

    A `00`-terminated string that happens to sit inside a `0x1E` record or inside a marker-less body's
    slot is not separately addressable text - and worse, once that slot is overwritten with English the
    entry reads as "rewritten" and the gate claims the UI class is done (measured 2026-11-29: 29,045 of
    32,608 entries looked done after one marker-less pass, when the real figure was 1,745).
    """
    spans = []
    for path in paths:
        p = ROOT / path
        if not p.exists():
            continue
        for r in csv.DictReader(open(p, encoding='utf-8'), delimiter='\t'):
            if 'slot_bytes' in r:                        # markerless_enum.tsv
                if not r['slot_bytes']:
                    continue
                o = int(r['offset'], 16)
                spans.append((o, o + int(r['slot_bytes'])))
            elif 'src_bytes' in r and 'ja' in r:         # dialogue_msg_rec.tsv
                o = int(r['offset'], 16)
                n = int(r['src_bytes'])
                spans.append((o, o + n + 1))
    spans.sort()
    return spans


def plausible_text(run, min_chars=2):
    """True when `run` reads as a real UI string rather than a data run the walk split out.

    Measured 2026-11-29 (fourteenth session): 402 of the work list's rows were under 10 bytes and were
    NOT text — `狂ロ`, `う<73?>`, `{1B}ぼけイ`, `ミロミロ京ヲ`. The walk starts a string wherever a
    terminator precedes it, so it happily cuts a kana pair in half inside a script table. These tests
    reject that, and each is a property of the BYTES, not of a length guess:

    * `<XX?>` in the decode  — `tolerant_decode` emits it for a byte that is not a valid trail, so an
      undecodable code means "not a string".
    * a leading `0x1B`       — a `1B`-terminated string belongs to the MARKER-LESS class (its `0x1B` is
      the message end), never to this one.
    * odd byte length with no ASCII byte in it — this encoding is 2 bytes per Japanese glyph, so an odd
      run is a split pair (`ミロミロ京ヲ` is 7 bytes = 3.5 glyphs).

    NOTE `min_chars` is deliberately 2: real labels are short (`魔法`, `防御`, `道具`) and a 3-glyph
    minimum would delete them. Fragments that survive this test are removed by the TABLE-level gate in
    `scan_tables` — a table whose entries are mostly unclean is a script table, not a label table.
    """
    if run and run[0] == 0x1B:
        return False
    txt = W.tolerant_decode(run) or ''
    if '?>' in txt:
        return False
    if len(txt) < min_chars:
        return False
    if len(run) % 2 and not any(0x20 <= b < 0x7F for b in run):
        return False
    # ...and it must actually SAY something: a run of wide punctuation with a lone kana in it
    # (`、、ぃ`, `、·10·ぃ`) is a table slice, not a label. Count only real letters/digits.
    letters = sum(1 for c in txt
                  if ('\u3040' <= c <= '\u30ff')          # kana
                  or ('\u4e00' <= c <= '\u9fff')          # kanji
                  or ('0' <= c <= '9') or c.isascii() and c.isalpha())
    if letters < 2 or letters < 0.5 * len(txt):
        return False
    # ...and it must look like a LABEL: either it carries kanji, or it is long enough to be a word.
    # `んゃ` / `けけ、` / `ィゃ` are two-glyph splices inside script tables; every real label measured
    # in this class (魔法, 逃げる, 道具, 影の戦士, 防御, 探索開始行, セーブしますか？) clears this bar.
    has_kanji = any('\u4e00' <= c <= '\u9fff' for c in txt)
    if not has_kanji and len(txt) < 4:
        return False
    return True


def covered_by(spans, a, b):
    """True when [a,b) lies inside one of the spans (spans are sorted by start)."""
    import bisect
    starts = [s for s, _e in spans]
    i = bisect.bisect_right(starts, a) - 1
    return i >= 0 and a >= spans[i][0] and b <= spans[i][1]


CLEAN_FRAC = 0.8         # a table must decode cleanly end to end to count as a label table


# ---------------------------------------------------------------------------------- entry KIND
# Measured 2026-12-05 on the 1,938-entry ledger. The class is found STRUCTURALLY (runs of
# `00`-terminated strings inside one sector), so "found" is not the same as "a label": 1,852 entries
# classify as `data` byte regions, and of the 156 non-EN entries only a handful are text. Three
# kinds are separable, and the third is honestly unprovable rather than inferred:
#   devtool  inside region_classify.DEVTOOL - Hudson's PC-98 GREP utility, shipped as data. Its
#            Japanese messages are the tool's own (`決定:リターン`, `FE.CRF あります`) and its ASCII
#            names (`grep.exe`, `.BAK`) sit in the same run. 71 entries / 11 tables.
#   ascii    every byte printable ASCII. The glyph table renders `NAME IN` as `はぢのて、なは`, so the
#            ledger calls already-Latin text "Japanese" (29 entries: NAME IN, STATUS, VILLAGE 1, .BAK).
#   fragment <= 4 B, or carries a runtime variable / control byte (0x10-0x1F). Shape CANNOT decide
#            these: 0xC0 is katakana ノ and also the push-constant family's first byte, 0xB0 is both
#            a katakana glyph and a script terminator. Calling them text invites English written over
#            VM operands; calling them code would be an inference. `fragment` states what is known:
#            no proven head, no writable slot, no writer. 102 of the 156 are <= 4 B.
#   text     the remainder - a real label.
# Nothing here changes what is WRITTEN (the queue already holds 0 of these); it changes what the
# report claims, so "156 still Japanese" stops reading like 156 untranslated strings.
def entry_region(raw, off, n):
    if RC.in_devtool(off, n):
        return 'devtool'
    if raw and all(0x20 <= b < 0x7F for b in raw):
        return 'ascii'
    if n <= 4 or any(0x10 <= b <= 0x1F for b in raw):
        return 'fragment'
    return 'text'


SHORT_KANA = 4           # a "short" run: no kanji, fewer glyphs than this - a real label (ツノ) or a
                         # split pair inside a script table (`んゃ`). Byte shape cannot tell them apart.


def run_kind(run):
    """'dirty' (not a string), 'short' (2-3 kana glyphs, no kanji) or 'clean' (a label we will book).

    Why this exists (measured 2026-11-29, session 8): the whole-table gate used to count a short kana
    run as DIRTY, which is right for a script table (`んゃ` splices) and wrong for a NAME table, where
    the entries really are two or three glyphs (`ツノ`, `ツメ`, `パンチ`). A table of 旅の少年 /
    勇者のバーサン / オンアダ / かみつき / ツノ / ツメ / パンチ therefore scored 4/7 and was thrown
    away with its four real labels - 30 name tables, 394 entries, every one of them still Japanese on
    screen. Counting short runs OUT of the denominator recovers the tables while a majority-short
    table (a script table) still fails, and requiring >= 2 clean entries keeps a table that is ALL
    short runs (`んゃ` / `ィゃ` / `んも`) from being booked.
    """
    txt = W.tolerant_decode(run) or ''
    if not txt or '?>' in txt or (run and run[0] == 0x1B):
        return 'dirty'
    if len(run) % 2 and not any(0x20 <= b < 0x7F for b in run):
        return 'dirty'
    letters = sum(1 for c in txt
                  if ('\u3040' <= c <= '\u30ff')          # kana
                  or ('\u4e00' <= c <= '\u9fff')          # kanji
                  or ('0' <= c <= '9') or c.isascii() and c.isalpha())
    if letters < 2 or letters < 0.5 * len(txt):
        return 'dirty'
    if not any('\u4e00' <= c <= '\u9fff' for c in txt) and len(txt) < SHORT_KANA:
        return 'short'
    return 'clean'


def scan_tables(img, min_run=3, min_len=2, max_len=60, limit=TEXT_END, spans=(), item_spans=()):
    """[(table_start, [(offset, n, text)])] for every run of clean text strings."""
    tables = []
    for a, b in user_spans(min(limit, len(img))):
        i = a
        while i < b:
            # a string starts at `i` only right after a terminator (or at the sector's first byte)
            if i != a and img[i - 1] != 0x00:
                i += 1
                continue
            runs = []                       # [(offset, n, kind)]
            j = i
            while j < b:
                e = img.find(b'\x00', j, min(j + max_len, b))
                if e < 0 or e - j < min_len:
                    break
                run = img[j:e]
                if run[-1] == 0x1B:
                    # a `1B`-terminated string belongs to the MARKER-LESS class (its 1B is the message
                    # end); counting it here would book the battle-message blocks twice and make the
                    # already-translated ones look like untranslated UI strings.
                    break
                if not text_run(run, 1):
                    break
                runs.append((j, len(run), run_kind(run)))
                j = e + 1
            entries = [(o, n, W.tolerant_decode(img[o:o + n]) or '') for o, n, k in runs if k == 'clean']
            dirty = sum(1 for _o, _n, k in runs if k == 'dirty')
            if len(entries) >= max(2, min_run) and len(entries) >= CLEAN_FRAC * (len(entries) + dirty):
                # the boot sector is the System Card's, not ours: track LBA 0 holds the Hudson
                # copyright notice and ANY change to it fails the boot with LOAD ERROR (measured by
                # byte bisect - build/protected.py). Enumerating it as a translatable UI string is
                # how the 2026-11-28 disc shipped non-booting.
                entries = [e for e in entries if not protected.blocked(e[0], e[1] + 1)]
                # ...and the item-name tables are `item_names_patch.py`'s: it writes all 468 copies at
                # the DISC stage with its own 8-glyph abbreviations, so booking them here splits one
                # name across two writers (measured: 158 of a 187-row draft was exactly this).
                if item_spans:
                    entries = [e for e in entries
                               if not any(a <= e[0] < b for a, b in item_spans)]
                if spans:
                    entries = [e for e in entries if not covered_by(spans, e[0], e[0] + e[1])]
                if len(entries) >= min_run:
                    tables.append((i, entries))
                    i = j
                    continue
            i += 1
    return tables


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--bin', default=str(PRISTINE))
    ap.add_argument('--min-run', type=int, default=3)
    ap.add_argument('--min-len', type=int, default=2)
    ap.add_argument('--out', help='per-entry ledger (offset src_bytes copies status table ja)')
    ap.add_argument('--work', help='translation work list (one row per distinct text)')
    ap.add_argument('--status', default='JP', help='for --work: which statuses to emit (default JP)')
    ap.add_argument('--grep', help='print tables containing this text')
    ap.add_argument('--exclude', default='build/tr/markerless_enum.tsv,build/dialogue_msg_rec.tsv',
                    help='spans owned by the other record kinds (comma separated)')
    ap.add_argument('--show', type=int, default=12, help='how many tables to print in the summary')
    a = ap.parse_args()

    img = pathlib.Path(a.bin).read_bytes()
    built = BUILT.read_bytes() if BUILT.exists() else img
    spans = load_spans([p.strip() for p in a.exclude.split(',') if p.strip()])
    if spans:
        print(f'excluding {len(spans)} spans owned by the 0x1E records / marker-less bodies')
    import item_names_patch as INP
    ispans = INP.copy_spans(img)
    print(f'excluding {len(ispans)} item-name copy spans (item_names_patch.py owns them)')
    tables = scan_tables(img, a.min_run, a.min_len, limit=TEXT_END, spans=spans, item_spans=ispans)
    entries = [(t0, o, n, txt) for t0, es in tables for o, n, txt in es]
    print(f'{len(tables)} tables, {len(entries)} entries (min-run {a.min_run}, min-len {a.min_len})')

    # one ledger row per ENTRY OCCURRENCE, built against the current body image
    rows = []
    for t0, o, n, txt in entries:
        _region = entry_region(img[o:o + n], o, n)
        status = 'JP' if built[o:o + n] == img[o:o + n] else 'EN'
        # AN ASCII RUN IS ALREADY LATIN (measured 2026-12-06). The glyph table maps ASCII bytes to
        # kana, so `SOUND ROOM` decodes as ぴばぶはづ、びばばの and `NAME IN` as はぢのて、なは; a lane
        # then romanised that fake kana back into romaji and wrote `Piba, Biba` over the English
        # (corpus row 0X250B51, removed). Anything whose bytes are printable ASCII needs no
        # translation, whatever the decoded kana says - so it is never JP work.
        if _region == 'ascii':
            status = 'EN'
        rows.append(dict(table=t0, offset=o, n=n, text=txt, status=status,
                         region=_region))

    # TABLE-LEVEL NARROWING (2026-12-05). A label table's entries are labels; where most entries of a
    # table are non-labels, the odd text-shaped member belongs to the same record stream. Measured at
    # 0x6C82CF / 0x6C83AE: 5/6/10-byte records alternating `82 e0 b0 12 xx b3` / `21 xx xx b0 38` /
    # `e0 31 41 e0 1a xx b7 c6 b7 14`. Its 5-byte members (`あぁうゾす`) pass a pure shape test and
    # were the only entries left in the work queue - all six were that stream, not one label.
    _per_table = collections.defaultdict(list)
    for r in rows:
        _per_table[r['table']].append(r)
    _demoted = 0
    for _t0, _rs in _per_table.items():
        _non = sum(1 for r in _rs if r['region'] == 'fragment')
        # only where WORK could be generated: an all-EN table is already finished, whatever its shapes
        if len(_rs) >= 2 and _non * 2 > len(_rs) and any(r['status'] != 'EN' for r in _rs):
            for r in _rs:
                if r['region'] == 'text':
                    r['region'] = 'fragment'
                    _demoted += 1
    if _demoted:
        print(f'  table-level: {_demoted} text-shaped entries demoted to fragment '
              f'(their table is mostly record bytes)')

    by_text = collections.defaultdict(list)
    for r in rows:
        by_text[r['text']].append(r)
    jp_texts = [t for t, rs in by_text.items() if all(r['status'] == 'JP' for r in rs)]
    print(f'{len(by_text)} distinct texts; {len(jp_texts)} still Japanese in every copy; '
          f'{len(rows) - sum(1 for r in rows if r["status"] == "JP")} entries already rewritten')
    # WHAT THE JP NUMBER IS MADE OF (2026-12-05). Without this line "156 still Japanese" reads like
    # 156 untranslated labels; it is not. `text` is the only kind a translator can act on.
    k = collections.Counter(r['region'] for r in rows)
    jpk = collections.Counter(r['region'] for r in rows if r['status'] == 'JP')
    print('  kinds: ' + '  '.join(f'{n} {v}' for n, v in k.most_common())
          + '   |   still-JP by kind: ' + '  '.join(f'{n} {v}' for n, v in jpk.most_common()))

    if a.grep:
        print(f'\ntables containing {a.grep!r}:')
        for t0, es in tables:
            if any(a.grep in txt for _o, _n, txt in es):
                print(f'  0x{t0:06X}  {len(es)} entries: '
                      f'{", ".join(txt for _o, _n, txt in es)[:90]}')
        return 0

    big = sorted(tables, key=lambda t: -len(t[1]))[:a.show]
    print('\nbiggest tables:')
    for t0, es in big:
        print(f'  0x{t0:06X}  {len(es):3d} entries  {", ".join(txt for _o, _n, txt in es)[:88]}')

    if a.out:
        with open(ROOT / a.out, 'w', encoding='utf-8', newline='\n') as fh:
            w = csv.writer(fh, delimiter='\t', lineterminator='\n')
            w.writerow(['offset', 'src_bytes', 'copies', 'status', 'table', 'ja', 'region'])
            for r in sorted(rows, key=lambda r: r['offset']):
                w.writerow([f'0x{r["offset"]:06X}', r['n'], len(by_text[r['text']]), r['status'],
                            f'0x{r["table"]:06X}', r['text'], r['region']])
        print(f'\n-> {a.out} ({len(rows)} entries)')

    if a.work:
        want = {s.strip().upper() for s in a.status.split(',')}
        out = []
        skipped = collections.Counter()
        for txt, rs in by_text.items():
            st = 'JP' if all(r['status'] == 'JP' for r in rs) else 'EN'
            if st not in want:
                continue
            # NEVER hand a lane a non-label (2026-12-05): a devtool/ascii/fragment entry has no
            # writable meaning here - answering it writes English over a VM operand or a file name.
            kind = rs[0]['region']
            if kind != 'text':
                skipped[kind] += 1
                continue
            out.append((rs[0]['offset'], rs[0]['n'], len(rs), txt))
        out.sort()
        with open(ROOT / a.work, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write('offset\tsrc_bytes\tcopies\tja\n')
            for o, n, c, txt in out:
                fh.write(f'0x{o:06X}\t{n}\t{c}\t{txt}\n')
        print(f'-> {a.work} ({len(out)} distinct texts, status {a.status})')
        if skipped:
            print('   withheld as non-label: ' + '  '.join(f'{k} {v}' for k, v in skipped.most_common()))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
