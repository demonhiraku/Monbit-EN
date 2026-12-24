#!/usr/bin/env python3
"""Generate `build/SKILLS.md`: the git-tracked map of the Hermes skills this project depends on.

WHY
    The skills live outside the repo (`%LOCALAPPDATA%/hermes/skills/...`), so nothing in git recorded that
    they exist, what they cover, or which reference file answers which question. Two failure modes followed:
    an agent re-derives a solved problem because it never learned the skill was there, and a doc points at a
    skill section that has been moved into `references/` (silently dangling). This map fixes both: it is
    committed, and `--check` fails when it disagrees with the skills on disk.

WHAT IT READS
    Each project skill's YAML frontmatter (name, version, description) and the `## Reference index` table in
    its SKILL.md — rows shaped `| `references/<file>.md` | read this when ... |`. A reference on disk that no
    index row mentions is reported as DANGLING (that is the check that matters), and so is an index row whose
    file is missing.

USAGE
    python build/skills.py --write      # regenerate build/SKILLS.md
    python build/skills.py --check      # gate: map is current AND every listed reference exists
    python build/skills.py --selftest

CANNOT SEE
    Skills whose index does not use the `| references/... |` shape (their refs are listed without a purpose,
    which is honest), and whether a skill's *prose* is still true — only that it exists and is mapped.
"""
import argparse
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'build/SKILLS.md'

# name -> path relative to the skills root. These are the ones this project actually uses.
PROJECT_SKILLS = [
    ('pce-cd-text-engine', 'software-development/pce-cd-text-engine'),
    ('geargrafx-debugging', 'geargrafx-debugging'),
    ('geargrafx-romhacking', 'geargrafx-romhacking'),
    ('geargrafx-harness', 'geargrafx-harness'),
]
# Loaded per-task rather than per-project; mapped by name only so the list is complete.
STANDING_SKILLS = ['hermes-agent', 'verify-subagent-claims', 'systematic-debugging']


def skills_root():
    env = os.environ.get('HERMES_SKILLS_DIR')
    if env:
        return pathlib.Path(env)
    repo_local = ROOT / '.agents/skills'
    if repo_local.is_dir():
        return repo_local
    return pathlib.Path(os.environ.get('LOCALAPPDATA', pathlib.Path.home() / 'AppData/Local')) / 'hermes/skills'


def frontmatter(text):
    m = re.match(r'^---\n(.*?)\n---\n', text, re.S)
    if not m:
        return {}
    out = {}
    for line in m.group(1).splitlines():
        mm = re.match(r'^(\w+):\s*(.*)$', line)
        if mm and mm.group(2) and not mm.group(2).startswith(('>-', '|')):
            out[mm.group(1)] = mm.group(2).strip().strip('"').strip("'")
    if not out.get('description'):
        d = re.search(r'^description:\s*>-\s*\n((?:\s{2,}.*\n)+)', m.group(1), re.M)
        if d:
            out['description'] = ' '.join(x.strip() for x in d.group(1).splitlines())
    return out


def index_rows(text):
    """[(ref_path, purpose)] from the `## Reference index` table."""
    rows = []
    for line in text.splitlines():
        m = re.match(r'^\|\s*`(references/[^`]+)`\s*\|\s*(.*?)\s*\|\s*$', line)
        if m:
            rows.append((m.group(1), m.group(2)))
    return rows


def survey(root=None):
    root = root or skills_root()
    out = []
    for name, rel in PROJECT_SKILLS:
        # Support both flat repo-local `.agents/skills/<name>/` and nested Hermes `<rel>/` layouts.
        d = root / name if (root / name / 'SKILL.md').exists() else root / rel
        sk = d / 'SKILL.md'
        if not sk.exists():
            out.append({'name': name, 'path': rel, 'missing': True})
            continue
        text = sk.read_text(encoding='utf-8')
        fm = frontmatter(text)
        rows = index_rows(text)
        on_disk = sorted(p.name for p in (d / 'references').glob('*.md')) if (d / 'references').is_dir() else []
        listed = [r[0].split('/', 1)[1] for r in rows]
        out.append({
            'name': name, 'path': rel, 'missing': False,
            'version': (fm.get('version') or '—'),
            'description': (fm.get('description') or '').replace('|', '/'),
            'lines': text.count('\n') + 1,
            'rows': rows,
            'dangling': sorted(set(on_disk) - set(listed)),      # on disk, not in the index
            'broken': sorted(set(listed) - set(on_disk)),        # in the index, not on disk
        })
    return out


