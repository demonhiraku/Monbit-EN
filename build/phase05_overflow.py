"""Phase 0.5 overflow measurement (rewrite_plan.md "Phase 0.5"): how far does natural, freshly
translated English overflow the pristine slots of one scene?

Read-only. Writes one TSV; touches no corpus, ledger, image or disc.

For every row of the fresh-EN input (offset, speaker, en_fresh with `{1E}` marking where the
translator wants a pause) this measures, with the SHIPPED pipeline's own models:

  * src_bytes  - `reinsert.slot_spec` on `build/t2_vwf.bin` (the image dte_fit sizes slots from), with
                 the next-offset rule taken from the whole corpus, exactly as `dte_fit` does;
  * layout     - greedy word wrap at `reinsert.WRAP` (188 px) priced by `rewrap_corpus.width`
                 (name slots priced per row by `rewrap_corpus.set_row`), the pristine end run's px
                 charged on the last line, pages of at most `dte_fit.FILL` = 3 drawn lines (gate
                 `page_lines`), translator pauses kept as page starts; then `rewrap_corpus.reflow_best`
                 against the slot (word-preserving break shifts only - no word is ever cut);
  * enc_bytes  - `rewrap_corpus.encoded_len` = `dte_compress.encode_body_min(enc_body(text))` with the
                 shipped 96-code table `build/dte_table_rec.bin` (fixed dictionary, see caveat in
                 build/tr/phase05_overflow.md);
  * the same numbers for the current shipped EN of the row (`build/tr/corpus.tsv`) as a calibration:
    the shipped rows were fitted to these slots, so they must come out <= src_bytes.

  python build/phase05_overflow.py [--fresh build/tr/phase05_fresh_en.tsv] [--out build/tr/phase05_overflow.tsv]
"""
import argparse
import bisect
import csv
import pathlib
import statistics
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'build')]
import reinsert as R            # noqa: E402
import linear_view as L         # noqa: E402
import dte_fit as F             # noqa: E402
import rewrap_corpus as W       # noqa: E402

SEP, PAGE = F.SEP, F.PAGE
FREE_RELOC = 22 * 8192          # card-RAM banks $6A-$7F (rewrite/free_bank_sweep.md)


def read_tsv(path):
    with open(path, encoding='utf-8', newline='') as fh:
        return list(csv.DictReader(fh, delimiter='\t', quoting=csv.QUOTE_NONE))


def wrap(words, limit):
    lines, cur = [], ''
    for w in words:
        cand = w if not cur else cur + ' ' + w
        if cur and W.width(cand) > limit:
            lines.append(cur)
            cur = w
        else:
            cur = cand
    if cur:
        lines.append(cur)
    return lines


def layout(en, tail):
    """Natural English -> drawn layout: 188 px lines, <= 3 lines a page, translator pauses kept."""
    paras = [p.split() for p in en.split(PAGE)]
    pages = []
    for k, words in enumerate(paras):
        lines = wrap(words, R.WRAP)
        if k == len(paras) - 1 and lines and W.width(lines[-1]) + tail > R.WRAP:
            # the pristine end run would push the last line past the wrap: re-wrap that tail tighter
            head = lines[:-1]
            lines = head + wrap(lines[-1].split(), R.WRAP - tail)
        for i in range(0, len(lines), F.FILL):
            pages.append(lines[i:i + F.FILL])
    return F.PAGE_SEP.join(SEP.join(p) for p in pages)


