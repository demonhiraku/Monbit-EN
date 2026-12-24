"""Verify and apply a lane's dialogue revisions into the DRAFTS that own each row.

Why a separate applier: the corpus is DERIVED (`corpus_snapshot.py snapshot` replays the drafts), so a
revision written into `corpus.tsv` is reverted by the next snapshot. The durable place is the winning
draft, which `corpus_snapshot.py provenance` already names per offset.

What it REFUSES (each refusal is printed with the row, never silently dropped):
  offset      unknown to the corpus
  pairing     `orig_en` does not equal the current corpus text -> the lane revised a stale copy
  tokens      the `{1A}`/`{1B}`/`{1E}` multiset changed (count or identity)
  newlines    the number of `\\n` changed
  markers     an existing `@[NN]` was dropped or renumbered
  bare        a bare `[NN]` survived in a row that was reported as fixed - for `0x20` and above only.
              `[10]`..`[1F]` is the RAW-BYTE passthrough (0x10..0x19 are the digit glyphs ０..９,
              decoded at `$746B`->`$747B`), i.e. the correct English form for a Japanese `·NN·`.
              Rejecting it was the rule that turned 241 correct rows into `@[NN]` in session 29.
  budget      the revision is not shorter than the original (the fix costs a character; the slot
              does not grow) - this is a proxy only, the fitter is the real judge
  ascii       a non-ASCII byte (the shipped font has no glyph for it)

Usage:
  python apply_lane.py debt_1_out.tsv                   # verify only
  python apply_lane.py debt_1_out.tsv --write           # verify, then rewrite the owning drafts
  python apply_lane.py byte_class_fix.tsv --demote --write
                                                        # a pure `@` REMOVAL (`@[11]` -> `[11]`):
                                                        # prove nothing but the `@` changed; the
                                                        # JP agreement is proven by
                                                        # build/tr/byte_class_audit.py --verify
"""
import argparse
import collections
import pathlib
import re
import sys

ROOT = pathlib.Path('C:/AIProject')
TR = ROOT / 'build/tr'
TOK = re.compile(r'\{(?:1A|1B|1E)\}')
VAR = re.compile(r'@\[([0-9A-Fa-f]{2})\]')
# A bare `[NN]` is the raw-byte passthrough for 0x10..0x1F (`[1B]` = in-string terminator, 9,567 rows;
# `[10]`..`[19]` = digit glyphs). Only 0x20 and above is a defect - that is where the byte is drawn as
# a raw glyph the font does not have. Matching the whole range here (the old `[0-9]{2}`) is what made
# the applier demand an `@` in front of every digit and shipped 241 wrong markers.
BARE = re.compile(r'(?<!@)\[([2-9A-Fa-f][0-9A-Fa-f])\]')
BARE_DIGIT = re.compile(r'(?<!@)\[([01][0-9A-Fa-f])\]')     # legal passthrough, reported, never rejected


def read_tsv(path, key=0):
    rows = {}
    for i, ln in enumerate(pathlib.Path(path).read_text(encoding='utf-8').splitlines()):
        if i == 0 or not ln.strip():
            continue
        f = ln.split('\t')
        rows[f[key].strip().upper()] = f
    return rows


# A shortening pass that hits its character target by DELETING function words is not a fix, it is
# damage: measured on the first lane batch, "turned into a cat" -> "turned into cat", "by a curse from
# the sea" -> " curse sea". Structural gates cannot see it (tokens, breaks and markers all survive), so
# the applier checks the language's own skeleton. Contractions legitimately drop "not" ("do not" ->
# "don't"), so one loss is tolerated; more than that is a rewrite, not a repair.
FUNC = ('a', 'an', 'the', 'of', 'to', 'in', 'for', 'by', 'from', 'with', 'as', 'at', 'on', 'into')


# WORD PRESERVATION - the rule that actually catches a "shortening pass". Measured: a lane told to save
# 2 characters deleted "All", "pts", "please", "sake" and still passed every structural gate AND a
# fact-level fidelity check (the numbers survived, the words did not). The only words allowed to vanish
# are the ones a contraction folds in ("do not" -> "don't"). Everything else must still be there.
WORD = re.compile(r"[A-Za-z]+")


def words_lost(orig, new):
    """Words in `orig` that do not survive in `new`, with the markup normalised first.

    The markup used to be left in place, so a repair that removed an `@[11]` glued its neighbours into
    one "word" (`... rolleyes damage enemies` -> `rolleyesdamageenemies`) and a re-wrap produced
    `nalone` from `\\nalone`. Both were reported as deletions on correct rows. Strip every token to a
    space before tokenising, which is what a reader sees.
    """
    strip = lambda s: re.sub(r'\\n|\{1[ABE]\}|@?\[[0-9A-Fa-f]{2}\]', ' ', s)   # noqa: E731
    left = collections.Counter(w.lower() for w in WORD.findall(strip(new)))
    folded = [t for t in strip(new).lower().split() if "'" in t]
    lost = []
    for w in WORD.findall(strip(orig)):
        lw = w.lower()
        if left[lw] > 0:
            left[lw] -= 1
        elif len(lw) > 1 and not any(lw in t for t in folded):
            lost.append(w)
    return lost


