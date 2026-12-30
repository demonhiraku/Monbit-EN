#!/usr/bin/env python3
"""Map every savestate in the tree -> the disc family it can load on, as a tracked file.

WHY
    `build/states*/` is in `.gitignore`, so `filemap.py` (which maps `git ls-files`) can NEVER list a
    state. FILEMAP's "which savestates exist" row pointed at `build/states_in/README.md`, which names
    two `.ggs` files while 270+ exist across six directories and thirteen disc families. The failure
    that follows is expensive and already happened: a state is chosen by filename, loaded against the
    wrong disc, and the mismatch is blamed on the patch. This tool turns the inventory into data.

    A `.ggs` is build-bound by `content_crc` (offset 1, u32 LE) and by nothing else that is cheap to
    read; `master_clock_cycles` (offset 5, u64) dates the capture inside a route. Both are read from
    the container header written by `GeargrafxCore::SaveState` — see `build/ggs_state.py` for the
    layout. Nothing is parsed that is not a fixed-size header field.

WHAT IT DOES
    python build/state_map.py --write [--media-crc 096C8676]
        scan the state roots and rewrite `build/STATE_MAP.md` (tracked, generated, never hand-edited).
    python build/state_map.py --check
        re-scan and compare the machine signature embedded in the map. Exit 1 if a state was added,
        removed, resized or re-saved (crc/cycles changed). Dates are NOT part of the signature: a
        re-copy of the same bytes must not redden a gate.
    python build/state_map.py --print
        the table only.
    python build/state_map.py --selftest
        synthetic tree in a temp dir; asserts add / remove / re-save are all detected.

HONESTY RULE
    A family label is emitted only where the note that established it is named in `FAMILIES`.
    Everything else prints `unlabelled` + a TODO — never a guessed disc.
"""
import argparse
import pathlib
import struct
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'build/STATE_MAP.md'
SIG_OPEN = '<!-- state-signature'
SIG_CLOSE = '-->'

# Directories that may hold states. Recursive; a `.ggs` anywhere under them is inventoried.
ROOTS = ['build', 'build/states_in', 'build/states_captured', 'build/states_out',
         'build/states_seen', 'build/scratch']

HEADER_LEN = 13                      # cdrom_hardware_enabled(1) + content_crc(4) + cycles(8)

# Established labels only. Each entry names the measurement that establishes it.
#   The binding itself is measured: `load_state_file` requires `content_crc == get_media_info().crc`
#   and answers `Failed to load state file` otherwise (NEXT history 2026-11-28, Geargrafx 1.8.9;
#   re-learned as hazard 1 in `build/archive/sessions/handoff_session27.md`).
FAMILIES = {
    0x1B764E84: 'JP pristine (Rev 4) — the control build; `_jp_ref.cue` carries this crc',
    0x096C8676: 'EN disc, session 35+ — today\'s `build/monbit_disc.cue`',
    0x709F524D: None,   # not established by any note — see HINTS
    0xD61ED24E: 'EN disc, session 27/28 generation (`build/archive/sessions/handoff_session27.md` hazard 1)',
    0x60D8B143: 'EN disc, session 27 generation (`build/archive/sessions/handoff_session27.md` hazard 1: it != D61ED24E)',
    0x5D212554: 'EN disc, pre-session-27 generation (`build/archive/sessions/kickoff_session37.md` L1 table)',
    0x2F145734: 'EN disc, 2026-11-28 generation — `monbit_disc.cue`\'s crc then (NEXT history)',
    0xB4478EB1: 'EN disc, 2026-11-28 generation, `_en_startcont.ggs` (refused on `2F145734`)',
}

# Filename/DATE evidence, not a note. Printed as a hint so nobody reads it as established.
HINTS = {
    0x709F524D: 'every capture is `s34_*`, 2026-12-06 07:05-07:44 (session-34 generation)',
    0x67E5ACDA: 'every capture is `canary_t*.ggs` (the canary set)',
}


def read_ggs(path):
    """Header fields of a Geargrafx state, or None if the file is not one."""
    try:
        with open(path, 'rb') as f:
            head = f.read(HEADER_LEN)
        if len(head) < HEADER_LEN:
            return None
        return {'crc': struct.unpack_from('<I', head, 1)[0],
                'cycles': struct.unpack_from('<Q', head, 5)[0],
                'cd': head[0]}
    except OSError:
        return None


def walk(root):
    """Roots nest (`build` contains `build/states_in`), so dedupe by resolved path."""
    seen = set()
    for name in ROOTS:
        d = pathlib.Path(root) / name
        if not d.is_dir():
            continue
        for p in sorted(d.rglob('*')):
            if not p.is_file():
                continue
            suf = p.suffix.lower()
            # `.raw` alone is a region dump (VRAM/palette), not a state — only `.state.raw` counts.
            if suf == '.ggs' or p.name.lower().endswith('.state') or \
                    p.name.lower().endswith('.state.raw'):
                rp = p.resolve()
                if 'gg_runs' in rp.parts:
                    continue          # gg_harness run output: one dir per run, transient, git-ignored
                if rp in seen:
                    continue
                seen.add(rp)
                yield p


