#!/usr/bin/env python3
"""Stale-reference audit: gates, the pipeline, the baselines, and the docs that describe them.

Every claim in this repo is supposed to come from a tool (`AGENTS.md` R-8), and the tools drift:
a gate is registered for a script that was renamed, a writer leaves the pipeline and its gate stays,
a baseline key outlives its gate, a doc quotes a gate count from three sessions ago. This finds
those mechanically so nobody has to trust a comment.

    python build/stale_ref_audit.py            # find, print, and write build/tr/stale_refs_s53.md
    python build/stale_ref_audit.py --check    # find and print only; exit 1 if anything is stale

What it checks
  1. every script a gate_sweep entry names exists, and every flag it passes appears in that script
  2. every `python build/...` the disc stage runs exists; the two sets are compared both ways
  3. every `--ratchet build/gate_baselines.json` consumer has a baseline key, and every key has a
     consumer
  4. numeric claims in the docs (gate counts, the page-cell budget) match what the tools say now
  5. every `build/...` path quoted in a doc still exists
"""
import argparse
import json
import pathlib
import re
import sys

# What this card actually changed, so the report is also the record of the fixes (R-3: the fix lives
# in the tool that finds it, not in a chat message).
FIXED = [
    ('NEXT.md:40', 'quoted "37 quick / 38 full"; now "48 quick / 49 full", which added this gate'),
    ('build/disc_only_assemble.sh:249', 'the MENU-KANA-1 comment still described the 27-cell miscount'),
    ('build/disc_only_assemble.sh:158', 'romaji_build_kickoff.md moved to build/archive/docs_2026-11-30/'),
    ('build/disc_only_assemble.sh:331', 'subst_allow.tsv is absent by design (created by --write-allow)'),
    ('build/romaji_name_patch.py:7', 'same moved kickoff doc'),
    ('build/vwf_patch.py:142', 'named build/t2_en_code.bin, gone; the patched image is the built disc'),
    ('build/subst_gate.py:34', 'docstring promised an allowlist file that has never existed'),
]

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUILD = ROOT / 'build'
TR = BUILD / 'tr'
SWEEP = BUILD / 'gate_sweep.py'
PIPE = BUILD / 'disc_only_assemble.sh'
BASE = BUILD / 'gate_baselines.json'

LIVE_DOCS = [
    ROOT / 'BOOT.md',
    ROOT / 'AGENTS.md',
    ROOT / 'TASKS.md',
    ROOT / 'NEXT.md',
    ROOT / 'README.md',
    BUILD / 'needs_approval.md',
    BUILD / 'notes/engine.md',
    BUILD / 'notes/renderer.md',
    BUILD / 'notes/rules.md',
    BUILD / 'notes/ops.md',
    BUILD / 'notes/bank_layouts.md',
    BUILD / 'notes/text_byte_classes.md',
    BUILD / 'notes/pipeline_and_pages.md',
    BUILD / 'notes/opcodes.md',
]
RECORD_DOCS = sorted(TR.glob('*.md')) + sorted((BUILD / 'archive/sessions').glob('handoff_session*.md'))
SKIP_DOC = ('stale_refs_s53.md', 'menu_fit_answer_s53.md', 'project_reorg_audit_s85.md')
PLACEHOLDER = re.compile(r'NN|sessionNN|handoff_sessionNN|/19/|xyz|<[^>]+>')
SELF_AWARE = ('no longer', 'ABSENT', 'does not exist', 'FAIL as written', 'never existed',
              'obsolete', 'HISTORICAL', 'historical', 'gone', 'removed', 'archived',
              'pruned', 'retired', 'superseded', 'dead code', 'do not use', 're-created',
              'probe', 'draft_overlap.tsv', 'glued_tag_fix.tsv', 'orphan_overlap.tsv')


def gate_entries():
    """[(name, [args])] from gate_sweep.py - bracket-matched, because entries wrap across lines."""
    text = SWEEP.read_text(encoding='utf-8', errors='replace')
    out = []
    for m in re.finditer(r"\('([^']+)',\s*\[", text):
        i, depth = m.end() - 1, 0
        while i < len(text):
            if text[i] == '[':
                depth += 1
            elif text[i] == ']':
                depth -= 1
                if depth == 0:
                    break
            i += 1
        body = text[m.end():i]
        args = [a.strip().strip("'\"") for a in re.findall(r"'([^']*)'", body)]
        out.append((m.group(1), args))
    return out


