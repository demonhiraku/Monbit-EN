"""Scope the MARKER-LESS text class: `0x00`-terminated strings with no `0x1E` box marker.

Why this exists: the corpus model only knows records that start with `0x1E`. Everything else that the
pump draws is invisible to it, and because our font is ASCII every one of those strings renders as
broken Latin on the shipped image (the intro narration at 0x250460 is the measured example). Before
translating the class, size it: which candidates are real messages, which are graphics/code that
merely decodes as kana, and which are already covered by a corpus row.

How a candidate is defined (deliberately narrow, see the tier column):

  * a maximal run of TEXT bytes containing no `0x1E`, terminated by `0x00`, length >= --min-len;
  * TEXT bytes are the encoding's single-byte kana ranges, SJIS kanji lead/trail pairs, `0x0D`,
    `0x1A`/`0x1B` markup and the runtime-variable bytes `0x10-0x19`/`0x1F` (names, prices, counts).

A bare byte-shape scan over this encoding produces ~7.7 k strings and most of the interesting ones are
FRAGMENTS that begin mid-sentence, because the run start is wherever a non-text byte happened to fall.
So every candidate gets a structural tier from its neighbours:

  tier 1  the byte before is `0x00` AND another text string starts right after the terminator.
          That is a string TABLE: two or more messages laid out back to back. Highest confidence.
  tier 2  the byte before is `0x00`, but the next byte does not begin a text string (table of one).
  tier 3  the run did not start at a terminator: a FRAGMENT, its real start is earlier in the image.
          Not translatable as-is; listed so the count is honest.

`class` then says what it is: `covered` (a corpus row already owns those bytes), `noise` (one char
repeated — the ECC/graphics case), `unwritable` (the body would run past its sector's user area, so
the ECC tool would shred anything written there), or `message`.

Usage:
  python build/markerless_scan.py                       # summary + ledger
  python build/markerless_scan.py --class message --tier 1 --work build/tr/markerless_work.tsv
  python build/markerless_scan.py --show 40             # print the longest N per class

Ledger (which one, and why): `--ledger` is build/tr/markerless_ledger.tsv, the JP-TEXT CATALOG
(offset, n, tier, class, kana, prev_hex, changed, ja) - one row per candidate string, tiered by the
scan's own confidence. It is authoritative for the JAPANESE TEXT only; its `changed` column is a
pre-refactor snapshot (2026-11-28) and must not be quoted as current state. It is NOT the occurrence
ledger (build/tr/markerless_enum.tsv), which is what the structure gates read for per-copy counts,
slot sizes and JP/EN status - regenerate that with `markerless_enumerate.py --scan-image`. The split,
and a staleness check for both, live in build/tr/markerless_ledgers.py.
"""
import argparse
import collections
import pathlib
import sys

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import strict_scan as S          # noqa: E402
import rec_work as W             # noqa: E402  (tolerant_decode is the one decoder)

PRISTINE = 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
BUILT = 'build/t2_en_dte_rec.bin'
CORPUS = 'build/dialogue_msg_rec.tsv'
TEXT_END = 0xE10000             # past this the image is audio/CD-DA, not text
SECTOR, HEADER, DATA = 2352, 16, 2048


def is_text_byte(b):
    return (0x21 <= b <= 0x72 or 0x74 <= b <= 0x80 or 0xA0 <= b <= 0xE6
            or 0x81 <= b <= 0x9F or b in (0x0D, 0x1A, 0x1B, 0x1C, 0x1D, 0x20)
            or 0x10 <= b <= 0x19 or b == 0x1F)


def in_sector(off, n):
    """Does [off, off+n] stay inside one sector's 2048-byte user area?"""
    _, o = divmod(off, SECTOR)
    return HEADER <= o and o + n < HEADER + DATA


def corpus_spans(path):
    out = []
    for i, ln in enumerate(pathlib.Path(path).read_text(encoding='utf-8').replace('\r', '').splitlines()):
        if i == 0 or not ln.strip():
            continue
        f = ln.split('\t')
        o, n = int(f[0], 0), int(f[1])
        out.append((o, o + 1 + n))
    out.sort()
    return out


def scan(img, min_len, min_kana):
    """Every maximal no-0x1E text run that ends at a 0x00."""
    cands = []
    i = 0
    while i < TEXT_END:
        if not is_text_byte(img[i]) or img[i] == 0x1E:
            i += 1
            continue
        j = i
        while j < TEXT_END and is_text_byte(img[j]) and img[j] != 0x1E:
            j += 1
        if j < TEXT_END and img[j] == 0x00 and img[j - 1] != 0x00 and (j - i) >= min_len:
            body = img[i:j]
            txt = W.tolerant_decode(body)
            kana = sum(1 for c in txt if '\u3040' <= c <= '\u30ff' or '\u4e00' <= c <= '\u9fff')
            if kana >= min_kana:
                cands.append((i, j - i, txt, kana))
        i = j if j > i else i + 1
    return cands