def scan(root=ROOT):
    """Deterministic inventory: one dict per state file, sorted by repo-relative path."""
    rows = []
    for p in walk(root):
        rel = str(p.relative_to(root)).replace('\\', '/')
        g = read_ggs(p) if p.suffix.lower() == '.ggs' else None
        row = {'path': rel, 'dir': str(pathlib.PurePosixPath(rel).parent),
               'name': p.name, 'size': p.stat().st_size}
        if g:
            row.update(kind='ggs', crc=g['crc'], cycles=g['cycles'])
        else:
            row.update(kind='retroarch', crc=None, cycles=None)
        rows.append(row)
    rows.sort(key=lambda r: r['path'])
    return rows


def signature(rows):
    """The bytes a state change moves. Dates and labels deliberately excluded."""
    return ['%s|%d|%s|%s' % (r['path'], r['size'],
                             '%08X' % r['crc'] if r['crc'] is not None else '-',
                             r['cycles'] if r['cycles'] is not None else '-')
            for r in rows]


def fam(crc):
    if crc is None:
        return 'retroarch'
    return FAMILIES.get(crc) or 'unlabelled'


def render(rows, media_crc=None):
    ggs = [r for r in rows if r['kind'] == 'ggs']
    families = {}
    for r in ggs:
        families.setdefault(r['crc'], []).append(r)
    L = []
    w = L.append
    w('# STATE_MAP — every savestate in the tree and the disc it loads on')
    w('')
    w('> **GENERATED by `build/state_map.py --write`. Never hand-edit** (the `--check` signature at the')
    w('> bottom is what a gate compares). States live in `build/states*/`, which is git-ignored, so')
    w('> `filemap.py` cannot list them — **this file is the tracked index**.')
    w('>')
    w('> Read it before loading a state. `load_state_file` requires the state\'s `content_crc` to equal')
    w('> the live `get_media_info().crc` and otherwise answers `Failed to load state file` — measured on')
    w('> 1.8.9 (`NEXT` history 2026-11-28, re-learned as `build/archive/sessions/handoff_session27.md` hazard 1). So the crc is')
    w('> what makes a state *usable*: a JP control and an EN strip state cannot be compared unless they')
    w('> share a family **and** sit at the same point in the route. That is `PA-8`.')
    w('')
    w('## Disc families (`content_crc`, the only header field that binds a state to a disc)')
    w('')
    w('| crc | states | cycles range | what it is |')
    w('|---|---|---|---|')
    for crc in sorted(families, key=lambda c: (-len(families[c]), c)):
        rs = families[crc]
        cy = [r['cycles'] / 1e9 for r in rs if r['cycles'] is not None]
        span = '%.1f – %.1f G' % (min(cy), max(cy)) if cy else '-'
        note = fam(crc)
        if note == 'unlabelled' and crc in HINTS:
            note = 'unlabelled — hint only: ' + HINTS[crc]
        if media_crc is not None and crc == media_crc:
            note += ' — **MATCHES THE MEDIA LOADED WHEN THIS MAP WAS WRITTEN**'
        w('| `%08X` | %d | %s | %s |' % (crc, len(rs), span, note))
    ra = [r for r in rows if r['kind'] == 'retroarch']
    if ra:
        w('| — (RetroArch `.state`) | %d | - | not loadable by the MCP; convert with `build/use_state.py` |' % len(ra))
    w('')
    if media_crc is not None:
        w('Live media crc at the last `--write`: **`%08X`** (%s). '
          '%d state(s) in the tree share it.' % (
              media_crc, fam(media_crc),
              sum(1 for r in ggs if r['crc'] == media_crc)))
    else:
        w('Live media crc: **not recorded** — re-run `--write --media-crc <hex>` from a running '
          'emulator (`get_media_info`).')
    w('')
    w('## How to read a row')
    w('')
    w('- `cycles` is `master_clock_cycles` — how far into the route the capture sits. Two states that')
    w('  must be compared (JP vs EN, bug vs clean) must be near each other **and** in the same family.')
    w('- `unlabelled` means nobody has established which disc that crc is. Measure it, then add the crc')
    w('  to `FAMILIES` in `build/state_map.py` with the note that proves it. Do not guess a build.')
    w('')
    bydir = {}
    for r in rows:
        bydir.setdefault(r['dir'], []).append(r)
    for d in sorted(bydir):
        rs = bydir[d]
        w('## `%s/` (%d)' % (d, len(rs)))
        w('')
        w('| file | kind | crc | cycles | size | family |')
        w('|---|---|---|---|---|---|')
        for r in rs:
            w('| `%s` | %s | %s | %s | %d | %s |' % (
                r['name'], r['kind'],
                '`%08X`' % r['crc'] if r['crc'] is not None else '—',
                '%.1f G' % (r['cycles'] / 1e9) if r['cycles'] is not None else '—',
                r['size'], fam(r['crc'])))
        w('')
    w(SIG_OPEN)
    w('# machine signature — build/state_map.py --check compares exactly this block')
    for line in signature(rows):
        w(line)
    w(SIG_CLOSE)
    return '\n'.join(L) + '\n'


