"""Pin what is shippable, and prove it has not moved.

Why: the build has three artifacts that drift independently - the corpus work set
(`build/tr/en_all_rec.tsv`), the body image (`build/t2_en_dte_rec.bin`) and the disc
(`build/t2_en_disc.bin`). A body image that changed after the last disc build means the disc on disk
is stale, and `verify_outputs.py` cannot see that on its own (it checks the artifacts it was told
about, not which one is newer). This pins the trio and fails when any of them moves.

Usage
  python build/pin_artifact.py record      # after a build you believe in
  python build/pin_artifact.py check       # before shipping, or at session start
  python build/pin_artifact.py check --strict-corpus   # also fail if the corpus moved after the pin

Columns: artifact, sha256, size, iso_time, git_head  (build/PINS.tsv)
Exit: 0 = all pins match, 1 = something moved (or is missing), 2 = usage error.
"""
import argparse
import hashlib
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
PINS = ROOT / 'build/PINS.tsv'
GITEXE = '~/AppData/Local/hermes/git/cmd/git.exe'
ARTIFACTS = [
    ('corpus', 'build/tr/en_all_rec.tsv'),
    ('body', 'build/t2_en_dte_rec.bin'),
    ('disc', 'build/t2_en_disc.bin'),
    # the three inputs/outputs that decide what the disc actually contains; none of these
    # was pinned before session 22, so "which dictionary produced this body?" had no answer.
    ('text', 'build/tr/dte_out_rec.tsv'),
    ('dict', 'build/tr/dte_dict_rec96.bin'),
    ('table', 'build/dte_table_rec.bin'),
    ('card', 'build/card_dte_rec.pce'),
]

NOTE = {
    'body': 'the body image carries the text: if it moved, REBUILD the disc '
            '(ALLOW_BUILD=1 bash build/disc_only_assemble.sh) before shipping',
    'disc': 'the disc moved: re-run python build/verify_outputs.py and the assembler gates, then re-pin',
    'corpus': 'the work set moved: the body image and the disc both predate it - rebuild from '
              'bash build/rec_assemble.sh',
    'text': 'the assembled text table moved: the body image predates it - rebuild from '
            'bash build/rec_assemble.sh',
    'dict': 'the DTE dictionary moved: every $A0-$FF expansion changes - rebuild the body AND the disc',
    'table': 'the 192-byte DTE table moved: it is installed at $DE00 - rebuild the disc',
    'card': 'the card build moved: it is a separate output from the same text table',
}


def sha256(p: pathlib.Path):
    if not p.exists():
        return None
    h = hashlib.sha256()
    with open(p, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def git_head():
    try:
        out = subprocess.run([GITEXE, 'rev-parse', '--short', 'HEAD'], cwd=str(ROOT),
                             capture_output=True, text=True, timeout=30)
        v = (out.stdout or '').strip()
        return v or 'unknown'
    except (OSError, subprocess.SubprocessError):
        return 'unknown'


def read_pins():
    pins = {}
    if not PINS.exists():
        return pins
    for ln in PINS.read_text(encoding='utf-8').splitlines():
        if not ln.strip() or ln.startswith('#'):
            continue
        f = ln.split('\t')
        if len(f) >= 2:
            pins[f[0]] = f       # artifact, sha256, size, iso_time, git_head
    return pins


def record(args):
    head = git_head()
    now = time.strftime('%Y-%m-%dT%H:%M:%S')
    lines = ['# pinned artifacts - python build/pin_artifact.py record',
             '#artifact\tsha256\tsize\tiso_time\tgit_head']
    any_missing = False
    for name, rel in ARTIFACTS:
        p = ROOT / rel
        h = sha256(p)
        if h is None:
            print(f'  SKIP {rel}: not on disk')
            any_missing = True
            continue
        # EACH artifact carries its OWN mtime. This column used to be the single `now` of the
        # record() call, which made every pin share one timestamp - so `check`'s order test
        # (`disc[3] < body[3]`) could never fire and a stale disc could be pinned green.
        mtime = time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(p.stat().st_mtime))
        lines.append(f'{rel}\t{h}\t{p.stat().st_size}\t{mtime}\t{head}')
        print(f'  pinned {rel:32} {h[:16]}... {p.stat().st_size:,} B  @{mtime}')
    # ORDER: test the edges BEFORE writing. Writing first meant a failed `record` still left a
    # PINS.tsv that blessed the stale pair (and a later `check` only re-tests disk mtimes).
    body_p = ROOT / 'build/t2_en_dte_rec.bin'
    disc_p = ROOT / 'build/t2_en_disc.bin'
    corp_p = ROOT / 'build/tr/en_all_rec.tsv'
    edges = ((corp_p, body_p, 'build/tr/en_all_rec.tsv', 'build/t2_en_dte_rec.bin',
              'the body image predates the work set - the fit did not run on this corpus'),
             (body_p, disc_p, 'build/t2_en_dte_rec.bin', 'build/t2_en_disc.bin',
              'the disc was not rebuilt from this body image'))
    stale = []
    for older, newer, on, nn, why in edges:
        if older.exists() and newer.exists() and older.stat().st_mtime > newer.stat().st_mtime:
            stale.append(f'FAIL: {on} is NEWER than {nn} - {why}.')
    if stale:
        for msg in stale:
            print(msg)
        print('  nothing was pinned: rebuild the stale layer, then record again.')
        return 1
    PINS.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    print(f'-> {PINS.relative_to(ROOT)} (git {head})')
    if any_missing:
        print('  note: a missing artifact is simply not pinned; `check` will not test it')
    return 0


