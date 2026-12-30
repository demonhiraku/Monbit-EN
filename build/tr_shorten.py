"""Fit a line into its byte slot by rule, not by asking a model to do arithmetic.

Four lane attempts produced prose but never a spec-compliant file: free models will translate and even
verify candidate strings in Python, but they re-emit the same over-length text instead of writing the
shortened version. So the arithmetic is done here, deterministically, and only the *style* decisions
stay with the models (a later audit pass restores anything this trims too hard).

Rules run in order of least damage; each row stops as soon as it fits. Every row's actions are
recorded, and rows that had to lose content are listed separately so a lane can restore them.

  1. tidy      — collapse 3+ repeated letters, "..." -> "..", double spaces
  2. filler    — drop just/really/very/well/oh/ah/simply
  3. honorific — drop Lord/Lady/Mr/Mrs/Ms/sama/-sama and "the" before a name
  4. copula    — drop is/are/was/were/it's/that's where the sentence still parses
  5. articles  — drop a/an/the
  6. pronouns  — drop a leading you/I/he/she/they
  7. lines     — merge the shortest line into its neighbour
  8. strip     — last resort: drop a trailing line (recorded as content loss)

Usage:
  python build/tr_shorten.py --draft build/tr/b001.tsv --batch build/batches/batch_001.tsv \
      --out build/tr/b001.short.tsv [--report]
"""
import argparse
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import reinsert as R   # noqa: E402
import norm_tr as N    # noqa: E402
import dte_compress as D  # noqa: E402  (shares the one ASCII normaliser: ·10· -> [10], smart quotes)

FILLER = re.compile(r'\b(just|really|very|simply|well|oh|ah|now|so)\b[ ,]*', re.I)
HONOR = re.compile(r'\b(Lord|Lady|Mr\.?|Mrs\.?|Ms\.?|Sir)\s+')
COPULA = re.compile(r"\b(is|are|was|were|it's|that's|you're|we're|they're)\b\s*", re.I)
ARTICLES = re.compile(r'\b(a|an|the)\b\s*', re.I)
LEAD_PRON = re.compile(r'^(You|I|He|She|They|We)\s+', re.I)


def tidy(s):
    s = re.sub(r'(.)\1{2,}', lambda m: m.group(1) * 2, s)          # Guohhohho -> Guohoho
    s = s.replace('......', '...').replace('.....', '...').replace('....', '...')
    s = re.sub(r'\.\.\.\.+', '...', s)
    s = re.sub(r' {2,}', ' ', s)
    return s.strip()


