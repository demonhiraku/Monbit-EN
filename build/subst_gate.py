"""Substitution-integrity gate: a translated body must keep every runtime call the JP makes.

The defect class (found 2026-11-30, scanner_notes.md §9)
--------------------------------------------------------
Every existing gate asks "is it still Japanese?".  None asked "did the substitution structure
survive?", so 103 rows shipped through a green build — including the item-pickup message the player
sees every time they take an item, where `81 97 11` had become a bare `11`.

  JP  81 97 82 6c | 4e | 0d | 81 97 11 71 | ...
  EN  81 97 82 6c | 0d | receive | 11 | ...          <- the call's prefix is gone

Tokens (measured, §9.1) — do NOT use a byte-range scan
------------------------------------------------------
  name call   `81 97 82 xx`  4 bytes (`82 6c` = Ｍ, `82 70` = Ｑ, `82 63` = Ｄ, `82 72` = Ｓ)
  entity call `81 97 10/11/12`  3 bytes (`＠·10·` …)
  bare var    `10/11/12`      1 byte, NO prefix.  These DRAW THE DIGITS ０..９ (`f8=$3F+c,
                              f9=$82`) and the JP uses them for prices/counts (150 in the corpus),
                              so a bare byte is not automatically a defect — but turning a prefixed
                              call into a bare byte changes a substituted name into a digit glyph.

A naive "count 81 97" undercounts (the name call is one token, not two) and "flag any byte in
81-9F" gives 228 false positives (the `82 6C` of `＠Ｍ` looks like a stray lead).  A naive "flag any
bare 10/11/12" gives 50 false positives on this disc: the JP itself carries bare price variables and
a correct translation preserves them.  What is a defect is a bare byte the JP does NOT have — i.e.
the prefix was dropped.

What this gate asserts, per translated unit
-------------------------------------------
1. `en_calls[type] < jp_calls[type]`  -> `lost-call`      (name, ent10, ent11, ent12 separately)
2. `en_bare[b] > jp_bare[b]`          -> `bare-entity`    (a call was flattened to a bare variable)
3. `en_ats > jp_ats`                  -> `literal-at`     (ASCII '@' where a marker belongs)
4. `en_calls[type] > jp_calls[type]`  -> `extra-call`     (REPORT only: a call the JP never makes)

`lost-call` is a failure unless the offset is in the allowlist, `build/tr/subst_allow.tsv` (created
by `--write-allow`; it does not exist today, which is the correct state - no allowance has ever been
accepted).  A deliberate vocative drop ("＠Ｍさま" -> "my lady") is a POLICY decision, not corruption:
record it in the allowlist and the gate reports it instead of failing.  That file is the written-down
decision.

Where the bytes come from — the rule that makes the numbers honest
------------------------------------------------------------------
The JP side is ALWAYS the pristine track (`Games/…Track 2.bin`).  It is byte-identical to
`build/t2_vwf.bin` outside the 196-byte font patch at `0x9A2FD`, so an offset means the same thing in
both, and a ledger's `status`/`ja` column is never consulted: both are snapshots.

The EN side is the built image expanded with the shipped DTE table (`build/tr/dte_dict_rec96.bin`).
`expand()` is required before tokenising: a code byte in `$A0-$FF` is two ASCII characters, and
tokenising the raw body would both hide a marker and invent bare bytes inside expanded pairs.

Units are the ROW SET, not every `0x1E` in the file: the merged 0x1E corpus (one row per message,
pages already merged) plus the UI and short-record ledgers.  Enumerating every `0x1E` yielded
72,799 "units" — data decodes as kana-adjacent bytes and the count is meaningless.  The marker-less
class is excluded by default: measured 2026-11-30, its ledger is dominated by glossary tables whose
"bodies" are packed term pairs (`evolvebeastsmysterious`), not Japanese prose — 1,485 of 1,510
anomalies there were table noise.  Pass `--include-markerless` only for a text-only subset.

Usage
-----
  python build/subst_gate.py                       # gate build/t2_en_disc.bin (the shipped image)
  python build/subst_gate.py --bin build/t2_en_dte_rec.bin
  python build/subst_gate.py --work build/tr/en_all_rec.tsv        # PRE-build: JP vs enc_body(en)
  python build/subst_gate.py --self-test           # prove it discriminates (synthetic cases)
  python build/subst_gate.py --write-allow         # write the allowlist skeleton for current defects

Report: `build/tr/subst_report.tsv` (one row per unit with an anomaly).
"""
import argparse
import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import dte_compress as D  # noqa: E402  (expand / enc_body — the shipped encoder pair)
import reloc_text as T    # noqa: E402
import reinsert as R      # noqa: E402  (body_start, enc_body: the writer's own definitions)

