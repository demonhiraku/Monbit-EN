"""Prove the build TOOLS still work against the consolidated work set, before any text is committed.

Why this exists: the working set moved from "merge 160 drafts on every build" to "read one frozen
`build/tr/corpus.tsv`", and the gates around it changed the same day (word-loss trigger, placeholder
scan, fragment gate, verify-only patcher, atomic ledger, artifact pins). A tool that silently stopped
matching the new input would not announce itself - the fit would just refuse to run, or worse, run on a
stale file. This script runs the whole matrix and says PASS/FAIL per check, without writing anything
except its own temp files and build/_selftest.log.

Run it BEFORE and AFTER any change to: rec_assemble.sh, disc_only_assemble.sh, tr_merge_all.py,
fix_kind_drafts.py, empty_guard.py, dte_fit.py, reinsert.py, verify_outputs.py, corpus_snapshot.py,
pin_artifact.py, placeholder_scan.py, markerless_enumerate.py, markerless_runs.py, untranslated_scan.py.

  python build/selftest_build_tools.py            # all checks
  python build/selftest_build_tools.py --quick    # skip the two slow ones (fit-compare, dry run)
  python build/selftest_build_tools.py --list

Exit 0 only when every check passes. A FAIL here means DO NOT BUILD.
"""
import argparse
import bisect
import hashlib
import os
import ast
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT_SCRATCH = 'build/tr/_selftest_out'      # checks write here; never over the evidence TSVs
LOG = ROOT / 'build/_selftest.log'
PY = sys.executable


def run(cmd, timeout=600, env=None):
    e = None
    if env:
        import os
        e = dict(os.environ); e.update(env)
    r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=timeout, env=e)
    return r.returncode, (r.stdout or '') + (r.stderr or '')


def rel(p):
    return str(pathlib.Path(p).relative_to(ROOT))


# ---------------------------------------------------------------- checks
def check_pycompile():
    """Every build tool still parses (a syntax error in a gate looks like a gate failure)."""
    bad = []
    # Only FIRST-PARTY tools. `build/vendor/**` and `build/archive/**` hold third-party and superseded
    # scripts (py2 `print`, assembly templates) that this project never runs.
    skip = ('vendor', 'archive', '__pycache__')
    files = [p for p in sorted((ROOT / 'build').rglob('*.py'))
             if not any(s in p.parts for s in skip)]
    for p in files:
        try:
            ast.parse(p.read_text(encoding='utf-8', errors='replace'))
        except SyntaxError as ex:
            bad.append(f'{rel(p)}:{ex.lineno}: {ex.msg}')
    return (not bad), '; '.join(bad[:5]) or f'{len(files)} first-party files parse'


def check_bash_syntax():
    bad = []
    for name in ('rec_assemble.sh', 'disc_only_assemble.sh'):
        rc, out = run(['bash', '-n', f'build/{name}'])
        if rc:
            bad.append(f'{name}: {out.strip()[:160]}')
    return (not bad), '; '.join(bad) or 'both assemblers parse'


def check_snapshot_matches_work():
    """The frozen work set is what the build would have merged."""
    rc, out = run([PY, 'build/tr/corpus_snapshot.py', 'check'])
    tail = [l for l in out.strip().splitlines() if l.startswith(('PASS', 'FAIL'))]
    return rc == 0, tail[-1] if tail else out.strip()[-200:]


def check_snapshot_fresh():
    """No draft/corpus/tool changed after the freeze (the guard that stops a stale build)."""
    rc, out = run([PY, 'build/tr/corpus_snapshot.py', 'fresh'])
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()][-3:]
    return rc == 0, ' | '.join(tail)


def check_fit_compare():
    """Fitting corpus.tsv and en_all_rec.tsv gives byte-identical fit/hex/table."""
    rc, out = run([PY, 'build/tr/corpus_snapshot.py', 'fit-compare'])
    tail = [l for l in out.strip().splitlines() if l.startswith(('PASS', 'FAIL'))]
    return rc == 0, tail[-1] if tail else out.strip()[-200:]


def check_box_budget():
    """GATE-1: every drawn line <=192 px (<=27 cells) and every box <=5 drawn lines.

    Runs on the WORK SET (post-rewrap), so it catches a layout violation before the fit; the
    assembler re-runs it on the fitted hex, which is what the writer inserts.
    """
    rc, out = run([PY, 'build/box_budget.py', '--table', 'build/tr/en_all_rec.tsv', '--out', OUT_SCRATCH])
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()]
    return rc == 0, (tail[-1] if tail else out.strip()[-200:])


def check_box_budget_baseline():
    """The gate still reproduces session-22's calibration (558 rows / 34 lines / 1,685 segments)."""
    rc, out = run([PY, 'build/box_budget.py', '--baseline'])
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()][-1:]
    return rc == 0, (tail[0] if tail else out.strip()[-200:])


def check_gate_sweep():
    """Every text gate in one read-only pass against the current body (no disc build)."""
    rc, out = run([PY, 'build/gate_sweep.py'], timeout=1800)
    tail = [l.strip() for l in out.strip().splitlines() if l.strip().startswith(('PASS', 'FAIL'))]
    return rc == 0, (tail[-1][:160] if tail else out.strip()[-200:])


# Gates whose --selftest needs an input image. WHICH gates are run is derived from their source; HOW
# each one is invoked is stated here, so a gate that grows a required argument is named, never skipped.
SELFTEST_ARGS = {
    'code_aware_gate': ['--bin', 'build/t2_vwf.bin'],
    'page_sep_gate': ['--bin', 'build/t2_en_dte_rec.bin'],
    'page_fill_gate': ['--bin', 'build/t2_en_dte_rec.bin'],
    'region_classify': ['--bin', 'build/t2_vwf.bin'],
}
# `engine_syntax --selftest` is the `engine-syntax-veto` check; running it twice buys nothing.
SELFTEST_SKIP = {'selftest_build_tools', 'engine_syntax'}


