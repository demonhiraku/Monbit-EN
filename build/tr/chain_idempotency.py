"""Acceptance test: the corpus replay chain must be IDEMPOTENT.

`corpus_snapshot.py snapshot` replays tr_merge_all -> fix_kind_drafts -> empty_guard over the drafts
and writes build/tr/corpus.tsv. When no text input has changed, that replay must reproduce the frozen
corpus EXACTLY. It did NOT until 2026-12-05: ~867 rows were rewritten and `{1E}` page breaks appeared
lost. The cause was a missing chain stage - `rewrap_corpus` SYNTHESISES `{1E}` (MAX_LINES=5) and the
replay never ran it. With that stage added the replay is byte-identical, so a corpus text edit is now
safe and changes exactly the row it touches.

    python build/tr/chain_idempotency.py            # report
    python build/tr/chain_idempotency.py --verbose  # print the first differing rows

Exit 0 only when ALL THREE hold:
  A. the chain is deterministic        (two runs from the same inputs are identical)
  B. the chain reproduces the corpus   (run 1 == build/tr/corpus.tsv, per offset, text column only)
  C. no page break is lost             (no row whose corpus text has {1E} lacks it after the chain)

Nothing here writes to the repo: both runs go to a scratch directory.
"""
import argparse
import difflib
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build' / 'tr'))
import corpus_snapshot as CS          # noqa: E402


def rows(p):
    """offset -> text, using the project's own reader so column quirks cannot fool the comparison."""
    r = CS.read_rows(p)
    return {k: v[1] for k, v in r.items()}


def diff(a, b, label_a, label_b):
    only_a = sorted(set(a) - set(b))
    only_b = sorted(set(b) - set(a))
    chan = [(k, a[k], b[k]) for k in sorted(set(a) & set(b)) if a[k] != b[k]]
    print(f'  {label_a} -> {label_b}: {len(chan)} changed, {len(only_a)} only in A, {len(only_b)} only in B')
    return chan, only_a, only_b


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--verbose', action='store_true')
    a = ap.parse_args()

    scr = pathlib.Path(tempfile.mkdtemp(prefix='chain_idem_'))
    run1, run2 = scr / 'run1.tsv', scr / 'run2.tsv'
    print(f'scratch: {scr}')

    print('== run 1')
    CS.run_chain(run1)
    print('== run 2 (same inputs)')
    CS.run_chain(run2)

    r1, r2, frz = rows(run1), rows(run2), rows(CS.SNAP)   # SNAP = the frozen English corpus,
                                                          # CORPUS = dialogue_msg_rec.tsv (Japanese)

    ok = True
    print('\nA. determinism')
    chan, oa, ob = diff(r1, r2, 'run1', 'run2')
    ok &= not (chan or oa or ob)

    print('\nB. reproduces the frozen corpus')
    chan2, oa2, ob2 = diff(r1, frz, 'run1', 'corpus.tsv')
    ok &= not (chan2 or oa2 or ob2)

    print('\nC. page breaks preserved')
    lost = [(k, frz[k], r1[k]) for k in frz
            if '{1E}' in frz[k] and '{1E}' not in r1.get(k, '')]
    print(f'  rows that lost {{1E}}: {len(lost)}')
    ok &= not lost

    if a.verbose:
        print('\nfirst differences (corpus -> run1):')
        for k, was, now in (chan2 or [])[:10]:
            print(f'  {k}\n    was: {was[:110]}\n    now: {now[:110]}')
        for k, was, now in lost[:5]:
            print(f'  LOST {k}: {was[:80]}')

    print('\n' + ('PASS: the chain is idempotent - a corpus edit can be re-frozen safely' if ok
                  else 'FAIL: the replay does not reproduce the frozen corpus (see above)'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
