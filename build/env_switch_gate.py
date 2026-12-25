"""Gate: no build step may change what ships because of an environment variable nobody set.

WHY (s51, `build/tr/fade_hook_dropped_s51.md`)
    `romaji_name_patch.py` wrote the NAME-FADE-1 hook only when `BANNER_HOOK=1` was exported. The
    build script never exported it, so a normal rebuild printed `SKIP` and shipped without the hook,
    and all 42 gates stayed green. The opposite also exists: `PROBE_CALLER` writes a TEMP probe hook
    into the disc when it is set, so a variable left over in a shell from a debugging session would
    ship a probe.

WHAT IT CHECKS
    1. INVENTORY  Every environment read in a script the pipeline runs (the Python files named in
                  `disc_only_assemble.sh` / `rec_assemble.sh`, plus those two scripts) must be
                  declared in `SWITCHES` below with its kind. A new, undeclared switch fails: whoever
                  adds one has to decide here whether it may change the shipped bytes.
    2. DEFAULTS   A `ship` switch (one that changes shipped bytes) must default to ON, i.e. read as
                  `os.environ.get('X', '1') != '0'`; an opt-in form (`== '1'`, no default) fails.
    3. CLEAN ENV  With `--build` (how `disc_only_assemble.sh` calls it), every `probe` switch must be
                  unset in the current environment, and every `ship` switch must not be `0` unless
                  `ALLOW_OPT_OUT=1` is also set, so an opt-out is deliberate.

    Exit 0 = PASS, 1 = a finding, 2 = a pipeline script is missing.

USAGE
    python build/env_switch_gate.py              # inventory + defaults (gate_sweep)
    python build/env_switch_gate.py --build      # + the environment of THIS build (disc_only_assemble.sh)
    python build/env_switch_gate.py --list       # every environment read, where, and its declared kind
    python build/env_switch_gate.py --selftest
"""
import argparse
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUILD = ROOT / 'build'
PIPELINES = ('disc_only_assemble.sh', 'rec_assemble.sh')

# kind: ship  = changes shipped bytes; must default ON, opt-out only on purpose
#       probe = a debugging write; must be UNSET during a build
#       build = controls the build itself (freeze, snapshot reuse), not the bytes it writes
#       tool  = logging / tracing / host paths; no effect on output
SWITCHES = {
    'BANNER_HOOK': 'ship',      # romaji_name_patch.py: the $5C9C NAME-FADE-1 hook
    'PROBE_CALLER': 'probe',    # romaji_name_patch.py: TEMP $A339 caller probe
    'ALLOW_BUILD': 'build',     # BUILD_FREEZE override, needs ALLOW_BUILD.reason
    'USE_SNAPSHOT': 'build',    # rec_assemble.sh: reuse the corpus snapshot (default 1)
    'PCE_TRACE': 'tool',        # pceharness.py: trace logging
    'REASON_FILE': 'build',     # shell variable in the assemble scripts, not exported
}

PY_ENV = re.compile(r"""os\.environ(?:\.get\(\s*['"](\w+)['"]\s*(?:,\s*([^)]*))?\)|\[\s*['"](\w+)['"]\s*\])""")
PY_GETENV = re.compile(r"""os\.getenv\(\s*['"](\w+)['"]\s*(?:,\s*([^)]*))?\)""")
SH_ENV = re.compile(r'\$\{(\w+):?[-=]([^}]*)\}')
PY_RUN = re.compile(r'python3?\s+(?:build/)?([\w/.-]+\.py)')


def pipeline_scripts():
    files, missing = [], []
    for sh in PIPELINES:
        p = BUILD / sh
        if not p.exists():
            missing.append(sh)
            continue
        files.append(p)
        for rel in sorted(set(PY_RUN.findall(p.read_text(encoding='utf-8', errors='replace')))):
            q = BUILD / rel
            (files if q.exists() else missing).append(q if q.exists() else rel)
    seen, out = set(), []
    for f in files:
        # This gate is the auditor, not a writer: its docstring and `--selftest` quote environment
        # reads as examples, so scanning itself reports UNDECLARED X / SECRET_PATCH (false positives
        # that stopped the build). Skip by name.
        if isinstance(f, pathlib.Path) and f.name == pathlib.Path(__file__).name:
            continue
        if f not in seen:
            seen.add(f)
            out.append(f)
    return out, missing


def reads(path):
    """(name, default-or-None, line number, line text) for every environment read in one file."""
    out = []
    for n, line in enumerate(path.read_text(encoding='utf-8', errors='replace').splitlines(), 1):
        s = line.strip()
        if s.startswith('#'):
            continue
        if path.suffix == '.py':
            for m in PY_ENV.finditer(line):
                out.append((m.group(1) or m.group(3), m.group(2), n, s))
            for m in PY_GETENV.finditer(line):
                out.append((m.group(1), m.group(2), n, s))
        else:
            for m in SH_ENV.finditer(line):
                out.append((m.group(1), m.group(2), n, s))
    return out


