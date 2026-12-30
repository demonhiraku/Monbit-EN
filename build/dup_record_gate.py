"""Gate: a JP record that exists at TWO offsets must be translated at BOTH of them.

WHY (measured 2026-12-06, session 34, on the shipped body `e15a14a8`):

The game ships the same Japanese record at more than one disc offset — a second copy that a
different scene loads. `corpus.tsv`, `dte_out_rec.tsv` and every writer are keyed by OFFSET, so
a row written for one copy leaves the other one Japanese, and **no existing gate can see it**:

  * `untranslated_scan` only inspects offsets that are CLAIMED, and the twin is not claimed;
  * `jp_census` files it under "still JP in the image", a ratchet bucket, not a defect;
  * the DTE/byte-class gates start from the row, so a record with no row is invisible.

Live proof this session: the egg chest's box 4 read disc `0x231CAE`, which is 50 bytes INSIDE a
record that starts at `0x231C7C` — a byte-identical copy of the Great Priest speech already
shipped at `0x12C9F2`. Because only `0x12C9F2` had a row, the chest drew Japanese while every
gate was green. After adding `0X231C7C` the two copies both carry the same English (335 B of
351, 8 pages x 3 lines) and this gate reports that group clean.

WHY IT HASHES THE PRISTINE IMAGE (`t2_vwf.bin`), NOT THE SHIPPED BODY: once one copy is
translated the two offsets no longer match. Hashing the shipped body splits every pair apart
the moment it is half-fixed — which is exactly why this defect survived every previous pass.

UNIVERSE: the union of the shipped claims (`dte_out_rec.tsv`, offset -> src_bytes) and the
strict record table (`messages_strict.tsv`). Records in NEITHER list cannot be seen by this
gate; `blind_claims` prints how many claims that leaves out so the limit is declared rather
than assumed.

CLASSES (each one is a fix decision, not a preference):

  mixed   HARD directional, ratcheted: at least one copy is claimed and at least one is not.
          The fix is a row for the unclaimed copy (or writer-side mirroring, which would take
          this class to 0 in one step). Ratcheted at the measured count until then.
  orphan  ratcheted: a duplicate group where NO copy is claimed. There is no translated twin to
          copy from, so it needs a row written from scratch. A second, separate job.
  short   NOT gated: collisions of texts shorter than `MIN_TEXT` bytes (`。`, `は`, …) are
          frequent and meaningless as translation defects - 49 mixed groups at 1 B vs 25 at 8 B.
          Reported so the gap is visible, never counted against the build.

  python build/dup_record_gate.py                       # pristine image, shipped claims
  python build/dup_record_gate.py --out build/tr/dup_record_split.tsv
  python build/dup_record_gate.py --selftest            # drops a claim, asserts the gate fires
  python build/dup_record_gate.py --ratchet build/gate_baselines.json

Exit 0 when `mixed` and `orphan` are at or below their baselines, 1 otherwise.
"""
import argparse
import bisect
import collections
import hashlib
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent

TERM = 0x1B          # record terminator inside the slot
NUL = 0x00           # the other terminator the game uses
MIN_TEXT = 8         # below this a byte-identical twin is noise, not a translation defect

DEFAULT_BIN = 'build/t2_vwf.bin'          # PRISTINE: a translated copy still matches its twin
DEFAULT_CLAIMS = 'build/tr/dte_out_rec.tsv'
DEFAULT_RECORDS = 'build/messages_strict.tsv'
DEFAULT_RATCHET = 'build/gate_baselines.json'

HARD = ('mixed',)     # must reach 0 once mirroring or a row lands
SOFT = ('orphan',)    # ratcheted at the measured count


def table(path):
    """offset -> src_bytes for a TSV whose first column is a hex offset and second a byte count."""
    out = {}
    p = pathlib.Path(path)
    for line in p.read_text(encoding='utf-8', errors='replace').splitlines():
        f = line.split('\t')
        if len(f) < 2 or not f[0].lower().startswith('0x'):
            continue
        try:
            out[int(f[0], 16)] = int(f[1])
        except ValueError:
            continue
    return out


def classify(n_claimed, n_members, short):
    """One place decides the class, so the selftest exercises exactly what the audit uses."""
    if short:
        return 'short'
    if n_claimed == 0:
        return 'orphan'
    if n_claimed < n_members:
        return 'mixed'
    return 'clean'


def text_bytes(image, off, n):
    """The record's bytes, cut at the SLOT's end, not at the first $1B.

    $1B is the record terminator, but it ALSO occurs mid-record (measured 2026-12-06: 0x282DD3), so
    cutting there produced 3 bogus "duplicate groups" that were really prefix collisions - and left
    a genuine twin unmatched. Cut at the first $00 (the pad terminator) and drop the $20 padding
    instead; two records that are byte-identical up to their slot still match.
    """
    body = image[off:off + n]
    for i, b in enumerate(body):
        if b == NUL:
            body = body[:i]
            break
    return body.rstrip(b'\x20')


def span_index(claims):
    """(sorted (start, end) claim spans, their start list) for interior tests."""
    spans = sorted((off, off + n) for off, n in claims.items() if n > 0)
    return spans, [st for st, _e in spans]


def is_interior(off, spans, starts):
    """True when `off` falls strictly inside another record's declared span."""
    i = bisect.bisect_left(starts, off) - 1
    return i >= 0 and spans[i][0] < off < spans[i][1]