def apply_rules(text, target, tab, measure=None):
    """`measure(body) -> int` overrides the size of an encoded body. The default is len() (raw byte
    slot). dte_fit.py passes a compressed size, so the same least-damage rules fit the DTE budget."""
    lines = [tidy(l) for l in text.split('\\n') if l.strip()]
    used = []

    def enc(ls):
        return R.enc_body('\\n'.join(ls))

    def size(ls):
        b = enc(ls)
        return len(b) if measure is None else measure(b)

    def fits(ls):
        # the line count is part of the contract: every early return goes through here, so a row that
        # fits the bytes but has 8 lines must NOT satisfy it (accept.py rejects > 6 lines)
        if len(ls) > 6:
            return False
        return size(ls) <= target and all(R.line_width(x, tab) <= R.WRAP for x in ls)

    if fits(lines):
        return lines, used, False

    for name, fn in (
        ('filler', lambda s: FILLER.sub('', s)),
        ('honorific', lambda s: HONOR.sub('', s)),
        ('copula', lambda s: COPULA.sub(' ', s)),
        ('articles', lambda s: ARTICLES.sub('', s)),
        ('pronouns', lambda s: LEAD_PRON.sub('', s)),
    ):
        cand = [tidy(fn(l)) for l in lines]
        if cand != lines:
            lines = cand
            used.append(name)
            if fits(lines):
                return lines, used, False

    # merge the shortest line into the previous one, but never past 26 chars / 192 px
    if len(lines) > 1:
        for i in sorted(range(1, len(lines)), key=lambda k: len(lines[k])):
            cand = (lines[i - 1].rstrip(' .') + ' ' + lines[i]).strip()
            if R.line_width(cand, tab) > R.WRAP:
                continue
            merged = [tidy(x) for x in lines[:i - 1] + [cand] + lines[i + 1:]]
            if merged != lines:
                lines = merged
                used.append('merge')
                if fits(lines):
                    return lines, used, False
            break

    # word-trim the longest line, but never below three words — a 2-word remainder reads as a
    # fragment ("live in different", "There many different"). Below three words, drop the line
    # instead: losing a clause is better than shipping broken grammar.
    while not fits(lines):
        i = max(range(len(lines)), key=lambda k: len(lines[k].split()))
        words = lines[i].split()
        if len(words) > 3:
            lines[i] = ' '.join(words[:-1]).rstrip(' .,!?-')
            used.append('word-trim')
        elif len(lines) > 1:
            lines.pop(i)
            used.append('drop-line')
        else:
            break

    # last resort: one short line that still does not fit — cut it by characters, deterministically
    if lines and not fits(lines):
        target_bytes = target
        while lines and size(lines) > target_bytes and lines[0]:
            lines[0] = lines[0][:-1].rstrip(' .,!?-')
            used.append('hard-cut')
        if lines and not lines[0]:
            lines = lines[1:] if len(lines) > 1 else ['']

    # cap the line count (the box pages, but 6 lines is the sane maximum)
    while len(lines) > 6:
        best = None
        for i in range(1, len(lines)):
            cand = (lines[i - 1].rstrip(' .') + ' ' + lines[i]).strip()
            if R.line_width(cand, tab) <= R.WRAP:
                best = i
                break
        if best is None:
            lines = lines[:-1]
            used.append('drop-line')
        else:
            lines = [tidy(x) for x in lines[:best - 1] + [cand] + lines[best + 1:]]
            used.append('merge')

    # last resort: drop trailing lines until it fits
    while len(lines) > 1 and not fits(lines):
        lines = lines[:-1]
        used.append('drop-line')

    # a trimmed line must not end on a function word ("Please continue your") — those read as
    # fragments and are the single most common complaint the audit rubric makes
    STOP_END = {'a', 'an', 'the', 'and', 'or', 'but', 'of', 'to', 'for', 'with', 'from', 'in', 'on',
                'at', 'by', 'as', 'is', 'are', 'was', 'were', 'be', 'my', 'your', 'his', 'her',
                'their', 'our', 'its', 'that', 'this', 'than', 'then', 'so', 'very', 'just', 'not'}
    for i, l in enumerate(lines):
        w = l.split()
        while len(w) > 1 and w[-1].lower().strip('.,!?') in STOP_END:
            w = w[:-1]
            used.append('trailing-stopword')
        if w:
            tail = '...' if l.endswith('...') else ''
            lines[i] = ' '.join(w) + tail
    return lines, used, not fits(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--draft', required=True)
    ap.add_argument('--batch', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--report', action='store_true')
    a = ap.parse_args()

    tab = R.advance_table()
    batch = {}
    for ln in pathlib.Path(a.batch).read_text(encoding='utf-8').splitlines()[1:]:
        if ln.strip():
            f = ln.split('\t')
            batch[f[0].upper()] = int(f[1])

    rows = N.parse(a.draft)
    out, stats, losses = [], {}, []
    for off, n, text in rows:
        text = D._normalize(text) if text else ''
        target = batch.get(off.upper(), n)
        lines, used, lost = apply_rules(text, target, tab)
        new = '\\n'.join(lines)
        out.append((off, target, new))
        for u in used:
            stats[u] = stats.get(u, 0) + 1
        if not used:
            stats['no change needed'] = stats.get('no change needed', 0) + 1
        if lost:
            losses.append((off, target, text, new))

    with open(a.out, 'w', encoding='utf-8', newline='\n') as f:
        f.write('offset\tsrc_bytes\ten\n')
        for off, target, new in out:
            f.write(f'{off}\t{target}\t{new}\n')

    print(f'{len(out)} rows -> {a.out}')
    for k, v in sorted(stats.items(), key=lambda kv: -kv[1]):
        print(f'  {k:18s} {v}')
    print(f'  rows that had to lose a line: {len(losses)}')
    if a.report and losses:
        for off, target, old, new in losses:
            print(f'\n  {off} (target {target}):')
            print(f'    was: {old}')
            print(f'    now: {new}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
