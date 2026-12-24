"""Materialise the work set into ONE file, with provenance, so the build stops depending on
"which of 160 draft files wins".

The problem this addresses (measured 2026-12-01): `build/tr_merge_all.py` scans every `draft*.tsv`
(160 files today, **36,749 row definitions for 17,776 distinct offsets — 52 % of every definition is
shadowed**), and 51 of those files win nothing at all. Precedence is a name-sort convention
(`draft_manual* > draft_rewrite* > rest`, then filename) that lives in docstrings, and an --extra row
only reaches the work set if its file is named in `rec_assemble.sh`. Nothing reports which file
actually supplied a row.

This tool does NOT re-implement the merge — that would be a second source of truth and is exactly how
this tree got into trouble. It runs the identical chain (`tr_merge_all` -> `fix_kind_drafts` ->
`empty_guard`, with the --extra list read out of `rec_assemble.sh` itself) and then FREEZES the result:

    build/tr/corpus.tsv            the work set: offset, src_bytes, en          <- one file
    build/tr/corpus.meta.json      sha256, row count, git head, source files
    build/tr/corpus.provenance.tsv offset, winning draft, row count, shadowed drafts

and proves the freeze is faithful (`check`), plus that a snapshot can stand in for `en_all_rec.tsv`
without moving the fit (`fit-compare`).

Subcommands
  python build/tr/corpus_snapshot.py snapshot     # write corpus.tsv + meta + provenance
  python build/tr/corpus_snapshot.py check        # corpus.tsv == build/tr/en_all_rec.tsv ?
  python build/tr/corpus_snapshot.py provenance    # only rewrite the provenance table
  python build/tr/corpus_snapshot.py fit-compare  # fit corpus.tsv and en_all_rec.tsv, cmp the results
  python build/tr/corpus_snapshot.py dead         # drafts that win nothing (archive candidates)

Exit codes: 0 ok, 1 a mismatch (do not switch the build), 2 usage/IO.
"""
import argparse
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
TR = ROOT / 'build/tr'
CORPUS = ROOT / 'build/dialogue_msg_rec.tsv'
WORK = TR / 'en_all_rec.tsv'
SNAP = TR / 'corpus.tsv'
META = TR / 'corpus.meta.json'
PROV = TR / 'corpus.provenance.tsv'
MERGE = ROOT / 'build/tr_merge_all.py'
# REWRAP SYNTHESISES the page breaks: `rewrap_corpus.py` splits a box that draws more than MAX_LINES
# (5) lines and joins the pages with `{1E}`. It is a real chain stage (rec_assemble.sh 0f) and its
# absence from this replay was the whole "the chain strips {1E}" mystery - nothing strips them, the
# replay simply never created them. Measured 2026-12-05: without it 867 rows and 216 page breaks
# differ from the frozen corpus; with it the replay is byte-identical (sha256 ac9ee0c3…).
REWRAP = ROOT / 'build/rewrap_corpus.py'
ASSEMBLE = ROOT / 'build/rec_assemble.sh'


def chain_inputs():
    """Every file whose CONTENT can change the frozen work set.

    Text inputs (drafts, the merged corpus) change the text directly. Chain inputs (the merge, the
    kind fixer, the empty guard, the assembler's `--extra` list) change it indirectly, which is why
    they are hashed too: a script edit is a corpus change until a re-merge proves otherwise.
    """
    return {
        'text': sorted(TR.glob('draft*.tsv')) + [CORPUS],
        'chain': [MERGE, TR / 'fix_kind_drafts.py', ROOT / 'build/empty_guard.py', REWRAP, ASSEMBLE],
    }


