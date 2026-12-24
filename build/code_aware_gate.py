"""Gate adapter: stop the text layer from being aimed at code, tiles or font bitmaps.

WHY
  Every text-side tool in this repo (untranslated_scan, prose_lint, draft_overlap_lint, the fitter) assumes
  the region it is given is *text*. Nothing checks that. `code_embedded.tsv` books 275,751 UNOWNED regions
  and, measured (see build/tr/region_class_s28.md), 95.6 % of them are data, 2.0 % graphics and 1.4 %
  16-bit x86 — only 0.9 % is text. A translation aimed at one of those regions either does nothing on screen
  or corrupts a bitmap, and the gates stay green.

WHAT IT DOES
  Classifies every region the text layer claims (corpus rows, `draft*.tsv` rows) with `region_classify`,
  counts the ones that are NOT text, and ratchets that count against `build/gate_baselines.json`.
  A claim on code/tiles is a hard error once the count rises above the baseline. The shipped dev-tool
  fragment (`region_classify.DEVTOOL`, 0x08539E-0x092000) is a named blocker of its own: a claim there
  is aimed at Hudson's GREP utility, not at anything the game draws.

  `--skip-list` is the other direction: writes a TSV of the image's code/graphics regions so scanners can
  skip them instead of decoding them as kana for the tenth time.

RULE 1: this wraps the existing decoders (`decode.Decoder`, `huc6280_disasm`); it does not rewrite any gate.

USAGE
  python build/code_aware_gate.py --bin build/t2_vwf.bin --ratchet build/gate_baselines.json
  python build/code_aware_gate.py --bin build/t2_vwf.bin --report          # human list, never fails
  python build/code_aware_gate.py --bin build/t2_vwf.bin --skip-list build/tr/code_regions.tsv \
         --from-tsv build/tr/code_embedded.tsv --looks-end
"""
import argparse
import collections
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import region_classify as RC        # noqa: E402

TR = HERE / 'tr'


def load_claims():
    """Every offset the text layer claims to own: corpus rows + draft rows. (offset, source)."""
    out = []
    for name in ('corpus.tsv',):
        p = TR / name
        if not p.exists():
            continue
        for i, ln in enumerate(p.read_text(encoding='utf-8', errors='replace').splitlines()):
            if i == 0 or not ln.strip():
                continue
            f = ln.split('\t')
            try:
                out.append((int(f[0], 16), int(f[1]), name))
            except Exception:
                pass
    for p in sorted(TR.glob('draft*.tsv')):
        for i, ln in enumerate(p.read_text(encoding='utf-8', errors='replace').splitlines()):
            if i == 0 or not ln.strip():
                continue
            f = ln.split('\t')
            try:
                out.append((int(f[0], 16), int(f[1]), p.name))
            except Exception:
                pass
    return out