def discover_gate_selftests():
    """Every tool that carries a `--selftest`, found by READING the tool.

    It used to name FOUR (bios_spec, tam_guard, enc_line, code_aware) while twelve tools had one, so
    `page_sep_gate --selftest` and `page_fill_gate --selftest` - the two gates this project's whole
    page model rests on - were never run, and `t2_fix --selftest` had been red for a session without
    anyone knowing (it modelled `$F9/$F8`; the routine now reads the cell through `($79)`). A
    hardcoded list decays silently; the file list cannot. Same lesson as verify_outputs #39's module
    list: derive it from the script.
    """
    out = []
    for p in sorted((ROOT / 'build').glob('*.py')):
        if p.stem in SELFTEST_SKIP:
            continue
        try:
            src = p.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        if "add_argument('--selftest'" not in src:
            continue
        out.append((p.stem, [PY, f'build/{p.name}', '--selftest'] + SELFTEST_ARGS.get(p.stem, [])))
    out.append(('patches_gate --poison', [PY, 'build/patches_gate.py', '--poison']))
    out.append(('sim_decoder --poison', [PY, 'build/sim_decoder_check.py', '--poison']))
    return out


def check_gate_selftests():
    """Each detector must prove it can FAIL: run every gate's --selftest in one pass."""
    gates = discover_gate_selftests()
    bad = []
    for name, cmd in gates:
        rc, out = run(cmd, timeout=900)
        if rc != 0:
            tail = [l.strip() for l in out.strip().splitlines() if l.strip()]
            bad.append(f'{name}: {tail[-1][:70] if tail else "no output"}')
    return not bad, (f'{len(gates) - len(bad)}/{len(gates)} gate selftests pass'
                     + (' - FAILED: ' + ' | '.join(bad) if bad else ''))


def check_dte_gate():
    """The DTE path end to end: the shipped bodies must decode back through the CARD's table.

    dte_gate runs inside rec_assemble, which means it is blind to the two states that actually ship
    wrong: a body edited after the last build, and a card that drifted from the dictionary. Every
    sweep gate reads the image as text; this one reads it through the decoder the game will use.
    """
    rc, out = run([PY, 'build/dte_gate.py', '--bin', 'build/t2_en_dte_rec.bin',
                   '--src', 'build/t2_vwf.bin', '--fit', 'build/tr/en_all_rec.cfit.tsv',
                   '--table', 'build/dte_table_rec.bin', '--card', 'build/card_dte_rec.pce'],
                  timeout=1800)
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()]
    return rc == 0, (tail[-1][:160] if tail else out.strip()[-200:])


def _tsv_rows(path):
    out = []
    for i, ln in enumerate((ROOT / path).read_text(encoding='utf-8', errors='replace').splitlines()):
        f = ln.split('\t')
        if i == 0 or len(f) < 3 or not f[1].isdigit():
            continue
        out.append((int(f[0], 0), int(f[1]), '\t'.join(f[2:])))
    return out


def check_fill_pages():
    """The page fill is a LAYOUT move: exact word order kept, reflow stays within WRAP, idempotent.

    Property test over the whole work set — `dte_fit.fill_pages` re-cuts multi-page records to
    `F.FILL` drawn lines per non-final page and (`_carry_dangling`, s58c) carries up to 3 trailing
    function words across a page break and reflows within `R.WRAP` (192 px). It counts drawn lines
    the way the WRITER will (`drawn_line`: a line-head `{1A}` is deleted, so a line of nothing but
    `{1A}` draws no row).
    """
    sys.path.insert(0, str(ROOT / 'build'))
    import dte_fit as F
    import reinsert as R
    import rewrap_corpus as W
    SEP, PAGE = W.SEP, W.PAGE
    rows = _tsv_rows('build/tr/en_all_rec.tsv')

    def _word_seq(text):
        """Ordered words that DRAW: markup and terminator tokens are structural, and the fill may
        drop a line holding only those (it draws no row), so stripping them checks exact word order."""
        text = re.sub(r'\{[^}]*\}', ' ', text.replace(SEP, ' ').replace(PAGE, ' '))
        text = re.sub(r'\[(?:1B|00)\]', ' ', text, flags=re.IGNORECASE)
        return text.split()

    bad, multi = [], 0
    for off, _n, t in rows:
        new = F.fill_pages(t)
        if _word_seq(new) != _word_seq(t):
            bad.append(f'0x{off:06X} words/order')
            continue
        lines = lambda s: [l for p in s.split(PAGE) for l in p.split(SEP) if F.drawn_line(l)]  # noqa: E731
        if lines(new) != lines(t):
            wide = [l for l in lines(new) if W.width(l) > R.WRAP]
            if wide:
                bad.append(f'0x{off:06X} reflow >{R.WRAP}px')
                continue
        if F.fill_pages(new) != new:
            bad.append(f'0x{off:06X} not idempotent')
            continue
        if PAGE not in t:
            if new != t:
                bad.append(f'0x{off:06X} paged a single-page record')
            continue
        counts = [len([l for l in p.split(SEP) if F.drawn_line(l)]) for p in new.split(PAGE)]
        multi += 1
        if any(x != F.FILL for x in counts[:-1]):
            bad.append(f'0x{off:06X} pauses at {counts}')
    return not bad, (f'{len(rows)} rows ({multi} multi-page): word order kept, reflow <= {R.WRAP}px, '
                     f'idempotent, every non-final page {F.FILL}'
                     + (f' - BAD {" | ".join(bad[:4])} ({len(bad)} total)' if bad else ''))


