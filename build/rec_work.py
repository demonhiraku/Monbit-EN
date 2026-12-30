"""Build the recovery work set: every message record no corpus row covers, as write units.

The previous work list (`build/tr/recover_work.tsv`) was derived from `messages_strict.tsv`, which
rejected any record containing a runtime-variable byte (0x10-0x19/0x1F = names and numbers the game
substitutes). That hid 508 of the real gaps: the image holds **5,162** records (not 4,402), of which
**783** are untranslated. Under the ASCII font every one of those draws Japanese as garbage, so they
are not optional.

This tool re-scans, groups records into *runs* (`1E <page> 0D 1E <page> ... 00`) and emits work units
in the shape the writer needs:

  * a run whose pages are ALL untranslated  -> ONE unit covering the whole run, pages joined with the
    `\\n{1E}\\n` page-break token (fewer translations, and the English flows across the box break);
  * a run with some pages already translated -> one unit PER untranslated page (the page-bounded write
    keeps its trailing `0D 1E` separator, so the translated pages after it stay intact).

Outputs:
  build/tr/recover_work2.tsv      offset  src_bytes  kind  pages  ja        (the ledger)
  build/batches_rec/batch_NNN.tsv offset  src_bytes  copies  ja           (tr_api.py input)
  build/tr/recover_work2.map.tsv  offset  src_bytes  kind  pages  ja       (one line per write unit;
                                                                          the fold step reads this)

Usage: python build/rec_work.py [--bin build/t2_vwf.bin] [--per-batch 40]
"""
import argparse
import collections
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import strict_scan as S  # noqa: E402  (body_end / decode_body are the one implementation)
import linear_view as L  # noqa: E402  (spans are LINEAR: a message may cross a sector wall)

TOKEN = chr(92) + 'n{1E}' + chr(92) + 'n'      # the page break the fitter splits on


def tolerant_decode(body):
    """`strict_scan.decode_body` with two documented gaps filled by a placeholder.

    It returns None for an SJIS pair Python's `shift_jis` has no codepoint for, and for the kana
    slots the table never attributed (0xD3, 0xE3, 0xE4, 0xE5). The game's own font draws all of
    them, so rejecting the body would hide the whole message. They become `<XX?>`: visible in the
    prompt, so a translator can read the sentence around them, and never silently guessed.
    """
    out, i, n = [], 0, len(body)
    while i < n:
        b = body[i]
        if 0x10 <= b <= 0x19 or b == 0x1F:
            out.append('\u00b7%02X\u00b7' % b)
            i += 1
            continue
        if 0x81 <= b <= 0x9F and i + 1 < n:
            try:
                out.append(body[i:i + 2].decode('shift_jis'))
                i += 2
                continue
            except Exception:
                out.append('<%02X%02X?>' % (b, body[i + 1]))
                i += 2
                continue
        if b in S.CODE:
            out.append(S.CODE[b])
            i += 1
            continue
        if b in S.MARKUP:
            out.append(S.MARKUP[b])
            i += 1
            continue
        out.append('<%02X?>' % b)
        i += 1
    return ''.join(out)


def span_text(img, off, n):
    """Japanese for a span. A `0D 1E` inside it is a box break of the SAME message (the corpus
    model: the row set decides), so it becomes the page token the fitter needs on its own line."""
    pages = L.linear(img, off + 1, n).split(b'\x0d\x1e')
    out = []
    for p in pages:
        t = tolerant_decode(p)
        if t is None:
            return None
        out.append(t.strip('\n'))
    return TOKEN.join(out)


def load(path):
    p = ROOT / path
    if not p.exists():
        return []
    return [ln.split('\t') for ln in p.read_text(encoding='utf-8').replace('\r', '').splitlines()[1:]
            if ln.strip()]


def in_sector(off, n, img_len=None):
    """The span must sit in USER AREAS - it may cross a sector wall, the loader streams user data.

    The track is raw MODE1 (16-byte header, 2048 data, 288 EDC/ECC). An offset or terminator that
    lands in EDC/ECC happens to decode as kana and then gets recomputed by `edcre`, which silently
    shreds the tail of any English written there (9 rows in the first recovery build). Reject those;
    they are scan false positives, not text. `linear_view` skips the 304 B gaps, so a crossing body
    is accepted while the gap itself never is.
    """
    if not L.in_user(off):
        return False
    if n <= 0:
        return True
    end = L.raw_end(off, n)
    if img_len is not None and end > img_len:
        return False
    return L.in_user(end - 1)


