#!/usr/bin/env python3
"""text_stage_stamp — bind the text body to the CONTENT of the modules that produced it.

`verify_outputs` check #39 used mtimes: every module in a hand-written six-name list had to be older
than `build/t2_en_dte_rec.bin`. Two problems, both measured in the s34 audit:

  * a `git checkout`/`cp` of a text-stage `.py` bumps its mtime without changing a byte, so the
    RELEASE gate went permanently red — and a red gate gets ignored;
  * the list was wrong: `rec_assemble.sh` runs ~25 stages, and `rewrap_corpus.py`, `tr_shorten.py`,
    `short_record_apply.py` and `indent_patch.py` were not in it. Two of those write into the body.

So: the module list is DERIVED from `build/rec_assemble.sh` (every `python <path>.py` it invokes —
the chain itself defines the chain), and the body is bound to their sha256 instead of their mtime.

    python build/text_stage_stamp.py --write    # at the end of rec_assemble.sh, after the body is final
    python build/text_stage_stamp.py --check    # verify_outputs #39 calls this
"""
import hashlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUILD = ROOT / 'build'
BODY = BUILD / 't2_en_dte_rec.bin'
SCRIPT = BUILD / 'rec_assemble.sh'
STAMP = BUILD / 't2_en_dte_rec.stamp.json'


def sha(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def modules():
    """Every build/*.py that rec_assemble.sh invokes, in script order, unique. Derived, not listed.

    The stamping tool itself is skipped: it is a step of the chain but cannot affect a byte of the body,
    so including it would make every edit to this file demand a full rebuild."""
    text = SCRIPT.read_text(encoding='utf-8', errors='replace')
    seen, out = set(), []
    for m in re.finditer(r'python3?\s+(build/[A-Za-z0-9_/.]+\.py)', text):
        rel = m.group(1)
        if rel in seen or rel == 'build/text_stage_stamp.py':
            continue
        seen.add(rel)
        out.append(rel)
    return out


def write():
    if not BODY.exists():
        print(f'FATAL: {BODY.relative_to(ROOT)} does not exist - nothing to stamp')
        return 1
    mods = modules()
    missing = [r for r in mods if not (ROOT / r).exists()]
    if missing:
        print(f'FATAL: rec_assemble.sh names modules that do not exist: {missing}')
        return 1
    data = {'body': sha(BODY), 'body_bytes': BODY.stat().st_size,
            'modules': {r: sha(ROOT / r) for r in mods}}
    STAMP.write_text(json.dumps(data, indent=1) + '\n', encoding='utf-8')
    print(f'stamped {BODY.relative_to(ROOT)} ({data["body_bytes"]:,} B) against {len(mods)} modules')
    return 0


def check():
    """(ok, message) — used by verify_outputs #39 and by --check."""
    if not BODY.exists():
        return False, f'{BODY.relative_to(ROOT)} is missing'
    if not STAMP.exists():
        return False, (f'no stamp ({STAMP.relative_to(ROOT)}) - run ALLOW_BUILD=1 bash '
                       f'build/rec_assemble.sh to write one')
    try:
        data = json.loads(STAMP.read_text(encoding='utf-8'))
    except ValueError as e:
        return False, f'the stamp is unreadable: {e}'
    body_now = sha(BODY)
    if data.get('body') != body_now:
        return False, (f'the body was rebuilt ({body_now[:12]}…) without re-stamping - re-run the '
                       f'tail of rec_assemble.sh')
    stamped = data.get('modules') or {}
    mods = modules()
    added = [r for r in mods if r not in stamped]
    removed = [r for r in stamped if r not in mods]
    changed = [r for r in mods if r in stamped and sha(ROOT / r) != stamped[r]]
    if added or changed or removed:
        bits = []
        if changed:
            bits.append('CHANGED: ' + ', '.join(changed))
        if added:
            bits.append('NEW to the chain: ' + ', '.join(added))
        if removed:
            bits.append('no longer in the chain: ' + ', '.join(removed))
        return False, ('; '.join(bits) + ' - the body predates them; run ALLOW_BUILD=1 bash '
                       'build/rec_assemble.sh, then the disc stage')
    return True, (f'body matches {len(mods)} text-stage modules by content '
                  f'(sha256, not mtime)')


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else '--check'
    if cmd == '--write':
        raise SystemExit(write())
    if cmd == '--modules':
        for r in modules():
            print(r)
        raise SystemExit(0)
    ok, msg = check()
    print(('PASS: ' if ok else 'FAIL: ') + msg)
    raise SystemExit(0 if ok else 1)
