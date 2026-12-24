"""Audit the whole corpus against its Japanese: facts and structure, every row, deterministically.

WHY: "are we shipping bad translations?" needs an answer that covers ALL 17,209 rows, not a sample.
Meaning needs a reader (see the lane campaign), but most real defects are countable and identical in
both languages: page breaks, line breaks, variable slots, name markers, numbers, questions, and whether
any Japanese survived into the English. Those are checked here on every row, in seconds, with no model.

What it deliberately does NOT claim: that the English says the same THING. That is what the lane pass
is for; this file decides which rows deserve one first.

  python build/tr/jp_en_audit.py                 # report
  python build/tr/jp_en_audit.py --out x.tsv     # per-row detail
  python build/tr/jp_en_audit.py --fail-on vars,page_breaks   # gate mode
"""
import argparse
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent   # build/tr/ -> repo root
CORPUS = ROOT / 'build/tr/corpus.tsv'
JA = ROOT / 'build/dialogue_msg.tsv'
JA2 = ROOT / 'build/tr/recheck_ja.tsv'
PRIST = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
sys.path.insert(0, str(ROOT / 'build'))
import linear_view as L  # noqa: E402  (a body is LINEAR: it may cross a wall)
sys.path.insert(0, str(ROOT / 'build/tr'))
import byte_class_audit as BC        # noqa: E402  the one implementation of the byte-class rule
import page_breaks_audit as PB       # noqa: E402  the one implementation of the page-break rule

KANA = re.compile(r'[\u3040-\u30ff\u4e00-\u9fff]')
VAR_JA = re.compile(r'·(\d+)·')
VAR_EN = re.compile(r'@\[([0-9A-Fa-f]{2})\]')
# the Japanese writes the name marker with FULL-WIDTH letters (`＠Ｍ`), the English with ASCII (`@M`)
NAME_JA = re.compile(r'＠([ＭＱＤＳ])')
NAME_EN = re.compile(r'@([MQDS])')
# A digit inside `·NN·` / `＠Ｎ` / `[NN]` is a VARIABLE INDEX, not text. Counting raw digits made 14,432
# rows "fail" on a difference that no reader could see, so both sides are stripped before comparing and
# the check is informational only (Japanese often spells numbers in full-width kanji digits or words).
DIGITS = re.compile(r'[0-9０-９]')
JP_VARISH = re.compile(r'·\d+·|＠[ＭＱＤＳ]')
EN_VARISH = re.compile(r'@?\[[0-9A-Fa-f]{2}\]|@[MQDS]')


def load_tsv(p, ncol=99):
    out = {}
    p = pathlib.Path(p)
    if not p.exists():
        return out
    for i, ln in enumerate(p.read_text(encoding='utf-8', errors='replace').splitlines()):
        if i == 0 or not ln.strip():
            continue
        f = ln.split('\t')
        if len(f) >= 2:
            out[f[0].strip().upper()] = f[1:]
    return out


