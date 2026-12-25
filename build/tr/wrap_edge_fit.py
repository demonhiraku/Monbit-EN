#!/usr/bin/env python3
"""wrap_edge_fit.py - WRAP-EDGE-1 (s56): re-lay rows the 188-px re-flow pushed over their byte slot.

Lowering the line budget from 192 to 188 px (reinsert.WRAP) moved line breaks in ~470 rows. The DTE
compressor pairs letters across a break differently, so a few rows came out 1-3 bytes larger and the
fitter (rec_assemble step `dte_fit`) would have deleted a word. Cutting words is not allowed (least
cutting), so this tool searches the LAYOUT instead:

  for each row given: every way to break each box's words into <= 5 lines of <= 188 px, words in the
  same order, pages where they are; grade each with the fitter's own measure (fit_repair.measure) and
  keep the most readable layout (breaks after punctuation, no orphan last line, fewer lines) whose
  cost fits the row's slot. Cost and slot are dte_fit's own: the whole body encoded once with
  encode_body_min, against the slot re-derived from build/t2_vwf.bin.

The result is written as a top-ranked manual draft, so `rewrap_corpus` leaves it byte-identical
(it already satisfies the box budget) and the choice survives every re-freeze.

Usage:
  python build/tr/wrap_edge_fit.py --old OLD_CORPUS.tsv --rows 0X233818,0X3C7791 \
      --out build/tr/draft_manual_zzzzzzzzzzzz_s56_wrapedge.tsv
"""
import argparse
import pathlib
import sys

B = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(B))
sys.path.insert(0, str(B / 'tr'))
import rewrap_corpus as RW   # noqa: E402
import fit_repair as FR      # noqa: E402
import dte_compress as D     # noqa: E402
import reinsert as R         # noqa: E402

PUNCT = ('.', ',', '!', '?', ';', ':', '…')


def box_layouts(words, cap=20000, last_lim=None):
    out = []

    def rec(i, acc):
        if len(out) >= cap:
            return
        if i == len(words):
            out.append(list(acc))
            return
        if len(acc) == RW.MAX_LINES:
            return
        line = ''
        for j in range(i, len(words)):
            line = words[j] if j == i else line + ' ' + words[j]
            if RW.width(line) > RW.WRAP:
                break
            if j == len(words) - 1 and last_lim is not None and RW.width(line) > last_lim:
                break                    # the message's last line must leave room for the end run
            acc.append(line)
            rec(j + 1, acc)
            acc.pop()
    rec(0, [])
    return out


def penalty(lines):
    p = sum(0 if l.rstrip().endswith(PUNCT) else 2 for l in lines[:-1])
    p += 6 if len(lines) > 1 and RW.cells(lines[-1].strip()) <= 6 else 0
    p += 2 * len(lines)
    # prefer balanced lines: penalise a line much shorter than the box's widest
    if len(lines) > 1:
        w = [RW.width(l) for l in lines]
        p += sum(1 for x in w[:-1] if x < 0.5 * max(w))
    return p


def fitter_cost(text, table):
    """EXACTLY dte_fit's test (`comp_len(D.enc_body(text)) > n`): the whole body encoded once with the
    line-start-safe encoder. NOT fit_repair.measure, which sums pages + a break cost and disagrees by a
    byte or two (measured s56 on 0x363BF2 / 0x67EC78)."""
    return len(D.encode_body_min(D.enc_body(text), table))


def best_layout(text, limit, tab, table, tail=0):
    lead = RW.SEP if text.startswith(RW.SEP) else ''
    pages = [[l for l in p.split(RW.SEP) if l.strip()] for p in text.replace(RW.PAGE, '\x1e').split('\x1e')]

    def cost(pgs):
        return fitter_cost(lead + RW.PAGE.join(RW.SEP.join(p) for p in pgs), table)

    for pi, lines in enumerate(pages):
        if any(not RW._wordy(l) for l in lines):
            continue
        best = None
        last_lim = RW.WRAP - tail if pi == len(pages) - 1 else None
        for cand in box_layouts(' '.join(lines).split(), last_lim=last_lim):
            trial = list(pages)
            trial[pi] = cand
            n = cost(trial)
            key = (0, penalty(cand), n) if n <= limit else (1, n, penalty(cand))
            if best is None or key < best[0]:
                best = (key, cand)
        if best is not None:
            pages[pi] = best[1]
    out = lead + RW.PAGE.join(RW.SEP.join(p) for p in pages)
    return out, cost(pages)