def check_body_parity():
    """Drawn LINES from the TEXT must equal drawn lines from the SHIPPED BYTES, per record.

    The class that cost session 34 two builds: the fitter counted a line holding only `{1A}` and
    `reinsert.strip_line_leads` deleted it, so 0x5B33FA read `[2,3]` on the disc while its own text
    said `[3,3]`. Text and bytes are two implementations of one rule; this is the check that they
    agree, on the image that ships.
    """
    sys.path.insert(0, str(ROOT / 'build'))
    import dte_fit as F
    import rewrap_corpus as W
    SEP, PAGE = W.SEP, W.PAGE
    fitted = {off: t for off, _n, t in _tsv_rows('build/tr/en_all_rec.cfit.tsv')}

    def text_pages(t):
        t = t[len(PAGE):] if t.startswith(PAGE) else t      # a leading token is the record marker
        return [len([l for l in p.split(SEP) if F.drawn_line(l)]) for p in t.split(PAGE)]

    def body_pages(b):
        b = b[1:] if b[:1] == bytes([0x1E]) else b
        return [len([s for s in p.split(b'\x0d') if s.rstrip(b'\x20\x00\x1b')])
                for p in b.split(bytes([0x1E]))]

    bad, seen = [], 0
    for i, ln in enumerate((ROOT / 'build/tr/dte_out_rec.tsv').read_text(
            encoding='utf-8', errors='replace').splitlines()):
        f = ln.split('\t')
        if i == 0 or len(f) < 3 or not f[1].isdigit():
            continue
        off = int(f[0], 0)
        t = fitted.get(off)
        if t is None:
            continue
        seen += 1
        a, b = text_pages(t), body_pages(bytes.fromhex(f[2].strip().strip('[]')))
        if a != b:
            bad.append((off, a, b))
    return not bad, (f'{seen} records: text and bytes draw the same lines'
                     + (f' - MISMATCH {[(hex(o), a, b) for o, a, b in bad[:4]]} ({len(bad)} total)'
                        if bad else ''))


def check_sim_decoder():
    """The SHIPPED decoder routine vs `dte_compress.expand` — run the code, not a model of it.

    `body-parity` compares two of our own models (fitter text vs reinsert bytes). This one takes the
    57-byte decoder out of the built disc, executes it on `build/cpu_sim.py`, and requires the
    character stream it produces to equal the model every gate uses. It caught its own first bug: a
    prefix search for `rts/stz` truncated the routine to 42 of 57 bytes, and the exhausted-stage
    failure named it. `--poison` mutates one routine byte in memory and requires a disagreement.
    """
    sys.path.insert(0, str(ROOT / 'build'))
    import sim_decoder_check
    ok, detail = sim_decoder_check.check_image()
    return ok, detail


def check_opcode_census():
    """A routine the simulator claims to cover must not use an opcode it lacks.

    `opcode_census --strict` exits 1 when a routine marked `simulated=True` in ROUTINES needs an opcode
    missing from `cpu_sim.OPS`. That is the one direction where "subset interpreter" becomes a lie:
    adding a check like `sim_decoder_check` for `advstride` while the simulator cannot run `lda (zp)`
    would fail at run time only if that path is exercised — this fails at build time, always.
    """
    rc, out = run([PY, 'build/opcode_census.py', '--strict'])
    lines = [l.strip() for l in out.strip().splitlines() if l.strip()]
    summary = next((l for l in lines if 'cpu_sim.OPS implements' in l), '')
    if rc != 0:
        return False, (summary + ' | ' + '; '.join(l for l in lines if l.startswith('$')))
    return True, (summary or 'opcode census ok') + ' — every simulated routine is covered'


def check_engine_veto():
    """PAR-2 negative test: the grammar gate must notice a deliberately broken terminator."""
    rc, out = run([PY, 'build/engine_syntax.py', '--selftest',
                   '--pristine', str(ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'),
                   '--built', 'build/t2_en_dte_rec.bin'])
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()]
    return rc == 0, (tail[-1][:160] if tail else out.strip()[-200:])


def check_t1_gate():
    """T1: the built decoder's half-pair flag must not alias name slot 0 (it was $353E)."""
    rc, out = run([PY, 'build/t1_gate.py'])
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()]
    return rc == 0, (tail[-1][:160] if tail else out.strip()[-200:])


def check_patches_gate():
    """T2 + R1 on the built IMAGE: the disc must carry both fixes and neither stock shape.

    WHY: these two are the only shipped writers whose fix no text gate can see — T2 is 36 bytes of
    bank-$68 code and R1 is a 10-byte data table repeated 77 times; a stage skipped or run on another
    image keeps every other gate green and only the screen changes (`1P`, one name painted over
    another). `t1_gate` is the model: assert on the image, not on the source that was supposed to
    reach it. Imported, not subprocessed — `patches_gate.check_image()` is a pure read returning the
    (ok, detail) shape this table uses, and it deframes 60 MB once (~1.5 s).
    """
    sys.path.insert(0, str(ROOT / 'build'))
    import patches_gate
    ok, detail = patches_gate.check_image()
    return ok, detail[:200]


def baseline(key, default):
    """Ratchet value from build/gate_baselines.json (lower it as a class is fixed; 0 = blocking)."""
    try:
        return int(json.loads((ROOT / 'build/gate_baselines.json').read_text(encoding='utf-8'))[key])
    except Exception:
        return default


def check_box_total():
    """L1 ratchet: records whose TOTAL drawn lines exceed 5 (cumulative slot model) must not grow.

    The per-page gate (check_box_budget) cannot see a record whose pages each fit 5 lines but whose
    slot pointer keeps counting; `--total` is that model and its table is build/tr/box_overflow.tsv.
    The bound lives in build/gate_baselines.json (`box_total`), target 0.
    """
    run([PY, 'build/box_budget.py', '--table', 'build/tr/en_all_rec.tsv', '--total', '--quiet'])
    rows = []
    tsv = ROOT / 'build/tr/box_overflow.tsv'
    if tsv.exists():
        rows = tsv.read_text(encoding='utf-8').splitlines()[1:]
    n, base = len(rows), baseline('box_total', 470)
    if n > base:
        return False, f'{n} records over 5 TOTAL lines (baseline {base}) — a row grew its page budget'
    return True, f'{n} records over 5 TOTAL lines (baseline {base}, target 0)'


