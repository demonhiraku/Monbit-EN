"""Audit the build tooling for the failure classes that have actually bitten this project.

WHY: each of these has shipped a wrong artifact or a false green at least once —
  * a "check" that writes (the dry-run rebuilt the image; box_budget rewrote 34 k lines of evidence),
  * a stage that swallowed its own failure (`|| true`, bare `except: pass`),
  * a patcher that patches an already-patched image or fails open on ambiguity,
  * a gate whose exit code is not the thing it prints.
This is a STATIC audit plus a guarded `--help` smoke test: it only runs `--help` on scripts that import
argparse (a script without argparse would execute its body), and it never runs anything else.

  python build/tool_audit.py            # report (exit 1 if a BLOCKER is found)
  python build/tool_audit.py --quiet    # counts only
"""
import argparse
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable or 'python'
SCAN_DIRS = ['build', 'build/tr', 'build/kg', 'build/helpers']

MUTATORS = [
    (re.compile(r"open\([^)]*['\"]w"), 'open(..., "w")'),
    (re.compile(r"\.write_text\("), 'Path.write_text'),
    (re.compile(r"\.write_bytes\("), 'Path.write_bytes'),
    (re.compile(r"\bshutil\.(copy|move|rmtree)\b"), 'shutil copy/move/rmtree'),
    (re.compile(r"\bos\.remove\("), 'os.remove'),
]
GATE_NAMES = re.compile(r'(^check_|_gate\.py$|_audit\.py$|^gate_|selftest|verify_outputs|_gates?_\.py$)')
CHECK_FLAG = re.compile(r"add_argument\(['\"]--(check|verify-only|dry-run)['\"]")
WRITE_FLAG = re.compile(r"add_argument\(['\"]--(write|apply|fix)['\"]")


def py_files():
    seen = []
    for d in SCAN_DIRS:
        p = ROOT / d
        if p.is_dir():
            seen += sorted(x for x in p.glob('*.py'))
    return sorted(set(seen))


def audit_py(path):
    """[(severity, code, message)] for one script."""
    if '.orig.' in path.name or path.name.endswith(('.bak', '_orig.py')):
        return [('INFO', 'backup-copy', f'{path.relative_to(ROOT).as_posix()}: backup copy, not a tool')]
    rel = path.relative_to(ROOT).as_posix()
    try:
        src = path.read_text(encoding='utf-8', errors='replace')
    except OSError as ex:
        return [('INFO', 'unreadable', f'{rel}: {ex}')]
    out = []
    is_gate = bool(GATE_NAMES.search(path.name)) and path.name != 'tool_audit.py'
    has_check = bool(CHECK_FLAG.search(src))
    has_write = bool(WRITE_FLAG.search(src))
    muts = [label for rx, label in MUTATORS if rx.search(src)]

    # 1) a gate/check that writes with no explicit write flag is a mutation hazard
    if is_gate and muts and not has_write:
        # A gate may emit a REPORT (that is evidence); it must never rewrite its own baseline or pin —
        # that is how a damaged corpus once read as a relaxed ratchet.
        # only filenames NEAR a write call count (a gate that merely reads corpus.tsv is fine)
        near = []
        for rx, _lbl in MUTATORS:
            for m in rx.finditer(src):
                near.append(src[max(0, m.start() - 300): m.end() + 300])
        targets = ' '.join(re.findall(r'[A-Za-z0-9_./-]+\.(?:tsv|json|bin|sha256)', ' '.join(near)))
        if re.search(r'baseline|PINS|gate_baselines|\.sha256|worklist', targets, re.I):
            out.append(('BLOCKER', 'gate-writes-baseline',
                        f'{rel}: gate-shaped and writes a BASELINE/PIN path ({targets[:60]}) with no --write'))
        else:
            out.append(('INFO', 'gate-writes-report',
                        f'{rel}: gate-shaped, writes a report file (accepted evidence)'))
    # 2) a patcher must offer --check (or be an obvious one-shot)
    if path.name.endswith('_patch.py') or path.name.endswith('_fix.py'):
        if not has_check:
            out.append(('WARN', 'patcher-no-check', f'{rel}: patcher with no --check mode'))
        if not has_write and '_patch.py' in path.name:
            pass    # `_patch.py` writers predate the convention: they write by default
    # 3) swallowed failures
    if re.search(r'except\s+(Exception|BaseException)?\s*(as\s+\w+)?\s*:\s*\n\s*pass\b', src):
        out.append(('WARN', 'except-pass', f'{rel}: bare `except ...: pass` swallows a failure'))
    # 4) exit code that is not the verdict
    if is_gate and not re.search(r'sys\.exit|SystemExit|return rc', src):
        out.append(('WARN', 'no-exit-code', f'{rel}: gate-shaped with no explicit exit status'))
    # 5) absolute developer paths
    for m in re.finditer(r'["\']([A-Za-z]:/[^"\']{4,})["\']', src):
        if 'hermes/git' not in m.group(1):
            out.append(('INFO', 'abs-path', f'{rel}: hard-coded path {m.group(1)[:60]}'))
    # 6) --help smoke test, only when argparse is present (a scriptless CLI would run its body)
    if 'argparse.ArgumentParser' in src:
        try:
            r = subprocess.run([PY, str(path), '--help'], cwd=str(ROOT), capture_output=True,
                               text=True, timeout=20)
            if r.returncode != 0:
                out.append(('BLOCKER', 'help-crashes',
                            f'{rel}: `--help` exited {r.returncode}: {(r.stderr or r.stdout).strip().splitlines()[:1]}'))
        except subprocess.TimeoutExpired:
            out.append(('WARN', 'help-hangs', f'{rel}: `--help` did not return in 20 s'))
    else:
        out.append(('INFO', 'no-argparse', f'{rel}: no argparse — running it always executes its body'))
    return out


