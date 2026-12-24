"""Every byte the build CHANGES in Track 2 must lie inside a DECLARED write span.

WHY (PA-2, adopted 2026-12-06 from `vendor/_ref/translate-retro-game/scripts/romdiff.py`)
  `patch_overlap_gate` is a BLACKLIST: "you did not write into a sensitive code block". This is the
  inverse question, which nothing asked: "you wrote somewhere you never declared". The failure class
  is a stale/off-by-one table offset, a wrong sector base, or a writer that pads past its slot: the
  text still passes every unit test because the tested rows are fine, while an untested byte lands in
  a pointer table or a streamed asset and only shows up as a corrupt screen hours later.

WHAT COUNTS AS DECLARED (all of it derived from the artifacts, never a hand list of offsets)
  1. `tr/dte_out_rec.tsv` + `reinsert.slot_spec()` — the writer's own extent rule. For each row the
     body starts at `body_start()`, is `n` bytes long, and the terminator byte (for a `\\x00` slot)
     is written too. This is the same code the build runs, imported, not re-modelled.
  2. `tr/draft_short_records.tsv` — `[offset+1, offset+1+src_bytes)`; the writer states it leaves
     the `0x1E` and the `0x00` alone.
  3. `tr/outside_class_slots.tsv` — the sector-wall class: a body that runs to the wall of its
     sector's user area, plus the continuation the table records.
  4. The patchers' own OLD byte strings (`vwf_patch`, `indent_patch`, `dte_patch`): a code patch
     declares itself by the bytes it replaces, so the sites are found in the pristine stream.

  Everything is measured in the USER-DATA stream (2048 B/sector): the EDC/ECC bytes of a touched
  sector are DERIVED by edcre and are not a declaration, so including them would only create noise.
  A side effect is that a text body running through the ECC area shows up here as a span that stops
  at the wall and continues at the recorded continuation offset.

  THE DISC STAGE IS NOT GATED YET (PA-2b). The shipped disc carries ~260 KB more changed bytes than
  the body image - the appended 8 KB installer block, the banner panel records, the item/title/name
  label tables and a few code stubs, all written AFTER framing. `--disc-report` prints today's
  residual so the next session can watch it shrink; only the body image is a PASS/FAIL statement.

FLOORS (a gate is only as wide as its class)
  `SPAN_FLOOR` and `COVER_FLOOR` are the measured declaration minimums. If a table is emptied or a
  row silently disappears, coverage collapses and this gate fails instead of passing vacuously.

Usage
  python build/declared_range_gate.py              # PASS/FAIL + up to 40 stray runs
  python build/declared_range_gate.py --strays 200 # more detail
  python build/declared_range_gate.py --json       # machine-readable summary
  python build/declared_range_gate.py --selftest   # synthetic proof the detector fires
Exit 0 only when every changed user-data byte is inside a declared span.
"""
import argparse
import bisect
import csv
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUILD = ROOT / 'build'
sys.path.insert(0, str(BUILD))

import reinsert  # noqa: E402  (the writer's own §body_start / §slot_spec)

SECTOR, HEADER, DATA = reinsert.SECTOR, reinsert.HEADER, reinsert.DATA
PRISTINE = ROOT / 'Games' / 'Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
BODY = BUILD / 't2_en_dte_rec.bin'
DISC = BUILD / 't2_en_disc.bin'

# Measured on build 52b59e36 (session 38): 17,202 row claims merge into 5,526 contiguous
# declared spans; 409,679 changed user-data bytes, 409,679 of them inside a span (0 stray).
# Floors are ratchets: they may only go up, and they exist so an emptied table fails instead of
# passing vacuously.
SPAN_FLOOR = 5_000         # merged declared spans
CLAIM_FLOOR = 17_000       # row claims behind them (a table that loses rows must fail)
COVER_FLOOR = 400_000      # changed user-data bytes inside declared spans
CLAIMS = 0                 # row claims measured by text_spans() on the last call