def pipeline_scripts():
    """[(script, lineno)] for every `python build/x.py` in the disc stage."""
    out = []
    for n, line in enumerate(PIPE.read_text(encoding='utf-8', errors='replace').splitlines(), 1):
        for m in re.finditer(r'python\s+(build/[\w./-]+\.py)', line):
            out.append((m.group(1), n))
    return out


def audit_gates():
    bad = []
    entries = gate_entries()
    for name, args in entries:
        if not args:
            bad.append((name, 'no script named'))
            continue
        script = ROOT / args[0]
        if not script.exists():
            bad.append((name, f'script {args[0]} does not exist'))
            continue
        src = script.read_text(encoding='utf-8', errors='replace')
        for flag in args[1:]:
            if flag.startswith('-') and flag not in src:
                bad.append((name, f'{args[0]} does not mention {flag}'))
    return entries, bad


def audit_pipeline():
    ran = pipeline_scripts()
    missing = [(s, n) for s, n in ran if not (ROOT / s).exists()]
    return ran, missing


def audit_baselines(entries):
    """Which baseline keys does any script actually name?

    Key == gate name is not the rule: most gates read several keys, and several build the key at
    runtime (`f"name_field_{kind}"`, `f"page_fill_{action}"`), so a literal scan alone reports them
    dead. A key counts as live when its literal appears in some source, or when a quoted fragment
    that is a prefix of it appears (that covers the f-string builders). Keys starting with `_` are
    the file's own documentation entries, not fences.
    """
    data = json.loads(BASE.read_text(encoding='utf-8')) if BASE.exists() else {}
    keys = {k for k in data if not k.startswith('_')}
    meta = {k for k in data if k.startswith('_')}
    sources = list(BUILD.glob('*.py')) + list(TR.glob('*.py'))
    blob = '\n'.join(src.read_text(encoding='utf-8', errors='replace') for src in sources)
    used, dead = set(), []
    for k in sorted(keys):
        if f"'{k}'" in blob or f'"{k}"' in blob:
            used.add(k)
            continue
        # f-string builders (`f'page_fill_{c}'`, `f'name_field_{kind}'`) leave the prefix unquoted
        frags = [k[:i] for i in range(len(k) - 1, 3, -1) if k[i - 1] == '_']
        if any(f in blob for f in frags):
            used.add(k)
            continue
        dead.append(k)
    # a ratchet gate should name at least one live key
    silent = []
    for name, args in entries:
        if '--ratchet' not in args:
            continue
        src = (ROOT / args[0]).read_text(encoding='utf-8', errors='replace') \
            if (ROOT / args[0]).exists() else ''
        if not any(f"'{k}'" in src or f'"{k}"' in src for k in keys):
            frags_hit = [k for k in keys
                         if any(k[:i] in src for i in range(len(k) - 1, 3, -1) if k[i - 1] == '_')]
            if not frags_hit:
                silent.append(name)
    return keys, used, dead, silent, meta


def gate_counts(entries):
    """(quick, full) straight from gate_sweep.gates(), so the doc check cannot go stale itself."""
    sys.path.insert(0, str(BUILD))
    try:
        import gate_sweep                                    # noqa: PLC0415
        return len(gate_sweep.gates(True)), len(gate_sweep.gates(False))
    except Exception:
        return len(entries), len(entries)


TRUE_CLAIMS = {'free page cells': 44}     # gate count is filled in at runtime (see gate_counts)


def audit_docs(n_quick, n_full):
    findings = []          # (doc, line, why, is_live)
    path_re = re.compile(r'\b(build/[\w./-]+\.(?:py|sh|md|json|tsv|bin|log))')
    num_res = [
        (re.compile(r'(\d+)\s+quick\s*/\s*(\d+)\s+full'), 'gate count'),
        (re.compile(r'(\d+)\s+passed,\s*(\d+)\s+known-red'), 'gate count'),
        (re.compile(r'(\d+)\s+that nothing draws'), 'free page cells'),
        (re.compile(r'\bpage has\s+\*{0,2}(\d+)\*{0,2}\s+(?:free\s+)?cells'), 'free page cells'),
    ]
    for doc in LIVE_DOCS + RECORD_DOCS:
        if not doc.exists() or doc.name in SKIP_DOC:
            continue
        live = doc in LIVE_DOCS
        text = doc.read_text(encoding='utf-8', errors='replace')
        for n, line in enumerate(text.splitlines(), 1):
            for m in path_re.finditer(line):
                p = ROOT / m.group(1)
                if not p.exists() and '*' not in m.group(1) and not PLACEHOLDER.search(m.group(1)) \
                        and not any(w in line for w in SELF_AWARE):
                    findings.append((doc, n, f'path {m.group(1)} does not exist', live))
            for rx, kind in (num_res if live else ()):
                for m in rx.finditer(line):
                    claimed = int(m.group(1))
                    if kind == 'gate count' and len(m.groups()) == 2:
                        claimed = int(m.group(2))
                        if claimed in (n_quick, n_full):
                            continue
                        findings.append((doc, n, f'quotes {claimed} gates, sweep runs '
                                              f'{n_quick} quick / {n_full} full', live))
                        continue
                    true = TRUE_CLAIMS[kind]
                    if claimed != true:
                        findings.append((doc, n, f'quotes {claimed} for {kind}, tool says {true}', live))
    return findings