def best_with_page_shifts(text, limit, tab, table, reach=3, tail=0):
    """best_layout, also trying each {1E} moved up to `reach` words earlier or later (one at a time).
    Page count is unchanged, so the break byte cost is too; only which words share a page moves."""
    lead = RW.SEP if text.startswith(RW.SEP) else ''
    pages = [' '.join(l for l in p.split(RW.SEP) if l.strip()).split()
             for p in text[len(lead):].replace(RW.PAGE, '\x1e').split('\x1e')]
    variants = [pages]
    for b in range(len(pages) - 1):
        for d in range(-reach, reach + 1):
            if d == 0:
                continue
            a_, b_ = pages[b], pages[b + 1]
            if d < 0 and len(a_) > -d:
                nv = pages[:b] + [a_[:d], a_[d:] + b_] + pages[b + 2:]
            elif d > 0 and len(b_) > d:
                nv = pages[:b] + [a_ + b_[:d], b_[d:]] + pages[b + 2:]
            else:
                continue
            variants.append(nv)
    best = None
    for v in variants:
        # seed each page as one over-long line; best_layout re-breaks every box from its words
        seed = lead + RW.PAGE.join(' '.join(p) for p in v)
        t, n = best_layout(seed, limit, tab, table, tail)
        lines = [l for pg in t.replace(RW.PAGE, '\x1e').split('\x1e') for l in [pg]]
        if any(len([x for x in pg.split(RW.SEP) if x.strip()]) > RW.MAX_LINES for pg in lines):
            continue
        if any(RW.width(x) > RW.WRAP for x in t.replace(RW.PAGE, RW.SEP).split(RW.SEP)):
            continue                     # a page whose words cannot be laid out at all
        key = (0, penalty([l for l in t.replace(RW.PAGE, RW.SEP).split(RW.SEP) if l.strip()]), n) \
            if n <= limit else (1, n, 0)
        if best is None or key < best[0]:
            best = (key, t, n)
    return best[1], best[2]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--old', required=True, help='the corpus before WRAP-EDGE-1 (each row there fitted)')
    ap.add_argument('--new', default=str(B / 'tr/corpus.tsv'))
    ap.add_argument('--rows', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    tab, table = R.advance_table(), RW.TABLE.read_bytes()
    load = lambda p: {l.split('\t')[0].upper(): l.split('\t') for l in
                      pathlib.Path(p).read_text(encoding='utf-8').splitlines()[1:]}
    old, new = load(a.old), load(a.new)
    # The real slot, re-derived from the image exactly as fit_repair does (src_bytes can be stale).
    import bisect
    img = (B / 't2_vwf.bin').read_bytes()
    order = sorted(r['off'] for r in D.read_rows(str(B / 'tr/en_all_rec.tsv')))

    def slot_of(k):
        o = int(k, 16)
        i = bisect.bisect_right(order, o)
        real, _t = R.slot_spec(img, o, order[i] if i < len(order) else None)
        return real if real is not None else int(new[k][1])

    tails = RW.tail_px_map(list(new))
    rows, bad = [], 0
    for k in [x.strip().upper() for x in a.rows.split(',') if x.strip()]:
        limit = slot_of(k)              # the fitter's slot, from the image
        tail = tails.get(k, 0)
        text, n = best_layout(new[k][2], limit, tab, table, tail)
        if n > limit:
            text, n = best_with_page_shifts(new[k][2], limit, tab, table, tail=tail)
        if RW.words(text) != RW.words(new[k][2]):
            raise SystemExit(f'{k}: word multiset changed - refusing')
        if any(RW.width(l) > RW.WRAP for l in text.replace(RW.PAGE, RW.SEP).split(RW.SEP)):
            raise SystemExit(f'{k}: a line is over {RW.WRAP} px - refusing')
        drawn = [l for l in text.replace(RW.PAGE, RW.SEP).split(RW.SEP) if l.strip()]
        if drawn and RW.width(drawn[-1]) + tail > RW.WRAP:
            raise SystemExit(f'{k}: the last line + its {tail}-px end run is over {RW.WRAP} px - refusing')
        ok = n <= limit
        bad += not ok
        print(f'{k}  cost {n} (slot {limit})  {"OK " if ok else "OVER"}  {text}')
        rows.append((k, new[k][1], text))
    with open(a.out, 'w', encoding='utf-8', newline='\n') as f:
        f.write('# WRAP-EDGE-1 (s56): layouts chosen by build/tr/wrap_edge_fit.py - 188 px lines that still\n'
                '# fit their slot (no word changed). Re-run the tool rather than editing by hand.\n')
        f.write('offset\tsrc_bytes\ten\n')
        for k, n, t in rows:
            f.write(f'{k}\t{n}\t{t}\n')
    print(f'{len(rows)} rows -> {a.out}; {bad} still over')
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main())
