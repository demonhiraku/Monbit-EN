"""Gate: a non-final page must FILL the box before the engine pauses on it.

WHY (measured 2026-12-06, session 34 on the shipped body `7bc84174` against the JP image):

The engine never resets the pen on `0x1E` (page_sep_gate), so a page break is only a *pause*: the
screen keeps the box until the next key. The JP fills the box before it pauses — over the **675**
multi-page records in the JP image, **1190 of 1203 non-final pages are 3 drawn lines** (the box holds
5: `dte_fit.MAX_LINES`, slot 6 is the 邪帝ギール mask band; 3 is the JP's pagination, capacity is not
pagination). Our side does not: **563 of the 675** records have a non-final page that is not 3 lines,
so the `0x1E` lands in the MIDDLE of the box, the engine draws straight through it and prints the
break as a blank cell — the ~8 px gap and `block you. / Listen well…` sharing a box (`0x233A33`, JP
`[3,3]` vs ours `[2,2]`).

This gate reads the SHIPPED body (`build/t2_en_dte_rec.bin`) and the JP cue, never the draft: a gate
that reads the draft would have accepted exactly what shipped.

CLASSES (each one is a fix decision, not a preference):

  recut    the record's own drawn lines already hold 3-line pages — only the POSITION of the `{1E}`
           is wrong, and moving it costs no text. `delta = target_breaks - old_break_cost` bytes,
           where a break at a line start costs 1 B and a mid-line break costs 2 B
           (`dte_fit.break_cost`); the record passes when `delta <= free` (its trailing `0x20`
           padding). HARD: this class must be 0 — the fix is pagination, not wording.
  merge    the record draws <= 3 lines in total, so a 3-line non-final page cannot exist without an
           EMPTY final page. The fix is to drop the `{1E}` (the box then shows all 3 lines, no
           pause) — or leave it as a deliberate pause and record it. HARD until each is decided.
  cost     a 3-line recut needs a byte the row does not have — either the break itself (`0x7A02C0`,
           `0x807D73`, +1 B over the slot) or the byte that keeps the PRISTINE END RUN (`dte_fit` will
           not spend that one: 8 rows, +1..2 B, e.g. `0x41F160`). The fix is a shorter English (a lane
           job), never a machine trim — RATCHETED, with the shortfall in the split TSV's `delta`.
  jp_odd   the JP itself does not pause at 3 on this record (13 of 675: `[6,4]`, `[2,3]`, …). There
           is no JP fill to match, so it is not ours to fix — RATCHETED at the measured 13.

  python build/page_fill_gate.py                       # the body image the disc is built from
  python build/page_fill_gate.py --out build/tr/page_fill_split.tsv
  python build/page_fill_gate.py --selftest            # poisons one row, asserts the gate fires
  python build/page_fill_gate.py --ratchet build/gate_baselines.json

Exit 0 when every fillable page is filled and every exception class is at or below its baseline, 1
otherwise.
"""
import argparse
import collections
import json
import pathlib
import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import linear_view as L      # noqa: E402  (slot bytes are LINEAR across sector walls)

ROOT = pathlib.Path(__file__).resolve().parent.parent

PAGE = 0x1E          # page break: a PAUSE, and the record's leading marker
BREAK = 0x0D         # the drawn line
TERM = 0x1B          # record terminator inside the slot
PAD = 0x20           # slot padding
FILL = 3             # the JP's non-final page: 1190 of 1203 pages, 662 of 675 records
CAP = 5              # dte_fit.MAX_LINES — reported, never used as the fill target

DEFAULT_JP = 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
DEFAULT_BIN = 'build/t2_en_dte_rec.bin'
DEFAULT_CLAIMS = 'build/tr/dte_out_rec.tsv'
DEFAULT_RATCHET = 'build/gate_baselines.json'

HARD = ('recut', 'merge')            # must reach 0
SOFT = ('cost', 'jp_odd')            # ratcheted at the measured count


def claims(path):
    """(offset, src_bytes) for every claim, in file order. Same reader as page_sep_gate."""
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


def pages_of(body):
    """The record's pages, with the leading `0x1E` (the record MARKER, not a break) stripped."""
    return (body[1:] if body[:1] == bytes([PAGE]) else body).split(bytes([PAGE]))


def blank(seg):
    """A drawn line's segment with the things the engine does not draw removed.

    `0x20` is the slot pad, `0x00` the slot end, `0x1B` the terminator. `0x1A` is NOT stripped: it is
    the 2-cell indent glyph, and a line holding only `0x1A` draws a blank ROW (the 740 rows session 33
    deleted) — counting it as nothing is how a 3-line page reads as 2.
    """
    return seg.rstrip(bytes([PAD, 0x00, TERM]))