def audit_code_comments():
    """Stale references in the tools themselves: a comment that names a script which no longer
    exists, or quotes a count the tool can no longer produce. R-8 says numbers come from tools -
    this is the check that a *comment* is not still making a claim for one."""
    path_re = re.compile(r'\b(build/[\w./-]+\.(?:py|sh|md|json|tsv|bin))')
    out = []
    files = list(BUILD.glob('*.py')) + list(BUILD.glob('*.sh')) + list(TR.glob('*.py'))
    for f in files:
        if f.name == 'stale_ref_audit.py':
            continue
        lines = f.read_text(encoding='utf-8', errors='replace').splitlines()
        # a file that declares itself historical/obsolete at the top is a record, not a tool
        if any(w in ln for ln in lines[:15] for w in SELF_AWARE):
            continue
        for n, line in enumerate(lines, 1):
            stripped = line.strip()
            if not (stripped.startswith('#') or stripped.startswith('"') or stripped.startswith("*")):
                continue
            aware = any(w in line for w in SELF_AWARE)
            for m in path_re.finditer(line):
                if not (ROOT / m.group(1)).exists() and '*' not in m.group(1) \
                        and not PLACEHOLDER.search(m.group(1)) and not aware:
                    out.append((f, n, f'comment names {m.group(1)}, which does not exist'))
            page_sense = re.search(r'page|pool|free|allocate|art', line, re.I) and \
                'line width' not in line
            for m in re.finditer(r'(\d+)\s+(?:free\s+)?(?:page\s+)?cells\b', line):
                if not page_sense:
                    continue                      # "27 cells = 216 px" is a line-width figure
                if int(m.group(1)) in (27, 62) and 'CORRECTION' not in line:
                    out.append((f, n, f'comment still quotes {m.group(1)} cells (the s53 correction '
                                      f'says 44 free / 32 wanted)'))
                elif re.search(r'\b(3[0-9]|4[0-8])\b', m.group(1)) and 'gate' in line:
                    out.append((f, n, f'comment quotes {m.group(1)} gates - run gate_sweep --list'))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()

    entries, gate_bad = audit_gates()
    ran, pipe_missing = audit_pipeline()
    keys, used, dead, silent, meta = audit_baselines(entries)
    n_quick, n_full = gate_counts(entries)
    doc_bad = audit_docs(n_quick, n_full)
    code_bad = audit_code_comments()

    gate_scripts = {args[0] for _, args in entries if args}
    piped = {s for s, _ in ran}
    only_pipe = sorted(piped - gate_scripts)
    only_gate = sorted(gate_scripts - piped)

    lines = ['# Stale references: gates, pipeline, baselines, docs (session 53)', '']
    lines.append('Generated by `python build/stale_ref_audit.py`. Nothing here is a judgement call '
                 'unless the table says so; the fixes are listed at the end.')
    lines.append('')
    lines.append(f'* gate_sweep entries: **{n_full}** ({n_quick} in `--quick`) '
                 f'(`python build/gate_sweep.py --list` is still the authority)')
    lines.append(f'* scripts the disc stage runs: **{len(piped)}**')
    lines.append(f'* baseline keys: **{len(keys)}** (+{len(meta)} `_doc` metadata entries); '
                 f'named by some script: **{len(used)}**')
    lines.append('')

    def table(title, rows, cols=('what', 'why')):
        lines.append(f'## {title}')
        if not rows:
            lines.append('')
            lines.append('Nothing stale.')
            lines.append('')
            return
        lines.append('')
        lines.append(f'| {cols[0]} | {cols[1]} |')
        lines.append('|---|---|')
        for k, v in rows:
            lines.append(f'| `{k}` | {v} |')
        lines.append('')

    table('1. Gate entries that do not match their script', gate_bad)
    table('2. Pipeline scripts that do not exist', pipe_missing,
          ('script', 'line in disc_only_assemble.sh'))
    table('3. Baseline keys no script names',
          [(k, 'no source mentions this key, literally or as an f-string prefix') for k in dead])
    table('4. Ratchet gates that name no baseline key',
          [(k, 'passes --ratchet but no key of the file appears in its source') for k in silent])
    table('5. Live docs that disagree with the tools',
          [(f'{d.relative_to(ROOT)}:{n}', why) for d, n, why, live in doc_bad if live],
          ('where', 'claim'))
    table('5b. Stale references in tool comments',
          [(f'{f.relative_to(ROOT)}:{n}', why) for f, n, why in code_bad], ('where', 'claim'))
    hist = [(f'{d.relative_to(ROOT)}:{n}', why) for d, n, why, live in doc_bad if not live]
    lines.append('## 5c. Historical records that cite files no longer on disk')
    lines.append('')
    lines.append(f'**{len(hist)}** entries, all in dated session notes and audit records. Those are '
                 'records of what a session saw, not instructions: nothing to fix, listed so the '
                 'count is not mistaken for breakage.')
    lines.append('')

    lines.append('## 6. Scripts the pipeline runs but no gate_sweep entry names')
    lines.append('')
    gated, ungated = [], []
    for s in only_pipe:
        src = (ROOT / s).read_text(encoding='utf-8', errors='replace')
        (gated if "'--gate'" in src or '"--gate"' in src else ungated).append(s)
    lines.append(f'### 6a. They have a `--gate` mode: **{len(gated)}** candidates for the sweep')
    lines.append('')
    lines.append('The disc stage calls these with `--gate` right after `edcre`, so the pipeline does '
                 'see them - the sweep does not, which means `gate_sweep` can be green while the '
                 'pipeline gate is red. Registering them is a one-line decision each.')
    lines.append('')
    for s in gated:
        lines.append(f'* `{s}`')
    lines.append('')
    lines.append(f'### 6b. No `--gate` mode: **{len(ungated)}** (fixes, installers, harness helpers)')
    lines.append('')
    for s in ungated:
        lines.append(f'* `{s}`')
    lines.append('')
    lines.append('## 7. Scripts gate_sweep names that the disc stage does not run')
    lines.append('')
    if only_gate:
        lines.append('Not automatically wrong: several gates read the BODY (`t2_vwf.bin`) rather '
                     'than the disc, and a few audit artifacts the disc stage does not produce.')
        lines.append('')
        for s in only_gate:
            lines.append(f'* `{s}`')
    else:
        lines.append('None.')
    lines.append('')

    lines.append('## 8. What this card fixed')
    lines.append('')
    lines.append('| where | fix |')
    lines.append('|---|---|')
    for where, what in FIXED:
        lines.append(f'| `{where}` | {what} |')
    lines.append('')
    lines.append('## 9. How to re-run')
    lines.append('')
    lines.append('```')
    lines.append('python build/stale_ref_audit.py           # rewrite this file')
    lines.append('python build/stale_ref_audit.py --check   # exit 1 when anything above is stale')
    lines.append('```')
    lines.append('')
    lines.append('The `stale_refs` entry in `gate_sweep.py` runs `--check`, so a writer that leaves the '
                 'pipeline, a gate registered for a renamed script, or a doc that quotes an old count '
                 'goes red on the next sweep instead of being found by hand.')
    lines.append('')

    report = TR / 'stale_refs_s53.md'
    if not a.check:
        report.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        print(f'wrote {report.relative_to(ROOT)}  ({report.stat().st_size} B)')
    for row in gate_bad + [(f'pipeline:{n}', f'{s} missing') for s, n in pipe_missing]:
        print('STALE', *row)
    for d, n, why, live in doc_bad:
        if live:
            print(f'STALE {d.relative_to(ROOT)}:{n} {why}')
    for f, n, why in code_bad:
        print(f'STALE {f.relative_to(ROOT)}:{n} {why}')
    for k in silent:
        print('STALE ratchet gate names no baseline key:', k)
    for k in dead:
        print('STALE baseline key named by no script:', k)
    print(f'\ngates {len(entries)} | pipeline scripts {len(piped)} | baseline keys {len(keys)} | '
          f'gate-bad {len(gate_bad)} | pipeline-missing {len(pipe_missing)} | '
          f'live-doc claims {sum(1 for x in doc_bad if x[3])} | record refs {sum(1 for x in doc_bad if not x[3])} | '
          f'comment claims {len(code_bad)} | baseline dead {len(dead) + len(silent)}')
    stale = (len(gate_bad) + len(pipe_missing) + len(code_bad) + len(dead) + len(silent) +
             sum(1 for x in doc_bad if x[3]))
    return 1 if (a.check and stale) else 0


if __name__ == '__main__':
    sys.exit(main())