def ud(raw):
    """User-data stream of a raw MODE1 track (headers and EDC/ECC dropped)."""
    out = bytearray()
    for s in range(len(raw) // SECTOR):
        base = s * SECTOR + HEADER
        out += raw[base:base + DATA]
    return bytes(out)


def raw2ud(off):
    lba, pos = divmod(off, SECTOR)
    if not HEADER <= pos < HEADER + DATA:
        return None                     # header or EDC/ECC: not a text byte
    return lba * DATA + (pos - HEADER)


def find_all(hay, needle):
    i = hay.find(needle)
    while i >= 0:
        yield i
        i = hay.find(needle, i + 1)


def text_spans(pris_raw, hex_tsv):
    global CLAIMS
    rows = []
    with open(hex_tsv, encoding='utf-8') as f:
        for r in csv.DictReader(f, delimiter='\t'):
            rows.append(int(r['offset'], 16))
    rows.sort()
    spans = []
    for i, off in enumerate(rows):
        nxt = rows[i + 1] if i + 1 < len(rows) else None
        n, term = reinsert.slot_spec(pris_raw, off, nxt)
        if n is None:
            continue
        bs = reinsert.body_start(pris_raw, off)
        # `n` is LINEAR (user bytes), and the de-framed ud stream is contiguous across sector walls,
        # so the declared range is a single `lo .. lo+n` interval - never a raw `bs+n` and never a
        # wall-by-wall split (that left 71 crossing rows 304 B short; measured s44).
        lo = raw2ud(bs)
        if lo is not None:
            spans.append((lo, lo + n + (1 if term == b'\x00' else 0)))
    CLAIMS = len(rows)
    return spans


def simple_spans(tsv, off_col, len_col, delta=0):
    spans = []
    if not pathlib.Path(tsv).exists():
        return spans
    with open(tsv, encoding='utf-8') as f:
        for r in csv.DictReader(f, delimiter='\t'):
            try:
                off = int(r[off_col], 16) + delta
                n = int(r[len_col])
            except (KeyError, ValueError):
                continue
            lo, hi = raw2ud(off), raw2ud(off + n - 1)
            if lo is not None and hi is not None:
                spans.append((lo, hi + 1))
    return spans


def outside_class_spans():
    spans = []
    tsv = BUILD / 'tr' / 'outside_class_slots.tsv'
    if not tsv.exists():
        return spans
    with open(tsv, encoding='utf-8') as f:
        for r in csv.DictReader(f, delimiter='\t'):
            try:
                s = int(r['slot_start'], 16)
                n = int(r['slot_len'])
            except (KeyError, ValueError):
                continue
            lo, hi = raw2ud(s), raw2ud(s + n - 1)
            if lo is None:
                continue
            spans.append((lo, hi + 1 if hi is not None else lo + 1))
            # continuation recorded by the classifier: `cont_offset` is the row it continues at,
            # `cont_len` the length of the continued body (both measured, see the table's evidence).
            cont = r.get('cont_offset') or ''
            clen = r.get('cont_len') or ''
            if cont and clen.isdigit() and int(clen) > 0:
                c = int(cont, 16)
                clo, chi = raw2ud(c), raw2ud(c + int(clen) - 1)
                if clo is not None and chi is not None:
                    spans.append((clo, chi + 1))
    return spans


def pattern_spans():
    """Code patches declare themselves: a patcher REPLACES its OLD byte string, wherever it finds it.

    The strings below are the patchers' own module constants (imported, not copied), so a change to
    what a patcher searches for changes the declaration with it. `dte_patch` builds its dispatch
    pattern inline in `main()`; it is repeated here because the site it rewrites ($7411) is the one
    hook with no module-level constant, and leaving it out is a 8-byte hole in the declaration.
    """
    import indent_patch as IP
    import vwf_patch as VW
    pats = [
        ('vwf BRANCH', VW.BRANCH), ('vwf TAIL', VW.TAIL), ('vwf CALL', VW.CALL),
        ('vwf TAG', VW.TAG), ('vwf KATA_LOW', VW.KATA_LOW), ('vwf CALL_816', VW.CALL_NEW),
        ('vwf CLEAR_LOOP', VW.CLEAR_LOOP), ('vwf ADV_MATH', VW.ADV_MATH),
        ('vwf SHIFT_ROUTINE', VW.SHIFT_ROUTINE), ('vwf ADVANCE_SITE', VW.ADVANCE_SITE),
        ('vwf SECOND_ADV', VW.SECOND_ADV), ('vwf COLUMN_TABLE', VW.COLUMN_TABLE),
        ('indent OLD', IP.OLD),
        ('dte dispatch', bytes([0xC9, 0x80, 0x90, 0x4F, 0xC9, 0xA0, 0xB0, 0x4B])),
    ]
    pris = ud(PRISTINE.read_bytes())
    spans = []
    for _label, pat in pats:
        for hit in find_all(pris, pat):      # already a USER-DATA offset
            spans.append((hit, hit + len(pat)))
    return spans


def load_spans(new_ud):
    pris_raw = PRISTINE.read_bytes()
    spans = []
    spans += text_spans(pris_raw, BUILD / 'tr' / 'dte_out_rec.tsv')
    spans += simple_spans(BUILD / 'tr' / 'draft_short_records.tsv', 'offset', 'src_bytes', delta=1)
    spans += outside_class_spans()
    spans += pattern_spans()
    return spans


def merge(spans):
    out = []
    for lo, hi in sorted(spans):
        if out and lo <= out[-1][1]:
            out[-1] = (out[-1][0], max(hi, out[-1][1]))
        else:
            out.append((lo, hi))
    return out


def check(orig, new, spans):
    """Return (errors, covered_bytes, changed_bytes, stray_runs)."""
    if len(orig) != len(new):
        return ['length differs: orig %d, new %d' % (len(orig), len(new))], 0, 0, []
    merged = merge(spans)
    starts = [lo for lo, _ in merged]
    changed = covered = 0
    errs, strays = [], []
    i, n = 0, len(new)
    while i < n:
        if orig[i] == new[i]:
            i += 1
            continue
        j = i
        while j < n and orig[j] != new[j]:
            j += 1
        changed += j - i
        k = bisect.bisect_right(starts, i) - 1
        if k >= 0 and merged[k][1] >= j:
            covered += j - i
        else:
            strays.append((i, j))
            if len(errs) < 50:
                errs.append('stray %07X-%07X (%d B) orig=%s new=%s'
                            % (i, j, j - i, orig[i:i + 12].hex(), new[i:i + 12].hex()))
        i = j
    stray_bytes = sum(e - s for s, e in strays)
    if stray_bytes:
        errs.append('%d changed byte(s) outside every declared span (in %d run(s))'
                    % (stray_bytes, len(strays)))
    return errs, covered, changed, strays


def selftest():
    orig = bytes(range(256)) * 4
    new = bytearray(orig)
    new[0x101:0x103] = b'\xaa\xbb'
    spans = [(0x100, 0x104)]
    errs, cov, chg, strays = check(orig, bytes(new), spans)
    assert not errs and cov == 2 and chg == 2, (errs, cov, chg)
    new[0x201] = 0x99                               # a byte in no span
    errs, cov, chg, strays = check(orig, bytes(new), spans)
    assert errs and stray_bytes(strays) == 1, errs
    errs, *_ = check(orig, bytes(new), [])          # an EMPTY declaration must fail loudly
    assert errs, 'empty declaration passed'
    errs, *_ = check(orig[:-4], bytes(new), spans)  # a truncated body image must fail
    assert errs, 'length mismatch passed'
    print('selftest ok')


def stray_bytes(strays):
    return sum(e - s for s, e in strays)


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--strays', type=int, default=40, help='stray runs to print')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--body', default=str(BODY), help='built Track-2 image to check')
    ap.add_argument('--pristine', default=str(PRISTINE), help='pristine Track-2 image')
    ap.add_argument('--disc-report', action='store_true',
                    help="print the NOT-YET-GATED disc-stage residual (PA-2b) and exit 0")
    a = ap.parse_args(argv[1:])
    if a.selftest:
        return selftest()

    orig = ud(pathlib.Path(a.pristine).read_bytes())
    new = ud(pathlib.Path(a.body).read_bytes())
    spans = load_spans(new)
    merged = merge(spans)
    errs, covered, changed, strays = check(orig, new, spans)

    if a.disc_report:
        disc = ud(DISC.read_bytes())
        orig2 = orig + b'\xff' * max(0, len(disc) - len(orig))
        spans2 = spans + [(len(orig), len(disc))]      # the appended installer block, 8 KB
        e2, c2, ch2, st2 = check(orig2[:len(disc)], disc, spans2)
        print('DISC STAGE (PA-2b, not gated): changed %d B, declared %d B, stray %d B in %d runs'
              % (ch2, c2, stray_bytes(st2), len(st2)))
        bands = {}
        for lo, hi in st2:
            bands[(lo // 0x10000) * 0x10000] = bands.get((lo // 0x10000) * 0x10000, 0) + hi - lo
        top = sorted(bands.items(), key=lambda kv: -kv[1])[:8]
        print('  top stray 64K bands: ' + ', '.join('%07X:%d' % kv for kv in top))
        return 0

    summary = {
        'declared_spans': len(merged),
        'claims': CLAIMS,
        'declared_bytes': sum(hi - lo for lo, hi in merged),
        'changed_bytes': changed,
        'covered_bytes': covered,
        'stray_bytes': stray_bytes(strays),
        'stray_runs': len(strays),
        'floors': {'spans': SPAN_FLOOR, 'cover': COVER_FLOOR},
    }
    if a.json:
        print(json.dumps(summary, indent=2))
    else:
        print('declared %d spans / %d B ; changed %d B ; covered %d B ; stray %d B in %d runs'
              % (len(merged), sum(hi - lo for lo, hi in merged), changed, covered,
                 summary['stray_bytes'], len(strays)))
    if len(merged) < SPAN_FLOOR:
        errs.append('declaration FLOOR: %d spans < %d (a table lost rows)' % (len(merged), SPAN_FLOOR))
    if CLAIMS < CLAIM_FLOOR:
        errs.append('claim FLOOR: %d row claims < %d (a table lost rows)' % (CLAIMS, CLAIM_FLOOR))
    if covered < COVER_FLOOR:
        errs.append('coverage FLOOR: %d B < %d B' % (covered, COVER_FLOOR))
    for e in errs[:a.strays]:
        print('  ' + e)
    if errs:
        print('FAIL')
        return 1
    print('PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