def inside_code_function(blob, off, lookback=1024, span=2048):
    """True when `off` falls inside a 16-bit x86 function body.

    The plain classifier judges a region in isolation, so a 4-byte claim (`アラ{1A}` at 0x08E1F7) reads as
    `tiny` even though it sits +172 bytes inside a Turbo Pascal function that starts at 0x08E14B and whose
    instruction chain covers it. This walks back for a `55 8B EC` prologue and checks the decoded instruction
    boundaries actually land on the claim. Measured: 1 of 1,521 build writes answers yes - a true positive.
    """
    try:
        import capstone  # noqa: F401  (availability test only; the handle is cached in region_classify)
    except Exception:
        return None
    md = RC._md('x86_16')    # GATE-SPEED s72: one handle, same options (skipdata) as the fresh one was
    for cand in range(max(off - lookback, 0), off + 1):
        if blob[cand:cand + 3] != b'\x55\x8b\xec':
            continue
        for ins in md.disasm(blob[cand:cand + span], cand):
            if ins.address == off:
                return cand
            if ins.address > off:
                break
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin', default='build/t2_vwf.bin')
    ap.add_argument('--ratchet', default=None, help='gate_baselines.json to compare/fail against')
    ap.add_argument('--report', action='store_true', help='print offenders, never fail')
    ap.add_argument('--max-print', type=int, default=12)
    ap.add_argument('--skip-list', default=None, help='write code/graphics regions here')
    ap.add_argument('--from-tsv', default=None, help='region list for --skip-list (default code_embedded.tsv)')
    ap.add_argument('--update-baseline', action='store_true', help='write the current count into --ratchet')
    ap.add_argument('--selftest', action='store_true', help='negative test: a claim on code must be flagged')
    ap.add_argument('--poison', action='store_true',
                    help='planted claims: prove the gate can FAIL, and that it does not over-fire')
    a = ap.parse_args()

    blob = pathlib.Path(a.bin).read_bytes()

    if a.selftest:
        # P1: 0x08539E is 16-bit x86 (build/tr/region_class_s28.md) - the gate MUST flag it.
        # P2: a corpus record is text - the gate MUST NOT flag it.
        cases = [(0x08539E, True, 'dev-tool fragment (code entry; now the named verdict devtool)'),
                 (0x0906F7, True, 'dev-tool string table (`GREP.EXE`) - same fragment'),
                 (0x1614FD4, False, 'duplicate asset run: has `55 8B EC`, no neighbour - NOT code'),
                 (0x12CC2D, False, 'corpus message record'),
                 (0x0A34BC, False, 'SJIS name table (must not be called code)')]
        ok = True
        for off, must_flag, why in cases:
            r = RC.classify(blob, off, 64)
            flagged = r['verdict'] in ('code', 'graphics', 'devtool')
            good = flagged == must_flag
            ok &= good
            print(f"{'ok  ' if good else 'FAIL'} 0x{off:06X} verdict={r['verdict']:<8} "
                  f"flagged={flagged:<5} want={must_flag:<5} {why}")
        return 0 if ok else 1

    if a.poison:
        # PROOF THAT IT BITES. Four planted claims through the same path the gate uses: two must be
        # flagged, two must not. Run by hand only - never in the build.
        # (offset, claim length, must_flag, why). Lengths are the real ones a claim would carry:
        # 6 B for a 4-byte record (the gate uses max(size, 6)), 89/64 for the two controls.
        cases = [(0x0906F7, 6, True, 'text claim inside the GREP utility string table (devtool)'),
                 (0x08E1F7, 6, True, 'a 4-byte claim inside an x86 function body (the CODE-1 row)'),
                 (0x12CC2D, 89, False, 'a real corpus record - must NOT be flagged'),
                 (0x0A34BC, 64, False, 'an SJIS name table - must NOT be flagged')]
        ok = True
        for off, size, must, why in cases:
            r = RC.classify(blob, off, size, profile='claim')
            fn = inside_code_function(blob, off) \
                if r['verdict'] not in ('code', 'graphics', 'devtool') else None
            flagged = r['verdict'] in ('code', 'graphics', 'devtool') or fn is not None
            good = flagged == must
            ok &= good
            where = '-' if fn is None else f'fn@{fn:#08X}'
            print(f"{'ok  ' if good else 'FAIL'} 0x{off:06X} verdict={r['verdict']:<8} {where:<12}"
                  f'flagged={flagged:<5} want={must:<5} {why}')
        print('poison PASS: the gate discriminates' if ok
              else 'poison FAIL: the gate cannot see a planted claim')
        return 0 if ok else 1

    if a.skip_list:
        src = pathlib.Path(a.from_tsv or (TR / 'code_embedded.tsv'))
        out = ['offset\tbytes\tverdict']
        n = 0
        for i, ln in enumerate(src.read_text(encoding='utf-8', errors='replace').splitlines()):
            if i == 0 or not ln.strip():
                continue
            f = ln.split('\t')
            try:
                off, size = int(f[0], 16), int(f[1])
            except Exception:
                continue
            v = RC.classify(blob, off, size)['verdict']
            if v in ('code', 'graphics', 'devtool'):
                out.append(f'0x{off:06X}\t{size}\t{v}')
                n += 1
        pathlib.Path(a.skip_list).write_text('\n'.join(out) + '\n', encoding='utf-8', newline='\n')
        print(f'{n} code/graphics regions -> {a.skip_list}')
        return 0

    claims = load_claims()
    tally = collections.Counter()
    bad = []        # code / graphics / inside an x86 body: NEVER acceptable -> baseline must be 0
    devtool = []    # inside the shipped dev-tool fragment: out of scope by decision -> ratcheted
    for off, size, src in claims:
        # the claim's OWN length, never a fixed window: a 4-byte record `アラ{1A}` at 0x08E1F7 was
        # flagged as x86 only because a 64-byte window swallowed the routine that follows it.
        r = RC.classify(blob, off, max(size, 6), profile='claim')
        tally[r['verdict']] += 1
        row = (off, src, r['verdict'], r['text'], r['uniq'] if 'uniq' in r else 0)
        if r['verdict'] == 'devtool':
            devtool.append(row)
            continue
        fn = inside_code_function(blob, off) if r['verdict'] not in ('code', 'graphics') else None
        if r['verdict'] in ('code', 'graphics') or fn is not None:
            why = r['verdict'] if fn is None else f'inside x86 fn@{fn:#08X}'
            bad.append((off, src, why, r['text'], r['uniq'] if 'uniq' in r else 0))

    tot = sum(tally.values()) or 1
    print(f'claimed text regions: {tot}')
    for k, v in tally.most_common():
        print(f'  {k:<9} {v:>6}  ({v * 100 / tot:.1f}%)')
    if bad:
        print(f'\nclaims sitting on code/graphics: {len(bad)}')
        for off, src, verdict, ratio, uniq in bad[:a.max_print]:
            print(f'  0x{off:06X}  {verdict:<8} {src:<22} kana_share={ratio} uniq={uniq}')
    if devtool:
        print(f'\nclaims inside the shipped dev-tool fragment '
              f'(0x{RC.DEVTOOL[0]:06X}-0x{RC.DEVTOOL[1]:06X}, out of scope, ratcheted): {len(devtool)}')
        for off, src, verdict, ratio, uniq in devtool[:min(a.max_print, 6)]:
            print(f'  0x{off:06X}  {verdict:<8} {src:<22}')
        if len(devtool) > min(a.max_print, 6):
            print(f'  ... {len(devtool) - min(a.max_print, 6)} more')

    if a.update_baseline:
        p = pathlib.Path(a.ratchet)
        d = json.loads(p.read_text(encoding='utf-8'))
        d['_code_aware_doc'] = (
            'regions the text layer claims (corpus + draft*.tsv) that classify as code/graphics or sit '
            'inside an x86 body. HARD: must stay 0.')
        d['_code_aware_devtool_doc'] = (
            'claims inside the shipped dev-tool fragment 0x%06X-0x%06X (Hudson GREP utility, inert data; '
            'user decision 2026-12-05: leave what is already applied, do not rework). Ratcheted: growth fails.'
            % RC.DEVTOOL)
        d['code_aware'] = len(bad)
        d['code_aware_devtool'] = len(devtool)
        p.write_text(json.dumps(d, indent=1) + '\n', encoding='utf-8', newline='\n')
        print(f'\nbaseline code_aware = {len(bad)}  code_aware_devtool = {len(devtool)} -> {p}')
        return 0

    if a.ratchet and not a.report:
        cfg = json.loads(pathlib.Path(a.ratchet).read_text(encoding='utf-8'))
        base, base_dev = cfg.get('code_aware'), cfg.get('code_aware_devtool')
        if base is None:
            print('\nno code_aware baseline yet - run with --update-baseline once, then this gate bites')
            return 0
        if bad:
            print(f'\nFAIL code_aware: {len(bad)} claimed-text regions are code/graphics '
                  f'(baseline {base}; this class has no allowance)')
            return 1
        if base_dev is None:
            print(f'\ncode_aware 0: ok (no devtool baseline yet - devtool claims not ratcheted)')
            return 0
        if len(devtool) > base_dev:
            print(f'\nFAIL code_aware_devtool: {len(devtool)} claims inside the dev-tool fragment, '
                  f'baseline {base_dev} - a new row is aimed at the GREP utility')
            return 1
        print(f'\ncode_aware 0 = ok   |   code_aware_devtool {len(devtool)} <= {base_dev}: ok')
    return 0


if __name__ == '__main__':
    sys.exit(main())
