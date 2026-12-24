"""Merge every per-batch draft into one corpus-wide TSV, with coverage.

The translation run writes build/tr/draft_NNN.tsv (offset, src_bytes, en) with `en` usually still a
little over budget — the deterministic fitter (tr_shorten.py) is what makes it fit, and it runs on
this merged file so a single pass covers all rows.

Missing rows and empty answers are reported, because an empty answer reinserts as a blank box (that
is how 42 rows of the first MT draft were lost: mt_batch.py dropped four chunks).

Usage:
  python build/tr_merge_all.py [--corpus build/dialogue_msg.tsv] [--dir build/tr] \
      [--glob 'draft_*.tsv'] [--out build/tr/en_all.tsv] [--min-coverage 0]
Exit 1 if any corpus row is missing or empty (unless --min-coverage is set lower).
"""
import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import protected  # noqa: E402  (boot-sector ranges that must never be written)


def read_pairs(path):
    out = {}
    p = pathlib.Path(path)
    if not p.exists():
        return out
    for i, ln in enumerate(p.read_text(encoding='utf-8', errors='replace').splitlines()):
        if not ln.strip() or i == 0 and ln.lower().startswith('offset'):
            continue
        f = ln.split('\t')
        if len(f) < 3:
            continue
        if len(f) > 3:
            # The lane sometimes echoes the row back with an extra column ("offset<TAB>src<TAB>79<TAB>text").
            # Taking f[2] there ships the stray number AS the English, so take the last non-empty field.
            print(f'  {p.name}: {len(f)} columns on {f[0]} — using the last field as the English')
            out[f[0].strip().upper()] = f[-1].strip()
            continue
        out[f[0].strip().upper()] = f[2].strip()
    return out


