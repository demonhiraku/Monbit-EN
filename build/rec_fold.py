"""Fold the recovery translations into the extended corpus.

Inputs
  build/dialogue_msg_ext.tsv        the 3,263-row corpus (candidate release corpus)
  build/tr/recover_work2.map.tsv    every write unit: offset, src_bytes, kind, pages, ja
  build/tr/draft_rec_*.tsv          the translations, keyed by the unit's representative offset
  build/tr/defect_fixes.tsv         the two audited text defects (offset, src_bytes, en)

Outputs
  build/dialogue_msg_rec.tsv        ext corpus + the recovered rows  -> dte_fit / the gates
  build/tr/draft_manual_rec.tsv     English for every recovered row + the defect fixes
                                    (named draft_manual_* so tr_merge_all ranks it highest)

A translation is keyed by its Japanese text, so one answer serves every unit that carries that text
(763 units carry 345 distinct texts). A merged multi-page unit must keep its `\\n{1E}\\n` page-break
token — dte_fit splits on exactly that token, and without it the whole message is treated as ONE box
and the rule cascade shreds it.

Usage: python build/rec_fold.py [--map build/tr/recover_work4.map.tsv]
"""
import argparse
import collections
import pathlib

ROOT = pathlib.Path(__file__).parent.parent
SEP = chr(92) + 'n'
PAGE = SEP + '{1E}' + SEP


def load(path):
    p = ROOT / path
    if not p.exists():
        return []
    return [ln.split('\t') for ln in p.read_text(encoding='utf-8').replace('\r', '').splitlines()[1:]
            if ln.strip()]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--map', default='build/tr/recover_work2.map.tsv',
                    help='write units: offset src_bytes kind pages ja (default: the 2026-11-27 set;'
                         ' pass recover_work4.map.tsv to add a later recovery pass)')
    ap.add_argument('--base', default='build/dialogue_msg_rec.tsv',
                    help='corpus the new rows are ADDED to (falls back to dialogue_msg_ext.tsv)')
    a = ap.parse_args()
    units = load(a.map)                                     # offset src_bytes kind pages ja
    # BASE: the corpus as it stands, NOT `dialogue_msg_ext.tsv`. The rebuild-from-ext shape silently
    # dropped 140 rows the previous recovery pass had added once the unit map was re-derived by a
    # better scanner: a row whose unit no longer appears in the map is not re-emitted, and ext never
    # had it (measured 2026-11-28: 4,021 -> 3,881 rows). Add the delta to the existing corpus instead.
    basep = ROOT / a.base
    if not basep.exists():
        basep = ROOT / 'build/dialogue_msg_ext.tsv'
    ext = basep.read_text(encoding='utf-8').replace('\r', '').splitlines()
    print(f'base corpus: {basep.relative_to(ROOT)} ({len(ext) - 1} rows)')

    got = {}
    for p in sorted((ROOT / 'build/tr').glob('draft_rec_*.tsv')):
        for f in load(str(p.relative_to(ROOT))):
            if len(f) >= 3 and f[2].strip():
                got[int(f[0], 16)] = f[2].strip()

    # ja -> en memory: a translation keyed by its Japanese survives a re-scan that moves or drops
    # the representative offset (a scan fix can retire the copy a batch happened to use).
    mem = {f[0]: f[1] for f in load('build/tr/rec_en_memory.tsv') if len(f) >= 2}

    by_text = collections.defaultdict(list)
    for u in units:
        by_text[u[4]].append(u)

    en_by_text, missing = {}, []
    for ja, copies in by_text.items():
        en = next((got[int(c[0], 16)] for c in copies if int(c[0], 16) in got), None)
        if en is None:
            en = mem.get(ja)
        if en is None:
            missing.append(copies[0][0])
            continue
        if len(copies[0]) > 3 and int(copies[0][3]) > 1 and '{1E}' not in en:
            # the lane dropped the page-break token. Re-insert it deterministically: split the
            # display lines into `pages` near-even groups. dte_fit paginates at 4 lines/box anyway,
            # so this only decides where the box break lands — never the text.
            npg = int(copies[0][3])
            lines = en.split(SEP)
            if len(lines) < npg:
                missing.append(copies[0][0] + f' (merged run, {len(lines)} lines for {npg} pages)')
                continue
            per = -(-len(lines) // npg)
            groups = [lines[i:i + per] for i in range(0, len(lines), per)]
            en = PAGE.join(SEP.join(g) for g in groups)
            print(f'  re-paged 0x{copies[0][0]}: {npg} pages, {len(lines)} lines -> '
                  f'{[len(g) for g in groups]}')
        en_by_text[ja] = en

    print(f'write units {len(units)}  distinct texts {len(by_text)}  translated {len(en_by_text)}  '
          f'missing {len(missing)}')
    for m in missing[:12]:
        print(f'  no English: {m}')
    if missing:
        return 1

    rows, seen = [], set()
    for u in units:
        off, n, ja = int(u[0], 16), int(u[1]), u[4]
        rows.append((off, n, en_by_text[ja]))
        if off in seen:
            raise SystemExit(f'0x{off:06X} appears twice in the unit map')
        seen.add(off)
    rows.sort()

    # the two audited text defects override the corpus English
    fixes = []
    for f in load('build/tr/defect_fixes.tsv'):
        if len(f) >= 3 and f[2].strip():
            fixes.append((int(f[0], 16), int(f[1]), f[2].strip()))

    # ACCUMULATE: this file is also the recovery log for passes whose units are no longer in the
    # current map (a better scanner re-derives the set), so start from what is already there and
    # override with this pass's rows. Rewriting it from `rows` alone dropped 140 rows' English and
    # the merge then failed on 413 corpus rows with "no English" (2026-11-28).
    prev = {}
    if (ROOT / 'build/tr/draft_manual_rec.tsv').exists():
        for f in load('build/tr/draft_manual_rec.tsv'):
            if len(f) >= 3 and f[2].strip():
                prev[int(f[0], 16)] = (int(f[1]), f[2].strip())
    for off, n, en in rows:
        prev[off] = (n, en)
    for off, n, en in fixes:
        prev[off] = (n, en)

    with open(ROOT / 'build/tr/draft_manual_rec.tsv', 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('offset\tsrc_bytes\ten\n')
        for off in sorted(prev):
            n, en = prev[off]
            fh.write(f'0x{off:06X}\t{n}\t{en}\n')

    have = {ln.split('\t')[0].upper() for ln in ext[1:] if ln.strip()}
    out = list(ext)
    added = 0
    for off, n, ja in ((int(u[0], 16), int(u[1]), u[4]) for u in units):
        if f'0X{off:06X}' in have:
            continue
        lines = ja.count(SEP) + 1
        out.append(f'0x{off:06X}\t{n}\t{lines}\t{ja}')
        added += 1
    (ROOT / 'build/dialogue_msg_rec.tsv').write_text('\n'.join(out) + '\n', encoding='utf-8', newline='\n')

    print(f'corpus: {len(out) - 1} rows ({added} added) -> build/dialogue_msg_rec.tsv')
    print(f'draft:  {len(rows)} recovered rows + {len(fixes)} defect fixes '
          f'-> build/tr/draft_manual_rec.tsv')

    # no two write rows may overlap: the writer refuses, but fail here with the pair named
    spans = sorted((o, o + 1 + n) for o, n, _e in rows)
    for (a0, a1), (b0, _b1) in zip(spans, spans[1:]):
        if a1 > b0:
            print(f'  OVERLAP 0x{a0:06X}..0x{a1:06X} with 0x{b0:06X}')
            return 1
    print('no overlaps')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
