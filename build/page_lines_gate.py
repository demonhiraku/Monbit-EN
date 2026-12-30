"""page_lines gate (PAGE-FIT-1, s61): no shipped page may draw more than 3 lines.

WHY: the message box draws 3 lines and scrolls 2 per A (notes/engine.md "Box model"); `{1E}` pauses but does not
start a clean box. A page with a 4th line therefore spills it into the next pause: the maintainer's traveler (0X2D1640)
showed a lone "right?" heading a page (tr/s61_indent/fit_s61.md). 146 rows shipped that way, from hard breaks
left by older, narrower wraps. review_fit.check already enforced 3 lines for review lanes; nothing enforced it
on the corpus the disc is built from. `box_budget` checks the 5-line VRAM slot pool, a different limit.

Reads build/tr/en_all_rec.tsv (the text stage's fitted output, the rows the disc encodes) and counts drawn lines
per `{1E}` page with review_fit's own model (`\\n` and `|` break; `{1A}`/`{1B}`/`[1B]`-only lines draw nothing).
Exempt (R-12): rows whose own JP runs a page past 3 lines (event narration, battle text - the box scrolls on JP
too; 29 such rows), and menu description windows (geometry unmeasured). See page_fit.over_row.
Poison self-test: a known 4-line page must be flagged, or the gate exits 2.

Exit 0 = clean, 1 = a page over 3 lines. HARD: the count must be 0.

  python build/page_lines_gate.py [build/tr/en_all_rec.tsv]
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'build/tr'), str(ROOT / 'build')]
import page_fit as P            # noqa: E402  (over(): review_fit's line model)

POISON = "I met a talking stone east in\\nthe hills.\\nStones talking is odd,\\nright?"


def main():
    path = ROOT / (sys.argv[1] if len(sys.argv) > 1 else 'build/tr/en_all_rec.tsv')
    if not P.over(POISON) or P.over(POISON.replace('\\nright?', ' right?')):
        print('page_lines: SELF-TEST FAILED - the 4-line traveler page was not told apart from its 3-line fix')
        return 2
    bad, n = [], 0
    for line in path.read_text(encoding='utf-8').splitlines():
        f = line.split('\t')
        if len(f) < 3 or not f[0].upper().startswith('0X'):
            continue
        n += 1
        if P.over_row(f[0], int(f[1]), f[2]):
            bad.append((f[0], f[2]))
    for off, t in bad[:30]:
        print(f'  {off}: {t[:110]}')
    print(f'page_lines: {"FAIL" if bad else "PASS"} - {len(bad)} of {n} rows have a page over {P.R.BOX_LINES} drawn lines '
          f'(fix: python build/tr/page_fit.py --write OUT.tsv); self-test OK')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