def read_pairs_n(path):
    """offset -> src_bytes for a draft TSV. A row the corpus does not have (the marker-less class)
    keeps its budget from the draft the translator was given, then dte_fit re-derives it from the
    image and prints a RECHECK if they disagree."""
    out = {}
    p = pathlib.Path(path)
    if not p.exists():
        return out
    for i, ln in enumerate(p.read_text(encoding='utf-8', errors='replace').splitlines()):
        if not ln.strip() or i == 0 and ln.lower().startswith('offset'):
            continue
        f = ln.split('\t')
        if len(f) < 3:
            continue
        try:
            out[f[0].strip().upper()] = int(f[1])
        except ValueError:
            continue
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--corpus', default='build/dialogue_msg.tsv')
    ap.add_argument('--dir', default='build/tr')
    ap.add_argument('--glob', default='draft_*.tsv')
    ap.add_argument('--out', default='build/tr/en_all.tsv')
    ap.add_argument('--min-coverage', type=float, default=1.0)
    ap.add_argument('--extra', nargs='*', default=[],
                    help='draft TSVs whose rows may sit OUTSIDE the corpus (the marker-less class). '
                         'Declared explicitly on purpose: the ordinary draft glob must not add rows.')
    ap.add_argument('--nontext', default='build/tr/nontext_records.tsv',
                    help='records the 0x1E scan found that are not text (offset, src_bytes, reason): dropped '
                         'from the base corpus so their bytes ship pristine; a draft row for one is an error')
    a = ap.parse_args()

    nontext = {}
    ntp = pathlib.Path(a.nontext)
    if ntp.exists():
        for ln in ntp.read_text(encoding='utf-8').splitlines():
            if not ln.strip() or ln.startswith('#'):
                continue
            f = ln.split('\t')
            if len(f) < 3 or not f[2].strip():
                raise SystemExit(f'{ntp}: every non-text record needs a reason: {ln!r}')
            nontext[f[0].upper()] = f[2]

    corpus = []
    for i, ln in enumerate(pathlib.Path(a.corpus).read_text(encoding='utf-8').splitlines()):
        if i == 0 or not ln.strip():
            continue
        f = ln.split('\t')
        if f[0].upper() in nontext:
            continue                      # not text: its bytes ship pristine (nontext_records.tsv)
        corpus.append((f[0].upper(), int(f[1])))

    merged, sources = {}, 0
    files = sorted(pathlib.Path(a.dir).glob(a.glob))
    # Precedence for the GLOB pass only (later wins): batch drafts -> rewrite passes -> manual
    # overrides, then filename order. NOTE (measured 2026-12-01): this rank does NOT apply to
    # --extra. An --extra row (a marker-less offset, `k not in corpus_offs`) is claimed by the
    # FIRST file in the --extra list that carries it (`if ... k in extra_keys: continue` below), so
    # its precedence is the CALLER's file order, which in rec_assemble.sh is built by prepending -
    # i.e. the LAST line in the EXTRA block wins. A file that is wired but listed too early loses
    # silently: that is how the six session-18 rows were "wired and invisible" (they are marker-less,
    # so the glob could never carry them). Must-win marker-less rows go at the END of that block.
    def rank(p):
        n = p.name
        return (2 if n.startswith('draft_manual') else 1 if n.startswith('draft_rewrite') else 0, n)
    for p in sorted(files, key=rank):
        got = read_pairs(p)
        if got:
            sources += 1
        for k, v in got.items():
            if v:
                merged[k] = v

    corpus_offs = {off for off, _n in corpus}
    rows = [(off, n, merged.get(off, '')) for off, n in corpus]
    # The boot sector is the card's, not ours: track LBA 0 carries the Hudson copyright notice and
    # ANY change to it makes the stock card print LOAD ERROR instead of booting (measured by byte
    # bisect, see build/protected.py). Drop those rows here so the fitter never budgets them.
    kept = []
    for off, n, en in rows:
        why = protected.blocked(protected.parse(off), 1)
        if why:
            print(f'  PROTECTED {off}: not translatable — {why}')
            continue
        kept.append((off, n, en))
    rows = kept
    # A row the CORPUS does not have can only come from a file declared with --extra. The marker-less
    # class has no 0x1E, so it was never a corpus record, yet the fitter and writer take it fine (the
    # image decides the row kind). Letting the ordinary draft glob do this is wrong: this tree holds
    # >100 draft files, and their stale offsets inject phantom rows (0x2A20F4 has no message at all,
    # which aborts dte_fit). Declaring the file keeps the exception explicit and auditable.
    extra = []
    extra_keys = set()
    for e in a.extra:
        p = pathlib.Path(e)
        if not p.exists():
            print(f'  WARNING --extra {e} does not exist')
            continue
        got, nn = read_pairs(p), read_pairs_n(p)
        added = 0
        for k, v in got.items():
            if not v or k in corpus_offs or k in extra_keys:
                continue
            why = protected.blocked(protected.parse(k), 1)
            if why:
                print(f'  PROTECTED {k}: not translatable — {why}')
                continue
            extra.append((k, nn.get(k), v))
            extra_keys.add(k)
            added += 1
        print(f'  --extra {p.name}: {added} row(s) outside the corpus')
    if extra:
        print(f'  {len(extra)} marker-less row(s) carried through')
        for off, _n, en in extra[:6]:
            print(f'    + {off} {en[:48]!r}')
    # A MERGED MULTI-PAGE RUN OWNS THE `0x1E` RECORDS INSIDE ITS SPAN (measured 2026-11-30, session 17).
    # An --extra row whose English contains `{1E}` is ONE message whose later page the corpus also books
    # as its own record (JP: `page1 0D 1E page2`). Both rows reach the writer, the merged run is written
    # last and its page break lands at its own byte offset - so the record's `0x1E` is gone and
    # reinsert's verify fails with `VERIFY 0x47747E: marker lost (0x82)` (17,137 slots, exactly 1 such
    # pair). Drop the nested record rows: the merged run already carries their text, and with the record
    # row gone there is nothing to overwrite.
    spans = []
    for off, n, en in extra:
        try:
            o = int(off, 16)
        except ValueError:
            continue
        if n and '{1E}' in (en or ''):
            spans.append((o, n))
    if spans:
        kept, dropped = [], []
        for off, n, en in rows:
            o = int(off, 16)
            host = next((mo for mo, mn in spans if mo < o < mo + mn), None)
            if host is not None:
                dropped.append((off, host))
                continue
            kept.append((off, n, en))
        rows = kept
        if dropped:
            print(f'  MERGED-RUN: {len(dropped)} nested record row(s) dropped (the merged run writes them)')
            for off, host in dropped[:8]:
                print(f'    - {off} inside the merged run at {host:#08x}')
    rows.extend(sorted(extra))
    revived = sorted({off.upper() for off, _, en in rows if off.upper() in nontext})
    if revived:
        print('FAIL a draft gives English to a non-text record (tr/nontext_records.tsv): ' + ', '.join(revived))
        return 1
    if nontext:
        print(f'  non-text: {len(nontext)} record(s) left pristine (tr/nontext_records.tsv)')
    missing = [off for off, _, en in rows if not en]
    with open(a.out, 'w', encoding='utf-8', newline='\n') as f:
        f.write('offset\tsrc_bytes\ten\n')
        for off, n, en in rows:
            f.write(f'{off}\t{n}\t{en}\n')

    cov = 1 - len(missing) / max(1, len(rows))
    print(f'{sources} draft files -> {a.out}: {len(rows)} rows, {len(missing)} without English '
          f'({cov * 100:.1f}% coverage)')
    for off in missing[:10]:
        print(f'  no English: {off}')
    return 0 if cov >= a.min_coverage else 1


if __name__ == '__main__':
    sys.exit(main())