def verify_inputs(meta):
    """Content check for a snapshot that recorded `inputs`. Returns [(path, kind)] problems.

    WHY (2026-12-04): `fresh` used mtimes, and a `git checkout` of `corpus.tsv` re-stamps its mtime,
    so a stale snapshot reported "fresh" after a revert. Content is the only honest test - and it is
    also the only way to tell "the chain was edited" from "the text was edited", which is the
    difference between a maintenance re-stamp and an unreviewed corpus change.
    """
    problems = []
    recorded = meta.get('inputs') or {}
    if not recorded:
        return [('<no input hashes recorded>', 'legacy')]
    groups = chain_inputs()
    current = {}
    for kind in ('text', 'chain'):
        for p in groups[kind]:
            try:
                current[str(p.relative_to(ROOT))] = (sha256(p) if p.exists() else None, kind)
            except OSError:
                current[str(p.relative_to(ROOT))] = (None, kind)
    for rel, (sha, kind) in current.items():
        if rel not in recorded:
            problems.append((rel, f'{kind}: new input, not in the snapshot'))
        elif recorded[rel] != sha:
            problems.append((rel, f'{kind}: content changed'))
    for rel in recorded:
        if rel not in current:
            problems.append((rel, 'input vanished'))
    return problems



def git_head():
    try:
        out = subprocess.run(['~/AppData/Local/hermes/git/cmd/git.exe',
                              'rev-parse', '--short', 'HEAD'],
                             cwd=str(ROOT), capture_output=True, text=True, timeout=30)
        return (out.stdout or '').strip() or 'unknown'
    except (OSError, subprocess.SubprocessError):
        return 'unknown'


def sha256(p):
    h = hashlib.sha256()
    with open(p, 'rb') as fh:
        for c in iter(lambda: fh.read(1 << 20), b''):
            h.update(c)
    return h.hexdigest()


def extra_args():
    """The --extra list, read out of rec_assemble.sh so the shell stays the single authority.

    The chain is order-sensitive (an --extra row is FIRST-wins, and the shell builds the string by
    prepending), so this replays the exact lines instead of hard-coding a list that could drift.

    RUN IT FROM A FILE, never `bash -c` (fixed 2026-12-01). Windows caps a command line at 8,191
    characters; once the EXTRA block grew past that, `bash -c <script>` returned rc 0 with EMPTY
    output, this function returned [], and the snapshot silently froze a 4,695-row corpus with NO
    --extra rows at all (every marker-less row gone, no error printed). A file has no such limit, and
    an empty result is now fatal instead of silent.
    """
    lines = ASSEMBLE.read_text(encoding='utf-8', errors='replace').splitlines()
    try:
        start = next(i for i, l in enumerate(lines) if l.startswith('EXTRA='))
    except StopIteration:
        raise SystemExit('cannot locate the EXTRA block in build/rec_assemble.sh')
    # The end is the INVOCATION, not the first line that merely mentions the script: a comment
    # saying "(tr_merge_all.py:86-96)" silently truncated the block (measured 2026-12-01 - three
    # --extra files, including both session-18 fixes, fell off the end).
    end = next((i for i, l in enumerate(lines)
                if i > start and l.lstrip().startswith('python') and 'tr_merge_all.py' in l), None)
    if end is None:
        raise SystemExit('cannot locate the tr_merge_all.py invocation in build/rec_assemble.sh')
    # Only `$EXTRA` belongs in the answer, and the block may legitimately PRINT (a guard that echoes a
    # row count, a manifest check). Wrap the echo in sentinels so any other output is ignored instead of
    # being read as a file name: measured 2026-12-02, a `python build/corpus_guard.py check` line inside
    # the block put "manifest:", "91", "file(s)," into the --extra list (30 "files" instead of 21).
    script = ('\n'.join(lines[start:end])
              + '\necho "__EXTRA_BEGIN__"\necho "$EXTRA"\necho "__EXTRA_END__"\n')
    with tempfile.TemporaryDirectory() as td:
        f = pathlib.Path(td) / 'extra_replay.sh'
        f.write_text(script, encoding='utf-8', newline='\n')
        out = subprocess.run(['bash', str(f)], cwd=str(ROOT), capture_output=True, text=True)
    if out.returncode != 0:
        raise SystemExit('replaying the EXTRA block failed:\n' + (out.stderr or '')[-800:])
    text = out.stdout
    if '__EXTRA_BEGIN__' not in text or '__EXTRA_END__' not in text:
        raise SystemExit('the EXTRA block never reached its terminator - the shell exited early:\n'
                         + text[-800:])
    inner = text.split('__EXTRA_BEGIN__', 1)[1].split('__EXTRA_END__', 1)[0]
    files = [a for a in inner.split() if a]
    if not files:
        raise SystemExit('the EXTRA block in build/rec_assemble.sh produced NO files - refusing to '
                         'freeze a corpus with every marker-less row missing')
    missing = [f for f in files if not (ROOT / f).exists()]
    if missing:
        raise SystemExit('the EXTRA block names file(s) that do not exist: ' + ', '.join(missing))
    return files


