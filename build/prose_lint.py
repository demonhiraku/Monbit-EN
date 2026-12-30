"""Prose lint for the translated corpus — the writing pass as a measurable gate.

Why: the box budget (GATE-1) says how much text a line may hold; this says whether the text
deserves the space. Every rule here is from the `humanizer` skill's list of AI-writing tells,
filtered to what is (a) objectively detectable and (b) worth cells in a 27-cell box. Cutting
filler and hedging is not only better prose, it is how overspill gets smaller without losing
meaning.

Usage
  python build/prose_lint.py                       # report + build/tr/prose_lint.tsv
  python build/prose_lint.py --fail-on filler,orphan   # gate mode for the build chain
Exit: 0 unless --fail-on is given and a listed rule fires.
"""
import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / 'build/tr/en_all_rec.tsv'
OUT = ROOT / 'build/tr/prose_lint.tsv'
# A word-level memory of the corpus. `dropped_word` is the only rule here that needs a REFERENCE: every
# other rule can be judged from one row alone, but "did this rewrite delete a word" cannot - measured
# 2026-12-05, a lane cut "by a curse from the sea!" to " curse sea!" and passed every structural check,
# including a fact-level fidelity review. The baseline is that reference: offset -> the words the row
# carried when the baseline was taken. Refresh it only when a loss is deliberate and reviewed.
BASELINE = ROOT / 'build/tr/word_baseline.tsv'

# Humanizer patterns 7 / 23 / 24 / 26 / 14 / 19, kept to unambiguous, greppable forms.
RULES = {
    'filler': [
        r'\bin order to\b', r'\bdue to the fact\b', r'\bat this point in time\b',
        r'\bin the event that\b', r'\bit is important to note\b', r'\bhas the ability to\b',
        r'\bin spite of the fact\b', r'\bfor the purpose of\b',
    ],
    'hedge': [
        r'\bperhaps\b', r'\bpossibly\b', r'\bit seems\b', r'\bsomewhat\b', r'\barguably\b',
        r'\bI think\b', r'\bI believe\b', r'\bkind of\b', r'\bsort of\b',
    ],
    'ai_vocab': [
        r'\bdelve\b', r'\btapestry\b', r'\btestament\b', r'\bshowcase\b', r'\bunderscor\w+\b',
        r'\bpivotal\b', r'\bintricat\w+\b', r'\bvibrant\b', r'\bleverage\b',
        r'\bat the end of the day\b', r'\bwhen it comes to\b', r'\bin a world where\b',
    ],
    'emdash': [r'[\u2014\u2013]'],
    'curly': [r'[\u2018\u2019\u201c\u201d]'],
    'dbl_space': [r'  +'],
    'shout': [r'\b[A-Z]{4,}\b'],          # ALL-CAPS words of 4+ letters
    'repeated_punct': [r'[!?]{2,}'],       # "!!" "??"
    # A ZERO-WIDTH tag glued between two words: `OK{1A}I'll` draws as `OKI'll`. `{1A}` costs a byte
    # but no glyph and no advance, so the words collide. Measured 2026-12-05: 398 rows. This runs on
    # `prose` (newlines already turned into spaces), so the harmless `\n{1A}` indent CANNOT match.
    'glued_tag': [r'[A-Za-z0-9]\{1A\}[A-Za-z0-9]'],
    # An in-band note left by a truncating draft pass (`[wide 31 - cut 5]`, `[over 12 - cut 12]`):
    # these were DRAWN IN-GAME on 31 records before WRITE-2. Never let one reach a build again.
    'editorial': [r'\[(?:wide|over|cut)\b'],
    # A BARE `[NN]` - two digits in brackets with no `@` - is not markup: it is a lane's guess at a
    # variable and it DRAWS as literal text (`[15][10][10] gold`). The count that started this rule
    # (260) was mostly a false positive: see below. The
    # The legitimate call form is `@[10]`. But `[NN]` is ALSO the raw-byte passthrough
    # (`dte_compress.enc_body`: "[hex] raw"), and the disassembly proves 0x10..0x1F are glyph/control
    # bytes, not markers: $746B branches 0x10..0x19 to `f9=$82, f8=$3F+code` (digits ０..９), $748C
    # sends 0x1A..0x1F to the six-entry table at $750C, and `[1B]` is the in-string terminator (9,567
    # rows). So only 0x20+ is a raw byte nobody writes by hand - that is the defect this rule names.
    'bare_marker': [r'(?<!@)\[[2-9][0-9A-Fa-f]\]'],
}
GLYPH = {0x1A: ' ', 0x1B: '!', 0x1C: '?', 0x1D: '-', 0x1E: '|', 0x1F: ']'}

