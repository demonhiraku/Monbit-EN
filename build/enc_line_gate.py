"""Gate: every encoded line fits the 26-byte line budget in the shipped stream.

WHY THIS REPLACED `line_chars_gate.py` (retraction, 2026-12-05)
  `line_chars_gate.py` counted SOURCE characters per line, `@[NN]` markup included, and compared them to 27.
  That measured nothing:
    - 2,374 was an artifact of counting markup as text; strip `@[NN]` and it is 1,051, and `box_budget.cells()`
      already strips markup and gates 27 cells / 192 px, which every one of those lines passes.
    - The binding quantity is the **encoded** byte length, and something upstream already holds it to 26:
      measured on `build/tr/dte_out_rec.tsv`, 32,557 encoded line segments split on both terminators (`0x0D`
      and `0x1E`) give **max = 26 bytes, 0 over budget**.
  So the claim "2,374 lines overflow the line slot" was false, and with it the idea that slot overflow explains
  the L1 strip. This gate keeps the invariant that actually holds, so the day a rewrap, a DTE change or a
  hand-edit pushes a line to 27 bytes, it fails.

WHAT IT READS
  `build/tr/dte_out_rec.tsv` — `offset / src_bytes / [hex]`, the encoded stream. Splits each record's hex on
  0x0D (line) and 0x1E (page), and takes the byte length of every non-empty segment.

USAGE
  python build/enc_line_gate.py
  python build/enc_line_gate.py --ratchet build/gate_baselines.json
  python build/enc_line_gate.py --ratchet build/gate_baselines.json --update-baseline
  python build/enc_line_gate.py --selftest
EXIT 0 = no line over budget, 1 = a line is over (or selftest fails).
"""
import argparse
import collections
import json
import pathlib
import re
import sys

BUDGET = 26
DEFAULT_TABLE = 'build/tr/dte_out_rec.tsv'


def encoded_lines(table):
    """-> list of (offset, length) for every encoded line segment."""
    out = []
    for i, ln in enumerate(pathlib.Path(table).read_text(encoding='utf-8', errors='replace').splitlines()):
        if i == 0 or not ln.strip():
            continue
        f = ln.split('\t')
        if len(f) < 3:
            continue
        try:
            blob = bytes.fromhex(re.sub(r'[^0-9a-fA-F]', '', f[2]))
        except ValueError:
            continue
        for seg in re.split(rb'[\r\x1e]', blob):
            if seg:
                out.append((f[0], len(seg)))
    return out


def over(table, budget=BUDGET):
    return [r for r in encoded_lines(table) if r[1] > budget]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--table', default=DEFAULT_TABLE)
    ap.add_argument('--budget', type=int, default=BUDGET)
    ap.add_argument('--ratchet', default=None)
    ap.add_argument('--update-baseline', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        import tempfile
        tmp = pathlib.Path(tempfile.gettempdir()) / '_enc_line_selftest.tsv'
        # P1: 27 encoded bytes must be caught.  P2: 26 must not.  P3: a page break resets the count.
        ok_bytes = 'ab' * 26
        bad_bytes = 'ab' * 27
        split_case = 'ab' * 20 + '1e' + 'ab' * 20   # 20 + page break + 20 -> both legal
        tmp.write_text('offset\tsrc\ten\n'
                       f'0x1\t1\t[{ok_bytes}]\n0x2\t1\t[{bad_bytes}]\n0x3\t1\t[{split_case}]\n',
                       encoding='utf-8', newline='\n')
        hits = over(tmp, 26)
        caught = len(hits) == 1 and hits[0][0] == '0x2'
        print(f"{'ok  ' if caught else 'FAIL'} selftest: 27-byte line caught={len(hits)==1}, "
              f"26-byte line exempt={all(h[0] != '0x1' for h in hits)}, "
              f"page break splits not merged={all(h[0] != '0x3' for h in hits)}")
        return 0 if caught else 1

    bad = over(a.table, a.budget)
    total = len(encoded_lines(a.table))
    print(f'encoded line segments in {a.table}: {total}   budget {a.budget} bytes   over: {len(bad)}')
    if bad:
        dist = collections.Counter(h[1] for h in bad)
        print('  distribution:', dict(sorted(dist.items())))
        print('  worst:', sorted(bad, key=lambda x: -x[1])[:6])

    if a.update_baseline:
        p = pathlib.Path(a.ratchet)
        d = json.loads(p.read_text(encoding='utf-8'))
        d.setdefault('_enc_line_doc',
                     'encoded lines (0x0D/0x1E terminated) longer than the 26-byte budget in the shipped stream. '
                     'Replaces line_chars, which counted source characters including @[NN] markup and measured '
                     'a limit that does not exist.')
        d['enc_line'] = len(bad)
        p.write_text(json.dumps(d, indent=1) + '\n', encoding='utf-8', newline='\n')
        print(f'\nbaseline enc_line = {len(bad)} written to {p}')
        return 0

    if a.ratchet:
        base = json.loads(pathlib.Path(a.ratchet).read_text(encoding='utf-8')).get('enc_line')
        if base is None:
            print('\nno enc_line baseline yet - run --update-baseline once')
            return 0
        if len(bad) > base:
            print(f'\nFAIL enc_line: {len(bad)} lines over {a.budget} bytes, baseline {base}')
            return 1
        print(f'\nenc_line {len(bad)} <= baseline {base}')
        return 0

    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
