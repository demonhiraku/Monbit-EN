"""Generate build/FILEMAP.md — a readable, always-current map of the repository.

WHY: 1,224 tracked files, 634 of them TSVs. The existing `build/README.md` is a 428-line
session-ordered narrative, so the question "where does the answer to X live?" needs names you
cannot guess. This map is generated FROM GIT (`git ls-files`), so it can never list a file that
does not exist or miss one that does, and each entry carries the file's OWN one-line description
(module docstring / first H1 / first shell comment) rather than an author's memory of it.

  python build/filemap.py            # rewrite build/FILEMAP.md
  python build/filemap.py --check    # current? + is every tool named? (selftest runs this)
  python build/filemap.py --print    # show it, write nothing

READ-ONLY apart from the one output file. No tool, ledger or image is touched.
"""
import argparse
import collections
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'build/FILEMAP.md'
GIT = None


def git(*args):
    global GIT
    if GIT is None:
        for cand in ('git', r'~/AppData/Local/hermes/git/cmd/git.exe'):
            try:
                subprocess.run([cand, '--version'], cwd=ROOT, capture_output=True, check=True)
                GIT = cand
                break
            except Exception:
                continue
        if GIT is None:
            sys.exit('git not found')
    r = subprocess.run([GIT, *args], cwd=ROOT, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f'git {" ".join(args)} failed: {r.stderr.strip()[:200]}')
    return r.stdout


def describe(path):
    """The file's own first line of self-description. Never invented."""
    p = ROOT / path
    try:
        text = p.read_text(encoding='utf-8', errors='replace')
    except Exception:
        return ''
    suf = p.suffix
    if suf == '.py':
        m = re.search(r'^\s*(?:"""|\'\'\')(.*?)(?:"""|\'\'\')', text, re.S | re.M)
        if m:
            for line in m.group(1).strip().splitlines():
                line = line.strip()
                if line:
                    return line[:150]
        for line in text.splitlines():
            if line.startswith('#'):
                return line.lstrip('# ').strip()[:150]
        return ''
    if suf == '.md':
        for line in text.splitlines():
            if line.startswith('# '):
                return line[2:].strip()[:150]
        for line in text.splitlines():
            if line.strip():
                return line.strip()[:150]
        return ''
    if suf == '.sh':
        lines = text.splitlines()
        for line in lines[1:]:
            if line.startswith('# ') and not line.startswith('#!'):
                return line[2:].strip()[:150]
        return lines[0][:150] if lines else ''
    return ''


# role of a build/ tool. Name first (the project's own naming conventions), then the file's own
# first line - a tool called `box_budget.py` never says "gate" in its name but its docstring opens
# "GATE-1", and that is the fact that matters when you are looking for the gates.
def role_of(name, doc=''):
    n, d = name.lower(), (doc or '').lower()
    if n.startswith('_'): return 'scratch/probe (leading underscore)'
    if n.endswith('.sh') or n.endswith('.asm'): return 'BUILD CHAIN'
    if 'gate' in n or d.startswith('gate') or ' gate' in d[:40]: return 'GATE'
    if re.search(r'patch|_fix|_apply|expand|reinsert|assemble|install', n) or 'write' in d[:40]:
        return 'WRITER'
    if re.search(r'scan|census|enumerat|classify|audit|inventory|measure|profil|ledger|coverage',
                 n) or re.search(r'^\W*(scan|audit|measure|count|find|is any)', d):
        return 'SCANNER'
    if re.search(r'render|shot|screenshot|ggs_|state_|slab|vram|burn|bat_|box_rows|probe', n):
        return 'EMULATOR / RENDER'
    if re.search(r'fit|dte_|decode|encode|compress|font|corpus|batch|accept|ask_', n):
        return 'ENCODER'
    if re.search(r'pin_|verify_|selftest|chain_|needs_|todo|guard|filemap', n):
        return 'RELEASE / PIN'
    if re.search(r'notes|doc|brief', n): return 'DOC TOOLING'
    if n.endswith(('.tsv', '.bin', '.txt', '.json', '.sha256', '.bps', '.pce', '.reason', '.cue')):
        return 'DATA / LEDGER'
    return 'OTHER'