def check_orphan_overlap():
    """RATCHET: the `zzzzz` orphan draft must not NEWLY shadow another draft on any row.

    `draft_manual_zzzzz_orphans.tsv` sorts last, so wherever it shares an offset with another draft its
    text wins — silently. Measured 2026-12-05: 1,113 of its 1,191 rows override a different text
    elsewhere (the "strange break" in the quicksand box was one). The current set is frozen in
    build/tr/orphan_overlap_baseline.tsv; a new override fails, and a row that stops overriding is
    reported so the baseline ratchets down. Nothing is auto-deleted.
    """
    rc, out = run([PY, 'build/tr/draft_overlap_lint.py'])
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()]
    detail = tail[-1][:170] if tail else out.strip()[-200:]
    if rc == 0:
        return True, detail
    return False, detail


def check_tasks_shape():
    """TASKS.md is the single source of open work: card ids unique, every backticked file pointer resolves.

    Supports both the current checkbox format (`- [ ] **CARD-ID** — ...`) and the legacy markdown table
    format (`> | id | ... |`). Fails if zero cards are found so a format change can never silently turn
    this check into a no-op.
    """
    txt = (ROOT / 'TASKS.md').read_text(encoding='utf-8')
    table_ids = re.findall(r'(?m)^> \| (\d+[a-z]?) \|', txt)
    check_ids = re.findall(r'(?m)^-\s+\[[ xX]\]\s+\*\*([A-Za-z0-9_./ -]+?)\*\*', txt)
    ids = table_ids + check_ids
    if not ids:
        return False, '0 task cards parsed from TASKS.md (format mismatch?)'
    dup = sorted({i for i in ids if ids.count(i) > 1})
    missing = []
    refs = []
    for ln in txt.splitlines():
        if ln.lstrip().startswith('> |'):
            cells = [c.strip() for c in ln.split('|')]
            if len(cells) >= 4 and re.match(r'^\d+[a-z]?$', cells[1]):
                refs += re.findall(r'`([A-Za-z0-9_./-]+\.(?:tsv|md|py|json|sh|bin|ggs|asm|png))`', cells[-2])
        elif re.match(r'^-\s+\[[ xX]\]\s+\*\*', ln.strip()):
            for ref in re.findall(r'`([A-Za-z0-9_./-]+\.(?:tsv|md|py|json|sh|bin|asm|png))`', ln):
                if '/' in ref or ref.endswith(('.py', '.md', '.tsv', '.json', '.sh')):
                    refs.append(ref)
    for ref in refs:
        if any(tok in ref for tok in ('*', 'NN', '<', '>')):
            continue
        if not any((ROOT / c / ref).exists() for c in ('', 'build', 'build/tr', 'build/helpers')):
            missing.append(ref)
    if dup or missing:
        bits = []
        if dup:
            bits.append('duplicate id(s) ' + ','.join(dup))
        if missing:
            bits.append('missing pointer(s) ' + ','.join(sorted(set(missing))[:6]))
        return False, '; '.join(bits)
    return True, f'{len(ids)} card(s), ids unique, {len(refs)} pointer(s) resolve'


def check_prose_ratchet():
    """TEXTLAYER-1 ratchet over prose_lint rules that are CHARGED but not yet blocking.

    `glued_tag` (a zero-width `{1A}` between two words draws nothing: `OK{1A}I'll` -> `OKI'll`, 398
    measured, 232 fixed) and `bare_marker` (a `[NN]` with no `@` is a lane's guess at a variable and
    DRAWS as literal text: `[15][10][10] gold`, 260 measured). Neither is in `--fail-on`, because the
    rows that cannot be fixed mechanically would block every build; instead each is frozen in
    build/gate_baselines.json and fails here on GROWTH. The queues are
    build/tr/glued_tag_blocked.tsv and the prose_lint table. `--fail-on` is the done state.
    """
    rc, out = run([PY, 'build/prose_lint.py'])
    bad, ok = [], []
    for rule, dflt in (('glued_tag', 166), ('bare_marker', 260)):
        m = re.search(rf'{rule}\s+(\d+) row', out)
        if not m:
            bad.append(f'{rule}: prose_lint printed no line')
            continue
        n, base = int(m.group(1)), baseline(rule, dflt)
        (bad if n > base else ok).append(f'{rule} {n}/{base}')
    if bad:
        return False, ' ; '.join(bad)
    return True, 'charged at or below baseline: ' + ', '.join(ok) + ' (target 0)'


def check_jp_census_ratchet():
    """C2 CHARGE (ratchet): no Japanese class may GROW, and none may go uncharged.

    This is the only check that charges the marker-less class at all. The shipping gate runs
    `untranslated_scan.py --allow-pending`, and that flag empties the marker-less fail list, so 196
    still-Japanese occurrences (105 `JP` + 42 `mixed` + quarantine, row C2e) sailed through a green
    build; `mixed` is charged by neither the residue gate nor the pending queue. Baselines live under
    `jp_census` in build/gate_baselines.json - a class that falls prints RATCHET so the number can be
    lowered. `jp_census.py --strict` (every class clean) is the done state, not this check.
    """
    rc, out = run([PY, 'build/jp_census.py', '--ratchet', 'build/gate_baselines.json'])
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()]
    detail = ' | '.join(tail[-2:])[:200] if tail else out.strip()[-200:]
    return rc == 0, detail


def check_l1_descriptor():
    """L1 ratchet: the message-box descriptor must not ask for more rows than the baseline."""
    h = baseline('l1_height', 6)
    rc, out = run([PY, 'build/l1_gate.py', '--max-height', str(h)])
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()]
    return rc == 0, (tail[-1][:170] if tail else out.strip()[-200:])