def render(data, root=None):
    root = root or skills_root()
    try:
        src_label = root.resolve().relative_to(ROOT.resolve()).as_posix()
        loc_note = 'Repo-local skills mirrored in this workspace (portable across Claude, Antigravity, and Hermes).'
    except ValueError:
        src_label = str(root)
        loc_note = 'The skills live outside the repo; this file is the **git-tracked pointer** to them.'
    L = ['# Skills this project depends on (generated — do not hand-edit)', '',
         loc_note,
         f'Source: `{src_label}`. Regenerate with `python build/skills.py --write`; gate `skills_map` keeps it current.',
         '', '## Load order for this project', '',
         "1. `skill_view('pce-cd-text-engine')` — the text engine (body = always-on rules + reference index).",
         '   Topic depth is NOT in the body: load it as `skill_view(name, \'references/<topic>.md\')`.',
         "2. `skill_view('geargrafx-debugging')` — breakpoints, trace filters, memory areas (emulator side).",
         "3. `skill_view('geargrafx-romhacking')` — disc/sector conventions, EDC/ECC, slot arithmetic.",
         '', 'Loaded per task, not per project: ' + ', '.join(f'`{s}`' for s in STANDING_SKILLS) + '.',
         '', '## Project skills', '',
         '| skill | version | lines | what it is for |',
         '|---|---|---|---|']
    for s in data:
        if s['missing']:
            L.append(f"| `{s['name']}` | — | — | **MISSING** at `{s['path']}` — the map is stale |")
        else:
            desc = s['description']
            if len(desc) > 120:
                desc = desc[:117].rsplit(' ', 1)[0] + '…'
            L.append(f"| `{s['name']}` | {s['version']} | {s['lines']} | {desc} |")
    for s in data:
        if s['missing']:
            continue
        L += ['', f"## `{s['name']}` — reference files", '',
              '| reference | read this when... |', '|---|---|']
        if not s['rows']:
            L.append('| — | no `## Reference index` table found; files listed on disk only |')
            for f in s['dangling']:
                L.append(f'| `references/{f}` | (no purpose row in the index) |')
        else:
            for ref, why in s['rows']:
                L.append(f'| `{ref}` | {why} |')
        if s['dangling']:
            L += ['', '**On disk but missing from the index (add an index row so it is discoverable):**',
                  '', ', '.join(f'`references/{f}`' for f in s['dangling'])]
        if s['broken']:
            L += ['', '**In the index but missing on disk (broken pointer — fix before shipping):**',
                  '', ', '.join(f'`references/{f}`' for f in s['broken'])]
    L.append('')
    return '\n'.join(L)


def selftest():
    import tempfile
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = pathlib.Path(td)
        (root / 'a' / 'references').mkdir(parents=True)
        (root / 'a' / 'SKILL.md').write_text(
            '---\nname: a\nversion: 9.9.9\ndescription: "demo skill"\n---\n\n'
            '## Reference index\n\n| file | read this when... |\n|---|---|\n'
            '| `references/x.md` | you need x |\n', encoding='utf-8')
        (root / 'a' / 'references' / 'x.md').write_text('# x\n', encoding='utf-8')
        (root / 'a' / 'references' / 'orphan.md').write_text('# orphan\n', encoding='utf-8')
        global PROJECT_SKILLS
        saved, PROJECT_SKILLS = PROJECT_SKILLS, [('a', 'a')]
        d = survey(root)[0]
        md = render(survey(root), root)
        PROJECT_SKILLS = saved
        checks = [
            ('reads the frontmatter version', d['version'] == '9.9.9'),
            ('reads the description', 'demo skill' in d['description']),
            ('parses an index row', d['rows'] and d['rows'][0][0] == 'references/x.md'),
            ('flags a reference with no index row', d['dangling'] == ['orphan.md']),
            ('renders the purpose text', 'you need x' in md),
            ('renders the dangling warning', 'orphan.md' in md),
        ]
        for name, good in checks:
            print(f'  {name:36s} {"PASS" if good else "FAIL"}')
            ok &= good
    print('SELFTEST', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--skills-dir', default=None)
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    root = pathlib.Path(a.skills_dir) if a.skills_dir else skills_root()
    data = survey(root)
    text = render(data, root)
    if a.check:
        bad = 0
        missing = [s['name'] for s in data if s['missing']]
        broken = [(s['name'], f) for s in data if not s['missing'] for f in s['broken']]
        dangling = [(s['name'], f) for s in data if not s['missing'] for f in s['dangling']]
        for name in missing:
            print(f'FAIL skill `{name}` is not installed at the expected path ({root})')
        for name, f in broken:
            print(f'FAIL `{name}` index points at references/{f}, which does not exist')
        for name, f in dangling:
            print(f'FAIL `{name}` has references/{f} on disk with no index row (undiscoverable)')
        bad += len(missing) + len(broken) + len(dangling)
        cur = OUT.read_text(encoding='utf-8') if OUT.exists() else ''
        if cur != text:
            print('FAIL build/SKILLS.md is stale — run python build/skills.py --write')
            bad += 1
        if bad:
            return 1
        n = sum(len(s.get('rows', [])) for s in data)
        print(f'PASS skills_map: {len(data)} project skill(s), {n} indexed reference(s), '
              f'none dangling, map current')
        return 0
    if a.write:
        OUT.write_text(text, encoding='utf-8')
        print(f'wrote {OUT} ({len(text.splitlines())} lines)')
        return 0
    print(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