def check(args):
    pins = read_pins()
    if not pins:
        print(f'FAIL: no pins at {PINS} - run `python build/pin_artifact.py record` after a build')
        return 1
    bad = 0
    for rel, f in pins.items():
        want, size = f[1], f[2] if len(f) > 2 else '?'
        got = sha256(ROOT / rel)
        if got is None:
            print(f'FAIL {rel}: MISSING (pinned {want[:16]}...)')
            bad += 1
            continue
        if got != want:
            print(f'FAIL {rel}: moved ({want[:16]}... -> {got[:16]}...)')
            key = next((k for k, r in ARTIFACTS if r == rel), None)
            if key and key in NOTE:
                print(f'     {NOTE[key]}')
            bad += 1
        else:
            print(f'  ok {rel:32} {got[:16]}... ({int(size):,} B)' if str(size).isdigit()
                  else f'  ok {rel:32} {got[:16]}...')
    body_p, disc_p = ROOT / 'build/t2_en_dte_rec.bin', ROOT / 'build/t2_en_disc.bin'
    if body_p.exists() and disc_p.exists() and disc_p.stat().st_mtime < body_p.stat().st_mtime:
        print(f'FAIL order: build/t2_en_disc.bin ({time.strftime("%H:%M:%S", time.localtime(disc_p.stat().st_mtime))}) '
              f'is OLDER than build/t2_en_dte_rec.bin ({time.strftime("%H:%M:%S", time.localtime(body_p.stat().st_mtime))}) '
              f'- the disc does not carry this body image')
        bad += 1
    if args.strict_corpus:
        # promised in the docstring since the file was written and never implemented
        corpus_p = ROOT / 'build/tr/en_all_rec.tsv'
        f = next((v for k, v in pins.items() if k.endswith('en_all_rec.tsv')), None)
        if corpus_p.exists() and f and len(f) > 3 and f[3]:
            cm = time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(corpus_p.stat().st_mtime))
            if cm > f[3]:
                print(f'FAIL corpus: build/tr/en_all_rec.tsv changed at {cm}, after its pin ({f[3]}) - '
                      f'the body was not rebuilt from this corpus')
                bad += 1
    if bad:
        print(f'\n{bad} artifact(s) do not match the pin. A pinned disc only ships when '
              f'`python build/verify_outputs.py` also passes.')
        return 1
    print('\nPASS: every pinned artifact is byte-identical to its pin.')
    print('Shipping still requires: python build/verify_outputs.py (39 checks: 32 machine + 7 text-chain).')
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('action', choices=['record', 'check'])
    ap.add_argument('--strict-corpus', action='store_true',
                    help='in check: also fail when the corpus (en_all_rec.tsv) is newer than the pin')
    a = ap.parse_args()
    return record(a) if a.action == 'record' else check(a)


if __name__ == '__main__':
    sys.exit(main())