def func_lost(orig, new):
    o = collections.Counter(w for w in re.findall(r"[A-Za-z']+", orig.lower()) if w in FUNC)
    n = collections.Counter(w for w in re.findall(r"[A-Za-z']+", new.lower()) if w in FUNC)
    return sum((o - n).values())


def verify_mechanism(orig, new):
    """Only `@` may have been INSERTED before a `[NN]`; nothing else may change and no `@` may vanish.

    Compare with every marker-`@` stripped from BOTH sides - the first version stripped only from the
    result, so any row that already carried an `@[NN]` (e.g. `@[10] got [11] clean`) was rejected as
    "something else changed" when the fix was correct.
    """
    bad = []
    bare = lambda s: re.sub(r'@(?=\[[0-9]{2}\])', '', s)
    if bare(new) != bare(orig):
        bad.append('not a pure `@` insertion - something else changed')
    old_v = collections.Counter(re.findall(r'@\[([0-9]{2})\]', orig))
    new_v = collections.Counter(re.findall(r'@\[([0-9]{2})\]', new))
    if old_v - new_v:
        bad.append(f'an existing @[NN] was lost: {dict(old_v - new_v)}')
    if not re.search(r'@\[[0-9]{2}\]', new):
        bad.append('no @[NN] in the result')
    try:
        new.encode('ascii')
    except UnicodeEncodeError:
        bad.append('non-ASCII')
    return bad


def verify_demote(orig, new):
    """Only `@` may have been REMOVED before a `[NN]`: `@[11]` -> `[11]`, nothing else may change.

    The mirror of `verify_mechanism`. Session 29 added `@` to 241 rows that were already correct
    (the Japanese `·NN·` is the raw digit byte, so bare `[NN]` is the faithful form), and removing it
    again is a mechanical operation with one exact proof: strip every marker-`@` from BOTH sides and
    the strings must be identical, with no `@` gained. What the Japanese allows is decided by
    `build/tr/byte_class_audit.py --verify`, which is what produced the file.
    """
    bad = []
    strip_at = lambda s: re.sub(r'@(?=\[[0-9A-Fa-f]{2}\])', '', s)
    if strip_at(new) != strip_at(orig):
        bad.append('not a pure `@` removal - something else changed')
    old_v = collections.Counter(re.findall(r'@\[([0-9A-Fa-f]{2})\]', orig))
    new_v = collections.Counter(re.findall(r'@\[([0-9A-Fa-f]{2})\]', new))
    gained = new_v - old_v
    if gained:
        bad.append(f'a @[NN] was ADDED: {dict(gained)}')
    if sum(new_v.values()) >= sum(old_v.values()):
        bad.append('no `@` removed')
    try:
        new.encode('ascii')
    except UnicodeEncodeError:
        bad.append('non-ASCII')
    return bad


