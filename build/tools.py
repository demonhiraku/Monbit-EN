#!/usr/bin/env python3
"""Which tool does this job, and what is the exact command? Prints the project's tool index.

WHY (agent-log audit, `build/tr/agent_rules_proposal_s52.md`)
    Over 2026-12-06..09 the agent made 2,141 raw emulator calls (about 60 rejected for wrong arguments)
    while `gg_harness.py` validates every one; it re-derived trace attribution, frame rendering and state
    lookups that already had tools; and long sessions lost the tool list to context compression. One short,
    generated index that is the FIRST call of any technical step (AGENTS.md rule R-1) fixes the lookup;
    `--check` keeps it honest (every listed script must exist, and `build/TOOLS.md` must be current).

USAGE
    python build/tools.py                # the index (<= 40 lines) - read this before any emulator/render/trace/build step
    python build/tools.py --write        # regenerate build/TOOLS.md
    python build/tools.py --check        # gate `tools_map`: TOOLS.md current AND every listed script exists
    python build/tools.py --selftest

ADDING A TOOL
    Add one row to TOOLS below (job, command, script path, note), run --write, commit TOOLS.md with it.
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'build/TOOLS.md'

# (group, job, command, script that must exist, note)
TOOLS = [
    ('emulator', 'any Geargrafx step (boot, load, frames, input, read, break, trace, render)',
     'python build/gg_harness.py run build/gg_scenarios/<x>.json', 'build/gg_harness.py',
     'validates args against the live schema; scenarios in build/gg_scenarios/ (README there)'),
    ('emulator', 'one emulator call, validated',
     "python build/gg_harness.py call <tool> '<json args>'", 'build/gg_harness.py',
     'use instead of raw mcp__geargrafx__* calls'),
    ('emulator', 'exact parameters of one MCP tool', 'python build/gg_harness.py schema <tool>',
     'build/gg_harness.py', 'VRAM offset is WORDS, size is BYTES'),
    ('emulator', 'which states load on the current disc', 'python build/gg_harness.py fixtures',
     'build/gg_harness.py', 'a state carries its own CD-RAM + card RAM (= the code of the build that saved it)'),
    ('states', 'which disc a state belongs to', 'python build/state_map.py --print',
     'build/state_map.py', 'never pick a state by filename; build/STATE_MAP.md'),
    ('states', 'crc / cycles / MPR of a state, offline', 'python build/gg_harness.py state-info S.ggs',
     'build/gg_harness.py', ''),
    ('render', 'exact frame from a state (core render, nearest scaling)',
     'python build/ggs_frame.py S.ggs out.png --scale 3', 'build/ggs_frame.py',
     '--embedded-only for GUI states (751,287 B); visual claims cite this file (rule R-5)'),
    ('render', 'approximate BG/sprite render without the core', 'python build/ggs_render.py S.ggs out.png',
     'build/ggs_render.py', 'labelled APPROXIMATE'),
    ('trace', 'who wrote which VRAM words, in order, and the last writer before the fade',
     'python build/tr/vdc_write_attr.py T.txt --range 0108-0117 --until vce-nonblack --state S.ggs',
     'build/tr/vdc_write_attr.py', 'trace needs cpu.instructions + vdc.registers + system.mpr'),
    ('screen', 'is the name-entry banner English in every lit frame of the fade',
     'python build/tr/fade_paint_check.py <dir of states>', 'build/tr/fade_paint_check.py',
     'states from gg_scenarios/probe_fade_dense.json'),
    ('screen', 'which screens still show stock kana from the 8x8 font',
     'python build/tr/kana_tile_census.py <states>', 'build/tr/kana_tile_census.py', '--gate exits 1'),
    ('screen', 'title / name banner checks', 'python build/title_gate.py REF.png RUN.png ; '
     'python build/banner_gate.py --state S --expect en', 'build/title_gate.py', ''),
    ('code', 'disassemble a CPU range from a bank image', 'python build/huc6280_disasm.py --bin B --base 0xA000 '
     '--start X --end Y', 'build/huc6280_disasm.py', ''),
    ('code', 'disassemble script-VM records', 'python build/vm_isa.py --disasm --bank 0x85 --start X --end Y',
     'build/vm_isa.py', ''),
    ('gates', 'all gates (quick) / artifact checks', 'python build/gate_sweep.py --quick ; '
     'python build/verify_outputs.py', 'build/gate_sweep.py', 'numbers come from here, not from docs (R-8)'),
    ('gates', 'build toolchain self-test (full required before shipping)',
     'python build/selftest_build_tools.py', 'build/selftest_build_tools.py',
     '--quick skips slow checks and prints NOT A FULL PASS'),
    ('gates', 'check gates, pipeline scripts, baselines, and live docs for drift',
     'python build/stale_ref_audit.py --check', 'build/stale_ref_audit.py', 'gate stale_refs'),
    ('gates', 'environment switches in the build', 'python build/env_switch_gate.py --list',
     'build/env_switch_gate.py', ''),
    ('build', 'rebuild the disc (frozen: needs ALLOW_BUILD=1 + build/ALLOW_BUILD.reason)',
     'ALLOW_BUILD=1 bash build/disc_only_assemble.sh', 'build/disc_only_assemble.sh',
     'every shipped byte comes from a patcher in this script (R-3)'),
    ('docs', 'list, load, or budget-check topic notes',
     'python build/notes.py list ; python build/notes.py show <topic> ; python build/notes.py check',
     'build/notes.py', 'load only the topic your card touches; budgets enforced in selftest'),
    ('docs', 'where is a tracked file (regenerate after git add)',
     'python build/filemap.py --check', 'build/filemap.py', 'build/FILEMAP.md, build/SKILLS.md'),
    ('docs', 'offline full-text / entity search across all project notes',
     'python build/notes_kg/notes_index.py query "<terms>" ; python build/kg/kg_query.py "<entity>"',
     'build/notes_kg/notes_index.py', 're-index with `index` / `kg_build.py` after doc edits'),
    ('rewrite', 'put final_en.tsv into the build (draft + reloc.tsv)', 'python build/final_en_draft.py --write',
     'build/final_en_draft.py', 'the ONLY writer of both files; then corpus_snapshot.py snapshot + corpus_guard.py make'),
    ('rewrite', 'does the built disc carry the whole script', 'python build/script_gate.py', 'build/script_gate.py',
     'reads every registered spot back from the disc'),
    ('rewrite', 'which lines had their wording cut (measure only)', 'python build/reloc_select.py --help',
     'build/reloc_select.py', 'final_en_draft.py decides what moves now; check with reloc_gate.py, reloc_test.py'),
    ('rewrite', 'meaning recheck with the local model', 'python build/recheck_local.py --dir <dir> --out <name> p01 ...',
     'build/recheck_local.py', 'the script asks the model; an agent never fills in verdicts'),
    ('rewrite', 'meaning recheck in two steps (blind translation, then compare)', 'python build/recheck_two.py translate|compare|confirm --dir <dir> --out <name> p01 ...',
     'build/recheck_two.py', 'one model server at a time; PLaMo needs llama.cpp b13494'),
    ('rewrite', 'reword lines that do not fit, with a local model', 'python build/reword_local.py --out <name> [unit_id ...]',
     'build/reword_local.py', 'measures every version with the shipped encoder; changes no text, a person picks'),
    ('rewrite', 'score a meaning-recheck pass', 'python build/recheck_score.py --dir <dir> --key <key> --out <name>',
     'build/recheck_score.py', 'brief: build/tr/recheck_for_hermes.md'),
]


def render():
    groups = []
    for g, *_ in TOOLS:
        if g not in groups:
            groups.append(g)
    lines = ['# TOOLS.md - which tool does this job (generated by `python build/tools.py --write`; gate `tools_map`)', '',
             'Read this (or run `python build/tools.py`) before any emulator, render, trace or build step. '
             'Raw `mcp__geargrafx__*` calls only when no row fits, and say so in the report.', '']
    for g in groups:
        lines += [f'## {g}', '', '| job | command | note |', '|---|---|---|']
        for gg, job, cmd, _script, note in TOOLS:
            if gg == g:
                lines.append(f'| {job} | `{cmd}` | {note} |')
        lines.append('')
    return '\n'.join(lines)


def short():
    out = []
    for g, job, cmd, _s, _n in TOOLS:
        out.append(f'[{g:8s}] {job}\n           {cmd}')
    return '\n'.join(out)


def check(root=ROOT, out=OUT):
    problems = [f'MISSING {s}' for *_, s, _n in TOOLS if not (root / s).exists()]
    if not out.exists():
        problems.append(f'{out.name} missing - run python build/tools.py --write')
    elif out.read_text(encoding='utf-8').replace('\r\n', '\n') != render() + '\n':
        problems.append(f'{out.name} is stale - run python build/tools.py --write')
    return problems


def selftest():
    import tempfile
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = pathlib.Path(td)
        out = root / 'build/TOOLS.md'
        for *_, s, _n in TOOLS:
            (root / s).parent.mkdir(parents=True, exist_ok=True)
            (root / s).write_text('')
        p = check(root, out)
        ok &= any('missing' in x for x in p); print(('PASS' if p else 'FAIL') + ' no TOOLS.md -> fails')
        out.write_text(render() + '\n', encoding='utf-8')
        p = check(root, out)
        ok &= not p; print(('PASS' if not p else 'FAIL') + ' current TOOLS.md + all scripts -> passes')
        out.write_text(render() + '\nedited\n', encoding='utf-8')
        p = check(root, out)
        ok &= any('stale' in x for x in p); print(('PASS' if p else 'FAIL') + ' edited TOOLS.md -> stale')
        out.write_text(render() + '\n', encoding='utf-8')
        (root / TOOLS[0][3]).unlink()
        p = check(root, out)
        ok &= any('MISSING' in x for x in p); print(('PASS' if p else 'FAIL') + ' a listed script deleted -> fails')
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.write:
        OUT.write_text(render() + '\n', encoding='utf-8')
        print(f'wrote {OUT} ({len(TOOLS)} tools)')
        return 0
    if a.check:
        p = check()
        for x in p:
            print('FAIL', x)
        print(f'tools_map: {"PASS" if not p else "FAIL"} - {len(TOOLS)} tools')
        return 1 if p else 0
    print(short())
    return 0


if __name__ == '__main__':
    sys.exit(main())
