"""Census of every Japanese remaining on the disc, by STRUCTURE, with one exit code.

Read `build/tr/full_jp_extraction_plan.md` first: it explains why a single byte scan cannot answer
"is any Japanese left" and why each class needs its own detector.

This driver does not re-implement any detector. It runs the existing ones, parses their summary
lines, merges them into `build/tr/jp_census.tsv`, and answers one question:

    python build/jp_census.py            # read-only report
    python build/jp_census.py --strict   # exit 1 if ANY class still has unlisted Japanese
    python build/jp_census.py --ratchet  # exit 1 only if a class GREW past build/gate_baselines.json
                                         # (the shipping form until the queue is empty; --strict is the
                                         #  definition of done, and switching is a one-word change)

Classes C1/C2/C4 (record text) and C3 (UI tables) are measured here. C5 (name tables), C6 (tile
graphics) and C7 (outside-record kana) are reported as UNMEASURED until their detectors land - they
are never silently reported as zero, because "no detector" and "no Japanese" are different answers.

Exit codes: 0 = nothing unlisted, 1 = unlisted Japanese, 2 = a detector failed to run.
"""
import argparse
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUILD = ROOT / 'build'
OUT = BUILD / 'tr' / 'jp_census.tsv'
PENDING = BUILD / 'tr' / 'markerless_pending.tsv'


def run(args, timeout=600):
    """Run a detector. Returns (stdout+stderr, exit code). A crash is data, not a reason to skip."""
    try:
        p = subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, text=True,
                           timeout=timeout)
        return p.stdout + p.stderr, p.returncode
    except subprocess.TimeoutExpired:
        return f'TIMEOUT after {timeout}s', 99


def count_enum():
    """The AUTHORITATIVE marker-less inventory is the per-row status in markerless_enum.tsv, not the
    pending file's reason column: pending is a byte-keyed CUT (171 rows) of an 11,253-row enumeration,
    and a body can sit at `mixed` - partly translated - while never being charged as work."""
    enum = BUILD / 'tr' / 'markerless_enum.tsv'
    if not enum.exists():
        return None
    nt = {int(l.split('\t')[0], 16) for l in (BUILD / 'tr' / 'nontext_records.tsv').read_text(
        encoding='utf-8').splitlines() if l.strip() and not l.startswith('#')}
    c = {}
    for line in enum.read_text(encoding='utf-8', errors='replace').splitlines()[1:]:
        f = line.split('\t')
        if len(f) > 6 and f[6].startswith('data'):
            continue        # s59: booked NOT TEXT by the enumerator (VM opcode body, nested frame) - not work
        if int(f[0], 16) in nt and f[5] == 'JP':
            continue        # evidenced non-text; voice_pristine proves it ships as the JP bytes
        if len(f) > 5:
            c[f[5]] = c.get(f[5], 0) + 1
    return c