PRISTINE = 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
TABLE = 'build/tr/dte_dict_rec96.bin'
NAME_LEAD = (0x81, 0x97)
TYPES = ('name', 'ent10', 'ent11', 'ent12')
BARES = ('10', '11', '12')


def tokens(body, jp=False):
    """Tokenise a body under the engine's own walk.

    `81 97` + `82 xx` = name call (4 B); `81 97` + a variable = entity call (3 B).  Any other
    `81-9F` lead consumes its trail byte (an SJIS pair in JP, residue in EN) so a trail of 0x40 or
    0x11 can never be counted as a literal '@' or a bare variable.  That walk is what makes the
    '@' test and the bare test usable: counted naively on the JP side they produce 150 false
    bare-variable hits and an inflated '@' count from kanji trail bytes.
    """
    # A name call is keyed by its SELECTOR (82 6C = Ｍ, 82 63 = Ｄ, 82 70 = Ｑ, 82 72 = Ｓ):
    # collapsing them into one counter lets `＠Ｍ` -> `＠Ｄ` (a different character speaking) pass.
    # 0x40 on the JP side is the GLYPH ち (806 corpus rows carry one, 1,000 bytes) - only an ASCII
    # body can hold a literal '@', so the count is 0 for jp=True. Measured on 30 loaded bodies
    # (build/tr/jp_state_vs_tools.md 5, MC2).
    c = {'ent10': 0, 'ent11': 0, 'ent12': 0, 'bare10': 0, 'bare11': 0, 'bare12': 0,
         'at': 0, 'odd_marker': 0}
    i, n = 0, len(body)
    while i < n:
        b = body[i]
        if b == NAME_LEAD[0] and i + 1 < n and body[i + 1] == NAME_LEAD[1]:
            t = body[i + 2] if i + 2 < n else -1
            if t == 0x82 and i + 3 < n:
                c['name_%02X' % body[i + 3]] = c.get('name_%02X' % body[i + 3], 0) + 1
                i += 4
                continue
            if t in (0x10, 0x11, 0x12):
                c['ent%02X' % t] += 1
                i += 3
                continue
            c['odd_marker'] += 1          # `81 97` followed by neither form: report, do not guess
            i += 3
            continue
        if b in (0x10, 0x11, 0x12):
            c['bare%02X' % b] += 1
            i += 1
            continue
        if b == 0x40:
            if not jp:
                c['at'] += 1
            i += 1
            continue
        if 0x81 <= b <= 0x9F and i + 1 < n:
            i += 2                         # SJIS pair / kana lead + trail
            continue
        i += 1
    return c


def verdict(jp, en):
    """(defects, reports) for one unit.  defects fail the build; reports are informational."""
    j, e = tokens(jp, jp=True), tokens(en)
    defects, reports = {}, {}
    name_keys = sorted(k for k in set(j) | set(e) if k.startswith('name_'))
    for t in [k for k in TYPES if not k.startswith('name')] + name_keys:
        jv, ev = j.get(t, 0), e.get(t, 0)
        if ev < jv:
            defects['lost-' + t] = jv - ev
        elif ev > jv:
            reports['extra-' + t] = ev - jv
    for b in BARES:
        if e['bare' + b] > j['bare' + b]:
            defects['bare-' + b] = e['bare' + b] - j['bare' + b]
    if e['at'] > j['at']:
        defects['literal-at'] = e['at'] - j['at']
    # `81 97 xx` where xx is neither a name selector nor 10/11/12 (the corpus has two `81 97 BF`).
    # Losing one is a lost call like any other; inventing one is a report, not a failure (MC4 caveat,
    # build/tr/jp_state_vs_tools.md: 0x13-0x1F never appear prefixed in the 30 loaded bodies).
    if e.get('odd_marker', 0) < j.get('odd_marker', 0):
        defects['lost-marker_odd'] = j['odd_marker'] - e['odd_marker']
    elif e.get('odd_marker', 0) > j.get('odd_marker', 0):
        reports['odd-marker'] = e['odd_marker'] - j['odd_marker']
    return defects, reports