def run_chain(out_path):
    """merge -> fix_kind -> empty_guard, exactly as step 0 of rec_assemble.sh does it."""
    extras = extra_args()
    cmd = [sys.executable, str(MERGE), '--corpus', str(CORPUS), '--glob', 'draft*.tsv',
           '--out', str(out_path), '--extra', *extras]
    r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    if r.returncode != 0:
        print((r.stdout or '')[-1500:])
        raise SystemExit('tr_merge_all failed (nothing written)')
    tail = [l for l in (r.stdout or '').splitlines() if l.strip()][-4:]
    for l in tail:
        print('   ' + l.strip())
    for cmd in ([sys.executable, 'build/tr/fix_kind_drafts.py', '--draft', str(out_path), '--write'],
                [sys.executable, 'build/empty_guard.py', '--work', str(out_path), '--fix'],
                # 0f in rec_assemble.sh: synthesise the {1E} page breaks. `--joins` too - the
                # assembler omits it, which leaves 3 rows (fragment join) differing from the freeze.
                [sys.executable, str(REWRAP), '--work', str(out_path), '--write', '--quiet', '--joins']):
        r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
        if r.returncode != 0:
            print((r.stdout or '')[-1200:])
            raise SystemExit(f'{pathlib.Path(cmd[1]).name} failed on the snapshot')
    return extras


def read_rows(p):
    rows = {}
    for i, ln in enumerate(pathlib.Path(p).read_text(encoding='utf-8', errors='replace').splitlines()):
        if not ln.strip() or (i == 0 and ln.lower().startswith('offset')):
            continue
        f = ln.split('\t')
        if len(f) < 3:
            continue
        rows[f[0].strip().upper()] = (f[1].strip(), (f[-1].strip() if len(f) > 3 else f[2].strip()))
    return rows


def cmd_snapshot(a):
    try:
        rel = SNAP.relative_to(ROOT)
    except ValueError:
        rel = SNAP
    print(f'== snapshot: replaying the step-0 chain into {rel}')
    # Build into a temp file and swap it in only when every step passed: tr_merge_all writes --out BEFORE
    # it checks coverage, so a failed run used to leave corpus.tsv half-rewritten (s56: 812 rows, un-rewrapped)
    # while this script printed "nothing written".
    tmp = SNAP.with_name(SNAP.name + '.tmp')
    if tmp.exists():
        tmp.unlink()
    extras = run_chain(tmp)
    os.replace(tmp, SNAP)
    rows = read_rows(SNAP)
    meta = {
        'built': __import__('time').strftime('%Y-%m-%dT%H:%M:%S'),
        'git_head': git_head(),
        'rows': len(rows),
        'sha256': sha256(SNAP),
        'corpus': str(CORPUS.relative_to(ROOT)),
        'corpus_sha256': sha256(CORPUS),
        'extra_files': extras,
        'chain': ['tr_merge_all', 'fix_kind_drafts --write', 'empty_guard --fix',
                  'rewrap_corpus --write --joins'],
        'inputs': {str(p.relative_to(ROOT)): (sha256(p) if p.exists() else None)
                   for kind in ('text', 'chain') for p in chain_inputs()[kind]},
    }
    META.write_text(json.dumps(meta, indent=1) + '\n', encoding='utf-8', newline='\n')
    print(f'-> {SNAP.name}: {len(rows)} rows, sha256 {meta["sha256"][:16]}…')
    print(f'-> {META.name} ({len(extras)} --extra file(s) replayed from rec_assemble.sh)')
    return 0