# A missing space at an MT word join (`WellYou're`, `he..Lost`, `?You've`). High precision only:
# a lower->Upper transition inside a word, or sentence punctuation followed by a capitalised word.
# Repeated-syllable tokens (laughter: GooGoo, GuGu, BuhBuh) are skipped; a stutter like `G...Gheel`
# is skipped when the letter before the ellipsis repeats the next word's initial. This cannot see
# `Wellthe`/`Godprotect` (no case change, both halves lowercase) - that needs a dictionary split and
# is a known blind spot of this informational rule.
_JOIN1 = re.compile(r'[a-z][A-Z][a-z]+')
_JOIN2 = re.compile(r'[.!?][A-Z][a-z]+')
_TOKEN = re.compile(r"[A-Za-z']+")
_REPEAT = re.compile(r'^(.{2,4})\1+$', re.I)


def _strip_markup(s):
    """Drop @[NN], {..} and [hex] tokens so a join across markup is still visible."""
    return re.sub(r'@\[\d+\]|\{[^}]*\}|\[[^\]]*\]', ' ', s)


def word_joins(line):
    """(kind, witness) missing-space candidates in one drawn line."""
    out = []
    for m in _JOIN1.finditer(line):
        tm = _TOKEN.search(line, m.start() - 1)
        tok = tm.group(0) if tm else m.group(0)
        if not _REPEAT.match(tok):
            out.append(('camel', m.group(0)))
    for m in _JOIN2.finditer(line):
        st = m.start()
        if st >= 2 and line[st - 2:st] == '..' and line[st - 3:st - 2].lower() == m.group(0)[1].lower():
            continue                      # G...Gheel: a stutter, not a join
        out.append(('punct', m.group(0)))
    return out


def cells(s):
    """Cell count of a drawn line: @[NN] and {1A}..{1F} are one cell each."""
    s = re.sub(r'@\[\d+\]', 'X', s)
    s = re.sub(r'\{1[ABCDEF]\}', 'X', s)
    return len(s)


_MARKUP = re.compile(r'@?\[[0-9A-Fa-f]{2}\]|\{1[ABCDEF]\}')


def _words(s):
    """The row's words, normalised so a REWRAP is never a loss and a CONTRACTION is never a loss.

    `\\n` is whitespace (a moved line break is not a deleted word), `{1A}`/`@[NN]` are zero-width, and
    a token containing an apostrophe folds the words it contracted ("do not" -> "don't").
    """
    s = s.replace('\\n', ' ').replace('\n', ' ')
    s = _MARKUP.sub(' ', s)
    return [w.lower() for w in re.findall(r"[A-Za-z]+", s)]


def dropped_words(prev, now):
    """Words present in `prev` (the baseline) and gone from `now`, ignoring contracted folds."""
    left = {}
    for w in _words(now):
        left[w] = left.get(w, 0) + 1
    folded = [t for t in now.lower().split() if "'" in t]
    gone = []
    for w in _words(prev):
        if left.get(w, 0) > 0:
            left[w] -= 1
        elif len(w) > 1 and not any(w in t for t in folded):
            gone.append(w)
    return gone


def load_baseline(path):
    out = {}
    p = Path(path)
    if not p.exists():
        return out
    for ln in p.read_text(encoding='utf-8').splitlines():
        f = ln.split('\t')
        if len(f) >= 2 and f[0].strip():
            out[f[0].strip().upper()] = f[1]
    return out