def classify(img, built, cands, spans):
    """Attach (tier, class) to each candidate. Order matters: covered beats noise beats fragment."""
    ends = {s + n for s, n in spans}          # body end (the 0x00 index) of each corpus row
    out = []
    for off, n, txt, kana in cands:
        end = off + n                          # index of the 0x00 terminator
        covered = any(not (end + 1 <= s or off >= e) for s, e in spans)
        prev = img[off - 1] if off else 0
        # does another text string begin right after this terminator?
        nxt = img[end + 1] if end + 1 < len(img) else 0
        chain = is_text_byte(nxt) and nxt != 0x1E
        tier = 1 if (prev == 0x00 and chain) else 2 if prev == 0x00 else 3
        top = collections.Counter(txt).most_common(1)[0][1] if txt else 0
        if covered:
            cls = 'covered'
        elif top * 2 > len(txt) or len(set(txt)) <= 2:
            cls = 'noise'
        elif not in_sector(off, n):
            cls = 'unwritable'
        else:
            cls = 'message'
        changed = built[off:off + n] != img[off:off + n]
        out.append(dict(off=off, n=n, txt=txt, kana=kana, tier=tier, cls=cls,
                        prev=prev, changed=changed, top=top))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pristine', default=PRISTINE)
    ap.add_argument('--built', default=BUILT)
    ap.add_argument('--corpus', default=CORPUS)
    ap.add_argument('--min-len', type=int, default=8)
    ap.add_argument('--min-kana', type=int, default=6)
    ap.add_argument('--ledger', default='build/tr/markerless_ledger.tsv',
                    help='JP-text CATALOG (content). Not build/tr/markerless_enum.tsv, the per-copy '
                         'occurrence ledger the structure gates read')
    ap.add_argument('--work', default=None, help='write offset/src_bytes/ja for the selected rows')
    ap.add_argument('--class', dest='cls', default=None, help='filter for --work (e.g. message)')
    ap.add_argument('--tier', type=int, default=None, help='filter for --work (1/2/3)')
    ap.add_argument('--show', type=int, default=8)
    a = ap.parse_args()

    img = (ROOT / a.pristine).read_bytes()
    built = (ROOT / a.built).read_bytes() if (ROOT / a.built).exists() else img
    spans = corpus_spans(ROOT / a.corpus)

    cands = scan(img, a.min_len, a.min_kana)
    rows = classify(img, built, cands, spans)

    print(f'{len(spans)} corpus rows; {len(rows)} marker-less candidates '
          f'(len>={a.min_len}, kana>={a.min_kana})\n')
    print(f'{"class":<11}{"n":>6}{"bytes":>10}   tier 1/2/3')
    for cls in ('message', 'covered', 'unwritable', 'noise'):
        sel = [r for r in rows if r['cls'] == cls]
        t = collections.Counter(r['tier'] for r in sel)
        print(f'{cls:<11}{len(sel):>6}{sum(r["n"] for r in sel):>10}   '
              f'{t.get(1,0):>4}/{t.get(2,0):<4}/{t.get(3,0):<4}')
    msg = [r for r in rows if r['cls'] == 'message']
    print(f'\nreal messages: {len(msg)} in {len({r["off"] for r in msg})} starts, '
          f'{sum(r["n"] for r in msg)} B')
    print(f'  still byte-identical Japanese in the build: {sum(1 for r in msg if not r["changed"])}')
    print(f'  already changed by us:                      {sum(1 for r in msg if r["changed"])}')
    t1 = [r for r in msg if r['tier'] == 1]
    print(f'  tier 1 (inside a real string table):        {len(t1)}  {sum(r["n"] for r in t1)} B')

    with open(ROOT / a.ledger, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('offset\tn\ttier\tclass\tkana\tprev_hex\tchanged\tja\n')
        for r in sorted(rows, key=lambda r: r['off']):
            fh.write(f'0x{r["off"]:06X}\t{r["n"]}\t{r["tier"]}\t{r["cls"]}\t{r["kana"]}\t'
                     f'{r["prev"]:02X}\t{int(r["changed"])}\t{r["txt"]}\n')
    print(f'\n-> {a.ledger}')

    show = sorted(msg, key=lambda r: -r['n'])
    if a.show:
        print(f'\nlongest {a.show} real messages:')
        for r in show[:a.show]:
            print(f'  0x{r["off"]:06X} n={r["n"]:3d} tier{r["tier"]} '
                  f'prev={r["prev"]:02X} {"CHANGED" if r["changed"] else "jp     "}  {r["txt"][:60]}')

    if a.work:
        sel = [r for r in msg
               if (a.cls is None or r['cls'] == a.cls) and (a.tier is None or r['tier'] == a.tier)]
        w = pathlib.Path(a.work)
        w.parent.mkdir(parents=True, exist_ok=True)
        with open(w, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write('offset\tsrc_bytes\tja\n')
            for r in sorted(sel, key=lambda r: r['off']):
                fh.write(f'0x{r["off"]:06X}\t{r["n"]}\t{r["txt"]}\n')
        print(f'-> {w}  ({len(sel)} rows)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
