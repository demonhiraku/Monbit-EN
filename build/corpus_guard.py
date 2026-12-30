"""Corpus safety: a hash manifest of every file a translated row can come from.

The corpus (`build/tr/corpus.tsv` → `build/tr/en_all_rec.tsv`) is DERIVED. The translations themselves
live in 86 `draft*.tsv` files plus the `--extra` chain in `build/rec_assemble.sh`, and every one of those
can be edited, renamed or lost without any gate noticing — the build simply ships less text and stays
green. This tool makes that impossible to miss:

  make   write `build/tr/corpus.sha256` - every draft, the corpus, provenance, the legacy corpus and the
         `--extra` files the assembler currently declares
  check  re-hash them and report anything missing or changed since the manifest

`check` exits 1 on a MISSING file (that is text loss), and prints changed files as a warning (that is
usually a normal edit; commit it, then re-run `make`).

Usage
  python build/corpus_guard.py make
  python build/corpus_guard.py check
"""
import argparse
import hashlib
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TR = ROOT / 'build/tr'
MANIFEST = TR / 'corpus.sha256'
ASSEMBLE = ROOT / 'build/rec_assemble.sh'
FIXED = [
    'build/tr/corpus.tsv',
    'build/tr/en_all_rec.tsv',
    'build/tr/corpus.provenance.tsv',
    'build/tr/corpus.meta.json',
    'build/dialogue_msg_rec.tsv',
]


def extra_files():
    """The `--extra` files the assembler declares, in shell order."""
    if not ASSEMBLE.exists():
        return []
    sh = ASSEMBLE.read_text(encoding='utf-8', errors='replace')
    # only the LITERAL tokens assigned into EXTRA; a `[ -f X ] &&` guard names the file on the same line
    names = set(re.findall(r'EXTRA="([^"]+)"', sh))
    out = []
    for chunk in names:
        for tok in chunk.replace('$EXTRA', ' ').split():
            tok = tok.strip()
            if tok.endswith('.tsv') and tok not in out:
                out.append(tok)
    return out


def targets():
    files = sorted(f'build/tr/{p.name}' for p in TR.glob('draft*.tsv'))
    files += [f for f in FIXED if (ROOT / f).exists()]
    files += [f for f in extra_files() if (ROOT / f).exists() and f not in files]
    return files


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for blk in iter(lambda: fh.read(1 << 20), b''):
            h.update(blk)
    return h.hexdigest()


def make():
    rows = [(sha(ROOT / f), f) for f in targets()]
    MANIFEST.write_text(
        '# corpus safety manifest - regenerate with: python build/corpus_guard.py make\n'
        '# a MISSING file here is lost translated text; a CHANGED file is an edit to commit\n'
        + ''.join(f'{h}  {f}\n' for h, f in rows), encoding='utf-8', newline='\n')
    print(f'wrote {MANIFEST.relative_to(ROOT)}: {len(rows)} file(s), '
          f'{sum((ROOT / f).stat().st_size for _, f in rows) / 1e6:.1f} MB of text')
    return 0


def sig():
    """One hash that stands for every source draft. A BUILD MUST NOT CHANGE THIS.

    The assembler runs a dozen stages over the work set; several of them can write, and two of them
    (`markerless_guard`, `empty_guard`) take a `--draft`/`--work` path that COULD point at a source file.
    If a stage ever rewrites a draft, translated text can disappear with the build still green - so the
    assembler records this value at stage 0a and refuses to finish if it moved.
    """
    h = hashlib.sha256()
    for p in sorted(TR.glob('draft*.tsv')):
        h.update(p.name.encode() + b'\0')
        h.update(bytes.fromhex(sha(p)))
    return h.hexdigest()


def check():
    if not MANIFEST.exists():
        print(f'STOP: no manifest at {MANIFEST.relative_to(ROOT)} - run `make` first')
        return 1
    missing, changed, same = [], [], 0
    for line in MANIFEST.read_text(encoding='utf-8').splitlines():
        if not line or line.startswith('#'):
            continue
        want, name = line.split('  ', 1)
        p = ROOT / name
        if not p.exists():
            missing.append(name)
        elif sha(p) != want:
            changed.append(name)
        else:
            same += 1
    print(f'manifest: {same + len(changed) + len(missing)} file(s), {same} unchanged, '
          f'{len(changed)} changed, {len(missing)} missing')
    for n in missing:
        print(f'  MISSING  {n}   <-- translated text is gone; check git: '
              f'git log --diff-filter=D -- {n}')
    for n in changed:
        print(f'  changed  {n}   (normal if you edited it - commit, then re-run `make`)')
    return 1 if missing else 0


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['make', 'check', 'sig'])
    a = ap.parse_args()
    if a.cmd == 'sig':
        print(sig())
        sys.exit(0)
    sys.exit(make() if a.cmd == 'make' else check())