def load():
    rows = []
    for ln in WORK.read_text(encoding='utf-8', errors='replace').splitlines():
        f = ln.split('\t')
        if len(f) < 3 or not f[1].isdigit():
            continue
        rows.append((f[0], '\t'.join(f[2:])))
    return rows


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--fail-on', default='', help='comma list of rule names that must be zero')
    ap.add_argument('--baseline', default=str(BASELINE), help='word baseline for dropped_word')
    ap.add_argument('--write-baseline', action='store_true',
                    help='refresh the baseline from the CURRENT corpus (only when a loss is reviewed)')
    a = ap.parse_args()

    rows = load()

    if a.write_baseline:
        bp = Path(a.baseline)
        bp.parent.mkdir(parents=True, exist_ok=True)
        with bp.open('w', encoding='utf-8', newline='\n') as fh:
            fh.write('offset\twords\n')
            for off, en in rows:
                fh.write(f'{off}\t{" ".join(_words(en))}\n')
        print(f'-> {bp.relative_to(ROOT) if str(bp).startswith(str(ROOT)) else bp} ({len(rows)} rows)')
        return 0

    base = load_baseline(a.baseline)
    hits = {k: 0 for k in RULES}
    hits['word_join'] = 0
    hits['dropped_word'] = 0
    orphan = 0
    flagged = []
    for off, en in rows:
        body = en.replace('\\n', '\n')
        lines = body.split('\n')
        prose = body.replace('\n', ' ')
        facts = []
        detail = ''
        for name, pats in RULES.items():
            for p in pats:
                if re.search(p, prose):
                    hits[name] += 1
                    facts.append(name)
                    break
        last = lines[-1]
        # A pure-markup line ({1A}, [1B], @[10]) is structural, not an orphan word line.
        bare = re.sub(r'\{[^}]*\}|\[[^\]]*\]', ' ', last)
        if len(lines) > 1 and cells(last) <= 2 and last.strip() and re.search(r'[A-Za-z0-9]', bare):
            orphan += 1
            facts.append('orphan')
        prev = base.get(off.upper())
        if prev is not None:
            gone = dropped_words(prev, en)
            if gone:
                hits['dropped_word'] += 1
                facts.append('dropped_word')
                detail = ' '.join(gone[:6])          # WHICH words vanished - the useful part
        joins = [w for line in lines for w in word_joins(_strip_markup(line))]
        if joins:
            hits['word_join'] += 1
            facts.append('word_join')
        # normalise for counting only: em dash / curls also cost or confuse cells
        normal = re.sub(r'[\u2014\u2013]', '-', re.sub(r'[\u2018\u2019]', "'",
                 re.sub(r'[\u201c\u201d]', '"', body)))
        if normal != body:
            facts.append('nonascii_punct')
        if facts:
            flagged.append((off, ','.join(sorted(set(facts))),
                            max(cells(l) for l in lines), body.replace('\n', ' / ')[:90], detail))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open('w', encoding='utf-8', newline='\n') as fh:
        fh.write('offset\trules\twidest_line_cells\tbody\tdetail\n')
        for r in flagged:
            fh.write('\t'.join(str(x) for x in r) + '\n')

    print(f'rows checked: {len(rows)}   baseline: {len(base)} row(s)')
    for k in list(RULES) + ['orphan', 'word_join', 'dropped_word']:
        n = orphan if k == 'orphan' else hits[k]
        print(f'  {k:15} {n:5} row(s)')
    print(f'  {"TOTAL flagged":15} {len(flagged):5} row(s)  -> {OUT.relative_to(ROOT)}')

    bad = [k.strip() for k in a.fail_on.split(',') if k.strip()]
    if bad:
        fired = [k for k in bad if (orphan if k == 'orphan' else hits.get(k, 0))]
        if fired:
            print(f'FAIL: prose rules fired: {", ".join(fired)}')
            return 1
        print(f'PASS: none of the required rules fired ({", ".join(bad)})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