# ------------------------------------------------------------------------------------ prior art
# build/vendor/ is gitignored, so `git ls-files` cannot see it - but it is exactly where a session
# should look FIRST for a tool that already exists (the BPS encoder had three copies vendored while
# a session was writing one). Descriptions are the verdicts recorded in
# `build/prior_art_notes.md`; re-check there before touching a clone.
PRIOR_ART = {
    'Alshark-PCECD-En': 'Python PCE Super CD toolchain; `tools/reinsert.py` writes in COOKED 2048-B '
                        'sector space, `cdecc.py` is a pure-Python EDC/ECC fixer, `huc6280dis.py` + JSON ops',
    'Atlas': 'script insertion with pointer relocation - EVALUATED, NOT A FIT (Monbit uses custom card-bank $6A-$7F relocation via build/reloc_text.py)',
    'benkei-gaiden-pce-en': 'stdlib PCE extract/fit/.tbl tooling + tests; `tools/fit.py` is the per-ENTRY '
                            'budget model (different shape from our per-body fitter)',
    'bssmpcetools': 'Sailor Moon PCE-CD toolchain, assets-heavy (same blackt family)',
    'dis6280': 'small HuC6280 disassembler (a second opinion for our decoder)',
    'emdrtools': 'Emerald Dragon FULL-SOURCE rebuild: discaster/libpce/blackt - the rebuild pipeline reference',
    'Etripator': 'PCE disassembler with `--cd` mode + JSON section config; the reference CD-track disassembly',
    'ezrominject-main': 'SJIS injector + the BIOS font->Latin hack (`patch_kanji2latin_letters_only.py`, '
                        'offsets 0x138A2 / 0x31FDA) - measured as NOT what Monbit\'s intro uses',
    'hexstring': 'trigraph/pair-selection study - the variable-length lever if 96 DTE codes stop being enough',
    'huc6280disasm': 'small HuC6280 disassembler (cross-check)',
    'mcp-crawl4ai-rag': 'crawl4ai RAG MCP server - doc retrieval, not PCE',
    'pceconv': 'shell script that rips/converts PCE (Super)CD data',
    'PCE-Disasm': 'PCE disassembler (cross-check)',
    'pidoltools': 'Private Eye Dol toolchain (same author/family as tenmatools)',
    'redumper': 'low-level CD dumper - validate the built cue/bin from an independent rip',
    'romtranslate-studio': 'Rust extractor/inserter with PCE-CD support + EDC/ECC (its tools are GBA/NDS TELA)',
    'snatcher': 'Snatcher PCE disassembly/reassembly',
    'snatcher-pce-english': 'AI-assisted translation toolchain: `translation/dte.py`, `asm6280.py`, '
                            '`cpu6280.py`, `font.py` - a second DTE/asm implementation',
    'snatcher-reassembly': 'byte-identical reassembly: `lint_pceas.py` (pceas byte-traps), `dump_to_pceas.py` '
                           '(independent disassembler), `REASSEMBLY.md` IPL map, hardware constants',
    'snatcher-translated': 'THE closest analogue (same hardware, same box model); `pce/tools/pcedict.py` is a '
                           'per-module CELL dictionary, `pce_words.py` shows a relocatable design',
    'SYSCARD_Translatefont': 'stock BIOS glyph sets (`font8x12.bin`, `font8x16.bin`) - compare before/after a font patch',
    'tengai-makyou-2-pce-cd-main': 'Ziria VWF + `tools/map_sectors.py` (derive a block head from sector structure), '
                                   '`extract_iso.py`/`hudson_vm.py`',
    'tenmatools': 'Tengai Makyou Ziria full rebuild toolchain (ODS/CSV script -> ISO)',
    'translate-retro-game': 'the playbook: `boxes.py` box gate, `jp_left.py` leftover-JP scan, `qa_gate.py` '
                            'screenshot manifest, `bps.py`, record/replay input tapes',
    'TurboRip': 'disc ripper (ISO/WAV/CUE)',
    'xak-i-ii-pce-english-main': 'Xak I&II EN patch; `DEVELOPMENT.md` = the subtitle failure modes to design against',
    'yunatools': 'Yuna PCE-CD toolchain (blackt/discaster/libpce family)',
}