def check_markup_only():
    """COV-1: every markup-only row must already be in the baseline set (a translated row must not
    lose its text), and the count must not grow past the baseline. Baseline:
    build/tr/markup_only.baseline.tsv (the 230 measured rows)."""
    run([PY, 'build/markup_only_audit.py'])
    tsv = ROOT / 'build/tr/markup_only.tsv'
    base_p = ROOT / 'build/tr/markup_only.baseline.tsv'
    if not tsv.exists():
        return False, 'markup_only_audit wrote no table'
    cur = {ln.split('\t')[0] for ln in tsv.read_text(encoding='utf-8').splitlines()[1:] if ln.strip()}
    base = ({ln.split('\t')[0] for ln in base_p.read_text(encoding='utf-8').splitlines()[1:] if ln.strip()}
            if base_p.exists() else set())
    limit = baseline('markup_only', 230)
    new = sorted(cur - base)[:4]
    if cur - base:
        return False, (f'{len(cur - base)} markup-only row(s) not in the baseline (e.g. {", ".join(new)}) '
                       f'— a translated row lost its text')
    if len(cur) > limit:
        return False, f'{len(cur)} markup-only rows (baseline {limit})'
    return True, f'{len(cur)} markup-only rows, all in the baseline set (target 0)'


def check_state_recipes():
    """Runtime assertions on captured states (build/state_gate.py). Known defects are tolerated until
    their fix lands; a recipe flips to `expect_clean` one word at a time."""
    rc, out = run([PY, 'build/state_gate.py'])
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()]
    n_known = sum(1 for l in tail if 'KNOWN DEFECT' in l)
    if rc != 0:
        return False, ' | '.join(l for l in tail if l.startswith('FAIL'))[:200]
    return True, f'{len([l for l in tail if l.startswith("PASS")])} recipe(s) pass, {n_known} known defect(s)'


def check_marker_range():
    """`@[NN]` must address the handler's 8-entry slot table (0x10..0x17 = slots 0..7). [decoded 2026-12-05]

    `$75DF` matches `81 97 NN`; `$763D lda $7658,y` with `slot = NN - $10` into 8 pointers
    ($353E..$36A7); `$7613` computes the index with NO bounds check. So an index past 7 is not an
    allowance, it is a wild read: `@[18]` -> pointer $826C, `@[19]` -> $8270 (both outside work RAM)
    and `@[93]` wraps 8-bit to slot 3, silently substituting the wrong value.

    The old note here said 0x18/0x19 were "engine codes this session did not decode" because the
    Japanese uses `·19·` — that reading was wrong: `0x10..0x19` take the digit branch at `$747B`
    (`82/(3F+code)` = ０..９), so the JP's `·19·` is a DIGIT BYTE, and `[19]` (no @) is the correct
    English passthrough for it. Full decode: build/notes/text_byte_classes.md.
    """
    import re
    p = ROOT / 'build/tr/en_all_rec.tsv'
    base_p = ROOT / 'build/tr/marker_oob.baseline.tsv'
    cur = set()
    for i, ln in enumerate(p.read_text(encoding='utf-8', errors='replace').splitlines()):
        if i == 0:
            continue
        off = ln.split('\t')[0]
        for m in re.finditer(r'@\[([0-9A-Fa-f]{2})\]', ln):
            n = int(m.group(1), 16)
            if not 0x10 <= n <= 0x17:
                cur.add((off, n))
    base = set()
    if base_p.exists():
        for ln in base_p.read_text(encoding='utf-8').splitlines()[1:]:
            if ln.strip():
                o, n = ln.split('\t')
                base.add((o, int(n, 16)))
    new = sorted(cur - base)
    if new:
        return False, (f'{len(new)} new marker index(es) outside 0x10..0x17: ' +
                       ', '.join(f'{o}@[{n:02X}]' for o, n in new[:4]) +
                       ' — decode what the engine does with it before editing the row')
    return True, (f'{len(cur)} known index(es) outside the 8-entry table, monitored not condemned '
                  f'(the JP uses ·19· too; target: decode, then 0)')


def check_state_map():
    """`build/STATE_MAP.md` must describe the states that are actually on disk.

    WHY (2026-12-06): every state lives in a git-ignored directory, so the map is the only tracked
    record of them; a map that has drifted describes files that no longer exist and the next session
    loads the wrong disc. `--check` compares a machine signature (path|size|crc|cycles), so an added,
    deleted or re-saved state fails while re-copied bytes with a new mtime do not.
    """
    rc, out = run([PY, 'build/state_map.py', '--check'])
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()]
    bad = [l for l in tail if l.startswith(('PASS', 'FAIL'))]
    return rc == 0, (bad[-1][:200] if bad else (tail[-1][:200] if tail else '')), out


def check_dispatch_runtime():
    """The harvested runtime dispatch map must still describe the shipped image.

    WHY (2026-12-06): code is entered through WRAM pointers on this engine (`JMP ($2005)` into the
    name clear routine our hook lives in). No static gate can see that edge, so a build could write a
    blob into the wrong dispatch target and pass every other check. The map is pinned from a real
    trace (`build/tr/dispatch_runtime.tsv`), and this re-verifies the sites, the targets and that no
    written byte covers a target's entry.
    """
    rc, out = run([PY, 'build/dispatch_runtime_gate.py'])
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()]
    bad = [l for l in tail if l.startswith(('PASS', 'FAIL'))]
    return rc == 0, (bad[-1][:200] if bad else (tail[-1][:200] if tail else '')), out


def check_call_sites():
    """The seven text-hook call sites must hold their pinned bytes, at their pinned addresses.

    WHY (2026-12-06): they were installed by hand-built writers across several revisions and pinned by
    no gate, so "right blob, wrong site" passed everything. The gate also requires the pristine anchors
    either side, which is what makes a one-byte move detectable.
    """
    rc, out = run([PY, 'build/call_sites_gate.py'])
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()]
    bad = [l for l in tail if l.startswith(('PASS', 'FAIL'))]
    return rc == 0, (bad[-1][:200] if bad else (tail[-1][:200] if tail else '')), out