def scan(img, min_kana=6):
    """Every message record in the image, from the ONE record model (`strict_scan.scan_records`).

    This used to carry its own copy of the acceptance rule and silently drifted from the scanner (it
    kept the old `ends with 1B or >= 2 breaks` test after `strict_scan` replaced it), so the batch set
    disagreed with both the scanner and the build gate. Now the only filter applied here is
    writability: a span must sit inside one sector's 2048-byte user area.
    """
    rows, dropped = [], 0
    for r in S.scan_records(img, min_kana=min_kana):
        if in_sector(r['offset'], r['n'], len(img)):
            rows.append((r['offset'], r['n'], r['term'], r['kind'], r['text']))
        else:
            dropped += 1
    return rows, dropped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin', default='build/t2_vwf.bin')
    ap.add_argument('--corpora', nargs='+',
                    default=['build/dialogue_msg_rec.tsv'])
    ap.add_argument('--out', default='build/tr/recover_work2.tsv')
    ap.add_argument('--map', default='build/tr/recover_work2.map.tsv')
    ap.add_argument('--batches', default='build/batches_rec')
    ap.add_argument('--per-batch', type=int, default=40)
    ap.add_argument('--skip', default='build/tr/untranslated_skip.tsv',
                    help='offsets that are decodable but not messages (scan artefacts) - never written')
    a = ap.parse_args()

    img = (ROOT / a.bin).read_bytes()
    rows, unwritable = scan(img)
    skip = set()
    if a.skip and (ROOT / a.skip).exists():
        for ln in (ROOT / a.skip).read_text(encoding='utf-8').replace(chr(13), '').splitlines()[1:]:
            if ln.strip():
                skip.add(int(ln.split('\t')[0], 16))
    if skip:
        before = len(rows)
        rows = [r for r in rows if r[0] not in skip]
        print(f'skipped {before - len(rows)} decodable non-message spans ({a.skip})')
    cov = []
    for c in a.corpora:
        for f in load(c):
            if len(f) >= 2:
                o = int(f[0], 16)
                cov.append((o, L.raw_end(o + 1 if img[o] == 0x1E else o, int(f[1]))))
    cov.sort()

    def covered(off, n):
        end = L.raw_end(off + 1 if img[off] == 0x1E else off, n)
        return any(not (end <= s or off >= t) for s, t in cov)

    unc = [r for r in rows if not covered(r[0], r[1])]

    # group into runs (a 'run' record starts a new group, 'page' records join the previous one)
    groups, cur = [], []
    for r in rows:
        if r[3] == 'run':
            if cur:
                groups.append(cur)
            cur = [r]
        else:
            cur.append(r)
    if cur:
        groups.append(cur)

    units = []              # (offset, span, kind, pages, ja)
    for g in groups:
        miss = [r for r in g if not covered(r[0], r[1])]
        if not miss:
            continue
        if len(miss) == len(g) and len(g) > 1:
            off = g[0][0]
            span = L.linear_end(img, off + 1, 4096)
            # A merged run is usable as ONE row while its span ends at a real 0x00 in the LOADER
            # stream; crossing a sector wall is fine now (the slot model is linear), so the old
            # "page by page" fallback is only for a span that does not close.
            if span and span > 0:
                units.append((off, span, 'run', len(g),
                              (chr(92) + 'n{1E}' + chr(92) + 'n').join(r[4] for r in g)))
                continue
            for r in g:
                units.append((r[0], r[1], 'page', 1, r[4]))
        elif len(miss) == len(g):
            r = g[0]
            units.append((r[0], r[1], 'page' if r[3] == 'page' else 'run', 1, r[4]))
        else:
            for r in miss:
                units.append((r[0], r[1], 'page', 1, r[4]))

    units.sort()
    # A row's real span is what the FITTER and the WRITER derive from the ROW SET, not what the scan
    # saw: a nested 0x1E stays a body byte unless a row starts there, so the whole message (both
    # boxes, joined by the page token) is one row. So adopt that span instead of validating against
    # the scan's — 56 of the last 63 units were the trailing page of a message whose second box the
    # scanner does not recognise as a record, and rejecting them cost the entire remaining gap.
    import bisect
    import reinsert as R
    dropped = {}
    cur = {u[0]: u for u in units}
    while True:
        live = {o: u for o, u in cur.items() if o not in dropped}
        alloffs = sorted(set([o for o, _n in cov] + list(live)))
        changed = False
        for off, u in list(live.items()):
            k = bisect.bisect_right(alloffs, off)
            nxt = alloffs[k] if k < len(alloffs) else None
            real, _term = R.slot_spec(img, off, nxt)
            if real is None:
                dropped[off] = 'no 0x00 and no box break inside the sector'
                changed = True
                continue
            if real == u[1]:
                continue
            txt = span_text(img, off, real)
            if txt is None:
                dropped[off] = f'span {real} B does not decode'
                changed = True
                continue
            cur[off] = (off, real, u[2], txt.count(TOKEN) + 1, txt)
            changed = True
        if not changed:
            break
    if dropped:
        print(f'dropped {len(dropped)} unit(s) the image cannot take:')
        for off in sorted(dropped):
            print(f'  0x{off:06X}: {dropped[off]}')
    units = [u for off, u in sorted(cur.items()) if off not in dropped]

    # no two write units may overlap
    for (o1, n1, *_r1), (o2, *_r2) in zip(units, units[1:]):
        if L.raw_end(o1 + 1 if img[o1] == 0x1E else o1, n1) > o2:
            raise SystemExit(f'OVERLAP: 0x{o1:06X}+{n1} runs into 0x{o2:06X}')

    # dedupe identical Japanese: one translation serves every copy
    by_text = collections.OrderedDict()
    for u in units:
        by_text.setdefault(u[4], []).append(u)

    lines = ['offset\tsrc_bytes\tkind\tpages\tja']
    for ja, copies in by_text.items():
        rep = copies[0]
        where = ' '.join(f'0x{c[0]:06X}' for c in copies)
        lines.append(f'0x{rep[0]:06X}\t{rep[1]}\t{rep[2]}\t{rep[3]}\t{ja}')
    (ROOT / a.out).write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')

    with open(ROOT / a.map, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('offset\tsrc_bytes\tkind\tpages\tja\n')
        for o, n, k, p, ja in units:
            fh.write(f'0x{o:06X}\t{n}\t{k}\t{p}\t{ja}\n')

    # batches for tr_api.py: offset <TAB> target <TAB> copies <TAB> ja
    # ja is prompt-ready: `＠` -> `@` and `·10·` -> `[10]`, the marker spelling the corpus already
    # uses. Raw `＠·10·` came back translated as a name ("M") or as digits glued together
    # ("151010 gold" for `·15·`+`·10·`), which silently breaks the game's substitution.
    def prompt_ja(ja):
        ja = ja.replace('\uff20', '@')
        return re.sub(r'\u00b7(\d+)\u00b7', r'[\1]', ja)

    bdir = ROOT / a.batches
    bdir.mkdir(parents=True, exist_ok=True)
    for old in bdir.glob('batch_*.tsv'):
        old.unlink()
    items = list(by_text.items())
    nb = 0
    for i in range(0, len(items), a.per_batch):
        nb += 1
        chunk = items[i:i + a.per_batch]
        out = ['offset\tsrc_bytes\tcopies\tja']
        for ja, copies in chunk:
            rep = copies[0]
            out.append(f'0x{rep[0]:06X}\t{rep[1]}\t{len(copies)}\t{prompt_ja(ja)}')
        (bdir / f'batch_{nb:03d}.tsv').write_text('\n'.join(out) + '\n', encoding='utf-8', newline='\n')

    print(f'records in image: {len(rows)}  covered: {len(rows) - len(unc)}  untranslated: {len(unc)}'
          f'  (dropped {unwritable} crossing a sector boundary)')
    print(f'untranslated bytes: {sum(r[1] for r in unc)}')
    print(f'write units: {len(units)}  distinct texts: {len(by_text)}  '
          f'(merged multi-page runs: {sum(1 for u in units if u[2] == "run" and u[3] > 1)})')
    print(f'batches: {nb} x {a.per_batch} -> {a.batches}')
    print(f'-> {a.out}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
