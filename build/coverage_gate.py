"""Coverage gate: prove that every user-data byte of Track 2 is accounted for.

Why this exists (2026-11-30): the project's text scanner models three record classes and gates each one,
but it never proves the *complement*. Anything outside all three classes is invisible to every gate, and
one such string shipped on the file-select screen and drew as junk. This tool inverts the question:

    for every byte of the disc's user data:
        is it inside a known text span, or provably not text?
    anything else is OUTSIDE and gets listed with a reason.

Modes
    python build/coverage_gate.py                  # report only (default) - never fails a build
    python build/coverage_gate.py --fail           # exit 1 if any OUTSIDE run looks like prose
    python build/coverage_gate.py --min-len 12 --out build/tr/outside_raw.tsv

Span sources (offsets + lengths from the existing catalogues, no re-scanning):
    build/messages_strict.tsv     0x1E records      (offset, src_bytes)
    build/tr/markerless_enum.tsv  marker-less bodies(offset, slot_bytes|string_bytes)
    build/tr/ui_strings.tsv       00-terminated UI  (offset, src_bytes)

Non-text is subtracted as:
    * sector headers (16 B) and EDC/ECC (304 B) - never user data at all,
    * everything `build/protected.py` protects (the System Card verifies it at boot).

Output: one row per maximal OUTSIDE run >= --min-len, with byte stats, a prose score, and the decoded
sample, so a human can triage instead of re-deriving.
"""
from __future__ import annotations

import argparse
import csv
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))

TRACK = ROOT / 'build/t2_en_disc.bin'
SECTOR, HEADER = 2352, 16
DATA = 2048

SPAN_FILES = [
    ('0x1E record', ROOT / 'build/messages_strict.tsv', 'src_bytes'),
    ('markerless', ROOT / 'build/tr/markerless_enum.tsv', 'slot_bytes'),
    ('ui string', ROOT / 'build/tr/ui_strings.tsv', 'src_bytes'),
    # The rows the build actually WRITES (s57c). messages_strict.tsv is a Nov-28 snapshot whose record
    # lengths predate the corpus slots (0x4F813C: 58 B there, 222 B written), so the tails of shipped
    # records read as OUTSIDE - and once 0x20 decoded as ぁ (s57b) the DTE English in them scored as
    # prose (11 false runs). A claim is the marker byte + `src_bytes` LINEAR body bytes from
    # reinsert.body_start(), exactly what the writer owns.
    ('written claim', ROOT / 'build/tr/dte_out_rec.tsv', 'src_bytes'),
    # The `00`-headed outside class has its own writer (outside_class_apply.py, rec_assemble 3c); its log
    # is the bytes it wrote: slot_start + slot_len, inside one user area (0x199EAD was charged before).
    ('outside class', ROOT / 'build/tr/outside_class_written.tsv', 'slot_len'),
]


def parse_spans():
    spans, per_class = [], {}
    for cls, path, lencol in SPAN_FILES:
        if not path.exists():
            print(f'  ! missing span file: {path.relative_to(ROOT)}')
            continue
        hdr = path.read_text(errors='replace').splitlines()[0].split('\t')
        try:
            oi = hdr.index('slot_start' if cls == 'outside class' else 'offset')
            li = hdr.index(lencol) if lencol in hdr else hdr.index('string_bytes')
        except ValueError:
            print(f'  ! {path.name}: no offset/{lencol} column')
            continue
        n = 0
        for ln in path.read_text(errors='replace').splitlines()[1:]:
            f = ln.split('\t')
            if len(f) <= max(oi, li):
                continue
            try:
                off = int(f[oi], 16)
                ln_bytes = int(f[li])
            except ValueError:
                continue
            if ln_bytes <= 0:
                continue
            spans.append((off, ln_bytes, cls))
            per_class[cls] = per_class.get(cls, 0) + ln_bytes
            n += 1
        print(f'  {cls:12s} {n:6d} spans, {per_class.get(cls,0):9,d} B')
    return spans, per_class


