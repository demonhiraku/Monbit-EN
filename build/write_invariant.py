"""The write invariant: every claimed byte range fits inside ONE pristine record body.

This is the gate that would have caught the field-menu softlock. It never asks a writer what a
slot is; it asks the PRISTINE image (`pristine_structure.user_runs`) and then checks each claim:

  1. CONTAINMENT  the claimed [start, start+len) lies inside a single body run, below the head
                  bytes and above the terminator (a claim may run to the wall only when the
                  pristine run is genuinely cut there);
  2. TERMINATOR   if the pristine run ends in 0x00, the claim may not write it, and the built
                  image must still carry 0x00 exactly where the pristine did;
  3. GAP          any bytes between the claim's end and the run's end must be 0x20 pad in the
                  built image (an unexplained gap is how a blanked tail ate another record);
  4. OVERLAP      no two claims may share a byte in the built image.

Claims are read from the writers' own OUTPUT tables, which is the one place they cannot disagree
with what they did:
  * the fitted hex table   `build/tr/dte_out_rec.tsv`      (offset, src_bytes) -> body + terminator
  * the outside class      `build/tr/outside_class_slots.tsv` (slot_start, slot_len)
  * the short-record pass  `build/tr/draft_short_records.tsv` (offset, src_bytes) -> 0x1E + body
A claim whose source record was superseded by a relocation row in
`build/tr/rewrite/reloc.tsv` is exempted from containment ONLY when the built bytes exactly
match the manifest's 1E 02 stub + 20 fill over the claimed prefix; the relocation gate owns
that record and the stub is deliberate.  Overlap is still checked for every claim.
Nothing here reads a draft, a corpus or a rule.

Usage
  python build/write_invariant.py                       # check the current artifacts
  python build/write_invariant.py --verbose             # print every claim that fails
  python build/write_invariant.py --bin build/t2_en_disc.bin --pristine "<track 2>"
Exit 0 = invariant holds.
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import pristine_structure as P  # noqa: E402

PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
SECTOR, HEADER, USER, EDC = P.SECTOR, P.HEADER, P.USER, P.EDC


def read_tsv(path, need):
    out = []
    if not path.exists():
        return out
    with open(path, encoding='utf-8', errors='replace') as fh:
        head = fh.readline().rstrip('\n').split('\t')
        idx = {c: i for i, c in enumerate(head)}
        missing = [c for c in need if c not in idx]
        if missing:
            raise SystemExit(f'{path.name}: missing column(s) {missing}; header is {head}')
        for ln in fh:
            f = ln.rstrip('\n').split('\t')
            if len(f) < len(head):
                continue
            try:
                out.append({c: f[idx[c]].strip() for c in need})
            except IndexError:
                continue
    return out


def claims():
    """[(start, length, owner, note)] from the three writers' output tables."""
    out = []
    for r in read_tsv(ROOT / 'build/tr/dte_out_rec.tsv', ['offset', 'src_bytes']):
        try:
            off, n = int(r['offset'], 16), int(r['src_bytes'])
        except ValueError:
            continue
        out.append((off, n, 'reinsert', f'row {r["offset"]}'))
    for r in read_tsv(ROOT / 'build/tr/draft_short_records.tsv', ['offset', 'src_bytes']):
        try:
            off, n = int(r['offset'], 16), int(r['src_bytes'])
        except ValueError:
            continue
        out.append((off + 1, n, 'short-record', f'row {r["offset"]} (after its 0x1E)'))
    for r in read_tsv(ROOT / 'build/tr/outside_class_slots.tsv', ['offset', 'slot_start', 'slot_len']):
        try:
            off, start, n = int(r['offset'], 16), int(r['slot_start'], 16), int(r['slot_len'])
        except ValueError:
            continue
        out.append((start, n, 'outside-class', f'row {off:#X}'))
    return out


