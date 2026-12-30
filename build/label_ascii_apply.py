"""Rewrite label/table rows as literal ASCII: the battle/menu lane has no DTE.

WHY (measured 2026-12-06, session 34): the script interpreter at `$6C1D` serves battle/script text
with two string opcodes and neither expands the 96-code DTE table:

  $FC (`FC lo hi x`, `$6D86`) walks the string to `$FF`; `$6C50` turns each byte into one BAT word
      (`byte + $80`), i.e. `$20-$7E` -> tiles `$A0-$FE` (the ASCII page).
  $FB (`FB lo hi n`, `$6DA3`) calls the 2-byte drawer `$76FE`, where our bank-$68 patch `$C800`
      maps any byte pair with byte0 < $80 to ONE ASCII glyph with stride 1.

A DTE code (`$A0-$FF`) therefore draws garbage on `$FC` (tile `$120-$17F`) or nothing at all on
`$FB` (`$C800` `.blank`: no ink, no pen advance, pointer still steps 2 - silent text loss).

Which rows are labels: a row whose PRISTINE body is a pure SJIS run - even length, every byte
`>= $80`, no `$0D`/`$1A-$1F`/`$1E`, no ASCII. Measured: **322 of 17,202** rows, and all 322 fit as
ASCII (a pure-SJIS slot spends 2 B per glyph, ASCII 1 B; 112 of them land exactly on the slot).

HOW, and why it needs no fitter change: a DTE body IS the plain ASCII stream, just compressed -
`expand(body, table)` gives back exactly what `enc_body(text)` produced. So for a label row the fix
is to expand its body and write that. The fitter only shortens a row when DTE does not fit; for
these rows ASCII always fits, so no text was trimmed and nothing is lost.

Runs after `dte_fit` and `fix_line_starts` (which only EXPANDS line-initial codes) and before
`reinsert` writes the image. The body column is `[hex]` in `dte_out_rec.tsv` - the brackets are
load-bearing: `box_budget` detects a hex column by them, and writing bare hex made it count hex
characters as text (26 cells for a 12-char label, 26 phantom over-budget rows).

  python build/label_ascii_apply.py --hex build/tr/en_all_rec.cfit.tsv --table build/tr/dte_dict_rec96.bin
  python build/label_ascii_apply.py --hex X --table T --report      # measure only, write nothing
"""
import argparse
import pathlib
import sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import dte_compress as D          # noqa: E402

ROOT = HERE.parent
TERM = 0x1B
NUL = 0x00


def parse(line):
    """offset, src_bytes, hex -> (off, n, bytes) or None. The en column may be wrapped in []."""
    f = [x.strip() for x in line.split('\t')]
    if len(f) < 3 or not f[0].lower().startswith('0x'):
        return None
    try:
        return int(f[0], 16), int(f[1]), bytes.fromhex(f[2].strip('[]'))
    except ValueError:
        return None


def pristine_body(image, off, n):
    b = image[off:off + n]
    for i, c in enumerate(b):
        if c in (TERM, NUL):
            return b[:i]
    return b


def is_label_row(body, off=None):
    """ONE classifier: ascii_lane_gate's (s59 - this copy had drifted into a second definition)."""
    import ascii_lane_gate as AL
    return AL.is_label_row(body, off)


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--hex', required=True, help='the fit output TSV (offset, src_bytes, hex)')
    ap.add_argument('--table', required=True, help='the 96-code DTE table the body was encoded with')
    ap.add_argument('--jp', default='build/t2_vwf.bin', help='pristine image, for the label test')
    ap.add_argument('--report', action='store_true', help='measure only')
    a = ap.parse_args()

    table = pathlib.Path(a.table).read_bytes()
    image = pathlib.Path(a.jp).read_bytes()
    path = pathlib.Path(a.hex)
    lines = path.read_text(encoding='utf-8').splitlines()
    out, done, over, marker = [], 0, [], 0
    for line in lines:
        row = parse(line)
        if row is None:
            out.append(line)
            continue
        off, n, body = row
        if not is_label_row(pristine_body(image, off, n), off):
            out.append(line)
            continue
        plain = D.expand(body, table)          # DTE body -> the plain ASCII stream
        if len(plain) > n:
            over.append((off, len(plain), n))
            out.append(line)
            continue
        if any(b >= 0x80 for b in plain):
            marker += 1                        # a runtime marker survived: leave the row alone
            out.append(line)
            continue
        done += 1
        cols = line.split('\t')
        bracketed = cols[2].strip().startswith('[')
        h = plain.hex()
        cols[2] = f'[{h}]' if bracketed else h
        out.append('\t'.join(cols))

    print(f'label rows rewritten as ASCII: {done}')
    if over:
        print(f'  over their slot (left as DTE): {len(over)} -> '
              + ', '.join(f'0x{o:06X} {ln}>{n}' for o, ln, n in over[:8]))
    if marker:
        print(f'  carry a runtime marker (left as DTE): {marker}')
    if not a.report:
        path.write_text('\n'.join(out) + '\n', encoding='utf-8')
        print(f'  -> {path}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