def read_signature(text):
    lines = text.splitlines()
    try:
        i = next(n for n, l in enumerate(lines) if l.startswith(SIG_OPEN))
        j = next(n for n, l in enumerate(lines) if n > i and l.strip() == SIG_CLOSE)
    except StopIteration:
        return None
    return [l for l in lines[i + 1:j] if l and not l.startswith('#')]


def check(root=ROOT, out=OUT, quiet=False):
    if not pathlib.Path(out).exists():
        print(f'FAIL state_map: {out} does not exist — run --write')
        return 1
    want = read_signature(pathlib.Path(out).read_text(encoding='utf-8', errors='replace'))
    if want is None:
        print('FAIL state_map: no machine signature in the map — regenerate with --write')
        return 1
    got = signature(scan(root))
    if want == got:
        print(f'PASS state_map: {len(got)} state(s) inventoried, map current')
        return 0
    miss = [l for l in got if l not in want]
    extra = [l for l in want if l not in got]
    print(f'FAIL state_map: map is stale — {len(miss)} new/changed, {len(extra)} gone')
    for l in miss[:6]:
        print('  + ' + l)
    for l in extra[:6]:
        print('  - ' + l)
    print('  fix: python build/state_map.py --write')
    return 1


def selftest():
    """A gate that cannot fail is decoration: prove add / remove / re-save are each detected."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = pathlib.Path(td)
        d = root / 'build/states_in'
        d.mkdir(parents=True)
        out = root / 'STATE_MAP.md'

        def mk(name, crc, cycles):
            with open(d / name, 'wb') as f:
                f.write(bytes([1]) + struct.pack('<I', crc) + struct.pack('<Q', cycles) + b'\0' * 64)

        mk('a.ggs', 0x1B764E84, 112_600_000_000)
        mk('b.ggs', 0x096C8676, 28_500_000_000)
        (d / 'c.state').write_bytes(b'#RZIP' + b'\0' * 32)

        rows = scan(root)
        assert len(rows) == 3, rows
        assert [r['kind'] for r in rows].count('ggs') == 2
        assert rows[0]['crc'] == 0x1B764E84, rows[0]
        out.write_text(render(rows, media_crc=0x096C8676), encoding='utf-8')
        rc = check(root, out, quiet=True)
        print('  baseline map          ', 'PASS' if rc == 0 else 'FAIL')
        ok &= rc == 0

        txt = out.read_text(encoding='utf-8')
        for needle in ('1B764E84', 'JP pristine', 'MATCHES THE MEDIA', 'c.state'):
            assert needle in txt, f'rendered map missing {needle!r}'
        print('  renders family + label', 'PASS')

        mk('z_new.ggs', 0x67E5ACDA, 1)
        rc = check(root, out, quiet=True)
        print('  detects an ADD        ', 'PASS' if rc == 1 else 'FAIL')
        ok &= rc == 1
        (d / 'z_new.ggs').unlink()

        mk('b.ggs', 0x096C8676, 28_600_000_000)          # same size, new cycles
        rc = check(root, out, quiet=True)
        print('  detects a RE-SAVE     ', 'PASS' if rc == 1 else 'FAIL')
        ok &= rc == 1
        mk('b.ggs', 0x096C8676, 28_500_000_000)

        (d / 'a.ggs').unlink()
        rc = check(root, out, quiet=True)
        print('  detects a REMOVAL     ', 'PASS' if rc == 1 else 'FAIL')
        ok &= rc == 1
        mk('a.ggs', 0x1B764E84, 112_600_000_000)

        rc = check(root, out, quiet=True)
        print('  restored => PASS      ', 'PASS' if rc == 0 else 'FAIL')
        ok &= rc == 0

        # a date-only change must NOT redden the gate (signature excludes it)
        (d / 'a.ggs').touch()
        rc = check(root, out, quiet=True)
        print('  mtime change ignored  ', 'PASS' if rc == 0 else 'FAIL')
        ok &= rc == 0

    print('SELFTEST', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--write', action='store_true', help='rewrite build/STATE_MAP.md')
    ap.add_argument('--check', action='store_true', help='map current? (gate)')
    ap.add_argument('--print', dest='show', action='store_true', help='print the map, write nothing')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--media-crc', help='live media crc from get_media_info, e.g. 096C8676')
    ap.add_argument('--root', help='scan root (selftest only)')
    ap.add_argument('--out', help='map path (selftest only)')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    root = pathlib.Path(a.root).resolve() if a.root else ROOT
    out = pathlib.Path(a.out).resolve() if a.out else OUT
    media = int(a.media_crc, 16) if a.media_crc else None
    if a.check:
        return check(root, out)
    rows = scan(root)
    text = render(rows, media)
    if a.show:
        sys.stdout.write(text)
        return 0
    if a.write:
        out.write_text(text, encoding='utf-8')
        g = sum(1 for r in rows if r['kind'] == 'ggs')
        print(f'wrote {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}: '
              f'{len(rows)} state(s), {g} .ggs, {len({r["crc"] for r in rows if r["crc"] is not None})} families')
        return 0
    ap.print_help()
    return 2


if __name__ == '__main__':
    sys.exit(main())