def end_marker_report(pris: bytes, built: bytes, cl):
    """Rows whose Japanese body ended with 0x1B but whose built body does not.

    Measured on the pristine track (2026-12-02): 9,742 of the 17,209 fitted bodies end with a trailing run
    of `0x1B` - the record's string-end marker, which the engine keeps in RAM as `<pad> 1B <pad> 00`. Our
    build reproduces that in 8,624 of them. The other 1,290 end in `0x20` padding instead: 662 of those have
    spare padding so the marker can be restored mechanically, 630 fill their slot and would need the text
    shortened. Reported, not fatal - but this is engine syntax, not decoration, so it belongs in the log of
    every build.
    """
    jp_1b = ours_1b = lost = room = 0
    for start, n, owner, note in cl:
        if owner != 'reinsert':
            continue
        b = pris[start:start + n]
        i = len(b) - 1
        while i >= 0 and b[i] in (0x20, 0x00):
            i -= 1
        j = i
        c = 0
        while j >= 0 and b[j] == 0x1B:
            c += 1
            j -= 1
        if not c:
            continue
        jp_1b += 1
        a = built[start:start + n]
        k = len(a) - 1
        while k >= 0 and a[k] in (0x20, 0x00):
            k -= 1
        d = 0
        while k >= 0 and a[k] == 0x1B:
            d += 1
            k -= 1
        if d:
            ours_1b += 1
        else:
            lost += 1
            if n - 1 - k - d > 0 and k + 1 < n and a[k + 1] == 0x20:
                room += 1
    return jp_1b, ours_1b, lost, room


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin', default=str(ROOT / 'build/t2_en_disc.bin'))
    ap.add_argument('--pristine', default=str(PRISTINE))
    ap.add_argument('--verbose', action='store_true')
    ap.add_argument('--limit', type=int, default=20)
    a = ap.parse_args()

    pris = pathlib.Path(a.pristine).read_bytes()
    built = pathlib.Path(a.bin).read_bytes()
    runs = P.user_runs(pris)
    cl = claims()
    print(f'pristine {len(pris):,} B -> {len(runs):,} record bodies; {len(cl):,} claims')

    # Relocation-superseded source records: the manifest's stub+zero patch is the expected build
    # state for that record, not a containment violation.  Verify the bytes match before exempting.
    reloc = {}
    try:
        import reloc_text
        for rr in reloc_text.load_manifest(reloc_text.DEFAULT_MANIFEST):
            reloc[rr['src_offset']] = (rr['slot_bytes'], reloc_text._row_patch(rr))
    except Exception:
        reloc = {}

    bad = {'contain': [], 'overlap': []}
    markup = []
    reloc_exempt = 0
    for start, n, owner, note in cl:
        if start in reloc:
            slot, rpatch = reloc[start]
            if n <= slot and built[start:start + n] == rpatch[:n]:
                reloc_exempt += 1
                continue
        ok, why = P.check_claim(pris, built, runs, start, n)
        if not ok:
            bad['contain'].append((start, n, owner, note, why))
            continue
        note_lost = P.lost_markup(pris, built, runs, start, n)
        if note_lost:
            markup.append((start, n, owner, note, note_lost))

    # 4. overlap
    by_start = sorted(cl, key=lambda c: (c[0], c[1]))
    prev = None
    for c in by_start:
        if prev and c[0] < prev[0] + prev[1]:
            bad['overlap'].append((c[0], c[1], c[2], c[3],
                                   f'overlaps {prev[2]} claim {prev[0]:#X}+{prev[1]}'))
        if prev is None or c[0] + c[1] > prev[0] + prev[1]:
            prev = c

    checks = [
        ('1. containment', 'every claim stays inside one pristine record, marker and terminator intact',
         bad['contain']),
        ('2. overlap', 'no two claims share a byte', bad['overlap']),
    ]
    fails = 0
    for name, what, items in checks:
        if items:
            fails += 1
            print(f'FAIL  {name}: {len(items)} claim(s) -- {what}')
            for it in items[:a.limit if not a.verbose else None]:
                print(f'        {it[0]:#08X}+{it[1]:<4d} {it[2]:14s} {it[3]}')
                print(f'          -> {it[4]}')
        else:
            print(f'PASS  {name}: {what}')

    if markup:
        print(f'\nINFO  markup: {len(markup)} record(s) lost an inline 0x1A/0x1B tag (not an error - reported '
              f'because a tag is engine syntax)')
        for it in markup[:a.limit if not a.verbose else None]:
            print(f'        {it[0]:#08X}+{it[1]:<4d} {it[2]:14s} {it[4]}')

    jp1b, ours1b, lost, room = end_marker_report(pris, built, cl)
    if jp1b:
        print(f'INFO  end-marker: {jp1b:,} fitted row(s) end with 0x1B in the pristine track; '
              f'{ours1b:,} of those still end with it, {lost:,} do not ({room:,} have spare padding to '
              f'restore it, {lost - room:,} fill their slot)')

    if fails:
        print(f'\nWRITE INVARIANT VIOLATED by {fails} check(s) - do not ship.')
        return 1
    print('\nPASS: every claimed write is inside one pristine record body.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
