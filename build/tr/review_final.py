"""CORPUS-REVIEW-1 final pass (s58c): decide every one of the 3,929 review pairs, then assemble one merge file.

Inputs:
- the batches `review_s58/batch_NN.tsv`;
- the lane output `review_s58/out/batch_NN.tsv` and its leftovers `out/unfit.tsv`;
- the Haiku judge `review_s58/judge/{in,out}_NN.tsv`;
- the Sonnet fix lanes `review_s58/fix/out_NN.tsv`.

  python build/tr/review_final.py plan       # buckets + code refits -> fix/plan.tsv, fix/in_NN.tsv (lane work)
  python build/tr/review_final.py assemble   # -> final/batch_final.tsv (batch layout), read by review_merge --dir

Buckets (each pair lands in exactly one):

| bucket | contents | goes to |
|---|---|---|
| `keep` | lane only re-flowed the stock words and the stock already fits, or the lane gave nothing and the stock fits | ships stock (nothing written) |
| `merge` | judge OK, words changed, header line and stock page breaks intact | ships the lane text |
| `reflow` | judge OK, same words, stock fails the fit check | ships the lane text |
| `refit` | judge OK, but the lane merged the item header or dropped a stock page break | re-wrapped here by `review_wrap` with the stock structure, if that fits; else `lane` |
| `lane` | judge flag, lane leftover, or a refit that does not fit | a Sonnet fix lane rewrites it |
"""
import collections
import glob
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import review_fit as F          # noqa: E402
import review_wrap as RW        # noqa: E402

R = HERE / 'review_s58'
FIX, FINAL = R / 'fix', R / 'final'
LANE_ROWS = 40


def norm(s):
    s = s.replace('\\n', ' ').replace('{1E}', ' ').replace('{1A}', '').replace('{1B}', '')
    return re.sub(r'\s+', ' ', s).strip()


def tsv(p):
    L = [x for x in pathlib.Path(p).read_text(encoding='utf-8-sig').splitlines() if x.strip()]
    h = L[0].split('\t')
    return [dict(zip(h, x.split('\t'))) for x in L[1:]]


def header_row(jp):
    return bool(re.match(r'^[^\\]*（[^）]*）\s*\\n', jp))


def load():
    base = {}
    for f in sorted(R.glob('batch_*.tsv')):
        for r in F.read_lane(f):
            base[r['id']] = r
    lane = {}
    for f in sorted((R / 'out').glob('batch_*.tsv')):
        for r in F.read_lane(f):
            lane[r['id']] = (r.get('new_en') or '').strip()
    judge = {}
    for f in sorted((R / 'judge').glob('in_*.tsv')):
        for s, o in zip(tsv(f), tsv(str(f).replace('in_', 'out_'))):
            judge[s['id']] = (o['verdict'].strip().upper(), o.get('reason', ''))
    unfit = {r['id']: r for r in tsv(R / 'out' / 'unfit.tsv')}
    return base, lane, judge, unfit


def stock_fits(r):
    return not F.check(r['en'], int(r['budget']), None)[1]


def refit(r, new):
    """Re-wrap the lane's words with the stock's structure: its first line for a header row, its page count."""
    st = r['en']
    prose = norm(new)
    if header_row(r['jp']):
        return None        # descriptions go to a lane: stock headers carry their own defects ("Wing dress (tsubasa")
    if header_row(r['jp']):
        head = st.split('\\n')[0].strip()
        if re.fullmatch(r'@\[1[0-7]\]|@[A-Z]', head) or not prose.startswith(norm(head)):
            return None
        prose = head + '\\n' + prose[len(norm(head)):].strip()
    if st.count('{1E}') > new.count('{1E}'):
        if norm(st) != norm(new):
            return None                      # reworded AND lost a page: where the break goes needs a reader
        prose = re.sub(r'\s*\\n\s*(?!\{1E\})', ' ', st)   # same words: the stock's own pages, its lines reflowed
        if header_row(r['jp']):
            return None
    w, b, e, _ = RW.fit(prose, int(r['budget']), st)
    if header_row(r['jp']) and not desc_ok(w):
        return None
    return None if e else w


def desc_ok(text):
    """An item/spell description is one page of <= 3 lines, like every JP one (172 rows: 157 x 3 lines, 13 x 2)."""
    return '{1E}' not in text and len([x for x in text.split('\\n') if F.drawn(x)]) <= 3