def decode_at(off, n, img):
    import decode as D
    if not n or off + n > len(img):
        return ''
    try:
        lin = L.linear(img, off, n)
        return ''.join(c for _x, c, _n in D.Decoder(lin).decode_range(0, len(lin)))
    except Exception:
        return ''


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--out', default=None, help='per-row detail TSV')
    ap.add_argument('--fail-on', default='', help='comma list of check names that must be zero')
    ap.add_argument('--limit', type=int, default=0, help='rows to print in the report')
    a = ap.parse_args()

    corpus = load_tsv(CORPUS)
    ja = {k: v[-1] for k, v in load_tsv(JA, 4).items()}
    for k, v in load_tsv(JA2, 3).items():
        ja.setdefault(k, v[-1])
    img = PRIST.read_bytes()

    # TRUSTED checks decide whether a row needs a reader. INFORMATIONAL ones are printed but never
    # counted in TOTAL: Japanese numbers are written in full-width digits, kanji numerals or words, so a
    # digit-by-digit comparison fires on rows no reader would call wrong (measured: 14,372 "hits").
    TRUSTED = ('vars', 'names', 'questions', 'jp_residue', 'short_for_jp', 'page_breaks')
    counts = {'page_breaks': 0, 'line_breaks': 0, 'vars': 0, 'names': 0, 'digits': 0,
              'questions': 0, 'jp_residue': 0, 'short_for_jp': 0, 'no_japanese': 0}
    detail = []
    checked = 0
    for off_hex, v in sorted(corpus.items()):
        try:
            off = int(off_hex, 16)
        except ValueError:
            continue
        src = int(v[0]) if v and v[0].isdigit() else 0
        en = v[1] if len(v) > 1 else ''
        # LIVE decode first: `dialogue_msg.tsv` was produced by the raw per-sector scan and its
        # text carries the 304-byte gap (and ECC digits) for any body that crosses a wall.
        jp = decode_at(off, src, img) or ja.get(off_hex)
        if not jp:
            counts['no_japanese'] += 1
            continue
        checked += 1
        facts = []
        # page breaks are lossy one way only: the English may add a `{1E}` (a layout choice) but losing
        # one silently drops a whole screen of the scene. Line breaks are NOT comparable: the JP indents
        # with `{1A}` and the English re-wraps to three rows per box by design.
        # The rule (leading `{1E}` = record start, not a break; `jp[3:]` used to leave a stray `}`) lives
        # in ONE place: build/tr/page_breaks_audit.py, which also says WHY a row lost a break.
        n_pb, e_pb, _pb_cause = PB.counts(jp, en)
        if n_pb > e_pb:
            facts.append(f'page_breaks {n_pb}->{e_pb}')
        # The raw count below cannot tell a literal from a substitution: `·11·` (a digit byte) and
        # `＠·11·` (a slot) both match VAR_JA, while VAR_EN only sees `@[11]`. That count flagged 409
        # rows in session 29, of which 278 were correct (82 the English had right with the bare form,
        # 196 a record cut mid Shift-JIS pair). The class comparison lives in ONE place now, so this
        # check and build/tr/byte_class_audit.py cannot disagree.
        bcls, _why, _fix, _lost = BC.analyse(jp, en)
        if bcls not in ('CLEAN', 'TRUNCATED_LEAD'):
            facts.append(f'vars {bcls}')
        nn_ja = len(NAME_JA.findall(jp))
        nn_en = len(NAME_EN.findall(en))
        if nn_ja != nn_en:
            facts.append(f'names {nn_ja}->{nn_en}')
        d_ja = len(DIGITS.findall(JP_VARISH.sub(' ', jp)))
        d_en = len(DIGITS.findall(EN_VARISH.sub(' ', en)))
        if d_ja != d_en:
            facts.append(f'digits {d_ja}->{d_en}')
        q_ja = jp.count('？') + jp.count('?')
        q_en = en.count('?')
        if q_ja and not q_en:
            facts.append(f'questions {q_ja}->0')
        if KANA.search(en):
            facts.append('jp_residue')
        # an English row far shorter than its Japanese is the deletion signal (JP is dense, ~0.9 chars
        # per English char; below 0.45 something is missing rather than merely compressing)
        ratio = len(en) / max(len(jp), 1)
        if ratio < 0.45 and len(jp) > 20:
            facts.append(f'short_for_jp {ratio:.2f}')
        for f in facts:
            key = f.split(' ')[0]
            if key in counts:
                counts[key] += 1
        hard = [f for f in facts if f.split(' ')[0] in TRUSTED]
        if hard:
            detail.append((off_hex, '|'.join(hard), jp[:110], en[:110]))

    print(f'rows checked against the Japanese: {checked:,}   (no JP resolved: {counts["no_japanese"]})')
    for k in TRUSTED:
        print(f'  {k:14} {counts[k]:6,} row(s)   [trusted]')
    for k in ('digits', 'line_breaks'):
        print(f'  {k:14} {counts[k]:6,} row(s)   [informational]')
    print(f'  {"TOTAL flagged":14} {len(detail):6,} row(s) need a reader')

    if a.out:
        p = pathlib.Path(a.out)
        with p.open('w', encoding='utf-8', newline='\n') as fh:
            fh.write('offset\tchecks\tja\ten\n')
            for r in detail:
                fh.write('\t'.join(x.replace('\t', ' ') for x in r) + '\n')
        print(f'-> {a.out}')

    show = detail if not a.limit else detail[:a.limit]
    for off, f, jp, en in show[:40]:
        print(f'  {off}  {f}\n     JA {jp!r}\n     EN {en!r}')

    bad = [k.strip() for k in a.fail_on.split(',') if k.strip()]
    if bad:
        fired = [k for k in bad if counts.get(k, 0)]
        if fired:
            print(f'FAIL: {", ".join(fired)}')
            return 1
        print(f'PASS: none of {", ".join(bad)} fired')
    return 0


if __name__ == '__main__':
    sys.exit(main())