def shape(text):
    pages = text.split(PAGE)
    per = [sum(1 for l in p.split(SEP) if F.drawn_line(l)) for p in pages]
    return sum(per), len(pages), max(per) if per else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--fresh', default=str(ROOT / 'build/tr/phase05_fresh_en.tsv'))
    ap.add_argument('--out', default=str(ROOT / 'build/tr/phase05_overflow.tsv'))
    a = ap.parse_args()

    data = (ROOT / 'build/t2_vwf.bin').read_bytes()
    table = (ROOT / 'build/dte_table_rec.bin').read_bytes()
    tab = R.advance_table()
    corpus = {r['offset'].upper(): r for r in read_tsv(ROOT / 'build/tr/corpus.tsv')}
    order = sorted(int(o, 16) for o in corpus)

    # JP text per offset from the Phase 1 registry (pristine-decoded, gate instance_map)
    units = {u['unit_id']: u for u in read_tsv(ROOT / 'build/tr/rewrite/units.tsv')}
    jp = {}
    for i in read_tsv(ROOT / 'build/tr/rewrite/instances.tsv'):
        if not i['pristine_offset'].strip():
            continue
        jp.setdefault(int(i['pristine_offset'], 16), units.get(i['unit_id'], {}).get('jp_text', ''))

    rows = []
    for r in read_tsv(a.fresh):
        off = int(r['offset'], 16)
        k = bisect.bisect_right(order, off)
        real, _term = R.slot_spec(data, off, order[k] if k < len(order) else None)
        if real is None:
            raise SystemExit(f'{r["offset"]}: no message at this offset')
        tail = R.tail_glyphs(L.linear(data, R.body_start(data, off), real))
        tpx = F.tail_px(tail, tab)
        W.set_row(off)
        fresh = W.reflow_best(layout(r['en_fresh'], tpx), real, table, tpx)
        if W.words(fresh) != W.words(r['en_fresh'].replace(PAGE, ' ')):
            raise SystemExit(f'{r["offset"]}: layout changed the word multiset')
        fb = W.encoded_len(fresh, table)
        # sensitivity: same words, no translator pauses (pages are only the 3-line fill)
        flat = W.reflow_best(layout(r['en_fresh'].replace(PAGE, ' '), tpx), real, table, tpx)
        fb_flat = W.encoded_len(flat, table)
        fl, fp, fmax = shape(fresh)
        ship = corpus.get(r['offset'].upper(), {}).get('en', '')
        sb = W.encoded_len(ship, table) if ship else ''
        sl, sp, _ = shape(ship) if ship else ('', '', '')
        j = jp.get(off, '')
        rows.append({
            'offset': r['offset'].upper(), 'speaker': r['speaker'],
            'src_bytes': real, 'tail_glyphs': len(tail),
            'jp_pages': j.count('{1E}') + 1 if j else '',
            'fresh_chars': len(r['en_fresh']), 'fresh_enc_bytes': fb,
            'fresh_lines': fl, 'fresh_pages': fp, 'fresh_max_lines_page': fmax,
            'fresh_fits': 'yes' if fb <= real else 'no', 'fresh_overflow': max(0, fb - real),
            'fresh_ratio': f'{fb / real:.2f}',
            'fresh_enc_bytes_nopause': fb_flat, 'fresh_overflow_nopause': max(0, fb_flat - real),
            'ship_enc_bytes': sb, 'ship_lines': sl, 'ship_pages': sp,
            'ship_fits': ('yes' if sb != '' and sb <= real else 'no') if ship else '',
            'fresh_minus_ship': fb - sb if sb != '' else '',
            'jp': j.replace('\t', ' '), 'en_fresh_layout': fresh, 'en_shipped': ship,
        })

    cols = list(rows[0])
    with open(a.out, 'w', encoding='utf-8', newline='') as fh:
        fh.write('\t'.join(cols) + '\n')
        for r in rows:
            fh.write('\t'.join(str(r[c]) for c in cols) + '\n')

    n = len(rows)
    over = [r['fresh_overflow'] for r in rows if r['fresh_overflow'] > 0]
    src = sum(r['src_bytes'] for r in rows)
    fresh = sum(r['fresh_enc_bytes'] for r in rows)
    ship = sum(r['ship_enc_bytes'] for r in rows if r['ship_enc_bytes'] != '')
    print(f'rows {n}  src {src} B  fresh {fresh} B ({fresh / src:.2f}x)  shipped {ship} B ({ship / src:.2f}x)')
    print(f'overflow rows {len(over)}/{n} = {100 * len(over) / n:.0f}%  sum {sum(over)} B  '
          f'median(over rows) {statistics.median(over) if over else 0}  max {max(over) if over else 0}')
    reloc = sum(r['fresh_enc_bytes'] for r in rows if r['fresh_overflow'] > 0)
    print(f'relocation payload (whole fresh body of every overflowing row) {reloc} B = '
          f'{reloc / src:.2f} x scene src; nopause overflow rows '
          f'{sum(1 for r in rows if r["fresh_overflow_nopause"] > 0)}, sum '
          f'{sum(r["fresh_overflow_nopause"] for r in rows)} B')
    print(f'median ratio fresh/src {statistics.median(r["fresh_enc_bytes"] / r["src_bytes"] for r in rows):.2f}')
    ship_bad = [r['offset'] for r in rows if r['ship_fits'] == 'no']
    print(f'shipped rows over their slot (calibration, expect 0): {len(ship_bad)} {ship_bad}')
    for pct in (5, 10, 15):
        k = sum(1 for r in rows if 0 < r['fresh_overflow'] <= real_pct(r, pct))
        print(f'  overflowing rows within {pct}% of their slot: {k}')
    shop = [r for r in rows if r['speaker'] in ('shopkeeper', 'innkeeper')]
    town = [r for r in rows if r not in shop]
    for name, g in (('townsfolk', town), ('shop/inn templates', shop)):
        gs = sum(r['src_bytes'] for r in g)
        print(f'  {name}: {len(g)} rows, {sum(1 for r in g if r["fresh_overflow"])} over, '
              f'fresh/src {sum(r["fresh_enc_bytes"] for r in g) / gs:.2f}')
    extrapolate(rows, src, reloc)
    print(f'wrote {a.out}')


def real_pct(r, pct):
    return r['src_bytes'] * pct / 100


def extrapolate(rows, src, reloc):
    """INFERENCE: scale the scene's ratios to the whole corpus, by distinct Phase-1 unit (copies of
    one unit can share one relocated payload: every stub carries its own base+pointer)."""
    inst = read_tsv(ROOT / 'build/tr/rewrite/instances.tsv')
    by = {}
    for i in inst:
        if i['pristine_offset'].strip():
            by.setdefault(int(i['pristine_offset'], 16), (i['unit_id'], i['class']))
    allu, dia = {}, {}
    for r in read_tsv(ROOT / 'build/tr/corpus.tsv'):
        u = by.get(int(r['offset'], 16))
        if not u:
            continue
        n = int(r['src_bytes'])
        allu[u[0]] = max(allu.get(u[0], 0), n)
        if u[1] == 'dialogue':
            dia[u[0]] = max(dia.get(u[0], 0), n)
    over = sum(r['fresh_overflow'] for r in rows) / src
    pay = reloc / src
    for name, g in (('dialogue-class distinct units', dia), ('all classes distinct units', allu)):
        t = sum(g.values())
        print(f'  EXTRAPOLATION {name}: {len(g)} units, {t} src B -> in-slot shortfall ~{over * t:,.0f} B, '
              f'relocation payload ~{pay * t:,.0f} B vs {FREE_RELOC:,} B free ($6A-$7F)')


if __name__ == '__main__':
    main()