def jp_body(src, off, n):
    """The JP span for a unit, from the PRISTINE track.  `off` is the row's offset."""
    s = R.body_start(src, off)
    return src[s:s + n]


def load_allow(path):
    allow = {}
    p = pathlib.Path(path)
    if not p.exists():
        return allow
    for ln in p.read_text(encoding='utf-8').splitlines():
        if not ln.strip() or ln.startswith('#'):
            continue
        f = ln.split('\t')
        allow[int(f[0], 16)] = f[2] if len(f) > 2 else (f[1] if len(f) > 1 else 'accepted')
    return allow


def units_from_ledgers(corpus, ui, short, src, include_markerless=False, markerless=None):
    """(offset, kind, n, term) for every writable unit of the gated classes.

    `n` is the row's own span (the writer's contract), NOT a run to the next 0x00: a page-bounded
    record keeps its `0D 1E` separator and the English for the NEXT page lives after it, so extending
    would count the next page's variables against this one (measured: 0x809490 read bare-10=6 from
    the following page's price line).
    """
    out = []
    for r in csv.DictReader(open(ROOT / corpus, encoding='utf-8'), delimiter='\t'):
        off = int(r['offset'], 16)
        if src[off] != 0x1E:
            continue
        # An INNER page break (0D 1E) is not a unit: the writer lays the record's English out
        # flat, so a page boundary moves when page 1's length changes (measured: 0x47747E moved
        # to 0x47747D after REWRAP-1 and read as a lost M-call). The opener owns the whole span.
        if off and src[off - 1] == 0x0D:
            continue
        out.append((off, 'strict', int(r['src_bytes']), r.get('term', '00')))
    for r in csv.DictReader(open(ROOT / ui, encoding='utf-8'), delimiter='\t'):
        out.append((int(r['offset'], 16), 'ui', int(r['src_bytes']), '00'))
    p = ROOT / short
    if p.exists():
        for r in csv.DictReader(open(p, encoding='utf-8'), delimiter='\t'):
            out.append((int(r['offset'], 16), 'short', int(r['bytes']), '00'))
    if include_markerless and markerless and (ROOT / markerless).exists():
        for r in csv.DictReader(open(ROOT / markerless, encoding='utf-8'), delimiter='\t'):
            head = int(r['head']) if r['head'].strip() else 0
            n = int(r['string_bytes'] or r['slot_bytes'] or 0)
            if n:
                out.append((int(r['offset'], 16), 'markerless', n, '00', head))
    return out


def en_span(built, s, n, term):
    """(raw_bytes, end) for a row: its own span, extended only where the write went FLAT.

    A page-bounded JP record ends just before `0D 1E`, which is the NEXT page's lead-in.  If the
    English fits one box the writer replaces that separator with text, so the unit is the built
    run up to its own 0x00 — untranslated_scan.py makes the same distinction for the residue test.

    RAW bytes, not expanded: the caller must run the untranslated test BEFORE D.expand().  expand()
    has no notion of SJIS pairs, so on untranslated JP it splits pairs (`89 BD` -> `89 76 69`) and
    re-lengths the body — 67 of 93 loaded bodies change.  A post-expansion `en == jp` test therefore
    almost never fires (only for bodies with no byte >= 0xA0) and feeds JP to verdict() as if English
    (measured: build/tr/jp_state_vs_tools.md 7, MC5).
    """
    if term == '1E' and built[s + n:s + n + 2] != b'\x0d\x1e':
        z = built.find(b'\x00', s, s + 4096)
        if z > s:
            return built[s:z], z
    return built[s:s + n], s + n