def check_skills_map():
    """build/SKILLS.md must describe the skills that are actually installed.

    WHY: the skills live outside the repo, so this file is the only thing in git that says they exist.
    It fails three ways: a project skill missing from disk, an index row pointing at a reference that
    is gone, and a reference on disk that no index row mentions (the agent cannot find it).
    """
    rc, out = run([PY, 'build/skills.py', '--check'])
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()]
    bad = [l for l in tail if l.startswith('FAIL')]
    ok = rc == 0 and any(l.startswith('PASS') for l in tail)
    return ok, (bad[0] if bad else (tail[-1] if tail else 'no output'))


def check_filemap():
    """Every tracked tool must be NAMED in build/FILEMAP.md, and the map must match the generator.

    WHY (2026-12-05): the map is how the next session finds anything in 1,200 files. A map that
    predates a tool is worse than no map - it sends the reader to a file that was renamed or to a
    tool that no longer exists. `filemap.py --check` regenerates in memory and compares, so this can
    only pass when every `.py`/`.sh` is listed and the committed file is what the generator prints.
    """
    rc, out = run([PY, 'build/filemap.py', '--check'])
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()]
    bad = [l for l in tail if l.startswith(('PASS', 'FAIL'))]
    return rc == 0, (bad[-1][:200] if bad else (tail[-1][:200] if tail else '')), out


def check_chain_provenance():
    """Every layer of the Track-2 artifact chain must be present and match its pinned hash.

    WHY (2026-12-04): a build only re-derives the last two layers. `build/t2_en_code.bin` had gone
    missing from the tree, and re-deriving `build/t2_vwf.bin` from pristine gives a file that differs
    in 30 bytes — so a regenerated lower layer silently changes shipped code. See build/CHAIN.json.
    """
    rc, out = run([PY, 'build/chain_provenance.py', 'check'])
    return rc == 0, (out.strip().splitlines()[-1][:180] if out.strip() else 'no output')


def check_tool_audit():
    """Static audit of the whole tool surface: a gate that writes its own baseline, a swallowed stage
    failure, a `--help` that crashes. Report-only findings are excluded; BLOCKERs fail this check."""
    rc, out = run([PY, 'build/tool_audit.py', '--quiet'])
    return rc == 0, (out.strip().splitlines()[0][:180] if out.strip() else 'no output')


def check_notes_budget():
    """The note-keeping structure must stay readable: BOOT short, AGENTS an index, NEXT live-only.

    WHY (2026-12-04): AGENTS.md reached 1,727 lines organised by session and nobody read it — a rule
    it had held since 2026-12-01 (`never patch CDRAM by addr - 0x4000`) was missed twice in one session.
    Bloat is now a build failure instead of a habit.
    """
    rc, out = run([PY, 'build/notes.py', 'check'])
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()]
    return rc == 0, (tail[-1][:200] if tail else out.strip()[-200:])


def check_pins():
    rc, out = run([PY, 'build/pin_artifact.py', 'check'])
    tail = [l for l in out.strip().splitlines() if l.strip().startswith(('PASS', 'FAIL'))]
    return rc == 0, (tail[-1] if tail else out.strip()[-200:]), out


def check_verify_outputs():
    """The release gate: 32 checks that the on-disk artifacts are current and correct."""
    rc, out = run([PY, 'build/verify_outputs.py'], timeout=900)
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()][-1:]
    return rc == 0, tail[0] if tail else out.strip()[-200:]


def check_no_placeholders():
    rc, out = run([PY, 'build/placeholder_scan.py', '--work', 'build/tr/en_all_rec.tsv'])
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()][-2:]
    return rc == 0, ' | '.join(tail)


def check_work_set_shape():
    """The work set carries the shapes the fitter and the writers require."""
    p = ROOT / 'build/tr/en_all_rec.tsv'
    rows, empty, nohdr = 0, 0, True
    for i, ln in enumerate(p.read_text(encoding='utf-8', errors='replace').splitlines()):
        if i == 0:
            nohdr = not ln.lower().startswith('offset')
            continue
        if not ln.strip():
            continue
        f = ln.split('\t')
        rows += 1
        if len(f) < 3 or not f[2].strip():
            empty += 1
    ok = (not nohdr) and empty == 0
    return ok, f'{rows:,} rows, {empty} empty, header={"missing" if nohdr else "ok"}'


def pinned_mismatches():
    """Artifacts whose current bytes differ from build/PINS.tsv (empty = the tree is reproducible)."""
    pins = ROOT / 'build/PINS.tsv'
    if not pins.exists():
        return []
    out = []
    for ln in pins.read_text(encoding='utf-8').splitlines():
        if not ln.strip() or ln.startswith('#'):
            continue
        f = ln.split('\t')
        if len(f) < 2:
            continue
        p = ROOT / f[0]
        if not p.exists():
            out.append((f[0], 'missing'))
        elif hashlib.sha256(p.read_bytes()).hexdigest() != f[1].strip():
            out.append((f[0], 'changed'))
    return out


