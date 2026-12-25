"""Merge review-lane output into the corpus override draft.

Reads every `build/tr/review_s58/out/batch_*.tsv` (a batch file with `new_en` filled), re-runs the fit check
(review_fit.check) on each rewrite, and writes one row per OFFSET to
`build/tr/draft_manual_zzzzzzzzzzzzzz_review_s58.tsv` (offset, that offset's src_bytes, new_en). A rewrite that
fails the check is refused and listed; nothing else is written. The draft sorts after every other draft_manual
file, so it wins the merge; `rec_assemble.sh` must list it in EXTRA (one line, added with the first merge).

  python build/tr/review_merge.py          # check + write
  python build/tr/review_merge.py --check  # report only
  python build/tr/review_merge.py --dir build/tr/review_s58/final   # the s58c final pass (review_final.py assemble)
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'build/tr'))
import review_fit as F                  # noqa: E402
sys.path.insert(0, str(ROOT / 'build'))
import region_classify as RC            # noqa: E402
import review_wrap as RW                # noqa: E402

OUTDIR = ROOT / 'build/tr/review_s58/out'
DRAFT = ROOT / 'build/tr/draft_manual_zzzzzzzzzzzzzz_review_s58.tsv'


def wall_pairs():
    """Offsets of both halves of every sector-wall fragment (tr/fragment_pairs.tsv, written by fragment_gate).
    A fragment's recorded offset may sit 1-2 bytes before its text (fragment_gate docstring), so those count too."""
    out = set()
    for l in (ROOT / 'build/tr/fragment_pairs.tsv').read_text(encoding='utf-8').splitlines()[1:]:
        f = l.split('\t')
        for v in f[0], f[1], f[3]:
            if v.startswith('0x'):
                out.update(int(v, 16) + d for d in (0, 1, 2))
    return out


PAIRS = wall_pairs()
import ascii_lane_gate as AL            # noqa: E402
JP_IMG = (ROOT / 'build/t2_vwf.bin').read_bytes()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--dir', default=str(OUTDIR), help='folder of batch_*.tsv (final pass: review_s58/final)')
    a = ap.parse_args()
    bud, key = {}, {}
    for l in (ROOT / 'build/tr/corpus.tsv').read_text(encoding='utf-8').split('\n')[1:]:
        p = l.split('\t')
        if len(p) > 2:
            bud[int(p[0], 16)] = int(p[1])
            key[int(p[0], 16)] = p[0]          # the corpus's own spelling (0X0904F6): a re-spelled key is a NEW row
    rows, bad, seen, skipped, repaired, labels_taken = [], [], {}, set(), set(), set()
    for f in sorted(pathlib.Path(a.dir).glob('batch_*.tsv')):
        for r in F.read_lane(f):
            new = (r.get('new_en') or '').strip()
            if not new:
                continue               # empty = no rewrite produced: keep the shipped English
            if 'NO FIT' in (r.get('note') or ''):
                bad.append(f'{f.name} {r["id"]}: note says NO FIT')
                continue
            for o in (int(v, 16) for v in r['offsets'].split(',')):
                if o in PAIRS:                 # a sector-wall fragment or its continuation: the two halves draw as ONE
                    skipped.add(o)             # line (fragment_gate measures the JOIN), so one half is never rewritten
                    continue
                if RC.in_devtool(o):           # the shipped dev-tool fragment: unreachable (region_classify), and
                    skipped.add(o)             # code_aware_devtool ratchets its claims - the review never touches it
                    continue
                if o not in bud:               # not a corpus row (e.g. the 51 editor strings at 0x904F6..): adding it
                    skipped.add(o)             # would write a NEW record to the disc; the review only rewrites rows
                    continue
                if AL.is_label_row(AL.pristine_body(JP_IMG, o, bud[o]), o):
                    # A label ships PLAIN ASCII (ascii_lane_gate: no DTE under $FB/$FC). s59: take the review's
                    # wording only when it fits the slot uncompressed on one line; skipping labels wholesale
                    # threw away real fixes ("Moon pearl" -> "Moon Veil" for つきのべーる).
                    plain = F.C.enc_body(F.C._normalize(new))
                    if ('\\n' in new or '{' in new or len(plain) > bud[o] or any(b >= 0x80 for b in plain)):
                        skipped.add(o)
                        continue
                    if o in seen and seen[o] != new:
                        bad.append(f'{f.name} {r["id"]} {o:#x}: two different rewrites for one label')
                        continue
                    seen[o] = new
                    rows.append(f'{key[o]}\t{bud[o]}\t{new}')
                    labels_taken.add(o)
                    continue
                if r['en'].startswith('\\n') and not new.startswith('\\n'):
                    new = '\\n' + new        # the record continues a line already on screen (wrap_phase_gate)
                rep = RW.fix_page_ends(new)    # a page that ends on "the/to/in" re-paged by words (corpus_qa T7)
                if rep != new and rep.count('{1E}') >= new.count('{1E}') and not F.check(rep, bud[o], r['en'], r['jp'])[1]:
                    new = rep
                    repaired.add(o)
                b, e, w = F.check(new, bud[o], r['en'], r['jp'])   # numbers vs the JP, slots vs the stock
                if e:
                    bad.append(f'{f.name} {r["id"]} {o:#x}: ' + '; '.join(e))
                    continue
                if o in seen and seen[o] != new:
                    bad.append(f'{f.name} {r["id"]} {o:#x}: two different rewrites for one offset')
                    continue
                seen[o] = new
                rows.append(f'{key[o]}\t{bud[o]}\t{new}')
    print(f'{len(rows)} offset row(s) fit, {len(bad)} refused, {len(skipped)} offset(s) skipped (wall-fragment halves, dev-tool fragment, or not corpus rows)')
    for b in bad[:50]:
        print('  REFUSED', b)
    ov = pathlib.Path(a.dir) / 'overrides.tsv'     # s58c: 25 rows with page breaks restored to the JP's count
    if ov.exists():                                  # (page_breaks_audit B_break_missing); same offset key wins
        o_rows = {l.split('\t')[0]: l for l in ov.read_text(encoding='utf-8').splitlines()[1:] if l.strip()}
        for k, l in o_rows.items():
            f = l.split('\t')
            b, e, w = F.check(f[2], int(f[1]))
            if e:
                bad.append(f'override {k}: ' + '; '.join(e))
        rows = [o_rows.get(r.split('\t')[0], r) for r in rows]
        print(f'{len(o_rows)} override row(s) from {ov.name}')
    print(f'{len(repaired)} offset(s) had a page ending on a function word re-paged')
    print(f'{len(labels_taken)} label offset(s) took the review wording (fits plain ASCII)')
    if not a.check and rows:
        DRAFT.write_text('offset\tsrc_bytes\ten\n' + '\n'.join(sorted(set(rows))) + '\n', encoding='utf-8')
        print(f'-> {DRAFT.relative_to(ROOT)}')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