def marked(length):
    return bytearray(length)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--track', default=str(TRACK))
    ap.add_argument('--out', default=str(ROOT / 'build/tr/outside_raw.tsv'))
    ap.add_argument('--min-len', type=int, default=12)
    ap.add_argument('--merge-gap', type=int, default=4,
                    help='merge OUTSIDE runs separated by <= N bytes (inline control/var bytes cut strings)')
    ap.add_argument('--fail', action='store_true', help='exit 1 when a NEW prose-looking run is outside')
    ap.add_argument('--baseline', default=str(ROOT / 'build/tr/outside_prose_baseline.tsv'),
                    help='offsets already triaged (a prose run here does not fail the gate)')
    ap.add_argument('--prose-score', type=float, default=0.65,
                    help='JP-baseline bigram score above which an unwritten OUTSIDE piece is Japanese (default 0.65)')
    a = ap.parse_args()

    track = pathlib.Path(a.track)
    data = track.read_bytes()
    size = len(data)
    print(f'track {track.name}: {size:,} B = {size // SECTOR:,} sectors')

    cov = marked(size)
    total_user = 0

    # 1. subtract the physical sector scaffolding: it is not user data at all
    for s in range(size // SECTOR):
        base = s * SECTOR
        for i in range(0, HEADER):
            cov[base + i] = 1
        for i in range(HEADER + DATA, SECTOR):
            cov[base + i] = 1
        total_user += DATA
    leftover = size % SECTOR
    for i in range(size - leftover, size):
        cov[i] = 1

    # 2. subtract what the System Card verifies at boot
    protected_ranges = []
    try:
        import protected as P
        for entry in getattr(P, 'PROTECTED', []):
            lo, hi = int(entry[0]), int(entry[1])
            name = entry[2] if len(entry) > 2 else 'range'
            protected_ranges.append((lo, hi, name))
    except Exception as e:  # pragma: no cover
        print(f'  ! protected.py unavailable: {e}')
    for lo, hi, name in protected_ranges:
        hi = min(hi, size)
        for i in range(lo, hi):
            cov[i] = 1
        print(f'  protected [{name}] 0x{lo:06X}-0x{hi:06X} ({hi-lo:,} B)')

    # 3. subtract the known text spans
    # Marked in the LOADER'S LINEAR VIEW: a span that reaches a sector wall continues at the next
    # sector's first user byte (linear_view), so a raw slice would leave every continuation OUTSIDE.
    import linear_view as L
    import reinsert as R
    spans, per_class = parse_spans()
    for off, ln, cls in spans:
        if off >= size:
            continue
        if cls == 'outside class':
            L.linear_write(cov, off, b'\x01' * ln)          # off = slot_start (after the 00 / 20 00 head)
            continue
        if cls == 'written claim':
            cov[off] = 1                                    # the record marker (or first body byte)
            L.linear_write(cov, R.body_start(data, off), b'\x01' * ln)
        else:
            L.linear_write(cov, off, b'\x01' * ln)
    del cov[size:]                                          # linear_write never grows past a wall it
                                                            # can't reach, but keep the length exact

    # 4. what is left?
    runs, i = [], 0
    while i < size:
        if cov[i]:
            i += 1
            continue
        j = i
        while j < size and not cov[j]:
            j += 1
        if j - i >= a.min_len:
            runs.append((i, j - i))
        i = j

    # 4b. MERGE runs separated by a short gap. A Japanese string in this game frequently contains inline
    # control/var bytes (the decoder shows them as `·FA·`, `·8C·`, `·03·`); those bytes are not text and
    # not covered, so a naive run split cuts the sentence mid-word -- measured 2026-11-30: 14 of 22 prose
    # rows ended mid-word, so every translation of them was a fragment. Merging across a gap of
    # <= --merge-gap bytes rebuilds the whole string.
    if a.merge_gap > 0 and runs:
        merged = [list(runs[0])]
        for off, ln in runs[1:]:
            prev_end = merged[-1][0] + merged[-1][1]
            if off - prev_end <= a.merge_gap:
                merged[-1][1] = (off + ln) - merged[-1][0]
            else:
                merged.append([off, ln])
        runs = [(o, l) for o, l in merged]

    covered = sum(1 for b in cov if b)
    outside_bytes = sum(ln for _, ln in runs)
    print(f'\nuser data        {total_user:,} B')
    print(f'covered          {covered:,} B ({covered/total_user*100:.1f}%)')
    print(f'OUTSIDE          {outside_bytes:,} B in {len(runs):,} runs >= {a.min_len} B')

    # 5. score each run for prose-likeness ON THE JP BASELINE (s57d, the maintainer: "fix the score").
    # The old score decoded the SHIPPED bytes and joined the tokens into one string, so markup
    # ('{1A}', '·11·', '\\n') counted 2-4 characters each and diluted real Japanese below 0.5 (poison
    # test: 0x4F813C's pages scored 0.34 / 0.28), while our DTE English decodes as kana and scored up.
    # Now: split the run at 0x00 into pieces; a piece counts only when its SHIPPED bytes are identical
    # to the JP disc's (we never wrote it) and the JP bytes read as dialogue under the bigram model of
    # jp_string_census.py (held-out JP rows p05 0.63; our English at the same offsets p99 0.21).
    import jp_string_census as JC
    jp_img = JC.JP.read_bytes()
    jp_model = JC.model(jp_img, JC.rec_rows())

    def prose_score(off: int, ln: int) -> tuple[float, str]:
        best, sample, k = 0.0, '', 0
        # the shipped track is longer (our appended blob); past the JP image's end nothing is Japanese
        jb = L.linear(jp_img, off, ln) if off < len(jp_img) else b''
        sb = L.linear(data, off, ln)
        if not jb:
            return 0.0, ''
        # same scope as the census: the shipped x86 dev-tool fragment + its SJIS data is never drawn by
        # the game, and past TEXT_END the track is ADPCM/graphics (s57d: 13 false NEW runs, all in these)
        if JC.X86[0] <= off < JC.X86[1] or off >= JC.TEXT_END:
            return 0.0, ''
        while k < len(jb):
            e = jb.find(b'\x00', k)
            e = len(jb) if e < 0 else e
            if e - k >= 4 and jb[k:e] == sb[k:e]:
                toks = JC.tokens(jb[k:e])
                sc = jp_model.score(toks)
                if sc > best:
                    best, sample = sc, ''.join(toks)[:60]
            k = e + 1
        return best, sample

    rows, prose = [], 0
    for off, ln in runs:
        sc, sample = prose_score(off, ln)
        if sc >= a.prose_score:
            prose += 1
        rows.append((off, ln, sc, sample))

    # The 22 known prose runs are TRIAGED, not fixed (6 recovered a full-length copy, 16 are cut in the
    # source). Without a baseline the gate can only ever say "22", which is the same as not gating: a new
    # untranslated string would hide inside the same count forever. The baseline names the offsets we have
    # already looked at, so --fail fires on anything NEW.
    baseline_path = pathlib.Path(a.baseline)
    known: dict[int, str] = {}
    if baseline_path.exists():
        for r in csv.DictReader(open(baseline_path, encoding='utf-8'), delimiter='\t'):
            try:
                known[int(r['offset'], 16)] = r.get('disposition', '')
            except (KeyError, ValueError):
                pass
    new_prose = [r for r in rows if r[2] >= a.prose_score and r[0] not in known]

    rows.sort(key=lambda r: -r[2])
    out = pathlib.Path(a.out)
    if not out.is_absolute():          # assemble passes a relative --out; relative_to(ROOT) then raises
        out = ROOT / out
    with out.open('w', encoding='utf-8') as f:
        f.write('offset\tsrc_bytes\tscore\tsample\n')
        for off, ln, sc, sample in rows:
            f.write(f'0x{off:06X}\t{ln}\t{sc:.2f}\t{sample}\n')
    try:
        shown = out.relative_to(ROOT)
    except ValueError:
        shown = out
    print(f'-> {shown}  ({len(rows):,} rows)')
    print(f'prose-looking OUTSIDE runs (score >= {a.prose_score}): {prose:,}'
          f'  ({len(known)} in baseline, {len(new_prose)} NEW)')
    for off, ln, sc, sample in rows[:10]:
        print(f'  0x{off:06X} {ln:>5}B score={sc:5.2f} {sample[:44]!r}')

    if a.fail and new_prose:
        print(f'\nFAIL: {len(new_prose):,} prose-looking run(s) outside every class and NOT in the baseline:')
        for off, ln, sc, sample in new_prose[:20]:
            print(f'  0x{off:06X} {ln:>5}B score={sc:5.2f} {sample[:56]!r}')
        print(f'   -> triage each one, then add it to {baseline_path.name}')
        return 1
    if a.fail:
        print(f'\nPASS: no NEW prose-looking runs ({prose:,} known/triaged)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