def lines_of(page):
    return [s for s in page.split(bytes([BREAK])) if blank(s)]


def break_cost(body):
    """Bytes the writer spends on this record's inner `0x1E`s (1 at a line start, 2 mid-line).

    The same arithmetic as `dte_fit.break_cost`, but measured on the shipped BYTES rather than on the
    TSV text: this gate must not depend on the writer agreeing with itself.
    """
    c = 0
    for k, b in enumerate(body):
        if b == PAGE and k:                       # k == 0 is the record marker
            c += 1 if body[k - 1] == BREAK else 2
    return c


def free_bytes(body):
    """Trailing `0x20` padding of the slot: the record's spare room, measured, not modelled."""
    k = len(body) - 1
    if k >= 0 and body[k] == 0x00:                # the slot's own terminator follows the record
        k -= 1
    f = 0
    while k >= 0 and body[k] == PAD:
        f += 1
        k -= 1
    return f


def classify(el, body):
    """(class, evidence) for one mismatched record. See the docstring's CLASSES."""
    total = sum(el)
    if total <= FILL:
        return 'merge', dict(total=total, free=free_bytes(body))
    target = -(-total // FILL) - 1                 # breaks a 3-line pagination needs
    old, free = break_cost(body), free_bytes(body)
    ev = dict(total=total, target=target, old=old, free=free, delta=target - old)
    return ('recut' if ev['delta'] <= free else 'cost'), ev


def audit(jp, image, rows):
    """Per-record facts + the mismatched records, with class and evidence."""
    seen = collections.Counter()
    recs = []
    for off, n in rows:
        if off <= 0 or off + n > len(image) or off + n > len(jp):
            seen['out_of_range'] += 1
            continue
        # LINEAR, not raw: a slot that crosses a sector wall continues at the next sector's user start;
        # the raw slice reads the EDC/ECC instead (s57c: 0x8A98FD read checksum bytes as a page break).
        jb, eb = L.linear(jp, off, n), L.linear(image, off, n)
        jpp = pages_of(jb)
        if len(jpp) < 2:
            seen['jp_single_page'] += 1              # no JP pause to match; page_sep owns these
            continue
        jl = [len(lines_of(p)) for p in jpp]
        el = [len(lines_of(p)) for p in pages_of(eb)]
        seen['multi'] += 1
        jp_odd = any(x != FILL for x in jl[:-1])
        if jp_odd:
            seen['jp_odd_total'] += 1
        if not any(x != FILL for x in el[:-1]):
            seen['ok'] += 1
            if jp_odd:
                seen['jp_odd_but_filled'] += 1       # EN fills the box where the JP did not
            continue
        if jp_odd:
            cls, ev = 'jp_odd', dict(total=sum(el), free=free_bytes(eb))
        else:
            cls, ev = classify(el, eb)
        recs.append(dict(off=off, n=n, jl=jl, el=el, cls=cls, **ev))
        seen[cls] += 1
    return seen, recs


def baselines(path):
    p = pathlib.Path(path)
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding='utf-8'))


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--bin', default=DEFAULT_BIN, help='English body image the disc is built from')
    ap.add_argument('--jp', default=DEFAULT_JP, help='pristine JP Track 2 (the fill measurements)')
    ap.add_argument('--claims', default=DEFAULT_CLAIMS)
    ap.add_argument('--ratchet', default=None, help='gate_baselines.json: FAIL when a class grows')
    ap.add_argument('--out', default=None, help='write the class split TSV here')
    ap.add_argument('--limit', type=int, default=8, help='sample rows to print (0 = none)')
    ap.add_argument('--selftest', action='store_true',
                    help='poison one filled record (merge two of its lines) and assert the gate fires')
    a = ap.parse_args()

    image = (ROOT / a.bin).read_bytes()
    jp = (ROOT / a.jp).read_bytes()
    rows = claims(ROOT / a.claims)
    if not rows:
        print('FAIL: no claims read - a gate that measures nothing is not a gate')
        return 1

    if a.selftest:
        return selftest(jp, bytearray(image), rows)

    seen, recs = audit(jp, image, rows)
    print(f'claims: {len(rows)}  multi-page records (JP pauses): {seen["multi"]}  '
          f'JP single-page: {seen["jp_single_page"]}  skipped: {seen["out_of_range"]}')
    print(f'fill: {seen["ok"]} records already pause where the JP does  '
          f'(JP itself off-3: {seen["jp_odd_total"]} total)')
    for c in HARD + SOFT:
        print(f'  {c:7} {seen[c]:4}' + ('  (HARD: must be 0)' if c in HARD else '  (ratcheted)'))

    if a.out:
        p = ROOT / a.out
        with p.open('w', encoding='utf-8', newline='\n') as fh:
            fh.write('offset\tsrc\tclass\tjp_pages\ten_pages\ttotal\ttarget\told\tfree\tdelta\ten\n')
            for r in recs:
                fh.write('\t'.join(str(x) for x in (
                    f'0x{r["off"]:06X}', r['n'], r['cls'], r['jl'], r['el'],
                    r.get('total', ''), r.get('target', ''), r.get('old', ''),
                    r.get('free', ''), r.get('delta', ''), '')) + '\n')
        print(f'-> {p}  ({len(recs)} row(s))')

    if a.limit:
        for c in HARD + SOFT:
            for r in [x for x in recs if x['cls'] == c][:a.limit]:
                ev = ' '.join(f'{k}={r[k]}' for k in ('total', 'target', 'old', 'free', 'delta') if k in r)
                print(f'  {c:7} 0x{r["off"]:06X} jp={r["jl"]} en={r["el"]} {ev}')

    rc = 1 if (seen['recut'] or seen['merge']) else 0
    if a.ratchet:
        base = baselines(ROOT / a.ratchet)
        for c in HARD + SOFT:
            key = f'page_fill_{c}'
            allow = base.get(key)
            if allow is None:
                print(f'FAIL (ratchet): no {key} baseline in {a.ratchet}')
                rc = 1
            elif seen[c] > allow:
                print(f'FAIL (ratchet): {c} {seen[c]} > baseline {allow}')
                rc = 1
            elif seen[c] < allow:
                print(f'note (ratchet): {c} {seen[c]} < baseline {allow} - lower {key}')
    ok = rc == 0
    print(('PASS' if ok else 'FAIL') + f': every fillable non-final page draws {FILL} lines '
          f'({seen["recut"]} recut, {seen["merge"]} merge outstanding)')
    return 0 if ok else 1