def audit_sh(path):
    rel = path.relative_to(ROOT).as_posix()
    src = path.read_text(encoding='utf-8', errors='replace')
    out = []
    has_e = bool(re.search(r'^set -[a-z]*e', src, re.M))
    guards = len(re.findall(r'\|\|\s*(exit 1|\{)', src))
    if not has_e:
        # `rec_assemble.sh` deliberately runs without -e and guards ~40 stages with `|| exit 1`; that is
        # a different risk (one missed guard) from a script that guards nothing.
        out.append(('WARN', 'no-set-e', f'{rel}: no `set -e` ({guards} explicit `|| exit` guard(s))'))
    n = len(re.findall(r'\|\|\s*true', src))
    if n:
        out.append(('WARN', 'fail-open', f'{rel}: {n}x `|| true` (stage failures can pass as success)'))
    if 'ALLOW_BUILD' not in src and 'BUILD_FREEZE' not in src and 'assemble' in path.name:
        out.append(('WARN', 'no-freeze-check', f'{rel}: builds but does not consult BUILD_FREEZE'))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--quiet', action='store_true')
    ap.add_argument('--only', metavar='SEVERITY')
    a = ap.parse_args()

    findings = []
    pys = py_files()
    for p in pys:
        findings += [(s, c, m, p.name) for s, c, m in audit_py(p)]
    shs = sorted((ROOT / 'build').glob('*.sh'))
    for p in shs:
        findings += [(s, c, m, p.name) for s, c, m in audit_sh(p)]

    if a.only:
        findings = [f for f in findings if f[0] == a.only.upper()]
    order = {'BLOCKER': 0, 'WARN': 1, 'INFO': 2}
    findings.sort(key=lambda f: (order[f[0]], f[1], f[3]))
    counts = {k: sum(1 for f in findings if f[0] == k) for k in order}
    print(f'{len(pys)} python tool(s), {len(shs)} shell script(s) — '
          f'{counts["BLOCKER"]} blocker(s), {counts["WARN"]} warning(s), {counts["INFO"]} info')
    if not a.quiet:
        for sev, code, msg, _name in findings:
            if sev == 'INFO' and code in ('no-argparse', 'abs-path'):
                continue
            print(f'  {sev:8s} {code:18s} {msg}')
        info = [f for f in findings if f[0] == 'INFO']
        if info:
            print(f'  ({len(info)} info line(s) hidden: no-argparse / hard-coded paths — --only INFO)')
    return 1 if counts['BLOCKER'] else 0


if __name__ == '__main__':
    sys.exit(main())
