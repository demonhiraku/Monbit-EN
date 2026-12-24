"""Keep a DTE code out of the first byte of a line.

Why: the engine has a dedicated line-start path (the Japanese bodies put 0x1A there - 3923 of our
3951 records have it). A line whose first byte is a DTE code (0xa0-$ff for a 96-code table) is not expanded on that
path; the code byte is drawn as the marker glyph (the '>' cursor seen at 0x23250C line 3, where
"that fine?" came out as "> at fine?").

This is a POST-PASS, not part of the encoder: forcing the rule inside `encode_body` costs one byte per
line, and the fitter then re-cut 682 records to pay for it (dropping whole clauses to save a
character) - see the note in dte_compress.encode_body. Here a row is only re-encoded when the result
still fits its slot: `encode_body_min` returns the SHORTEST line-start-safe encoding (a DP, so a
shifted pairing can win the byte back), otherwise the body is left exactly as the fitter built it.

Usage (inside rec_assemble.sh, between the fit and the write):
    python build/fix_line_starts.py --hex build/tr/dte_out_rec.tsv --fit build/tr/en_all_rec.cfit.tsv \
        --table build/dte_table_rec.bin --out build/tr/dte_out_rec.tsv
"""
import argparse
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import dte_compress as D      # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--hex', required=True)
    ap.add_argument('--fit', required=True)
    ap.add_argument('--table', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()

    table = pathlib.Path(a.table).read_bytes()
    limits = {}
    for line in pathlib.Path(a.fit).read_text(errors='replace').splitlines():
        p = line.split('\t')
        if len(p) >= 3 and p[0].lower().startswith('0x'):
            limits[int(p[0], 16)] = int(p[1])          # src_bytes per record

    out, fixed, too_big = [], [], []
    for line in pathlib.Path(a.hex).read_text(errors='replace').splitlines():
        p = line.split('\t')
        CODE_HI = 0xA0 + (len(pathlib.Path('build/dte_table_rec.bin').read_bytes()) // 2) - 1
        m = re.match(r'\[([0-9a-fA-F]+)\]', p[2]) if len(p) >= 3 else None
        if not m or not p[0].lstrip('-').lower().startswith('0x'):
            out.append(line)
            continue
        off = int(p[0], 16)
        body = bytes.fromhex(m.group(1))
        n = limits.get(off, len(body))
        starts = [0] + [i + 1 for i, b in enumerate(body) if b in (0x0D, 0x1E)]
        # upper bound from the table: 88 codes end at $F7, 96 codes end at $FF
        if not any(k < len(body) and 0xA0 <= body[k] <= CODE_HI for k in starts):
            out.append(line)                          # nothing to do
            continue
        # shortest line-start-safe encoding: a DP, so a shifted pairing can win the byte back
        # ([th][at] -> [t][ha][t] is often the same length). Taken only if the slot can pay for it.
        safe = D.encode_body_min(D.expand(body, table), table)
        if len(safe) <= n:
            p[2] = '[' + safe.hex() + ']'
            fixed.append((hex(off), len(body), len(safe)))
        else:
            too_big.append((hex(off), len(safe), n))
        out.append('\t'.join(p))

    pathlib.Path(a.out).write_text('\n'.join(out) + '\n')
    print(f'line-start-safe: {len(fixed)} record(s) re-encoded '
          f'(net {sum(b - a_ for _, a_, b in fixed):+d} byte(s)); '
          f'{len(too_big)} still do not fit and stay as built')
    if too_big:
        print('  needs shorter English:', too_big[:6])


if __name__ == '__main__':
    main()
