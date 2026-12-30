"""Enumerate the runs AFTER the first inside each marker-less block, and write them.

A marker-less block is not one message: it is a short opcode head followed by SEVERAL `...1B 00`
messages that the pump draws in sequence. `markerless_enumerate.py` books the first run only, so every
later run stays Japanese and our ASCII font renders its bytes as junk — measured 2026-11-28 on the
chest block `0x231AE7` (3 messages: 念波 / 宝箱には… / ＠Ｍは…手に入れた) and its twin `0x231C16`.

Measured scope: **708 distinct runs, 316,742 occurrences** across the bank copies.

The 1B is INSIDE the slot (a marker-less body must end with it, exactly as the first run does), and
each run is written in place like any other marker-less body. A run's start may be preceded by a short
`0D` / `1A` / `0D 1A 0D` prologue (the separator between messages) — that prologue is NOT part of any
slot and must not be written.

Usage
  python build/markerless_runs.py --work build/tr/work_runs.tsv          # build the work list
  python build/markerless_runs.py --draft build/tr/draft_runs.tsv --write
      -> build/tr/draft_markerless_runs_rec.tsv  (one row per occurrence)
"""
import argparse
import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import rec_work as W                                  # noqa: E402
import protected                                      # noqa: E402

PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
PROLOGUE = (0x0D, 0x1A)


def runs_after_first(img, off, slot):
    """[(start, end_incl_1b)] for every run after the first in the block starting at `off`."""
    out, i = [], off + slot
    if img[i:i + 1] == b'\x00':          # the terminator that follows the run's own 0x1B
        i += 1
    while 0 <= i < len(img):
        j = i
        while j < i + 6 and img[j] in PROLOGUE:      # 0D / 1A separators between messages
            j += 1
        if j >= len(img) or img[j] in (0x00, 0x1B):
            break                                    # padding, or the pointer table
        e = img.find(b'\x1b\x00', j, j + 200)
        if e < 0:
            break
        out.append((j, e + 1))                       # the 1B belongs to the slot
        i = e + 2
    return out


def collect(img, ledger):
    """{ja: [(offset, n)]} for every extra run in the ledger's blocks."""
    seen, out = set(), {}
    seen_off = {protected.parse(r['offset']) for r in ledger}
    for r in ledger:
        # Skip the rows this tool itself appended (`why` = 'markerless run 2..N'): walking those as
        # blocks re-derives runs from runs, inflating the occurrence count (measured: 312k instead of
        # 311k, and the writer then wrote 5,476 of 178,336 rows because most "occurrences" were dupes).
        if (r.get('why') or '').startswith('markerless run'):
            continue
        off, slot = protected.parse(r['offset']), int(r['slot_bytes'] or 0)
        head = int(r.get('head') or 0)
        if not slot or off in seen:
            continue
        seen.add(off)
        # A SCRIPT block's string does not start at `off`: the ledger's head is the measured distance to
        # the text (0x231C16 head 6 -> string at 0x231C1C). Walking from `off` booked the block's own
        # first run as a "run 2", so two rows wrote the same bytes and the verify reported a body
        # mismatch (measured 2026-11-28 on 0x231C1C / 0x5903CB).
        for s, e in runs_after_first(img, off + head, slot):
            # A run whose body is already booked 1-3 bytes EARLIER is the same body with a `0D`/`1A`
            # separator still attached to the other row's start: two rows on one slot (measured
            # 2026-11-29: 0x2A208B booked by the first-run walk with a leading `1A`, and this tool
            # booking the same text again at 0x2A208C). Keep the row that already exists - it may be
            # translated, and moving it would shift its English by a byte.
            if any((s - d) in seen_off for d in (1, 2, 3)):
                continue
            txt = W.tolerant_decode(img[s:e - 1]) or ''
            if not txt or '?>' in txt:
                continue
            out.setdefault(txt, []).append((s, e - s))
    # The ledger can hold a block twice (block start and string start), which made every run appear
    # twice: 44,968 "fit" rows collapsed to 5,470 distinct offsets. Dedupe by offset — the disc's
    # occurrence count, not the ledger's row count, is what the writer needs.
    return {t: sorted(set(v)) for t, v in out.items()}


def owned_spans(root=ROOT):
    """[(start, end)] already owned by another writer — a run row must never overlap one.

    Two rows that share bytes corrupt each other and surface as `VERIFY ...: body mismatch` or
    `marker lost` (measured 2026-11-28 at 0x5903CB / 0x4FED41). The owned sets are the corpus records,
    the marker-less FIRST runs, the UI strings and the item-name copies.
    """
    import csv as _csv
    out = []
    def add(path, key_n='src_bytes'):
        p = root / path
        if not p.exists():
            return
        for r in _csv.DictReader(open(p, encoding='utf-8'), delimiter='\t'):
            try:
                o = protected.parse(r['offset'])
            except (KeyError, ValueError):
                continue
            if (r.get('why') or '').startswith('markerless run'):
                continue
            n = r.get(key_n) or r.get('slot_bytes') or '0'
            try:
                n = int(n)
            except ValueError:
                n = 0
            mk = 1 if (r.get('head') or '0') == '0' else 0
            out.append((o, o + max(1, n) + 1))
    add('build/dialogue_msg_rec.tsv')
    add('build/tr/markerless_enum.tsv', 'slot_bytes')
    add('build/tr/ui_strings.tsv')
    import item_names_patch as INP
    out += INP.copy_spans((root / 'build/t2_en_disc.bin').read_bytes())
    out += [(lo, hi) for lo, hi, _w in protected.PROTECTED]
    out.sort()
    return out