def run_gate(a):
    src = (ROOT / a.src).read_bytes()
    table = (ROOT / a.dte_table).read_bytes()
    built = b''

    if a.work:
        # PRE-build mode: the row set is the merged work file; the EN side is enc_body(en), which is
        # exactly what the writer will write.  JP still comes from the pristine track.
        # Same UNIT SET as the image mode: a full work file also carries the marker-less table
        # class, whose bodies are packed term pairs and would bury the real defects (measured:
        # 1,461 'defects' of which nearly all are table noise). Gate the classes this gate owns.
        allowed = set()
        for r in csv.DictReader(open(ROOT / a.corpus, encoding='utf-8'), delimiter='\t'):
            allowed.add(int(r['offset'], 16))
        for r in csv.DictReader(open(ROOT / a.ui, encoding='utf-8'), delimiter='\t'):
            allowed.add(int(r['offset'], 16))
        sp = ROOT / a.short
        if sp.exists():
            for r in csv.DictReader(open(sp, encoding='utf-8'), delimiter='\t'):
                allowed.add(int(r['offset'], 16))
        if a.include_markerless:
            for r in csv.DictReader(open(ROOT / a.markerless, encoding='utf-8'), delimiter='\t'):
                allowed.add(int(r['offset'], 16))
        rows, dropped = [], 0
        for r in csv.DictReader(open(ROOT / a.work, encoding='utf-8'), delimiter='\t'):
            off = int(r['offset'], 16)
            if off not in allowed:
                dropped += 1
                continue
            rows.append((off, 'work', int(r['src_bytes']), '00', 0, r['en']))
        print(f'work mode: {len(rows)} rows in the gated classes, {dropped} outside them skipped')
    else:
        built = (ROOT / a.bin).read_bytes()
        if len(built) < len(src):
            raise SystemExit(f'STOP: {a.bin} ({len(built):,} B) is shorter than {a.src} - '
                             f'pass the disc/body image, not a ledger')
        rows = units_from_ledgers(a.corpus, a.ui, a.short, src,
                                  a.include_markerless, a.markerless)

    allow = load_allow(a.allow)
    report, fail, reported, skipped = [], [], [], 0
    seen = set()
    flat = []               # (start, end) of units judged whole; page rows inside one are covered
    covered = 0
    rows = sorted(rows, key=lambda r: r[0])          # openers before their pages; ledgers are not sorted
    for row in rows:
        off, kind, n = row[0], row[1], row[2]
        term = row[3] if len(row) > 3 else '00'
        head = row[4] if len(row) > 4 else 0
        en_text = row[5] if len(row) > 5 else None
        if (off, kind) in seen:
            continue
        seen.add((off, kind))

        s = R.body_start(src, off) + head
        if flat and flat[-1][0] < s < flat[-1][1]:
            covered += 1
            continue          # this page's text was replaced by the previous row's flat English
        jp = src[s:s + n]
        if not jp:
            continue
        if a.work:
            try:
                en = R.enc_body(en_text)
            except (ValueError, TypeError) as e:
                report.append(dict(offset=off, kind=kind, verdict='unencodable', detail=str(e)[:120],
                                   jp=jp.hex(), en=''))
                fail.append((off, 'unencodable'))
                continue
        else:
            moved = T.resolve(built, s - 1)      # relocated: judge the whole message the stub leads to
            if moved is not None:
                end = src.index(b'\x00', s)
                raw, jp = moved[1:], src[s:end]
                flat.append((s, end))
            else:
                raw, end = en_span(built, s, n, term)
            if moved is None and term == '1E' and end > s + n:
                z = src.find(b'\x00', s, s + 4096)
                jp = src[s:z] if z > s else jp
                flat.append((s, end))
            if raw == src[s:s + len(raw)]:
                skipped += 1
                continue                  # untranslated: compare RAW, never expanded (MC5)
            en = D.expand(raw, table)
        defects, reps = verdict(jp, en)
        if defects:
            detail = '; '.join(f'{k}={v}' for k, v in sorted(defects.items()))
            report.append(dict(offset=off, kind=kind, verdict=detail, detail='',
                               jp=jp.hex(), en=en.hex()))
            if off in allow:
                reported.append((off, detail))
            else:
                fail.append((off, detail))
        if reps:
            detail = '; '.join(f'{k}={v}' for k, v in sorted(reps.items()))
            report.append(dict(offset=off, kind=kind, verdict='report: ' + detail, detail='',
                               jp=jp.hex(), en=en.hex()))

    out = pathlib.Path(a.out)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=['offset', 'kind', 'verdict', 'detail', 'jp', 'en'],
                           delimiter='\t', lineterminator='\n')
        w.writeheader()
        for r in report:
            r = dict(r)
            r['offset'] = '0x%06X' % r['offset']
            w.writerow(r)

    print(f'subst gate: {len(seen)} units, {skipped} untranslated, '
          f'{covered} inside a unit judged whole, {len(report)} anomalies, {len(fail)} unlisted defects, {len(reported)} allowlisted')
    for off, d in fail[:40]:
        print(f'  FAIL 0x{off:06X}  {d}')
    if len(fail) > 40:
        print(f'  … {len(fail) - 40} more (see {a.out})')
    for off, d in reported[:10]:
        print(f'  ok*  0x{off:06X}  {d}   ({allow.get(off, "")[:60]})')
    print(f'  report -> {a.out}')
    return 1 if fail else 0