VENDORED = {
    'edcre': 'Mode-1 EDC/ECC fixer - THE one the build runs (`edcre -k -s 230`)',
    'stocksys': 'the System Card 3.0 image the QA harness boots (`--sysdir build/vendor/stocksys`)',
    'sysdir': 'the same card under the harness\'s default directory name',
    'carddir': 'the card directory the core reads by default',
    'carddir_dte': 'the DTE card build (dte_patch output under the core\'s expected name)',
    'carddir_dte_ext': 'the EXT build\'s card - the harness needs `--sysdir build/vendor/carddir_dte_ext`, '
                       'which must equal `build/card_dte_ext.pce`',
    'carddir_dte_rec': 'the REC build\'s card - the one the shipped disc installs',
    'dtedir': 'a `syscard3.pce` copy under another directory name (harness variants)',
    'dshadoff': 'the BIOS font->Latin hack lineage (`xlateFont.asm`, `font8x12.bin`)',
    'spleen': 'the 8x16 spleen font our VWF glyphs are built from (`.bdf`/`.psfu`)',
    'manuals': 'official Hu7 manuals (BIOS, PSG driver, software) - schema truth, but OCR\'d',
    'pcedev': 'OCR of the same manuals (`bios_ocr.txt`) - faster to grep than the PDF',
    'oss-pce-cd-bios': 'a real BIOS reimplementation on the same core - where the `tam`+IRQ finding was measured',
    'mt': 'NLLB/CTranslate model weights (~GB, gitignored) for the local translation lane',
    'curl': 'a vendored curl binary',
}


def tsv_family(name):
    """Group the 600+ TSVs by their leading token so the list is scannable."""
    base = pathlib.Path(name).stem.lower()
    for sep in ('_', '-'):
        if sep in base:
            return base.split(sep)[0]
    return re.sub(r'\d+$', '', base)


