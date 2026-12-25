"""rewrite_markers gate: Phase 3 marker integrity for the rewrite work TSV.

For every unit except voice-subtitle, the English carries exactly the runtime markers of its pristine
JP line:
  JP ＠·NN·   -> EN @[NN]       (slot 0x10..0x17 only; @[18]/@[19] are illegal)
  JP ·NN·     -> EN [NN]        (raw runtime byte)
  JP ＠M/Q/D/S -> EN @M/@Q/@D/@S (name substitutions)
  JP {1E}     -> EN {1E}        (page break)
Exception (the maintainer, 2026-12-15 and 2026-12-19): an item description opening `＠·10·（reading）` shows the long name only, so
its English must NOT carry that @[10] (it draws the short menu name in front of the long one).
JP layout controls {1A} and {1B} do not ship in English (legacy EN convention: English layout uses
the \\n escape and {1E}); braces around them in the English are rejected.
Also rejects control bytes / non-ASCII in the English (style_gate covers raw Japanese separately).

Input: build/tr/rewrite/final_en.tsv (or --work FILE). Findings -> build/tr/rewrite/rewrite_markers_findings.tsv
Usage: python build/rewrite_markers_gate.py [--work FILE] [--selftest]
"""
import argparse
import csv
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
RW = ROOT / 'build/tr/rewrite'
FIND = RW / 'rewrite_markers_findings.tsv'

_MK_NAMED = re.compile(r'＠·([0-9A-Fa-f]{2})·')
_MK_LETTER = re.compile(r'＠([ＭＱＤＳ])')
_MK_VAR = re.compile(r'·([0-9A-Fa-f]{2})·')
LMAP = {'Ｍ': 'M', 'Ｑ': 'Q', 'Ｄ': 'D', 'Ｓ': 'S'}

_DESC = re.compile(r'^＠·10·（')             # item description: short name, then the reading

_FOUND_NAMED = re.compile(r'@\[([0-9A-Fa-f]{2})\]')
_FOUND_BARE = re.compile(r'(?<!@)\[([0-9A-Fa-f]{2})\]')
_FOUND_LETTER = re.compile(r'@([MQDS])(?![A-Za-z0-9])')


def expect_tokens(ja):
    ja = _DESC.sub('（', ja)
    named = sorted('@[' + x.upper() + ']' for x in _MK_NAMED.findall(ja))
    bare_src = _MK_NAMED.sub('', ja)
    bare = sorted('[' + x.upper() + ']' for x in _MK_VAR.findall(bare_src))
    letters = sorted('@' + LMAP[x] for x in _MK_LETTER.findall(ja))
    return named, bare, letters, ja.count('{1E}')


def found_tokens(en):
    named = sorted('@[' + x.upper() + ']' for x in _FOUND_NAMED.findall(en))
    bare_src = _FOUND_NAMED.sub('', en)
    bare = sorted('[' + x.upper() + ']' for x in _FOUND_BARE.findall(bare_src))
    letters = sorted('@' + x for x in _FOUND_LETTER.findall(en))
    return named, bare, letters, en.count('{1E}')


def check(ja, en):
    """returns list of problem strings (empty = ok)."""
    probs = []
    if not en:
        return ['empty']
    if any(ord(c) > 0x7E or (ord(c) < 0x20 and c not in '\t') for c in en):
        probs.append('non-ascii-or-control')
    if re.search(r'\{1[AB]\}', en):
        probs.append('JP-layout-token-in-EN')
    exp = expect_tokens(ja)
    got = found_tokens(en)
    if exp != got:
        probs.append('markers want named=%s bare=%s sub=%s page=%d got named=%s bare=%s sub=%s page=%d' %
                     (exp[0], exp[1], exp[2], exp[3], got[0], got[1], got[2], got[3]))
    for x in got[0]:
        n = int(x[2:4], 16)
        if not (0x10 <= n <= 0x17):
            probs.append('illegal-slot ' + x)
    if re.search(r'\{[0-9A-Fa-f]{2}\}', en.replace('{1E}', '')):
        probs.append('unknown-brace-token')
    return probs


def selftest():
    BS = chr(92)
    cases = [
        ('＠·10·は力つきた', '@[10] has fallen', True),
        ('＠Ｍは念波を使った', '@M used Psi', True),
        ('＠Ｍは念波を使った', '@M used Psi and @M laughed', False),
        ('今{1A}オースの印で{1B}', 'Now by the seal of Aus', True),
        ('今{1A}オースの印で', 'Now {1A} by the seal', False),
        ('隠されし{1A}扉あり' + BS + 'n{1E}されば{1B}', 'A hidden door' + BS + 'n{1E}' + BS + 'nThen it opens', True),
        ('隠されし{1A}扉あり' + BS + 'n{1E}されば{1B}', 'A hidden door then it opens', False),
        ('＠·10·〉{1A}消費ＭＰ{1A}＠·11·' + BS + 'n＠·18·の魔法', '@[10]> MP cost @[11]' + BS + 'n@[18] magic', False),
        ('＠·10·〉{1A}消費ＭＰ{1A}＠·11·' + BS + 'n·12·の魔法', '@[10]> MP cost @[11]' + BS + 'n[12] magic', True),
        ('·10··10·{1A}', '[10][10]', True),
        ('＠·10·（りゅうのうろこ）' + BS + 'n·12·倍', 'Dragon Scale' + BS + 'nx [12]', True),
        ('＠·10·（りゅうのうろこ）' + BS + 'n·12·倍', '@[10] (Dragon Scale)' + BS + 'nx [12]', False),
        ('＠·10·（＠·12·）' + BS + 'n＠·11·', '@[12]' + BS + 'n+@[11]', True),
    ]
    ok = True
    for ja, en, want in cases:
        got = not check(ja, en)
        if got != want:
            ok = False
            print('SELFTEST FAIL', ja, en, check(ja, en), 'want ok=', want)
    print('rewrite_markers selftest', 'PASS' if ok else 'FAIL')
    return ok


def load_work(path):
    rows = {}
    with open(path, encoding='utf-8', newline='') as f:
        for r in csv.DictReader(f, delimiter='\t'):
            rows[r['unit_id']] = r['en']
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', default=str(RW / 'final_en.tsv'))
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return 0 if selftest() else 1
    units = {}
    with open(RW / 'units.tsv', encoding='utf-8', newline='') as f:
        for r in csv.DictReader(f, delimiter='\t'):
            units[r['unit_id']] = r
    work = load_work(pathlib.Path(a.work))
    checked = 0
    bad = 0
    with open(FIND, 'w', encoding='utf-8', newline='\n') as o:
        o.write('unit_id\tclass\tproblem\tdetail\n')
        for uid, u in units.items():
            if u['class'] == 'voice-subtitle':
                continue
            en = work.get(uid)
            if en is None:
                bad += 1
                o.write(f'{uid}\t{u["class"]}\tmissing-row\tno row in work TSV\n')
                continue
            checked += 1
            probs = check(u['jp_text'], en)
            for p in probs:
                bad += 1
                o.write(f'{uid}\t{u["class"]}\t{p.split(" ")[0]}\t{p[:300]}\n')
    print(f'rewrite_markers [{a.work}]: {checked} unit(s) checked, {bad} finding(s) -> {FIND}')
    return 0 if bad == 0 else 1


if __name__ == '__main__':
    sys.exit(main())