"""Project notes: list, show, and budget-check the split note files.

Why this exists (2026-12-04): `AGENTS.md` had grown to 1,727 lines organised by session, so a rule it
contained (`AGENTS.md:876`, "never patch CDRAM by addr - 0x4000") was missed twice in one session. The
file is now a <=200-line index of rules + pointers; the detail lives in `build/notes/*.md`, one topic
per file, loaded only when relevant. These budgets are enforced by `selftest_build_tools.py`
(`notes-budget`), so bloat fails the build instead of quietly making the docs unread.

  python build/notes.py list            # topics, sizes, first line
  python build/notes.py show engine     # print one topic (cheap context load)
  python build/notes.py check           # budgets (same check the selftest runs)
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
NOTES = ROOT / 'build' / 'notes'

BUDGET = {
    'BOOT.md': 40,                        # the only mandatory read; its own header says "keep under 40 lines"
    'AGENTS.md': 120,                     # index: rules + topic table
    'NEXT.md': 40,                        # live block only; history lives in notes/next_history.md
    'TASKS.md': 80,                       # live open work only; completed work lives in notes/tasks_history.md
    'build/notes/engine.md': 400,
    'build/notes/renderer.md': 200,       # split out of engine.md so BOTH stay readable in one sitting
    'build/notes/rules.md': 600,          # coverage policy + hard rules + traps
    'build/notes/ops.md': 520,            # runbook + tooling + doc map
    'build/notes/bank_layouts.md': 140,   # card bank $68/$6A+ and bank $85/$84/$81 layouts
    'build/notes/text_byte_classes.md': 140,  # byte classes & substitution markers
    'build/notes/pipeline_and_pages.md': 100, # text vs disc stages, page pause/fill
    'build/notes/opcodes.md': 120,        # what the shipped helper code uses vs what cpu_sim can run
    'build/notes/history.md': 2600,       # append-only archive; a ceiling, not a target
}

TOPICS = (
    'engine', 'renderer', 'rules', 'ops',
    'bank_layouts', 'text_byte_classes', 'pipeline_and_pages', 'opcodes',
    'history',
)


def topics():
    for t in TOPICS:
        p = NOTES / f'{t}.md'
        if p.exists():
            lines = p.read_text(encoding='utf-8').splitlines()
            first = next((ln.lstrip('#> ').strip() for ln in lines if ln.strip().startswith('#')), '')
            yield t, p, len(lines), first


def cmd_list():
    print(f'{"topic":18s} {"lines":>6s}  title')
    for t, p, n, first in topics():
        print(f'{t:18s} {n:6d}  {first[:90]}')
    print(f'\nload one with: python build/notes.py show <topic>')
    return 0


def cmd_show(topic):
    p = NOTES / f'{topic}.md'
    if not p.exists():
        print(f'no topic {topic!r}; available: {", ".join(TOPICS)}')
        return 2
    sys.stdout.write(p.read_text(encoding='utf-8'))
    return 0


def cmd_check():
    bad = []
    for rel, cap in BUDGET.items():
        p = ROOT / rel
        if not p.exists():
            bad.append(f'{rel}: missing')
            continue
        n = len(p.read_text(encoding='utf-8').splitlines())
        if n > cap:
            bad.append(f'{rel}: {n} lines (cap {cap}) — move detail into build/notes/')
    ag = ROOT / 'AGENTS.md'
    if ag.exists():
        text = ag.read_text(encoding='utf-8')
        for t in TOPICS:
            if f'build/notes/{t}.md' not in text:
                bad.append(f'AGENTS.md does not point at build/notes/{t}.md')
        if 'cpu - $4000' not in text and 'addr - 0x4000' not in text:
            bad.append('AGENTS.md lost the CPU->memory warning — that rule has cost two sessions')
    if bad:
        for b in bad:
            print('  FAIL ' + b)
        return 1
    sizes = {rel: len((ROOT / rel).read_text(encoding='utf-8').splitlines()) for rel in BUDGET if (ROOT / rel).exists()}
    print('  ' + ', '.join(f'{k}={v}' for k, v in sizes.items()) + ' — all within budget')
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', nargs='?', choices=['list', 'show', 'check'],
                    help='list | show <topic> | check')
    ap.add_argument('topic', nargs='?')
    g = ap.add_mutually_exclusive_group()
    g.add_argument('--list', action='store_true')
    g.add_argument('--check', action='store_true')
    g.add_argument('--show', metavar='TOPIC')
    a = ap.parse_args()
    if a.show or a.cmd == 'show':
        return cmd_show(a.show or a.topic or '')
    if a.check or a.cmd == 'check':
        return cmd_check()
    if a.list or a.cmd == 'list':
        return cmd_list()
    return cmd_list()


if __name__ == '__main__':
    sys.exit(main())