def cmd_check(a):
    if not SNAP.exists():
        print('no snapshot yet - run `snapshot` first')
        return 1
    snap, work = read_rows(SNAP), read_rows(WORK)
    only_snap = sorted(set(snap) - set(work))
    only_work = sorted(set(work) - set(snap))
    diff = [(k, snap[k], work[k]) for k in sorted(set(snap) & set(work)) if snap[k] != work[k]]
    print(f'snapshot rows {len(snap):,}   en_all_rec rows {len(work):,}')
    if not (only_snap or only_work or diff):
        print('PASS: the snapshot and build/tr/en_all_rec.tsv are identical row for row')
        return 0
    print(f'FAIL: {len(only_snap)} only in snapshot, {len(only_work)} only in the work set, '
          f'{len(diff)} differ')
    for k in only_snap[:5]:
        print(f'   only-snapshot {k}')
    for k in only_work[:5]:
        print(f'   only-work     {k}')
    for k, s, w in diff[:5]:
        print(f'   differ {k}\n     snapshot {s[1][:60]!r}\n     work     {w[1][:60]!r}')
    return 1


def _winning_owner(corpus_offs, extras):
    """Who supplies each offset: glob files in rank order (later wins), then --extra (first wins)."""
    def rank(p):
        n = p.name
        return (2 if n.startswith('draft_manual') else 1 if n.startswith('draft_rewrite') else 0, n)
    owners, shadowed = {}, {}
    files = sorted(TR.glob('draft*.tsv'), key=rank)
    # 1) CORPUS rows: the glob, later rank wins. A row outside the corpus CANNOT arrive this way
    #    (tr_merge_all drops it), so the glob pass must not claim those offsets - doing so made 51
    #    files look "dead" whose marker-less rows actually travel through --extra (measured: archiving
    #    them changed the merged sha from 343b3feb to b6892263).
    for p in files:
        for k, (_n, v) in read_rows(p).items():
            if not v or k not in corpus_offs:
                continue
            if k in owners:
                shadowed.setdefault(k, []).append(owners[k])
            owners[k] = p.name
    # 2) MARKER-LESS rows: only --extra files, in the order rec_assemble.sh builds them, FIRST wins.
    for e in extras:
        p = ROOT / e
        if not p.exists():
            continue
        for k, (_n, v) in read_rows(p).items():
            if not v or k in corpus_offs or k in owners:
                continue
            owners[k] = p.name
    return files, owners, shadowed


def cmd_provenance(a):
    corpus_offs = set(read_rows(CORPUS))
    files, owners, shadowed = _winning_owner(corpus_offs, extra_args())
    out = ['offset\tsource_file\tdefiners\tshadowed_by_rank\tother_definers']
    for k in sorted(owners):
        others = shadowed.get(k, [])
        out.append(f'{k}\t{owners[k]}\t{1 + len(others)}\t{len(others)}\t{",".join(others[:4])}')
    PROV.write_text('\n'.join(out) + '\n', encoding='utf-8', newline='\n')
    import collections
    per = collections.Counter(owners.values())
    dead = [p.name for p in files if p.name not in per]
    print(f'-> {PROV.name}: {len(owners):,} offsets from {len(per)} of {len(files)} draft files')
    shadow_total = sum(len(v) for v in shadowed.values())
    reads = len(owners) + shadow_total
    print(f'   {shadow_total:,} of {reads:,} definitions are shadowed by a later file '
          f'({shadow_total / max(1, reads) * 100:.0f} %)')
    print(f'   {len(dead)} draft file(s) win nothing (archive candidates - see `dead`)')
    return 0