def plan():
    base, lane, judge, unfit = load()
    FIX.mkdir(exist_ok=True)
    out, work, cnt = [], [], collections.Counter()
    for i, r in base.items():
        new = lane.get(i, '')
        v, why = judge.get(i, ('', ''))
        b, text, problem = None, '', ''
        if i in unfit:
            u = unfit[i]
            b, problem = 'lane', f"lane leftover: {u['class']}: {u['reason']}"
            text = u.get('draft', '') or new
        elif not new:
            b = 'keep' if stock_fits(r) else 'lane'
            problem = 'no rewrite and the stock does not fit'
        elif v and v != 'OK':                  # before keep: a flag on copied stock words is a STOCK defect
            b, problem, text = 'lane', f'judge {v}: {why}', new
        elif norm(new) == norm(r['en']) and stock_fits(r):
            b = 'keep'                          # the lane only re-flowed words that already fit
        elif (header_row(r['jp']) and new.split('\\n')[0].strip() != r['en'].split('\\n')[0].strip()) \
                or r['en'].count('{1E}') > new.count('{1E}'):
            w = refit(r, new)
            if w:
                b, text = 'refit', w
            else:
                b, text = 'lane', new
                problem = ('item/spell description: name line first, then at most 2 lines, ONE page, no {1E}'
                           if header_row(r['jp']) else
                           'the lane dropped a page break the stock had; put page breaks where the JP has {1E}')
        elif norm(new) == norm(r['en']):
            b, text = ('keep', '') if stock_fits(r) else ('reflow', new)
        else:
            b, text = 'merge', new
        if b in ('merge', 'reflow') and F.digits(text) != F.jp_digits(r['jp']):
            b, problem = 'lane', f"numbers differ from the JP {F.jp_digits(r['jp'])} -> {F.digits(text)}"
        cnt[b] += 1
        out.append((i, b, text, problem))
        if b == 'lane':
            work.append((i, r['budget'], r['jp'], r['en'], text, problem))
    (FIX / 'plan.tsv').write_text('id\tbucket\ttext\tproblem\n' + ''.join('\t'.join(x) + '\n' for x in out),
                                  encoding='utf-8')
    for k in range(0, len(work), LANE_ROWS):
        (FIX / f'in_{k // LANE_ROWS:02d}.tsv').write_text(
            'id\tbudget\tjp\tstock_en\tattempt\tproblem\n'
            + ''.join('\t'.join(x) + '\n' for x in work[k:k + LANE_ROWS]), encoding='utf-8')
    print(' '.join(f'{k} {v}' for k, v in cnt.most_common()), f'| {len(work)} lane rows in '
          f'{(len(work) + LANE_ROWS - 1) // LANE_ROWS} files')


def assemble():
    base, *_ = load()
    pl = {r['id']: r for r in tsv(FIX / 'plan.tsv')}
    fixed = {}
    for f in sorted(FIX.glob('out_*.tsv')):
        for r in tsv(f):
            fixed[r['id']] = r
    rows, cnt, miss = [], collections.Counter(), []
    for i, p in pl.items():
        b, text, note = p['bucket'], p['text'], ''
        if b == 'lane':
            fx = fixed.get(i)
            if not fx:
                miss.append(i)
                continue
            text, note = fx.get('new_en', '').strip(), fx.get('note', '')
            if fx.get('decision', '').strip().upper() == 'KEEP' or not text:
                cnt['lane_keep'] += 1
                continue
        if b == 'keep':
            continue
        r = base[i]
        if header_row(r['jp']) and not desc_ok(text):
            miss.append(i + '(description not 1 page of <=3 lines)')
            continue
        cnt[b] += 1
        rows.append([i, r['offsets'], r['budget'], r['flags'], r['qa_detail'], r['jp'], r['en'], text, note])
    FINAL.mkdir(exist_ok=True)
    (FINAL / 'batch_final.tsv').write_text('\t'.join(F.COLS) + '\n' + ''.join('\t'.join(x) + '\n' for x in rows),
                                          encoding='utf-8')
    print(' '.join(f'{k} {v}' for k, v in cnt.most_common()), f'| {len(rows)} rows -> {FINAL / "batch_final.tsv"}')
    if miss:
        print(f'NOT ASSEMBLED: {len(miss)} ({" ".join(miss[:20])})')
        sys.exit(1)


if __name__ == '__main__':
    {'plan': plan, 'assemble': assemble}[sys.argv[1]]()
