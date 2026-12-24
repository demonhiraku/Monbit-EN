"""Fit check for review-lane rewrites: does new English fit the slot it replaces?

A lane returns TSV rows `id<TAB>offsets<TAB>budget<TAB>new_en` (the batch file's own columns, with `new_en` filled).
For every row this checks what the build will enforce, so a lane can iterate before handing back:

  bytes   the DTE-encoded body (frozen shipped table `tr/dte_dict_rec96.bin`) must be <= budget
  width   every drawn line <= 188 px with a 6-letter name in each slot and digits for [10]-[19]
  lines   every page ({1E}) <= 3 drawn lines (the field box shows 3)
  slots   the @-slots and [1B] count of the original are kept (a lost @M drops a name; [1B] ends the record)
  numbers every number and bare [10]-[19] digit slot of the original is kept (+38 -> +18 ships a wrong stat)
  chars   no character the font cannot draw (non-ASCII is a row FAIL, never a crash), no raw newline (encodes
          as 0x0A, not a break) and no doubled backslash before n (draws a stray backslash). The only line
          breaks are a literal backslash-n and `|`, both 0x0D.
  {1B}    the encoder drops `{1B}` (0 bytes, see dte_compress.enc_body), so a changed `{1B}` count is a
          WARN, not a FAIL. The terminator that matters is `[1B]`.

  python build/tr/review_fit.py LANE_OUT.tsv            # PASS/FAIL per row, exit 1 on any FAIL
  python build/tr/review_fit.py --text 51 "So @M was the Great\\nPriest of the Monbit tribe!\\nBe sure to beat Gheel!"
"""
import argparse
import collections
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'build'))
import dte_compress as C              # noqa: E402
import width as W                      # noqa: E402

TABLE = (ROOT / 'build/tr/dte_dict_rec96.bin').read_bytes()
LIMIT_PX, BOX_LINES = 188, 3


def nbytes(en):
    return len(C.encode_body_min(C.enc_body(C._normalize(en)), TABLE))


BREAK = re.compile(r'\\n|\|')                     # literal backslash-n or |, both encode as 0x0D
SLOT = re.compile(r'@\[1[0-7]\]|@[A-Z]')
NUM = re.compile(r'\[1[0-9]\]|\d+')
HEXADDR = re.compile(r'\b0x[0-9A-Fa-f]{4,}\b')    # 2 shipped rows (0x7D77AD, 0x7D7D1E) draw their own offset


def drawn(line):
    s = re.sub(r'\{1[AB]\}|\[1B\]', '', line)
    s = SLOT.sub('usery', s)
    return re.sub(r'\[1[0-9]\]', '5', s).strip()


def numbers(s):
    """Digit runs and bare [10]-[19] digit slots, outside @-slots and the [1B] terminator."""
    s = SLOT.sub(' ', s).replace('[1B]', ' ')
    s = HEXADDR.sub(' ', s)            # a leaked `0x7D77AD` address is a defect, not a number to keep
    s = re.sub(r'\{[0-9A-Fa-f]{2}\}', ' ', s)
    return sorted(NUM.findall(s))


def digits(s):
    """Number runs as drawn: a bare [1x] draws digit x (text_byte_classes), so `[13][17]` and `37` are equal."""
    s = SLOT.sub(' ', s).replace('[1B]', ' ')
    s = HEXADDR.sub(' ', re.sub(r'\{[0-9A-Fa-f]{2}\}', ' ', s))
    s = re.sub(r'\[(?!1[0-9]\])[0-9A-Fa-f]{2}\]', ' ', s)    # other raw bytes ([1F] ...) are not numbers
    s = re.sub(r'\[1([0-9])\]', r'\1', s)
    return sorted(re.findall(r'\d+', s))


def jp_digits(jp):
    """The same from the Japanese: ＠·1x· is a slot (dropped), a bare ·1x· is digit x, ０-９ are digits."""
    s = re.sub(r'⟨[0-9A-Fa-f]+⟩', ' ', jp)                    # undecoded SJIS codes
    s = re.sub(r'＠·1[0-9]·', ' ', s)
    s = re.sub(r'·1([0-9])·', r'\1', s)
    s = s.translate({0xFF10 + k: str(k) for k in range(10)})
    s = re.sub(r'\{[0-9A-Fa-f]{2}\}|·[0-9A-Fa-f]{2}·', ' ', s)
    return sorted(re.findall(r'\d+', s))


WORDNUM = {w: str(k) for k, w in enumerate('zero one two three four five six seven eight nine ten'.split())}
WORDNUM.update({'once': '1', 'twice': '2', 'first': '1', 'second': '2', 'third': '3'})


def jp_slots(jp):
    """@-slots the JP carries: ＠·10·..＠·17· -> @[10]..@[17], ＠Ｍ -> @M (full-width letter)."""
    s = [f'@[{m}]' for m in re.findall(r'＠·(1[0-7])·', jp)]
    s += ['@' + chr(ord(c) - 0xFEE0) for c in re.findall(r'＠([Ａ-Ｚ])', jp)]
    return sorted(s)