def overlaps(spans, a, b, own_off):
    import bisect
    starts = [s for s, _e in spans]
    i = bisect.bisect_right(starts, b) - 1
    while i >= 0 and spans[i][1] > a:
        lo, hi = spans[i]
        if lo < b and hi > a and not (lo == own_off or lo == a):
            return True
        i -= 1
    return False


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--bin', default=str(PRISTINE))
    ap.add_argument('--ledger', default='build/tr/markerless_enum.tsv')
    ap.add_argument('--work', help='write the distinct-run translation work list here')
    ap.add_argument('--draft', help='a translated draft (offset src_bytes en) to expand')
    ap.add_argument('--out', default='build/tr/draft_markerless_runs_rec.tsv')
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--append-ledger', action='store_true',
                    help='append the extra runs to the enumerator ledger, so the gate and the writer '
                         'see them as part of the marker-less class instead of being blind to them')
    a = ap.parse_args()

    img = pathlib.Path(a.bin).read_bytes()
    ledger = list(csv.DictReader(open(ROOT / a.ledger, encoding='utf-8'), delimiter='\t'))
    runs = collect(img, ledger)
    occ = sum(len(v) for v in runs.values())
    print(f'{len(ledger)} ledger blocks -> {len(runs)} distinct extra runs, {occ} occurrences')

    if a.work:
        p = ROOT / a.work
        with p.open('w', encoding='utf-8', newline='\n') as f:
            f.write('offset\ttarget\tnote\tja\n')
            for txt, where in sorted(runs.items(), key=lambda kv: kv[1][0][0]):
                off, n = where[0]
                f.write(f'0x{off:06X}\t{n}\tmarkerless run x{len(where)}\t{txt}\n')
        print(f'-> {p} ({len(runs)} rows, first occurrence each)')

    if a.append_ledger:
        # Close the gate's blind spot: the enumerator books one run per block, so every later run was
        # invisible to `untranslated_scan.py` (and to the writer). Append them in the ledger's own
        # schema, tagged `markerless-run` so a future reader can tell them apart.
        p = ROOT / a.ledger
        lines = p.read_text(encoding='utf-8').splitlines()
        hdr = lines[0].split('\t')
        have = {ln.split('\t')[0].lower() for ln in lines[1:] if ln.strip()}
        added = 0
        # A RUN THAT STARTS WITH 0x1E IS A MARKED RECORD, and the corpus already owns it (measured
        # 2026-12-01: 448 such rows, 444 of them exactly on a `0x1E` record offset, every one booked
        # `JP` and failing the gate as a phantom untranslated body). Skip them here instead of
        # advertising them as marker-less work.
        pris = PRISTINE.read_bytes() if PRISTINE.exists() else b''
        skipped_rec = 0
        with p.open('a', encoding='utf-8', newline='\n') as f:
            for txt, where in sorted(runs.items(), key=lambda kv: kv[1][0][0]):
                for s, n in where:
                    key = f'0x{s:06x}'
                    if key in have:
                        continue
                    if pris and s < len(pris) and pris[s] == 0x1E:
                        skipped_rec += 1
                        continue
                    have.add(key)
                    row = {h: '' for h in hdr}
                    row.update(offset=key, head='0', kind='plain', string_bytes=str(n - 1),
                               slot_bytes=str(n), status='JP', why='markerless run 2..N',
                               candidates='', ja=txt)
                    f.write('\t'.join(row.get(h, '') for h in hdr) + '\n')
                    added += 1
        print(f'appended {added} run rows to {a.ledger}'
              + (f'  (skipped {skipped_rec}: they start with 0x1E, i.e. a marked record the corpus owns)'
                 if skipped_rec else ''))

    if a.draft:
        answers = {}
        for i, ln in enumerate(pathlib.Path(a.draft).read_text(encoding='utf-8').splitlines()):
            if i == 0 and ln.lower().startswith('offset'):
                continue
            f = ln.split('\t')
            if len(f) >= 3:
                try:
                    answers[protected.parse(f[0])] = f[-1].strip()
                except ValueError:
                    pass
        # map an answer back to its text through the work list's offsets
        by_off = {where[0][0]: txt for txt, where in runs.items()}
        spans = owned_spans()
        rows, nofit, clash = [], 0, 0
        for off, en in answers.items():
            txt = by_off.get(off)
            if not txt or not en:
                continue
            from reinsert import enc_body
            for s, n in runs[txt]:
                if overlaps(spans, s, s + n, s):
                    clash += 1
                    continue
                if len(enc_body(en.replace('{1B}', '[1B]'))) > n:
                    nofit += 1
                    continue
                rows.append((s, n, en))
        rows.sort()
        print(f'{len(answers)} answers -> {len(rows)} rows; {nofit} did not fit a copy; '
              f'{clash} overlapped a span another writer owns')
        if a.write and rows:
            out = ROOT / a.out
            existing = {}
            if out.exists():
                for i, ln in enumerate(out.read_text(encoding='utf-8').splitlines()):
                    if i == 0 and ln.lower().startswith('offset'):
                        continue
                    f = ln.split('\t')
                    if len(f) >= 3:
                        existing[f[0].upper()] = (f[0], f[1], f[2])
            for s, n, en in rows:
                existing[f'0X{s:06X}'] = (f'0x{s:06X}', str(n), en)
            with out.open('w', encoding='utf-8', newline='\n') as fh:
                fh.write('offset\tsrc_bytes\ten\n')
                for k in sorted(existing, key=lambda s: protected.parse(s)):
                    o, n, en = existing[k]
                    fh.write(f'{o}\t{n}\t{en}\n')
            print(f'wrote {out} ({len(existing)} rows)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