def rows(path):
    p = ROOT / path
    try:
        with p.open('rb') as f:
            return sum(1 for _ in f) - 1
    except Exception:
        return -1


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--print', dest='show', action='store_true', help='print, do not write')
    ap.add_argument('--check', action='store_true',
                    help='is the committed FILEMAP.md current? (exit 1 if stale, or if any tool is '
                         'unnamed in it) - wired into build/selftest_build_tools.py')
    ap.add_argument('--out', default='build/FILEMAP.md')
    a = ap.parse_args()

    files = [f for f in git('ls-files').splitlines() if f.strip()]
    root = [f for f in files if '/' not in f]
    agents = [f for f in files if f.startswith('.agents/')]
    docs = [f for f in files if f.startswith('docs/')]
    tools = [f for f in files if f.startswith('tools/')]
    b = [f for f in files if f.startswith('build/')]

    flat = sorted(f for f in b if f.count('/') == 1)
    subs = collections.defaultdict(list)
    for f in b:
        parts = f.split('/')
        if len(parts) > 2:
            subs[parts[1]].append(f)

    L = []
    w = L.append
    w('# FILEMAP — where everything is')
    w('')
    w('Generated from `git ls-files` by `python build/filemap.py`; every line under a file name is')
    w('that file\'s own first description, not a summary. Regenerate after adding files.')
    w('')
    w(f'`{len(files)}` tracked files: `{len(root)}` at the root, `{len(agents)}` in `.agents/`, '
      f'`{len(docs)}` in `docs/`, `{len(tools)}` in `tools/`, `{len(b)}` in `build/` '
      f'(`{len(flat)}` flat, `{len(subs)}` subdirectories).')
    w('')
    w('## Start here')
    w('')
    w('| question | open |')
    w('|---|---|')
    w('| what are the rules / what must I never do | `BOOT.md` -> `AGENTS.md` -> `build/notes/rules.md` |')
    w('| what is true about the engine (measured) | `build/notes/engine.md` section `HARDENED` |')
    w('| what state is the work in | `NEXT.md` (live block) + `TASKS.md` + newest `build/tr/handoff_s*.md` |')
    w('| which tool/command does this job | `python build/tools.py` (`build/TOOLS.md`) |')
    w('| where is the canonical rewritten script & style guide | `build/tr/rewrite/final_en.tsv`, `style_guide.md`, `canon_names.tsv`, `build/tr/rewrite_plan.md` |')
    w('| how do I run the build | `build/notes/ops.md` + `build/disc_only_assemble.sh` |')
    w('| is the shipped disc correct | `python build/verify_outputs.py` (39 checks) |')
    w('| do all gates pass | `python build/gate_sweep.py --quick` |')
    w('| is the toolchain sane | `python build/selftest_build_tools.py` |')
    w('| where does our code and data live (card bank `$68`, name-entry pages, hooks) | `build/notes/bank_layouts.md` |')
    w('| how do I test something in the emulator (automated, no fumbling) | `python build/gg_harness.py run build/gg_scenarios/<x>.json` — skill `geargrafx-harness`; ops in `build/gg_scenarios/README.md` |')
    n_states = None
    try:                       # live count: a stale number in this row is worse than none
        import state_map
        n_states = len(state_map.scan(ROOT))
    except Exception:
        pass
    w('| which savestates exist, and which disc each one loads on | `build/STATE_MAP.md` — '
      + (f'**{n_states}** states scanned from' if n_states else 'every state in')
      + ' the git-ignored `build/states*/` dirs, grouped by `content_crc`; states are not tracked, so '
        'this map cannot list them. Refresh with `python build/state_map.py --write` |')
    w('')
    # ---- the ledgers people actually read, with LIVE row counts (a stale count is worse than none)
    w('## The evidence you actually open')
    w('')
    w('| file | rows | what it decides |')
    w('|---|---|---|')
    key = [
        ('build/tr/corpus.tsv', 'the release corpus (derived - never edit; fix the draft)'),
        ('build/tr/en_all_rec.tsv', 'the merged work set the fitter reads'),
        ('build/tr/dte_out_rec.tsv', 'the fitted/encoded bodies that get written'),
        ('build/tr/markerless_enum.tsv', 'per-occurrence marker-less ledger (regenerated each build)'),
        ('build/tr/markerless_pending.tsv', 'marker-less bodies deliberately not written, with reasons'),
        ('build/tr/markerless_heads.tsv', 'the MEASURED text heads (14 and 6) and their state evidence'),
        ('build/tr/ui_strings.tsv', 'UI/table entries + `region` kind (text/fragment/ascii/devtool)'),
        ('build/tr/ui_work.tsv', 'the UI work list - 0 rows means no UI label is untranslated'),
        ('build/tr/glued_tag_blocked.tsv', 'the +1 B word-loss queue (ratcheted, needs wording)'),
        ('build/tr/jp_census.tsv', 'still-Japanese count by class (the ratchet the build reads)'),
        ('build/untranslated_report.tsv', 'what the gates report as left, per class'),
        ('build/tr/region_class.tsv', 'text/code/data verdict per unowned region'),
        ('build/tr/outside_prose_baseline.tsv', 'prose outside every class (22 triaged)'),
        ('build/gate_baselines.json', 'every ratchet value, with the reason for each'),
        ('build/PINS.tsv', 'pinned artifact hashes (the release contract)'),
        ('build/CHAIN.json', 'layer hashes: disc -> body -> code -> card'),
    ]
    for rel, what in key:
        if (ROOT / rel).exists():
            n = rows(rel)
            w(f'| `{rel}` | {n:,} | {what} |')
    w('')
    w('## Root')
    for f in sorted(root):
        d = describe(f)
        w(f'- `{f}`' + (f' — {d}' if d else ''))
    w('')
    if agents:
        w(f'## .agents/ (repo-local portable skills, {len(agents)} files; indexed in `build/SKILLS.md`)')
        for f in sorted(agents):
            if f.endswith('SKILL.md'):
                d = describe(f)
                w(f'- `{f}`' + (f' — {d}' if d else ''))
        w('')
    w('## tools/ (standalone, not part of the build)')
    for f in sorted(tools):
        d = describe(f)
        w(f'- `{f}`' + (f' — {d}' if d else ''))
    w('')
    w('## docs/ (proposal + audit; the ACTIVE one is v3)')
    for f in sorted(docs):
        d = describe(f)
        w(f'- `{f}`' + (f' — {d}' if d else ''))
    w('')

    # ---- prior art: git-ignored, so it must come from the filesystem
    ref = ROOT / 'build/vendor/_ref'
    if ref.is_dir():
        clones = sorted((p.name for p in ref.iterdir() if p.is_dir()), key=str.lower)
        w(f'## Prior art — cloned references ({len(clones)}, in `build/vendor/_ref/`, git-ignored)')
        w('')
        w('Read `build/prior_art_notes.md` before touching one; never import from here in shipped code.')
        w('Ask this list BEFORE writing a tool - the BPS encoder already had three copies when one was written.')
        w('')
        for name in clones:
            note = PRIOR_ART.get(name, '')
            if not note:
                rd = next((f for f in ('README.md', 'README', 'readme.md') if (ref / name / f).exists()), None)
                note = describe(f'build/vendor/_ref/{name}/{rd}') if rd else 'no description on file'
            w(f'- `{name}/` — {note}')
        w('')
    vd = ROOT / 'build/vendor'
    if vd.is_dir():
        dirs = sorted((p.name for p in vd.iterdir() if p.is_dir() and p.name != '_ref'), key=str.lower)
        w(f'### vendored assets and directories ({len(dirs)}, in `build/vendor/`, git-ignored)')
        for name in dirs:
            note = VENDORED.get(name, '')
            w(f'- `{name}/`' + (f' — {note}' if note else ''))
        w('')

    # ---- build/ flat, grouped by role
    w(f'## build/ — flat ({len(flat)} files)')
    w('')
    by_role = collections.defaultdict(list)
    for f in flat:
        by_role[role_of(pathlib.Path(f).name, describe(f))].append(f)
    order = ['BUILD CHAIN', 'GATE', 'WRITER', 'SCANNER', 'ENCODER', 'EMULATOR / RENDER',
             'RELEASE / PIN', 'DOC TOOLING', 'DATA / LEDGER', 'OTHER',
             'scratch/probe (leading underscore)']
    for r in order:
        fs = by_role.get(r)
        if not fs:
            continue
        w(f'### {r} ({len(fs)})')
        for f in fs:
            d = describe(f)
            w(f'- `{pathlib.Path(f).name}`' + (f' — {d}' if d else ''))
        w('')

    # ---- build/ subdirectories
    w(f'## build/ subdirectories ({len(subs)})')
    w('')
    for name in sorted(subs, key=lambda s: -len(subs[s])):
        fs = sorted(subs[name])
        w(f'### build/{name}/ ({len(fs)})')
        if name in ('tr', 'archive', 'batches', 'batches_ext', 'batches_rec', 'batches_local'):
            # bulk evidence: group by family, do not dump 600 filenames
            fam = collections.defaultdict(list)
            for f in fs:
                fam[tsv_family(pathlib.Path(f).name) if f.endswith('.tsv') else '(other)'].append(f)
            for k in sorted(fam, key=lambda x: -len(fam[x])):
                group = fam[k]
                if k == '(other)':
                    for f in group:
                        d = describe(f)
                        w(f'- `{f.split("/", 2)[-1]}`' + (f' — {d}' if d else ''))
                else:
                    w(f'- `{k}*` — {len(group)} file(s)')
        else:
            for f in fs:
                d = describe(f)
                w(f'- `{f.split("/", 2)[-1]}`' + (f' — {d}' if d else ''))
        w('')

    text = '\n'.join(L).rstrip() + '\n'

    if a.show:
        print(text)
        return 0

    if a.check:
        # EVERY TOOL MUST BE NAMED. The map is generated, so a tool that exists and is not in it means
        # the map is stale - and a stale map sends the next session to the wrong file, which is worse
        # than no map. `.py`/`.sh` are the tools; bulk TSV families are grouped on purpose and are not
        # required to be named individually.
        tools = [f for f in files if (f.startswith('build/') or f.startswith('tools/'))
                 and f.endswith(('.py', '.sh'))]
        missing = [f for f in tools if pathlib.Path(f).name not in text]
        unmat = [f for f in tools if not describe(f)]
        ok = True
        print(f'tracked files {len(files)}  tools {len(tools)}  named in map {len(tools) - len(missing)}')
        if missing:
            ok = False
            print(f'FAIL {len(missing)} tool(s) are NOT named in the map:')
            for f in missing[:15]:
                print(f'   {f}')
        if unmat:
            # informational: a tool with no docstring gets no description in the map
            print(f'info {len(unmat)} tool(s) have no docstring (listed by name only): '
                  + ', '.join(pathlib.Path(f).name for f in unmat[:8]))
        disk = ROOT / a.out
        cur = disk.read_text(encoding='utf-8') if disk.exists() else ''
        if cur != text:
            ok = False
            old, new = cur.splitlines(), text.splitlines()
            diff = [i for i in range(min(len(old), len(new))) if old[i] != new[i]]
            first = diff[0] if diff else min(len(old), len(new))
            print(f'FAIL {a.out} is STALE ({len(old)} lines on disk, {len(new)} generated; '
                  f'first difference at line {first + 1}):')
            for i in (diff[:4] or [first]):
                if i < len(new):
                    print(f'   - {new[i][:110]}')
            print(f'   regenerate with: python build/filemap.py')
        else:
            print(f'PASS {a.out} is current ({len(text.splitlines())} lines)')
        return 0 if ok else 1
    (ROOT / a.out).write_text(text, encoding='utf-8', newline='\n')
    print(f'-> {a.out}  ({len(L)} lines, {len(files)} tracked files)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