def interior_offsets(claims):
    """Offsets that fall STRICTLY INSIDE another claim's declared span - not record starts.

    Measured 2026-12-06: 83 of the 94 "unclaimed twins" the gate reported are interior offsets of a
    record that is already claimed (e.g. 0x136EC9 sits inside 0x136EA8, whose declared span runs to
    0x136EEA). They match a sibling's bytes because they are a sub-span of one, and writing English
    there corrupts the record that owns them - `preflight.py` caught 83 span overlaps when a draft
    tried it. A twin must be a record START, so these are excluded and reported separately.
    """
    spans = sorted((off, off + n) for off, n in claims.items() if n > 0)
    starts = [s for s, _e in spans]
    out = set()
    for off in claims:
        i = bisect.bisect_left(starts, off) - 1
        if i >= 0 and spans[i][0] < off < spans[i][1]:
            out.add(off)
    return out


def audit(image, claims, records):
    """Group every known offset by its PRISTINE text and classify each duplicate group."""
    spans, starts = span_index(claims)
    universe = {o: n for o, n in records.items() if not is_interior(o, spans, starts)}
    universe.update(claims)                       # claims win on overlap (they carry the shipped size)
    groups = collections.defaultdict(list)
    for off, n in universe.items():
        if off <= 0 or off + n > len(image):
            continue
        txt = text_bytes(image, off, n)
        groups[hashlib.sha1(txt).hexdigest()].append((off, len(txt), txt))

    rows, counts = [], collections.Counter()
    for key, members in groups.items():
        if len(members) < 2:
            continue
        claimed = [off for off, _n, _t in members if off in claims]
        short = max(n for _o, n, _t in members) < MIN_TEXT
        cls = classify(len(claimed), len(members), short)
        counts[cls] += 1
        for off, n, txt in members:
            rows.append({'cls': cls, 'off': off, 'claim': off in claims,
                         'group': len(members), 'n': n, 'txt': txt})
    return counts, rows


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--bin', default=DEFAULT_BIN)
    ap.add_argument('--claims', default=DEFAULT_CLAIMS)
    ap.add_argument('--records', default=DEFAULT_RECORDS)
    ap.add_argument('--ratchet', default=None)
    ap.add_argument('--out', default=None)
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    image = pathlib.Path(a.bin).read_bytes()
    claims, records = table(a.claims), table(a.records)
    if a.selftest:
        return selftest(image, claims, records)

    counts, rows = audit(image, claims, records)
    blind = [off for off in claims if off not in records]
    print(f'gate 21 dup_record  (pristine {a.bin}, {len(claims)} claims, {len(records)} records)')
    print(f'  mixed   {counts["mixed"]:4d} duplicate group(s), '
          f'{sum(1 for r in rows if r["cls"] == "mixed" and not r["claim"]):4d} unclaimed offset(s)'
          '   HARD: a row per copy, or writer-side mirroring')
    print(f'  orphan  {counts["orphan"]:4d} duplicate group(s), '
          f'{sum(1 for r in rows if r["cls"] == "orphan"):4d} offset(s), none claimed   ratcheted')
    print(f'  short   {counts["short"]:4d} duplicate group(s) under {MIN_TEXT} B   not gated (see docstring)')
    print(f'  clean   {counts["clean"]:4d} duplicate group(s), every copy claimed')
    print(f'  blind_claims {len(blind)} claim(s) are not in {a.records}, so their twins '
          'are outside this gate\'s universe')

    if a.out:
        out = pathlib.Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open('w', encoding='utf-8', newline='\n') as fh:
            fh.write('class\toffset\tclaimed\tgroup_size\ttext_bytes\ttext\n')
            for r in sorted(rows, key=lambda r: (r['cls'], r['off'])):
                txt = r['txt'].decode('ascii', 'replace').replace('\t', ' ').replace('\n', ' ')[:60]
                fh.write(f'{r["cls"]}\t0x{r["off"]:06X}\t{int(r["claim"])}\t{r["group"]}\t{r["n"]}\t{txt}\n')
        print(f'  -> {a.out} ({len(rows)} rows)')

    if not a.ratchet:
        return 0
    base = json.loads(pathlib.Path(a.ratchet).read_text(encoding='utf-8'))
    bad = 0
    for cls, key in (('mixed', 'dup_record_mixed'), ('orphan', 'dup_record_orphan')):
        allowed = base.get(key)
        if allowed is None:
            print(f'  FAIL ratchet has no `{key}` baseline (add it: {counts[cls]})')
            bad = 1
        elif counts[cls] > allowed:
            print(f'  FAIL {cls} {counts[cls]} > baseline {allowed}')
            bad = 1
        else:
            print(f'  ok   {cls} {counts[cls]} <= baseline {allowed}')
    return bad


def selftest(image, claims, records):
    """Classifier table first, then a real clean group with one claim removed."""
    cases = [((1, 2, False), 'mixed'), ((0, 2, False), 'orphan'),
             ((2, 2, False), 'clean'), ((1, 2, True), 'short')]
    bad = [(args, got, want) for args, want in cases for got in (classify(*args),) if got != want]
    if bad:
        print(f'FAIL classifier: {bad}')
        return 1
    print('PASS classifier: mixed/orphan/clean/short')

    counts0, rows0 = audit(image, claims, records)
    clean = [r for r in rows0 if r['cls'] == 'clean']
    if not clean:
        print('FAIL: no clean duplicate group to poison - cannot prove the gate fires')
        return 1
    victim = clean[0]['off']
    poisoned = {k: v for k, v in claims.items() if k != victim}
    counts1, rows1 = audit(image, poisoned, records)
    fired = [r for r in rows1 if r['off'] == victim and r['cls'] == 'mixed']
    ok = counts1['mixed'] == counts0['mixed'] + 1 and len(fired) == 1
    print(('PASS' if ok else 'FAIL') +
          f': dropped the claim for 0x{victim:06X} (a clean copy) -> '
          f'mixed {counts0["mixed"]}->{counts1["mixed"]}, '
          f'{"fired as mixed" if fired else "NOT noticed"}')
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