def words_cover(en, have, want):
    """True when the English has no digit the JP lacks and every missing JP digit is said as a word
    ("One person" for ·11·人). Written s58c: the lane brief tells writers to spell small numbers out."""
    have, want = collections.Counter(have), collections.Counter(want)
    if have - want:
        return False
    words = collections.Counter(WORDNUM[w] for w in re.findall(r'[a-z]+', en.lower()) if w in WORDNUM)
    return not (want - have) - words


def check(en, budget, orig=None, jp=None):
    """Return (bytes, errors, warnings)."""
    errs, warns = [], []
    if '\n' in en or '\r' in en:
        errs.append('raw newline (encodes as 0x0A, not a break): write a literal backslash-n')
    if re.search(r'\\\\n', en):
        errs.append('doubled backslash before n (draws a stray backslash)')
    bad = sorted({c for c in en if not (0x20 <= ord(c) < 0x7F) and not C._normalize(c)})
    if bad:     # curly quotes, ... and e-acute are mapped to ASCII by the encoder; anything else is dropped
        errs.append('non-ASCII, dropped by the encoder: ' + ' '.join(f'{c}(U+{ord(c):04X})' for c in bad))
    en = C._normalize(en.replace('\r', '').replace('\n', '\\n'))   # what the build encodes; raw newline already FAILed
    if HEXADDR.search(en):
        errs.append(f'leaked address {HEXADDR.search(en).group()} (would be drawn as text)')
    b = nbytes(en)
    if b > budget:
        errs.append(f'bytes {b}>{budget}')
    for pg in en.split('{1E}'):
        ls = [drawn(x) for x in BREAK.split(pg)]
        ls = [x for x in ls if x]
        if len(ls) > BOX_LINES:
            errs.append(f'page has {len(ls)} lines')
        for x in ls:
            w = W.width(x)
            if w > LIMIT_PX:
                errs.append(f'{w}px "{x[:30]}"')
    if jp is not None:                   # slots from the JP: matched all 1,542 good rows (s58c); some stock rows
        a, o = sorted(SLOT.findall(en)), jp_slots(jp)       # print a name where the JP prints a digit
        if a != o:
            errs.append(f'slots differ from the JP {o} -> {a}')
    if orig is not None:
        toks = [('[1B]', re.compile(r'\[1B\]'))] + ([] if jp is not None else [('slots', SLOT)])
        for name, tok in toks:
            a, o = sorted(tok.findall(en)), sorted(tok.findall(orig))
            if a != o:
                errs.append(f'{name} changed {o} -> {a}')
    if jp is not None:                   # the JP is the authority on numbers when we have it
        a, o = digits(en), jp_digits(jp)
        if a != o and not words_cover(en, a, o):
            errs.append(f'numbers differ from the JP {o} -> {a}')
    elif orig is not None:
        a, o = numbers(en), numbers(orig)
        if a != o:
            errs.append(f'numbers changed {o} -> {a}')
    if orig is not None:
        if en.count('{1B}') != orig.count('{1B}'):
            warns.append(f'{{1B}} {orig.count("{1B}")} -> {en.count("{1B}")} (0 bytes, cosmetic)')
    return b, errs, warns


COLS = ['id', 'offsets', 'budget', 'flags', 'qa_detail', 'jp', 'en', 'new_en', 'note']   # the batch layout


def read_lane(path):
    """Rows of a lane TSV as dicts. A header without `new_en` (seen s58c: one character per tab-joined
    cell) falls back to the batch layout COLS when the data rows have its column count; else it refuses."""
    raw = pathlib.Path(path).read_bytes()
    enc = 'utf-16' if raw[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-8-sig'
    lines = [x for x in raw.decode(enc).splitlines() if x]
    hdr = lines[0].split('\t')
    if 'new_en' not in hdr:
        if not all(len(x.split('\t')) == len(COLS) for x in lines[1:]):
            sys.exit(f'{path}: header has no new_en column and the rows are not the {len(COLS)}-column batch layout')
        hdr = COLS
    return [dict(zip(hdr, x.split('\t'))) for x in lines[1:]]


def verdict(e, w):
    return 'FAIL' if e else ('WARN' if w else 'PASS')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('tsv', nargs='?')
    ap.add_argument('--text', nargs=2, metavar=('BUDGET', 'EN'))
    ap.add_argument('--orig', help='with --text: the shipped English, to check slots/numbers against')
    a = ap.parse_args()
    if a.text:
        b, e, w = check(a.text[1], int(a.text[0]), a.orig)
        print(f'{verdict(e, w)}  {b}/{a.text[0]} B  ' + '; '.join(e + w))
        sys.exit(1 if e else 0)
    bad = n = 0
    for r in read_lane(a.tsv):
        new = (r.get('new_en') or '').strip()
        if not new:
            continue
        n += 1
        b, e, w = check(new, int(r['budget']), r.get('en'))
        if e:
            bad += 1
        print(f'{verdict(e, w)}  {r["id"]}  {b}/{r["budget"]} B  ' + '; '.join(e + w))
    print(f'{n - bad}/{n} rows fit')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
