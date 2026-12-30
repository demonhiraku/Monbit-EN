"""Expand the extension translations to every duplicate body and build the extended corpus.

The batches translate one *representative* offset per distinct Japanese text; the image holds 2,194
copies of those 1,294 texts. This expands each translation to all copies, then writes:

  build/tr/draft_ext_all.tsv      offset, src_bytes, en        (merge input, wins by name)
  build/dialogue_msg_ext.tsv      offset, src_bytes, lines, ja (corpus + the extension)

Usage: python build/ext_expand.py [--dry]
"""
import argparse
import collections
import pathlib

ROOT = pathlib.Path(__file__).parent.parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--full', default='build/messages_full.tsv')
    ap.add_argument('--corpus', default='build/dialogue_msg.tsv')
    ap.add_argument('--drafts', default='build/tr')
    ap.add_argument('--out-corpus', default='build/dialogue_msg_ext.tsv')
    ap.add_argument('--out-draft', default='build/tr/draft_ext_all.tsv')
    a = ap.parse_args()

    # 1. every message body the scan found that is not in the original corpus
    import sys
    sys.path.insert(0, str(ROOT / 'build'))
    import reinsert as R
    img = (ROOT / 'build/t2_vwf.bin').read_bytes()
    slot_end = R.slot_end
    ext, dropped = [], 0
    for ln in (ROOT / a.full).read_text(encoding='utf-8').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) == 4 and f[2] == 'no':
            off = int(f[0], 16)
            real = slot_end(img, off)        # the image is the authority, never the scan's column
            if real is None:
                dropped += 1                 # scan false positive: not a 0x1E..0x00 slot here
                continue
            ext.append((off, real, f[3]))
    if dropped:
        print(f'dropped {dropped} scan rows that are not message slots in the image')
    # 1b. rows the gate proved it cannot reproduce (16 as of the first extended build) are dropped
    # by offset; they need the writer/decoder investigated, not shipping.
    badp = ROOT / 'build/tr/ext_bad.txt'
    if badp.exists():
        badset = {int(x, 16) for x in badp.read_text(encoding='utf-8').split() if x.strip()}
        before = len(ext)
        ext = [r for r in ext if r[0] not in badset]
        if before != len(ext):
            print(f'dropped {before - len(ext)} rows the gate cannot reproduce')

    by_text = collections.defaultdict(list)
    for off, n, ja in ext:
        by_text[ja].append((off, n))

    # 2. translations produced by the batch runs, keyed by the offset the model answered for
    got = {}
    for p in sorted((ROOT / a.drafts).glob('draft_ext_*.tsv')):
        for ln in p.read_text(encoding='utf-8').splitlines()[1:]:
            f = ln.split('\t')
            if len(f) >= 3 and f[2].strip():
                # the lane keeps {1A}/{1B} markers in its answers; enc_body drops them anyway, so
                # strip here or the fit sees inflated byte counts. Key by int offset to match ext.
                got[int(f[0], 16)] = f[2].replace('{1A}', '').replace('{1B}', '').strip()

    # 3. drop rows whose body runs past the next message's start (a 0x00 search that jumped over a
    # nested page). Two overlapping writes corrupt each other, and the gate catches it as garbage.
    ext.sort()
    # also drop any extension row that overlaps an ORIGINAL corpus row: both get written, and the
    # later write eats the other, which is what the gate reports as "does not decode back".
    base_rngs = []
    for ln in (ROOT / a.corpus).read_text(encoding='utf-8').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) >= 2:
            o0 = int(f[0], 16)
            base_rngs.append((o0, o0 + 1 + int(f[1])))
    base_rngs.sort()
    keep = []
    for off, n, ja in ext:
        end = off + 1 + n
        clash = any(not (end <= s or off >= e) for s, e in base_rngs)
        if clash:
            dropped += 1
            continue
        keep.append((off, n, ja))
    ext = keep
    clean = []
    for k, (off, n, ja) in enumerate(ext):
        end = off + 1 + n
        nxt = ext[k + 1][0] if k + 1 < len(ext) else 1 << 62
        if end > nxt:
            dropped += 1
            continue
        clean.append((off, n, ja))
    ext = clean
    if dropped:
        print(f'dropped {dropped} overlapping/foreign rows; {len(ext)} extension bodies kept')
    by_text = collections.defaultdict(list)
    for off, n, ja in ext:
        by_text[ja].append((off, n))

    # 3b. expand: a translation for any copy of a text is the translation for all copies
    rows, missing = [], 0
    for ja, copies in by_text.items():
        en = next((got[o] for o, _ in copies if o in got), None)
        if en is None:
            missing += 1
            continue
        for off, n in copies:
            rows.append((off, n, en))

    print(f'{len(ext)} bodies / {len(by_text)} distinct texts')
    print(f'translated distinct texts: {len(by_text) - missing}; missing: {missing}')
    print(f'expanded rows: {len(rows)}')

    (ROOT / a.out_draft).write_text(
        'offset\tsrc_bytes\ten\n' + ''.join(f'0x{o:06X}\t{n}\t{e}\n' for o, n, e in rows),
        encoding='utf-8', newline='\n')

    # 4. corpus = original rows + extension rows (offset, src_bytes, lines, ja)
    base = (ROOT / a.corpus).read_text(encoding='utf-8').splitlines()
    have = {ln.split('\t')[0].upper() for ln in base[1:]}
    out = [base[0]]
    out += base[1:]
    added = 0
    for off, n, ja in ext:
        if off in have:
            continue
        lines = ja.count(chr(92) + 'n') + 1
        out.append(f'0x{off:06X}\t{n}\t{lines}\t{ja}')
        added += 1
    (ROOT / a.out_corpus).write_text('\n'.join(out) + '\n', encoding='utf-8', newline='\n')
    print(f'corpus: {len(out) - 1} rows ({added} added) -> {a.out_corpus}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
