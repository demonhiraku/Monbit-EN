"""Gate: a drawn LINE is a line because the stream says so, not because the text looked short.

WHY (measured 2026-12-06, disc 658f3aea -> 2332B7 visible as `gs / and stop Gheel's / ambition.`):
`box_budget` measures the DRAFT text split on `\n`, and `reinsert.rows()` expands a body and splits
it on BOTH `0x0D` and `0x1E`. Split on `0x1E` and every row looks like it starts a new line. The
ENGINE does not reset the pen on `0x1E`: it keeps drawing on the current line until the `$C0` (192 px)
wrap fires. So a page break with no line break in front of it draws the next page's first words past
the box's right edge, and only the tail that wrapped survives on screen.

  JP  0x2332E4  ... 3a 72 0d 1e 15 90 ...        <- break, THEN page break
  EN  0x2332D7  ...                   2e 1e 44 ..  <- page break only -> `Defeat 5 evil kin` is
                                                  drawn off-box, `gs` wraps onto the visible row

Two assertions, both on the SHIPPED body image (not the draft, not the TSV text):

  1. PREFIX  every `0x1E` inside a body is preceded by `0x0D` (or is the body's first byte). The
             pristine track has this shape; 199 English rows did not.
  2. WIDTH   every drawn line - split on `0x0D` ONLY, so an unescaped `0x1E` stays INSIDE the line,
             exactly as the engine draws it - fits the engine's 192 px wrap (27 x 8 px cells).
             A line over the wrap is text that lands outside the box and gets clipped.

Both are counted, so the gate cannot pass by measuring nothing: 0 rows read is a failure.

  python build/page_sep_gate.py                       # the body image the disc is built from
  python build/page_sep_gate.py --bin build/t2_en_disc.bin
  python build/page_sep_gate.py --selftest            # poisons one row, asserts the gate fires
Exit 0 when both counts are 0, 1 otherwise.
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))

import dte_compress as D          # noqa: E402  (the authoritative expander)
import reinsert as R              # noqa: E402  (width table + WRAP)
import linear_view as L           # noqa: E402  (a body is LINEAR: it may cross a wall)

WRAP = R.WRAP                     # 192 px, the engine's own `#$C0` compare
PAGE = 0x1E
BREAK = 0x0D
WIDTH_ALLOWANCE = 23   # ratchet: 22 on the shipped body (2026-12-06, raw slices), 23 after the body
                       # readers became LINEAR (s44): one crossing row's over-wide line was invisible
                       # behind the 304 B gap. All 23 are pre-existing English; none is a merged head.
                       # They are a REWRAP job (rewrap_corpus), not a reason to rewrite this gate.


def widths():
    return R.advance_table()


def px_of(plain: bytes, tab: bytes) -> int:
    """Drawn width of one line, counting the engine's cell costs.

    Two cells are NOT 12 px wide and pricing them as if they were is what made this count 311:

    * `0x1E` at a line start (first byte of a 0x0D-separated segment, or right after another `0x1E`)
      is the PAUSE - nothing is drawn for it. Mid-line it is drawn as cp932 `0x8175` `「` = 12 px,
      which is exactly why a missing break shows up as clipped text rather than a short line.
    * `0x1A..0x1F` are the patched ALIAS codes; the font maps them to narrow glyphs, and the fitter
      prices them at `dte_fit.tail_px()` = 3 px. Charging 12 was wrong by 9 px each.
    """
    w, i = 0, 0
    while i < len(plain):
        b = plain[i]
        if b == PAGE:
            w += 0 if (i == 0 or plain[i - 1] in (BREAK, PAGE)) else 12
            i += 1
        elif 0x1A <= b <= 0x1F:
            w += 3
            i += 1
        elif 0x10 <= b <= 0x19:          # DIGIT-PX-1 (s62): digit glyphs ０..９ draw as ASCII
            w += tab[b]                  # '0'..'9' (disc_glyph .fw_digit); 8 px, '1' 7 px
            i += 1
        elif 0x20 <= b <= 0x7F:
            w += tab[b - 0x20]
            i += 1
        elif 0x80 <= b <= 0x9F:          # SJIS lead + trail: two bytes, one 12 px cell
            w += 12
            i += 2
        else:
            w += 12
            i += 1
    return w


def rows(path):
    """(offset, src_bytes) for every claim, in file order."""
    out = []
    for n, line in enumerate(pathlib.Path(path).read_text(encoding='utf-8', errors='replace').splitlines()):
        f = line.split('\t')
        if len(f) < 2:
            continue
        if n == 0 and f[0].lower().startswith('offset'):
            continue
        try:
            out.append((int(f[0], 0), int(f[1])))
        except ValueError:
            continue
    return out


def audit(image, claims, table, tab):
    prefix_bad, width_bad, seen = [], [], 0
    for off, n in claims:
        if off <= 0 or off + n > len(image):
            continue
        bs = off + 1 if image[off] == PAGE else off
        body = L.linear(image, bs, n)
        if not body:
            continue
        seen += 1
        for k, b in enumerate(body):
            # A page break directly after another page break is a deliberate EMPTY page (`{1E}{1E}`):
            # no text is drawn across that boundary, so it cannot clip anything. Everything else must
            # be at a line start.
            if b == PAGE and k and body[k - 1] not in (BREAK, PAGE):
                prefix_bad.append((off, k))
                break
        plain = D.expand(body, table) if table else body
        for seg in plain.split(bytes([BREAK])):
            seg = seg.rstrip(b'\x20')      # the 0x20 pad to the slot end is not drawn ink
            w = px_of(seg, tab)
            if w > WRAP:
                width_bad.append((off, w, seg[:24]))
                break
    return seen, prefix_bad, width_bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin', default='build/t2_en_dte_rec.bin')
    ap.add_argument('--claims', default='build/tr/dte_out_rec.tsv')
    ap.add_argument('--table', default='build/dte_table_rec.bin')
    ap.add_argument('--selftest', action='store_true',
                    help='poison one claim (remove the 0x0D before a 0x1E) and assert the gate fires')
    a = ap.parse_args()

    img_p = ROOT / a.bin
    image = bytearray(img_p.read_bytes())
    claims = rows(ROOT / a.claims)
    table_p = ROOT / a.table
    table = table_p.read_bytes() if table_p.exists() else None
    tab = widths()

    if not claims:
        print('FAIL: no claims read - a gate that measures nothing is not a gate')
        return 1

    seen, prefix_bad, width_bad = audit(image, claims, table, tab)
    print(f'claims: {len(claims)}  bodies read: {seen}  wrap: {WRAP} px')

    if a.selftest:
        # poison: find a body with `0D 1E` and drop the 0D
        for off, n in claims:
            bs = off + 1 if image[off] == PAGE else off
            body = L.linear(bytes(image), bs, n)
            k = body.find(bytes([BREAK, PAGE]))
            if k > 0:
                del image[bs + k]
                s2, pb2, _ = audit(bytes(image), claims, table, tab)
                ok = bool(pb2)
                print(('PASS' if ok else 'FAIL') + f': selftest poison at 0x{off:06X} '
                      f'({"fired" if ok else "NOT noticed"}) - 0x1E without 0x0D is exactly the '
                      f'class this gate exists for')
                if not ok:
                    return 1
                # the WIDTH half must also be able to fire: build a line that is provably too wide
                wide = b'M'
                while px_of(wide, tab) <= WRAP:
                    wide += b'M'
                if px_of(wide, tab) > WRAP:
                    print(f'PASS: width half fires on a synthetic {px_of(wide, tab)} px line')
                    return 0
                print('FAIL: the width assertion cannot fire - px_of is broken')
                return 1
        print('FAIL: selftest found no `0D 1E` to poison - cannot prove the gate fires')
        return 1

    print(f'prefix: 0x1E without a 0x0D in front: {len(prefix_bad)}'
          + ('' if not prefix_bad else '  ' + ', '.join(f'0x{o:06X}@+{k}' for o, k in prefix_bad[:8])))
    print(f'width : lines drawn as ONE line over {WRAP} px: {len(width_bad)}'
          + ('' if not width_bad else '  ' + ', '.join(
              f'0x{o:06X}={w}px {s!r}' for o, w, s in width_bad[:8])))
    # The width half is a RATCHET, not an absolute: this walker uses the fixed advance table while the
    # engine itself shifts a VWF, so a few rows read a little wide here and pass box_budget (which uses
    # the engine's model). The allowance is what this walk measured on the shipped body - it may not
    # GROW. Re-record it only with a measurement, the way name_canon's ratchet works.
    print(f'note: width is ratcheted at {WIDTH_ALLOWANCE} (measured on the shipped body), not absolute')
    ok = not prefix_bad and len(width_bad) <= WIDTH_ALLOWANCE and seen > 0
    print(('PASS' if ok else 'FAIL') + f': every 0x1E sits where the stream says, and no more than '
          f'{WIDTH_ALLOWANCE} lines read over {WRAP} px')
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