def selftest(jp, image, rows):
    """Poison a record that PASSES and assert the gate fires on it.

    The poison is the defect itself: blank one `0x0D` inside a non-final page that draws 3 lines,
    which merges two drawn lines and leaves a 2-line page for the engine to pause on. The byte is
    OVERWRITTEN (`0x0D` -> `0x20`), never deleted: deleting shifts every later claim in the image by
    one byte and "proves" the gate fires on records it never touched (measured the first time this
    selftest ran: 465 -> 468). A change of length is not a change of layout.
    """
    seen, recs = audit(jp, bytes(image), rows)
    bad = {r['off'] for r in recs}
    target = None
    for off, n in rows:
        if off in bad or off <= 0 or off + n > len(image):
            continue
        jb = jp[off:off + n]
        if len(pages_of(jb)) < 2 or any(x != FILL for x in
                                        [len(lines_of(p)) for p in pages_of(jb)[:-1]]):
            continue
        body = image[off:off + n]
        base = off + 1 if body[:1] == bytes([PAGE]) else off
        # find a non-final page with >= 2 drawn lines and the BREAK that ends its first drawn line
        for page in pages_of(body)[:-1]:
            p0 = body.find(page, base - off)
            segs = page.split(bytes([BREAK]))
            drawn = [i for i, s in enumerate(segs) if blank(s)]
            if len(drawn) >= 2:
                rel = p0 + sum(len(s) + 1 for s in segs[:drawn[0]]) + len(segs[drawn[0]])
                if 0 < rel < len(body) and body[rel] == BREAK:
                    target = (off, off + rel)
                break
        if target:
            break
    if not target:
        print('FAIL: selftest found no filled record to poison - cannot prove the gate fires')
        return 1
    off, k = target
    before = len([r for r in recs if r['off'] == off])
    image[k] = PAD                                  # 0x0D -> 0x20: two drawn lines become one
    seen2, recs2 = audit(jp, bytes(image), rows)
    fired = [r for r in recs2 if r['off'] == off]
    ok = before == 0 and len(fired) == 1 and fired[0]['cls'] in HARD + SOFT
    print(('PASS' if ok else 'FAIL') +
          f': selftest poison at 0x{off:06X} (0x0D -> 0x20) -> '
          f'{"fired as " + fired[0]["cls"] if fired else "NOT noticed"}'
          f'  recut {seen["recut"]}->{seen2["recut"]} merge {seen["merge"]}->{seen2["merge"]}')
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