def count_pending():
    """Marker-less bodies still waiting for translation, split by whether the head is even provable."""
    if not PENDING.exists():
        return None, None
    plain = head = 0
    for line in PENDING.read_text(encoding='utf-8', errors='replace').splitlines():
        if not line or line.startswith('#'):
            continue
        reason = line.split('\t')[1] if '\t' in line else ''
        if 'script-head-unproven' in reason:
            head += 1
        else:
            plain += 1
    return plain, head


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--strict', action='store_true',
                    help='exit 1 if any measured class still has unlisted Japanese')
    ap.add_argument('--ratchet', nargs='?', const='build/gate_baselines.json', default=None,
                    metavar='BASELINE_JSON',
                    help='ratchet mode: exit 1 only when a class GROWS past its baseline; reports '
                         'every fall so the number can be lowered (default baseline: gate_baselines.json)')
    ap.add_argument('--out', default=str(OUT))
    a = ap.parse_args()

    rows = []          # class, measured, count, status, evidence
    failures = []

    # ---- C1/C2/C4: the record walk -------------------------------------------------------------
    out, rc = run(['build/untranslated_scan.py'])
    if rc not in (0, 1):
        failures.append(f'untranslated_scan.py exited {rc}')
    walk = re.search(r'(\d+) records in the walk, (\d+) clean, (\d+) with a problem', out)
    pending = re.search(r'pending lists hold (\d+) still-Japanese row', out)
    # ANCHOR ON THE UI LINE. A bare '(\d+) still Japanese' matches the SHORT-RECORD line first
    # ("short-record class: 10 records, 0 still Japanese") and silently reports a false zero.
    ui_left = re.search(r'UI strings \(`00`-terminated tables\):.*?(\d+) still Japanese', out)
    rows.append(('C1 record bodies', True,
                 int(walk.group(3)) if walk else None,
                 ('unlisted' if int(walk.group(3)) else 'clean') if walk else 'UNMEASURED',
                 walk.group(0) if walk else 'summary line not found'))
    plain, head = count_pending()
    enum = count_enum()
    if enum is None:
        rows.append(('C2 marker-less', False, None, 'UNMEASURED', 'markerless_enum.tsv absent'))
    else:
        # Non-text bodies are dropped at the SCAN now (markerless_enumerate excludes tile maps with
        # map_claim_gate.is_tile_map), so a status-JP row is a text row: no downstream subtraction.
        jp = enum.get('JP', 0)
        mixed = enum.get('mixed', 0)
        quar = enum.get('quarantine', 0)
        rows.append(('C2a marker-less JP', True, jp,
                     'unlisted' if jp else 'clean', f'status JP of {sum(enum.values())} enumerated'))
        rows.append(('C2b marker-less mixed', True, mixed,
                     'unlisted' if mixed else 'clean',
                     'PARTLY translated (a page or two still JP) - charged by NEITHER the gate nor pending'))
        rows.append(('C2c marker-less quarantine', True, quar,
                     'unproven' if quar else 'clean', 'engine/unproven head - do not write'))
    if plain is not None and head is not None:
        rows.append(('C2d pending-charged', True, plain + head,
                     'note',
                     f'{plain + head} byte-keyed rows charge the gate (a cut of the enum, not the total)'))
    # C2e is the only row that measures the IMAGE rather than the inventory: the occurrences the
    # shipping gate waves through because disc_only_assemble.sh passes --allow-pending. C2a-c say how
    # many bodies are untranslated; C2e says how much of it is ON THE DISC right now.
    if pending:
        rows.append(('C2e still-JP in image', True, int(pending.group(1)),
                     'unlisted' if int(pending.group(1)) else 'clean',
                     'occurrences `untranslated_scan.py --allow-pending` lets through (the build gate)'))
    rows.append(('C3 UI tables', True, int(ui_left.group(1)) if ui_left else None,
                 ('unlisted' if int(ui_left.group(1)) else 'clean') if ui_left else 'UNMEASURED',
                 'excluded as DATA needs per-row verdict (plan P2)' if ui_left
                 else 'UI summary line not found - do not read this as zero'))

    # ---- C7: outside-record kana ----------------------------------------------------------------
    out7, rc7 = run(['build/audit_leftover_ja3.py'], timeout=900)
    if rc7 not in (0, 1):
        failures.append(f'audit_leftover_ja3.py exited {rc7}')
    m7 = re.search(r'(\d+) outside-record kana segments; (\d+) are hiragana-heavy prose', out7)
    rows.append(('C7 outside-record kana', True,
                 int(m7.group(2)) if m7 else None,
                 'untriaged' if m7 else 'UNMEASURED',
                 m7.group(0) if m7 else 'summary line not found'))

    # ---- C5/C6: no detector yet - report as unmeasured, never as zero ---------------------------
    rows.append(('C5 name tables (codes)', False, None, 'UNMEASURED',
                 'INV-ENCODING: needs the slot-writer BP (plan P3)'))
    rows.append(('C6 tile graphics', False, None, 'UNMEASURED',
                 'screens + tile diff vs pristine (plan P4)'))

    # ---- report ---------------------------------------------------------------------------------
    lines = ['class\tmeasured\tcount\tstatus\tevidence']
    for cls, measured, count, status, ev in rows:
        lines.append(f'{cls}\t{"y" if measured else "n"}\t{"" if count is None else count}\t{status}\t{ev}')
    pathlib.Path(a.out).write_text('\n'.join(lines) + '\n', encoding='utf-8')

    w = max(len(r[0]) for r in rows)
    print(f'\n{"class":<{w}}  {"count":>7}  status')
    print('-' * (w + 24))
    for cls, measured, count, status, _ in rows:
        print(f'{cls:<{w}}  {"" if count is None else count:>7}  {status}')
    print(f'\n-> {a.out}')

    for f in failures:
        print(f'DETECTOR FAILED: {f}')

    blocking = [r for r in rows if r[3] in ('unlisted', 'unproven', 'untriaged')]
    unmeasured = [r for r in rows if r[3] == 'UNMEASURED']
    print(f'\n{len(blocking)} class(es) with work left, {len(unmeasured)} UNMEASURED '
          f'(no detector yet - not the same as clean)')

    if a.ratchet:
        try:
            base = json.loads(pathlib.Path(a.ratchet).read_text(encoding='utf-8'))['jp_census']
        except Exception as e:
            print(f'FAIL: cannot read the ratchet baseline {a.ratchet!r}: {e}')
            return 2
        if failures:
            print('FAIL: a detector did not run - the census is not trustworthy')
            return 2
        grew, missing, fell, unparsed = [], [], [], []
        for cls, measured, count, status, ev in rows:
            if count is None:
                # A measured class with no count means its detector's summary line changed and the
                # regex missed: skipping it is how a class passes without being measured (S3).
                if measured:
                    unparsed.append((cls, ev))
                continue
            if cls not in base:
                missing.append((cls, count))
            elif count > base[cls]:
                grew.append((cls, base[cls], count))
            elif count < base[cls]:
                fell.append((cls, count, base[cls]))
        for cls, n, b in fell:
            print(f'RATCHET: {cls} fell {b} -> {n} - lower it in {a.ratchet}')
        if unparsed:
            print('FAIL: a measured class produced no count - its detector output was not recognised, '
                  'so the baseline check would pass it unmeasured:')
            for cls, ev in unparsed:
                print(f'  {cls}: {ev}')
            return 2
        if missing:
            print('FAIL: class(es) with no baseline (add one, never let a class be uncharged): '
                  + ', '.join(f'{c} ({n})' for c, n in missing))
        if grew:
            print('FAIL: a Japanese class GREW past its baseline:')
            for cls, b, n in grew:
                print(f'  {cls}: {b} -> {n} ({n - b:+d})')
        if missing or grew:
            return 1
        print(f'PASS (ratchet): {len([r for r in rows if r[2] is not None])} measured class(es) held at '
              f'or below baseline - the census can only fall (--strict is the done state)')
        return 0

    if a.strict:
        if failures:
            print('FAIL: a detector did not run - the census is not trustworthy')
            return 2
        if blocking:
            print('FAIL: unlisted Japanese remains (see the table)')
            return 1
        if unmeasured:
            print('FAIL: a class has no detector, so "zero" cannot be claimed for it')
            return 1
        print('PASS: every class measured and clean')
    return 0


if __name__ == '__main__':
    sys.exit(main())
