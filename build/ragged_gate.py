"""ragged_breaks gate (s61, the maintainer): no field-dialogue line breaks mid-clause when the whole next line fits on it.

WHY: rows kept hard breaks from narrower wraps or from the JP's own short lines, so the box drew
"Feed the / dragon / lots of Dora fruit." (0X3E54EF) and "See / others?". 300 field rows were joined in s61
(tr/page_fit_s61/page_fit_s61.md). Scope and rule: build/tr/ragged_scan.py (rows whose JP opens with {1E}; a
capitalised next line joins only after a word that cannot end a phrase, so "Avalanche / Be careful!" stays; the
row's end mark counts against its last line, as in rewrap_corpus).
Poison self-test: the maintainer's example must be flagged and its joined form must pass, or exit 2.

Exit 0 = clean, 1 = a ragged break. HARD: the count must be 0.

  python build/ragged_gate.py
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'build/tr'), str(ROOT / 'build')]
import battle_box           # noqa: E402
import ragged_scan as G    # noqa: E402

POISON = 'Please, Monbit. Feed the\\ndragon\\nlots of Dora fruit.'


def main():
    if not G.ragged(POISON) or G.ragged(G.join_ragged(POISON)) or not G.ragged('Avalanche\\nBe careful!') == []:
        print('ragged_breaks: SELF-TEST FAILED')
        return 2
    bad, field = [], G.P.RW.WRAP
    for o, n, t, tail in G.field_rows(with_tail=True):
        G.P.RW.WRAP = battle_box.PX if int(str(o), 16) in battle_box.rows() else field    # the box this row is drawn in
        if G.ragged(t, tail):
            bad.append((o, t))
    G.P.RW.WRAP = field
    for o, t in bad[:30]:
        print(f'  {o}: {t[:110]}')
    print(f'ragged_breaks: {"FAIL" if bad else "PASS"} - {len(bad)} field row(s) break mid-clause where the next line '
          f'fits (fix: ragged_scan.join_ragged); self-test OK')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