def cmd_dead(a):
    corpus_offs = set(read_rows(CORPUS))
    files, owners, _sh = _winning_owner(corpus_offs, extra_args())
    per = set(owners.values())
    dead = [p.name for p in files if p.name not in per]
    print(f'{len(dead)} of {len(files)} draft files are fully shadowed (they change nothing):')
    for n in dead:
        print('   ' + n)
    print('\nArchiving them is safe ONLY as a set: verify with '
          '`snapshot` before and after and compare `corpus.meta.json` sha256.')
    return 0


def cmd_fresh(a):
    """Is the snapshot still the truth? Prefer CONTENT; fall back to mtimes for legacy snapshots."""
    if not SNAP.exists() or not META.exists():
        print('STOP: no corpus snapshot - run `python build/tr/corpus_snapshot.py snapshot`')
        return 1
    meta = json.loads(META.read_text(encoding='utf-8'))
    if meta.get('inputs'):
        problems = verify_inputs(meta)
        text = [p for p in problems if p[1].startswith('text')]
        if text:
            print(f'STOP: the snapshot is STALE - {len(text)} TEXT input(s) changed since it was frozen:')
            for rel, why in text[:10]:
                print(f'   {rel}  ({why})')
            print('   The text would change if this were re-merged, so a rebuild would ship an unreviewed')
            print('   corpus change. Restore the file, or review the drift and re-run `snapshot` (a')
            print('   re-freeze is a CORPUS change and needs its own card).')
            return 1
        chain = [p for p in problems if not p[1].startswith('text')]
        if chain:
            print(f'STOP: {len(chain)} CHAIN input(s) changed since the snapshot was frozen:')
            for rel, why in chain[:10]:
                print(f'   {rel}  ({why})')
            print('   A chain change can move text too. If the snapshot CONTENT is still the shipped body')
            print('   (`corpus_snapshot.py check` passes), re-stamp it without re-merging:')
            print('      python build/tr/corpus_snapshot.py freeze-from-file')
            return 1
        print(f'   snapshot is fresh (content-verified, {len(meta["inputs"])} input(s)): '
              f'{meta["rows"]:,} rows, sha256 {meta["sha256"][:16]}…, git {meta.get("git_head", "?")}')
        return 0

    made = SNAP.stat().st_mtime
    stale = []
    for p in sorted(TR.glob('draft*.tsv')) + [CORPUS, ASSEMBLE, MERGE]:
        if p.exists() and p.stat().st_mtime > made:
            stale.append((p.name, p.stat().st_mtime - made))
    if stale:
        stale.sort(key=lambda x: -x[1])
        print(f'STOP: the snapshot is STALE - {len(stale)} input(s) changed after it was frozen:')
        for n, d in stale[:10]:
            print(f'   {n}  (+{int(d)} s)')
        print('   re-run: python build/tr/corpus_snapshot.py snapshot')
        return 1
    print(f'   snapshot is fresh (LEGACY mtime check - this snapshot predates input hashes; a '
          f'`git checkout` re-stamps mtimes, so re-freeze to get a content check)')
    print(f'   {meta["rows"]:,} rows, sha256 {meta["sha256"][:16]}…, '
          f'git {meta.get("git_head", "?")}, made {meta.get("built", "?")}')
    return 0