def self_test():
    """Prove the walk discriminates, on synthetic bodies with known answers."""
    P = bytes.fromhex
    cases = [
        # (label, jp, en, expect_defect_substring or None)
        ('call kept', P('8197826c4e'), P('8197826c0d4869'), None),
        ('name flattened to @', P('8197826c'), P('57686572652069732040'), 'literal-at'),
        ('entity flattened to bare', P('819711'), P('11'), 'bare-11'),
        ('bare price preserved', P('0d1110'), P('0d1110'), None),
        ('bare price INVENTED', P('0d11'), P('0d1110'), 'bare-10'),
        ('name dropped', P('8197826c0d41'), P('0d41'), 'lost-name'),
        ('entity dropped', P('819710'), P(''), 'lost-ent10'),
        ('extra call is reported, not failed', P('41'), P('8197826c41'), None),
        ('JP 0x40 is the glyph ち, EN 0x40 is a literal @',
         P('8c5c40'), P('8197826c40'), 'literal-at'),
        ('name selector swapped M->D', P('8197826c'), P('81978263'), 'lost-name_6C'),
        ('same name selector kept', P('81978263'), P('81978263'), None),
        ('odd marker lost', P('8197bf41'), P('41'), 'lost-marker_odd'),
    ]
    bad = 0
    for label, jp, en, want in cases:
        d, r = verdict(jp, en)
        got = ';'.join(sorted(d))
        ok = (want is None and not d) or (want is not None and any(want in k for k in d))
        # the last case wants no defect: JP has a @ (trail) and EN has a real @ too
        if label.startswith('kanji trail') and d:
            ok = False
        print(f'  {"PASS" if ok else "FAIL"}  {label:34s} defects={got or "-"}')
        bad += not ok
    print(f'self-test: {len(cases) - bad}/{len(cases)}')
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin', default='build/t2_en_disc.bin')
    ap.add_argument('--src', default=PRISTINE)
    ap.add_argument('--work', default=None,
                    help='merged work TSV (offset, src_bytes, en): pre-build mode')
    ap.add_argument('--corpus', default='build/dialogue_msg_rec.tsv')
    ap.add_argument('--ui', default='build/tr/ui_strings.tsv')
    ap.add_argument('--short', default='build/tr/short_records.tsv')
    ap.add_argument('--markerless', default='build/tr/markerless_enum.tsv')
    ap.add_argument('--include-markerless', action='store_true',
                    help='also gate marker-less rows (dominated by glossary tables — see docstring)')
    ap.add_argument('--dte-table', default=TABLE)
    ap.add_argument('--allow', default='build/tr/subst_allow.tsv')
    ap.add_argument('--out', default='build/tr/subst_report.tsv')
    ap.add_argument('--self-test', action='store_true')
    a = ap.parse_args()
    if a.self_test:
        raise SystemExit(self_test())
    raise SystemExit(run_gate(a))


if __name__ == '__main__':
    main()