def opt_in(text, default):
    """True when the read only turns the switch ON if someone set it (the s51 failure shape)."""
    if default is None:
        return True
    d = default.strip().strip('\'"')
    return d in ('', '0', 'None', 'False') or "== '1'" in text or '== "1"' in text


def check(build_env=False, env=None, files=None, switches=None):
    env = os.environ if env is None else env
    switches = SWITCHES if switches is None else switches
    if files is None:
        files, missing = pipeline_scripts()
        if missing:
            return [f'MISSING pipeline script(s): {", ".join(map(str, missing))}'], 2, []
    findings, table = [], []
    for f in files:
        for name, default, n, text in reads(f):
            kind = switches.get(name)
            table.append((name, kind or 'UNDECLARED', f'{f.name}:{n}', default))
            if kind is None:
                findings.append(f'UNDECLARED {name} at {f.name}:{n}: declare it in env_switch_gate.SWITCHES '
                                f'(ship / probe / build / tool) - `{text[:90]}`')
            elif kind == 'ship' and opt_in(text, default):
                findings.append(f'OPT-IN {name} at {f.name}:{n}: a shipped feature must default ON '
                                f"(os.environ.get('{name}', '1') != '0') - `{text[:90]}`")
    if build_env:
        for name, kind in switches.items():
            if kind == 'probe' and env.get(name):
                findings.append(f'PROBE SET {name}={env.get(name)!r}: a debugging write would ship - unset it')
            if kind == 'ship' and env.get(name) == '0' and env.get('ALLOW_OPT_OUT') != '1':
                findings.append(f'OPT-OUT {name}=0 without ALLOW_OPT_OUT=1: dropping a shipped feature must be deliberate')
    return findings, (1 if findings else 0), table


def selftest():
    import tempfile
    ok = True

    def expect(cond, msg):
        nonlocal ok
        print(('PASS ' if cond else 'FAIL ') + msg)
        ok &= bool(cond)
    with tempfile.TemporaryDirectory() as td:
        d = pathlib.Path(td)
        good = d / 'good.py'
        good.write_text("import os\nif os.environ.get('BANNER_HOOK', '1') != '0':\n    pass\n")
        bad = d / 'bad.py'
        bad.write_text("import os\nif os.environ.get('BANNER_HOOK') == '1':\n    pass\n")
        new = d / 'new.py'
        new.write_text("import os\nX = os.environ.get('SECRET_PATCH')\n")
        sh = d / 'a.sh'
        sh.write_text('if [ "${ALLOW_BUILD:-0}" = "1" ]; then :; fi\n')
        sw = dict(SWITCHES)
        f, rc, _ = check(files=[good, sh], switches=sw, env={})
        expect(rc == 0 and not f, 'default-on ship switch + declared build switch pass')
        f, rc, _ = check(files=[bad], switches=sw, env={})
        expect(rc == 1 and any('OPT-IN BANNER_HOOK' in x for x in f), "the s51 opt-in form (== '1', no default) fails")
        f, rc, _ = check(files=[new], switches=sw, env={})
        expect(rc == 1 and any('UNDECLARED SECRET_PATCH' in x for x in f), 'an undeclared switch fails')
        f, rc, _ = check(files=[good], switches=sw, env={'PROBE_CALLER': '1'}, build_env=True)
        expect(rc == 1 and any('PROBE SET' in x for x in f), '--build: a probe variable left set fails')
        f, rc, _ = check(files=[good], switches=sw, env={'BANNER_HOOK': '0'}, build_env=True)
        expect(rc == 1 and any('OPT-OUT' in x for x in f), '--build: an opt-out without ALLOW_OPT_OUT fails')
        f, rc, _ = check(files=[good], switches=sw, env={'BANNER_HOOK': '0', 'ALLOW_OPT_OUT': '1'}, build_env=True)
        expect(rc == 0, '--build: a deliberate opt-out passes')
        f, rc, _ = check(files=[good], switches=sw, env={}, build_env=True)
        expect(rc == 0, '--build: a clean environment passes')
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--build', action='store_true', help='also check the current environment (run by the build)')
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    findings, rc, table = check(build_env=a.build)
    if a.list:
        for name, kind, where, default in sorted(table):
            print(f'{name:14s} {kind:10s} {where:34s} default={default}')
    for f in findings:
        print(f)
    n_files = len(pipeline_scripts()[0])
    print(f'env_switch: {"PASS" if rc == 0 else "FAIL"} - {len(table)} environment read(s) in {n_files} pipeline '
          f'script(s), {len(findings)} finding(s)')
    return rc


if __name__ == '__main__':
    sys.exit(main())