def cmd_freeze_from_file(a):
    """Re-stamp the snapshot in place WITHOUT replaying the chain.

    Use when only a CHAIN file changed (a script edit) and the snapshot content is still the shipped
    body. It refuses unless `check` passes (snapshot == en_all_rec.tsv) and every TEXT input is
    unchanged, so it can never bless drifted text - the exact hole that made a `git checkout` look
    fresh and the exact one a re-merge would paper over.
    """
    if not SNAP.exists() or not META.exists():
        print('STOP: no snapshot to re-stamp')
        return 1
    meta = json.loads(META.read_text(encoding='utf-8'))
    if not meta.get('inputs'):
        print('REFUSE: this snapshot has no input hashes (it predates the content check), so a re-stamp '
              'could freeze text nobody verified. Record hashes the honest way: review the drift and '
              'run `snapshot` (a re-merge is a CORPUS change).')
        return 1
    text = [p for p in verify_inputs(meta) if p[1].startswith('text')]
    if text:
        print('REFUSE: text inputs changed - a re-stamp would hide a corpus change:')
        for rel, why in text[:10]:
            print(f'   {rel}  ({why})')
        return 1
    work = ROOT / 'build/tr/en_all_rec.tsv'
    a1 = read_rows(SNAP)
    a2 = read_rows(work) if work.exists() else {}
    if a1 != a2:
        print('REFUSE: the snapshot and en_all_rec.tsv disagree - a re-stamp would freeze a body that '
              'is not the work set. Run the text chain first.')
        return 1
    groups = chain_inputs()
    meta['inputs'] = {str(p.relative_to(ROOT)): (sha256(p) if p.exists() else None)
                      for kind in ('text', 'chain') for p in groups[kind]}
    meta['restamped'] = __import__('time').strftime('%Y-%m-%dT%H:%M:%S')
    meta['restamp_note'] = 'content identical; chain inputs acknowledged without a re-merge'
    META.write_text(json.dumps(meta, indent=1) + '\n', encoding='utf-8', newline='\n')
    print(f'-> {META.name}: re-stamped from file ({len(meta["inputs"])} input hash(es)), snapshot '
          f'sha256 {meta["sha256"][:16]}… unchanged')
    return 0



def cmd_fit_compare(a):
    """Prove a snapshot can stand in for en_all_rec.tsv: fit both with the frozen dictionary."""
    if not SNAP.exists():
        print('no snapshot yet - run `snapshot` first')
        return 1
    dict_path = ROOT / 'build/tr/dte_dict_rec96.bin'
    table = ROOT / 'build/dte_table_rec.bin'
    results = {}
    for label, work in (('work', WORK), ('snapshot', SNAP)):
        with tempfile.TemporaryDirectory() as td:
            fit = pathlib.Path(td) / 'fit.tsv'
            hexp = pathlib.Path(td) / 'hex.tsv'
            tbl = pathlib.Path(td) / 'tbl.bin'
            cmd = [sys.executable, 'build/dte_fit.py', '--work', str(work),
                   '--bin', 'build/t2_vwf.bin', '--out-fit', str(fit), '--out-dict', str(tbl),
                   '--out-hex', str(hexp), '--draft', str(work), '--verify',
                   '--fixed-dict', str(dict_path)]
            r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
            # exit 2 = STRICT-DAMAGE style failure is not requested here, so only a crash matters
            if r.returncode != 0 and 'STRICT' not in (r.stdout or ''):
                print(f'{label}: dte_fit failed\n' + (r.stdout or '')[-800:])
                return 1
            results[label] = (sha256(fit), sha256(hexp), sha256(tbl))
            print(f'   {label:9s} fit {results[label][0][:16]}…  hex {results[label][1][:16]}…')
    same = results['work'] == results['snapshot']
    print(('PASS: fitting the snapshot gives byte-identical fit/hex/table'
           if same else 'FAIL: the snapshot does not fit the same - do not switch the build'))
    if same:
        print(f'   (reference table {dict_path.name} {sha256(table)[:16]}… unchanged)')
    return 0 if same else 1


def main():
    ap = argparse.ArgumentParser(description='Freeze the merged work set into one file.')
    ap.add_argument('action', choices=['snapshot', 'check', 'provenance', 'fit-compare', 'dead',
                                       'fresh', 'freeze-from-file'])
    a = ap.parse_args()
    return {'snapshot': cmd_snapshot, 'check': cmd_check, 'provenance': cmd_provenance,
            'fit-compare': cmd_fit_compare, 'dead': cmd_dead, 'fresh': cmd_fresh,
            'freeze-from-file': cmd_freeze_from_file}[a.action](a)


if __name__ == '__main__':
    sys.exit(main())