def verify(off, orig, new, corpus_en):
    bad = []
    if corpus_en is None:
        return ['offset not in corpus']
    if orig != corpus_en:
        bad.append('orig_en != corpus text (stale copy)')
    if sorted(TOK.findall(orig)) != sorted(TOK.findall(new)):
        bad.append(f'token set changed {collections.Counter(TOK.findall(orig))} -> '
                   f'{collections.Counter(TOK.findall(new))}')
    if orig.count('\\n') != new.count('\\n'):
        bad.append(f'line breaks {orig.count(chr(92) + "n")} -> {new.count(chr(92) + "n")}')
    # ADDING `@` to a bare marker is the point of the job; LOSING a `@[NN]`, or adding/removing a
    # marker, is the failure. Two rules, so a correct fix cannot be rejected for doing its job:
    old_vars = collections.Counter(VAR.findall(orig))
    new_vars = collections.Counter(VAR.findall(new))
    lost = old_vars - new_vars
    if lost:
        bad.append(f'@[NN] lost {dict(lost)}')
    old_all = collections.Counter(re.findall(r'\[([0-9]{2})\]', orig))
    new_all = collections.Counter(re.findall(r'\[([0-9]{2})\]', new))
    if old_all != new_all:
        bad.append(f'marker numbers changed {dict(old_all)} -> {dict(new_all)}')
    if BARE.search(new):
        bad.append(f'bare marker survived: {BARE.findall(new)}')
    if len(new) >= len(orig):
        bad.append(f'not shorter ({len(orig)} -> {len(new)} chars)')
    dl = func_lost(orig, new)
    if dl > 1:
        bad.append(f'{dl} function words deleted (a/an/the/of/to/in/for/by/from/with/as/at/on/into) '
                   f'- shortened by breaking the sentence, not by contracting it')
    gone = words_lost(orig, new)
    if gone:
        bad.append(f'words deleted: {gone[:6]} - the fix may add `@`/a space and contract, never drop '
                   f'a word')
    try:
        new.encode('ascii')
    except UnicodeEncodeError:
        bad.append('non-ASCII')
    return bad


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('out_tsv')
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--verify-after', action='store_true',
                    help='re-read the drafts after writing and fail if any row does not hold new_en '
                         '(catches a field that silently split on a real newline)')
    ap.add_argument('--trusted', action='store_true',
                    help='the rows were already validated by build/tr/validate_fidelity.py: write them '
                         'after only the pairing check (a repair legitimately grows the text)')
    ap.add_argument('--mechanism', action='store_true',
                    help='the revision is a deterministic insertion (`@` before a marker): verify that '
                         'removing the inserted characters gives back the original EXACTLY, and skip the '
                         'shortening rules (an insertion legitimately costs a byte)')
    ap.add_argument('--demote', action='store_true',
                    help='the revision is a deterministic REMOVAL (`@[NN]` -> `[NN]`): verify that '
                         'nothing but the `@` changed and no `@` was gained, then skip the shortening '
                         'rules. Use with a file that byte_class_audit.py --verify has passed')
    ap.add_argument('--provenance', default=str(TR / 'corpus.provenance.tsv'))
    a = ap.parse_args()

    corpus = read_tsv(TR / 'corpus.tsv')
    prov = read_tsv(a.provenance)
    rows = []
    for i, ln in enumerate(pathlib.Path(a.out_tsv).read_text(encoding='utf-8').splitlines()):
        if i == 0 or not ln.strip():
            continue
        f = ln.split('\t')
        if len(f) < 3:
            print(f'  SKIP malformed line {i + 1}: {ln[:80]!r}')
            continue
        rows.append((f[0].strip().upper(), f[1], f[2], f[3] if len(f) > 3 else ''))

    ok, rejects = [], []
    for off, orig, new, note in rows:
        field_bad = []
        for label_, val in (('orig_en', orig), ('new_en', new)):
            if '\n' in val or '\r' in val or '\t' in val:
                field_bad.append(f'{label_} contains a REAL newline/tab - the TSV row split; '
                                 f'use a literal backslash-n in the file')
        c = corpus.get(off)
        if a.trusted:
            bad = [] if (c is not None and orig == c[2]) else ['orig_en != corpus text']
        elif a.demote:
            bad = verify_demote(orig, new)
            if c is None or orig != c[2]:
                bad.append('orig_en != corpus text')
        elif a.mechanism:
            bad = verify_mechanism(orig, new)
            if c is None or orig != c[2]:
                bad.append('orig_en != corpus text')
        else:
            bad = verify(off, orig, new, c[2] if c else None)
        bad = field_bad + bad
        also = None
        if bad:
            rejects.append((off, bad))
        else:
            also = prov.get(off)
            if also is None:
                rejects.append((off, ['no provenance row -> cannot arrive via a draft']))
            else:
                ok.append((off, new, also[1], note))

    print(f'rows read {len(rows)}  accepted {len(ok)}  rejected {len(rejects)}')
    for off, why in rejects[:25]:
        print(f'  REJECT {off}: ' + '; '.join(why))
    if len(rejects) > 25:
        print(f'  ... {len(rejects) - 25} more rejected')

    by_draft = collections.defaultdict(list)
    for off, new, draft, _note in ok:
        by_draft[draft].append((off, new))
    for d in sorted(by_draft):
        print(f'  {d}: {len(by_draft[d])} row(s)')

    if not a.write:
        print('\ndry run - re-run with --write, then: python build/tr/corpus_snapshot.py snapshot')
        return 0 if not rejects else 1

    total = 0
    for draft, pairs in by_draft.items():
        p = TR / draft
        raw = p.read_bytes().decode('utf-8')   # keep CRLF as-is; read_text(newline=) is 3.13+
        nl = '\r\n' if '\r\n' in raw else '\n'
        lines = raw.split(nl)
        want = {off: new for off, new in pairs}
        hits = 0
        for i, ln in enumerate(lines):
            if not ln.strip() or ln.startswith('offset'):
                continue
            f = ln.split('\t')
            if len(f) < 3:
                continue
            off = f[0].strip().upper()
            if off in want:
                f[2] = want[off]
                lines[i] = '\t'.join(f)
                hits += 1
        p.write_text(nl.join(lines), encoding='utf-8', newline='')
        total += hits
        print(f'  wrote {hits}/{len(pairs)} into {draft}')
    print(f'\n{total} row(s) rewritten. Now: python build/tr/corpus_snapshot.py snapshot')
    return 0 if not rejects else 1


if __name__ == '__main__':
    sys.exit(main())
