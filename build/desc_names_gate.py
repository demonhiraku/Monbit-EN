"""desc_names gate (s61 DESC-NAME-1, the maintainer: "Full name alone"): every item description row in
tr/s61_desc/desc_names.py FULL ships with line 1 = the item's full English name and no `@[10]` before it.

WHY: the row drew `@[10]` (the menu name, "Vigor") then the full name -> "Vigor Vigor Moss"
(tr/s61_desc/en_c3.png, the maintainer's state6). A later draft or rewrap that restores the slot fails here.
Poison self-test: the old row text must fail, or exit 2. HARD.

  python build/desc_names_gate.py
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'build/tr/s61_desc'), str(ROOT / 'build/tr'), str(ROOT / 'build')]
import desc_names as D    # noqa: E402


def bad_row(off, text):
    first = text.split('\\n')[0]
    return '@[10]' in text or first != D.FULL[off][1]


def main():
    if not bad_row('0X132F0B', '@[10] Vigor Moss\\nMedicinal moss. Heals [12][15]\\nHP.'):
        print('desc_names: SELF-TEST FAILED')
        return 2
    rows = {}
    for ln in (ROOT / 'build/tr/en_all_rec.tsv').read_text(encoding='utf-8').splitlines():
        f = ln.split('\t')
        if len(f) >= 3 and f[0].upper() in D.FULL:
            rows[f[0].upper()] = f[2]
    bad = [o for o in D.FULL if o not in rows or bad_row(o, rows[o])]
    for o in bad:
        print(f'  {o}: {rows.get(o, "(missing)")[:90]}')
    print(f'desc_names: {"FAIL" if bad else "PASS"} - {len(bad)} of {len(D.FULL)} item description rows do not '
          f'open with the full name; self-test OK')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