def check_dry_run(expect_wordloss=None):
    """Run rec_assemble on the snapshot and assert the fit gate's verdict matches its own count.

    `expect_wordloss=None` (the default since 2026-12-01, when the queue reached 0) means: do not
    pre-decide. The gate must either report rows that LOST a word and fail, or report 0 lost rows and
    exit 0 - and the two must agree. Hard-coding True made a CLEAN corpus look like a relaxed gate
    (measured: 0 rows lost was reported as 'did NOT report word loss (gate relaxed?)'), so the check
    now fails only on disagreement, which is what a relaxed gate actually looks like.

    SAFETY (2026-12-04): this check used to be a REAL build. `rec_assemble.sh` writes fixed paths, so a
    pending code/corpus change got committed to the artifacts by a *verification* run (it only restored
    mtimes where the sha was unchanged). It now refuses to run unless every pinned artifact is
    byte-identical to its pin - in that state the run can only reproduce bytes, so the check keeps its
    value and loses its teeth. A pending change returns a warning, not a build.
    """
    drift = pinned_mismatches()
    if drift:
        return True, (f'SKIPPED: {len(drift)} artifact(s) differ from the pins '
                      f'({", ".join(n for n, _ in drift[:3])}) - a dry run would rewrite them. '
                      f'Build deliberately (ALLOW_BUILD=1) instead.')
    # A rebuild that reproduces identical bytes must not look like a change: `verify_outputs.py`
    # check 6 compares mtimes, so this dry run used to leave the tree "stale" and the next verify run
    # failed with `disc predates the body` although nothing had changed. Snapshot (sha, mtime) of the
    # chain files BEFORE the run and restore the mtime wherever the sha is unchanged - the clock then
    # records when the bytes last changed, which is what that gate is asking.
    chain = ['build/tr/en_all_rec.tsv', 'build/tr/en_all_rec.cfit.tsv', 'build/tr/dte_out_rec.tsv',
             'build/dte_table_rec.bin', 'build/t2_en_dte_rec.bin', 'build/t2_en_disc.bin',
             'build/bank68_install.bin', 'bank68.bin']
    before = {}
    backup = ROOT / 'build' / '_build_scratch' / 'dryrun_backup'
    backup.mkdir(parents=True, exist_ok=True)
    for rel in chain:
        p = ROOT / rel
        if p.exists():
            before[rel] = (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            shutil.copy2(p, backup / pathlib.Path(rel).name)
    rc, out = run(['bash', 'build/rec_assemble.sh'], timeout=900,
                  env={'USE_SNAPSHOT': '1', 'ALLOW_BUILD': '1'})
    # The guard above only knows about ARTIFACTS. A pending change to a TOOL (or to a corpus input the
    # pins do not cover) passes that guard, then rewrites the artifacts - and a later `pin_artifact.py
    # record` would bless them. Measured 2026-12-04 18:59: a self-test run baked a work-in-progress
    # patcher into "verified" artifacts this way. So: restore the bytes, not just the mtime, and fail.
    drifted = [rel for rel, (sha, _m) in before.items()
               if (ROOT / rel).exists() and hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() != sha]
    if drifted:
        for rel in drifted:
            shutil.copy2(backup / pathlib.Path(rel).name, ROOT / rel)
            sha, mtime = before[rel]
            os.utime(ROOT / rel, ns=(mtime, mtime))
        return False, (f'the dry run produced DIFFERENT bytes for {len(drifted)} artifact(s) '
                       f'({", ".join(pathlib.Path(r).name for r in drifted[:3])}) - a tool or corpus '
                       f'change is pending; restored the artifacts and did not pass')
    for rel, (sha, mtime) in before.items():
        p = ROOT / rel
        if p.exists() and hashlib.sha256(p.read_bytes()).hexdigest() == sha:
            os.utime(p, ns=(mtime, mtime))
    reached = {}
    for key, needle in (('step0', 'assemble the work set'), ('0c', '0c. no marker-less row'),
                        ('0d', '0d. no placeholder'), ('fit', '1. fit the corpus')):
        reached[key] = needle in out
    if not all(reached.values()):
        return False, f'did not reach the fit gate: {reached}'
    if 'STOP:' in out:
        stop = [l.strip() for l in out.splitlines() if l.strip().startswith('STOP:')][:2]
        return False, 'stopped early: ' + ' | '.join(stop)
    lost = [l for l in out.splitlines() if 'LOST a word (tidy-normalised):' in l]
    count = None
    if lost:
        try:
            count = int(lost[0].split(':')[1].split('of')[0].strip())
        except (IndexError, ValueError):
            count = None
    if count is None:
        return False, 'reached the fit but the word-loss count is missing (gate blind?)'
    if expect_wordloss is True and not count:
        return False, 'reached the fit but did NOT report word loss (gate relaxed?)'
    if expect_wordloss is False and count:
        return False, f'the corpus is clean by design but the fit still lost {count} row(s)'
    if count and rc == 0:
        return False, f'{count} row(s) lost a word but the gate exited 0 (gate relaxed?)'
    if not count and rc != 0:
        return False, 'the fit reports 0 lost rows but exited non-zero (stale queue?)'
    return True, (lost[0].strip()[:120] if count else '0 rows lost, exit 0')


def check_ledger_atomic():
    """The ledger is written .tmp + os.replace and has a stamp sidecar."""
    src = (ROOT / 'build/markerless_enumerate.py').read_text(encoding='utf-8', errors='replace')
    has_replace = 'os.replace(' in src
    has_stamp = '.stamp' in src
    stamp = (ROOT / 'build/tr/markerless_enum.stamp')
    ok = has_replace and has_stamp
    return ok, (f'os.replace={"y" if has_replace else "n"}, stamp={"y" if has_stamp else "n"}, '
                f'sidecar={"present" if stamp.exists() else "absent (rescan not run)"}')


def check_my_gate_guards():
    """The two silent-drop traps: --extra two-role provenance, and bypass accounting."""
    issues = []
    sh = (ROOT / 'build/rec_assemble.sh').read_text(encoding='utf-8', errors='replace')
    if 'ALLOW_BUILD.reason' not in sh:
        issues.append('ALLOW_BUILD reason guard missing')
    if 'USE_SNAPSHOT' not in sh:
        issues.append('snapshot branch missing')
    snap = (ROOT / 'build/tr/corpus_snapshot.py').read_text(encoding='utf-8', errors='replace')
    if 'k not in corpus_offs' not in snap:
        issues.append('provenance model does not exclude non-corpus rows from the glob pass')
    return (not issues), '; '.join(issues) or 'bypass guard + snapshot branch + two-role provenance'


def check_declared_range():
    """PA-2: every changed user-data byte lies in a DECLARED span, and a poisoned copy must FAIL.

    The pass half alone is weak (an empty declaration would pass), so this also flips one byte in a
    gap that the gate itself computes, and requires the gate to catch exactly that byte.
    """
    rc, out = run([PY, 'build/declared_range_gate.py'])
    tail = [l.strip() for l in out.strip().splitlines() if l.strip()]
    if rc != 0:
        return False, tail[-1][:160] if tail else out.strip()[-200:]
    sys.path.insert(0, str(ROOT / 'build'))
    import declared_range_gate as G
    body = G.BODY.read_bytes()
    spans = G.merge(G.load_spans(G.ud(body)))
    gap = None
    for cand in range(0x400000, len(body) // G.SECTOR * G.DATA, 0x800):
        k = bisect.bisect_right([lo for lo, _ in spans], cand) - 1
        if k < 0 or spans[k][1] <= cand:
            gap = cand
            break
    if gap is None:
        return False, 'no undeclared gap to poison (declaration covers the image?)'
    raw = bytearray(body)
    lba, pos = divmod(gap, G.DATA)
    raw[lba * G.SECTOR + G.HEADER + pos] ^= 0xFF
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='declared_range_')) / 'poison.bin'
    tmp.write_bytes(bytes(raw))
    rc2, out2 = run([PY, 'build/declared_range_gate.py', '--body', str(tmp), '--strays', '2'])
    shutil.rmtree(tmp.parent, ignore_errors=True)
    if rc2 == 0 or 'stray 1 B' not in out2:
        return False, f'poison at ud {gap:#x} was not caught (rc={rc2})'
    return True, (tail[-2][:110] if len(tail) > 1 else 'declaration covers every changed byte') \
        + f'; poison at ud {gap:#x} caught'


CHECKS = [
    ('pycompile', check_pycompile, False),
    ('bash-syntax', check_bash_syntax, False),
    ('work-set-shape', check_work_set_shape, False),
    ('box-budget', check_box_budget, False),
    ('box-budget-baseline', check_box_budget_baseline, False),
    ('box-total-ratchet', check_box_total, False),
    ('orphan-overlap', check_orphan_overlap, False),
    ('l1-descriptor', check_l1_descriptor, False),
    ('markup-only', check_markup_only, False),
    ('state-recipes', check_state_recipes, False),
    ('marker-range', check_marker_range, False),
    ('notes-budget', check_notes_budget, False),
    ('chain-provenance', check_chain_provenance, False),
    ('filemap-current', check_filemap, False),
    ('skills-map', check_skills_map, False),   # skills live outside git — their map is the only pointer
    ('state-map', check_state_map, False),        # the git-ignored states vs the tracked index
    ('dispatch-runtime', check_dispatch_runtime, True),   # harvests banks with a 60 MB diff, ~2 s
    ('call-sites', check_call_sites, False),      # right blob, wrong site: the hole that passed
    ('tool-audit', check_tool_audit, True),        # ~30 s: one --help per argparse tool
    ('engine-syntax-veto', check_engine_veto, False),
    ('t1-gate', check_t1_gate, False),
    ('patches-gate', check_patches_gate, False),
    ('snapshot-matches-work', check_snapshot_matches_work, False),
    ('snapshot-fresh', check_snapshot_fresh, False),
    ('pins', check_pins, False),
    ('no-placeholders', check_no_placeholders, False),
    ('ledger-atomic', check_ledger_atomic, False),
    ('gate-guards', check_my_gate_guards, False),
    ('declared-range', check_declared_range, False),  # PA-2: no write outside a declared span
    ('verify-outputs', check_verify_outputs, False),
    ('fit-compare', check_fit_compare, True),
    ('dry-run', lambda: check_dry_run(), True),
    ('gate-sweep', check_gate_sweep, True),
    ('gate-selftests', check_gate_selftests, True),
    ('dte-gate', check_dte_gate, True),          # ~2 s: deframes 60 MB and decodes 17,209 bodies
    ('fill-pages', check_fill_pages, False),      # the fill rule, property-tested on every row
    ('body-parity', check_body_parity, False),    # the text model vs the bytes that ship
    ('sim-decoder', check_sim_decoder, False),     # the SHIPPED routine vs the model
    ('opcode-census', check_opcode_census, False), # simulated routines vs cpu_sim.OPS
    ('jp-census-ratchet', check_jp_census_ratchet, True),
    ('prose-ratchet', check_prose_ratchet, False),
    ('tasks-shape', check_tasks_shape, False)
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--quick', action='store_true', help='skip the slow checks')
    ap.add_argument('--list', action='store_true')
    a = ap.parse_args()
    if a.list:
        for n, _f, slow in CHECKS:
            print(f'{n:22s} {"slow" if slow else "fast"}')
        return 0

    lines, fails = [], 0
    t0 = time.time()
    print(f'build tool self-test — {time.strftime("%Y-%m-%d %H:%M:%S")}\n')
    for name, fn, slow in CHECKS:
        if a.quick and slow:
            lines.append(f'SKIP {name:22s} (--quick)')
            print(lines[-1])
            continue
        ts = time.time()
        try:
            res = fn()
            ok, detail = (res[0], res[1]) if isinstance(res, tuple) else (res, '')
        except Exception as ex:                     # a check that crashes is a FAIL, not a skip
            ok, detail = False, f'{type(ex).__name__}: {ex}'
        fails += 0 if ok else 1
        lines.append(f'{"PASS" if ok else "FAIL"} {name:22s} {detail} ({time.time() - ts:.1f}s)')
        print(lines[-1])

    skipped = (len([l for l in lines if l.startswith('SKIP')])
               + len([l for l in lines if l.startswith('PASS') and 'SKIPPED' in l]))
    print(f'\n{len([l for l in lines if l.startswith("PASS")])} passed, {fails} failed, '
          f'{skipped} skipped — {time.time() - t0:.1f}s')
    if fails:
        print('DO NOT BUILD: fix the FAIL(s) above first.')
    elif skipped:
        # A check that did not run cannot be green. `--quick` crops the slow checks, and the dry run
        # returns SKIPPED when the tree is dirty — either way this run must not read as a green light.
        print(f'NOT A FULL PASS: {skipped} check(s) did not run — only a full run may say "OK to build".')
    else:
        print('OK to build. Next: bash build/rec_assemble.sh   (then disc_only_assemble.sh)')
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    print(f'log -> {rel(LOG)}')
    return 0 if fails == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
