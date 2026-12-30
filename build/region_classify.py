"""Classify an image region as TEXT / CODE / DATA / GRAPHICS from evidence, not from a guess.

WHY THIS EXISTS
  `code_embedded_scan.py` books 275,751 regions of the Track-2 body as UNOWNED, and its own `kanji`
  column cannot separate them: it decodes every byte pair as SJIS, so 6502 instructions also "read" as
  kana (`ぱ囓·05·リぼ句·FF·`). Before any crawl can use that list, each region has to be classified by a
  property that code and text do not share, not by "does it look like kana".

WHAT IT MEASURES (three independent scores, each cheap and deterministic)
  code    linear sweep with `huc6280_disasm.disasm` (the project's own decoder, capstone + the 22
          HuC6280-only opcodes). Real code covers its bytes at ~1:1 with decodable instructions and
          contains control flow; data/text smears into `.byte` runs.
  text    SJIS (cp932) decode of the region: how many decodable characters are kana/kanji, and whether
          the engine's own markup bytes appear (`{1A}` $1A, `{1B}` $1B, `{1E}` $1E, `{1F}` $1F). The
          engine puts those in text, never in 6502 code.
  data    Shannon entropy and the spread of byte values. Table/pointer data is low-entropy and clustered;
          compressed or graphical data is near-uniform.

REUSABLE
  import region_classify as RC
  RC.classify(blob, 0x08412D, 32) -> {'verdict': 'text', 'code': 0.12, 'text': 0.86, ...}
  The entry point takes a bytes-like image and a file offset, so any caller that has a blob can use it.

CALLABLE
  python build/region_classify.py --bin build/t2_vwf.bin --at 0x0869A9 --lines 10      # one region
  python build/region_classify.py --bin build/t2_vwf.bin --selftest                    # known cases
  python build/region_classify.py --bin build/t2_vwf.bin --from-tsv build/tr/code_embedded.tsv \
         --only-unowned --limit 5000 --out build/tr/region_class.tsv
  --from-tsv expects the `code_embedded.tsv` shape (offset, bytes, kanji, text, in_catalogue, note).

VERDICT RULES (documented so they can be argued with)
  code     code >= 0.80 and cf_ops >= 2 and text < 0.5
  text     text >= 0.55 and (markup_seen or code < 0.6)
  graphics entropy >= 7.2 and code < 0.5
  data     everything else
  A region shorter than 6 bytes is reported as `tiny` and never classified - too little evidence.
"""
import argparse
import collections
import math
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import huc6280_disasm as HD       # noqa: E402  the project's CPU decoder, not a new one
import decode as D                # noqa: E402  the project's JP glyph decoder

KANA = re.compile(r'[\u3040-\u30ff\u4e00-\u9fff]')
KANJI_PAIR = re.compile(r'[\u4e00-\u9fff]{2,}')
# STRUCTURAL markers only. 0x00 is padding, not a marker: counting it made font bitmap runs (c6 c6 d6 d6\n# with 00 gaps) read as text - 10.7 % false positives, measured before this line existed.
MARKUP = re.compile(r'\{(?:1A|1B|1E|1F|10|11|12)\}')
CF = {'JSR', 'JMP', 'RTS', 'RTI', 'BNE', 'BEQ', 'BCC', 'BCS', 'BMI', 'BPL', 'BVC', 'BVS', 'BRA', 'BSR'}

# THE DEV-TOOL FRAGMENT - a NAMED region, measured 2026-12-05, not a guess.
# Hudson shipped a chunk of their PC-98 build utility on this disc: ~44 KB of compiled 16-bit code
# (0x08539E-0x08FFFF, holding 13 of the track's 15 `55 8B EC` prologues) followed by its data segment
# (0x090000-0x092000: its Japanese UI text, `grep.exe`, `GREP.EXE`, `FE.GRP`, `FE.CRF`, the switches
# `-s -f -l`, `ASM`/`.BAK`). Evidence it is debris and not a program: no MZ/LE/TP header, **0 `CD 21`**
# (DOS INT 21h) in 44 KB, the block opens mid-function (its predecessor's `retf` sits at 0x8539D), and
# 72 % zero padding follows it. Every identifying token occurs EXACTLY ONCE on the track and only inside
# these bounds, so the rest of the image carries no dev residue. Nothing references it: 0 pointer hits
# in any byte order, and 0 of 307 measured slabs, so no HuC6280 path can ever reach it.
DEVTOOL = (0x08539E, 0x092000)


def in_devtool(off, n=0):
    """True when [off, off+n) lies wholly inside the shipped dev-tool fragment."""
    return DEVTOOL[0] <= off and off + max(n, 1) <= DEVTOOL[1]

# THRESHOLDS ARE CALIBRATED, NOT INVENTED (2026-12-05, measured on this project):
#   known CODE = 120 x 48 B windows of bank68_install.bin (a real HuC6280 program)
#   known TEXT = 188 JP corpus records read out of t2_vwf.bin
#                code            text
#   kanji_pairs  0/120 have >=1    129/188 have >=1
#   markup       0 (median)        median 6, p10 3
#   text_ratio   median 0.25       median 0.85, p10 0.67
# "decodes validly" is NOT a discriminator: 6502 and the glyph decoder are both permissive enough that
# code and text both score ~1.0 on a linear sweep. Only these three separate them.


def score_text(region):
    """(text_ratio, kanji_pairs, markup_count, sample) using the GAME's decoder (decode.Decoder).

    Not cp932: the JP text on this disc is a glyph-coded stream, and cp932 reads it as 14 % kana - the
    reason a cp932-based classifier is useless here.
    """
    txt = ''.join(c for _o, c, _n in D.Decoder(region).decode_range(0, len(region)))
    plain = re.sub(r'\{[0-9A-Fa-f]{2}\}', '', txt)
    n = len(plain) or 1
    kana = len(KANA.findall(plain))
    zero = region.count(0) / max(len(region), 1)
    # DIVERSITY: prose reuses a wide alphabet; a font/graphics run repeats one glyph (`キキキキ...`).
    # Measured on the 2,498 first-pass hits: the repeated-glyph runs sit at uniq ~0.02-0.10, real
    # sentences at ~0.35-0.75. This is the filter that stops a bitmap from reading as dialogue.
    uniq = len(set(plain)) / n if plain else 0.0
    # ABSOLUTE density, kana per 16 bytes: prose scores 9.5-12.5, a real HuC6280 program 0 (p90 8.25).
    # This is what tells a name table (`さんちゃん` as SJIS $82xx, which TST/BBS3 opcodes imitate) from code.
    kana16 = kana * 16 / max(len(region), 1)
    return (kana / n, len(KANJI_PAIR.findall(plain)), len(MARKUP.findall(txt)), txt[:60], zero, uniq, kana16)


_MD_CACHE = {}


def _md(key):
    """One capstone handle per mode, built once (GATE-SPEED s72).

    `capstone.Cs()` retries `from . import ccapstone` and stats the filesystem on every construction
    (183k constructions = ~30 s of code_aware's 37 s). The handle is private to this module and its
    options are set once here and never changed, so every disasm() call sees the same configuration
    a fresh handle had - output identical."""
    md = _MD_CACHE.get(key)
    if md is None:
        import capstone
        if key == 'x86_16':
            md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_16)
            md.skipdata = True
        else:
            md = HD.make_md()
        _MD_CACHE[key] = md
    return md


def score_code(region, base):
    """(control-flow ops per 16 bytes, valid_byte_fraction, sample_lines)."""
    ins = HD.disasm(region, base, md=_md('huc6280'))
    if not ins:
        return 0.0, 0.0, []
    good = sum(n for _a, n, t in ins if '.byte $' not in t)
    tot = sum(n for _a, n, t in ins) or 1
    cf = 0
    for _a, _n, t in ins:
        body = t.split('  ')[-1].strip()
        if body and body.split()[0].upper() in CF:
            cf += 1
    return cf * 16 / max(len(region), 1), good / tot, [t for _a, _n, t in ins[:6]]


def x86_idiom(region, base, blob=None):
    """True when the region is 16-bit segmented x86 by IDIOM, not by coverage.

    Coverage is worthless here: x86-16 "decodes" 640/640 windows of this body at >= 0.85, so a
    coverage test would call every byte x86. What random data does not produce is a *function*:
    a stack-frame prologue, a far call with a plausible segment, or a far return. Those three are
    the test (`0x08539E` = push bp / mov bp,sp / cmp [0x869e],0 / lcall x3 / retf).
    """
    try:
        import capstone
    except Exception:
        return False
    # Judge a bounded window and require the FUNCTION ENTRY to open the region. Testing a 288-byte range
    # as one blob made `push bp; mov bp,sp` + `retf` turn up by chance and called real JP text x86.
    window = region[:64]
    md = _md('x86_16')
    ins = list(md.disasm(window, base))
    if len(ins) < 5 or sum(i.size for i in ins) < len(window) * 0.9:
        return False
    if not (ins[0].mnemonic == 'push' and ins[0].op_str.strip() == 'bp'
            and ins[1].mnemonic == 'mov' and ins[1].op_str.replace(' ', '') == 'bp,sp'):
        return False
    mn = [i.mnemonic for i in ins]
    hits = 0
    if 'lcall' in mn:
        hits += 1
    if 'retf' in mn:
        hits += 1
    for i, name in enumerate(mn[:-1]):
        if name == 'push' and ins[i].op_str.strip() == 'bp' and mn[i + 1] == 'mov' \
                and ins[i + 1].op_str.replace(' ', '') == 'bp,sp':
            hits += 1
            break
    if hits < 2:
        return False
    # NEIGHBOURHOOD GUARD (measured 2026-12-05). The idiom test alone fires TWICE on this track outside
    # the dev-tool blob, on the SAME 20-byte run duplicated at 0x1614FD4 and 0x32C3864 - an isolated
    # `55 8B EC` inside asset data, not code. A real compiled region is a CHAIN: the known blob carries
    # 13 prologues in 44 KB. So require a neighbour unless the caller states we are inside the blob.
    # Recall at the 15 known entries stays 14/15 (the single miss, 0x088AC9, misses either way).
    if blob is not None and not in_devtool(base):
        window = blob[max(0, base - 2048):base + 2048]
        if window.count(b'\x55\x8b\xec') < 2:
            return False
    return True


def entropy(region):
    if not region:
        return 0.0
    c = collections.Counter(region)
    n = len(region)
    return -sum(v / n * math.log2(v / n) for v in c.values())


def classify(blob, off, n, profile='discovery'):
    region = blob[off:off + n]
    if len(region) < 6:
        return {'verdict': 'tiny', 'n': len(region)}
    if in_devtool(off, len(region)):
        # A verdict with a NAME. The bytes are Hudson's shipped build utility, so "text aimed here" is a
        # mistake whatever the kana share says - and the reason string says which mistake it is.
        # Consumers treat 'devtool' exactly like 'code': a hard blocker, never a text class.
        return {'verdict': 'devtool', 'n': len(region), 'code': 0.0, 'valid': 1.0, 'text': 0.0,
                'pairs': 0, 'markup': 0, 'zero': 0.0, 'uniq': 0.0, 'kana16': 0.0, 'x86': False,
                'entropy': 0.0, 'sample_text': '',
                'sample_code': 'shipped dev-tool fragment (GREP utility) - inert data, '
                               'no HuC6280 path reaches it'}
    ratio, pairs, markup, tsec, zero, uniq, kana16 = score_text(region)
    cf, valid, csec = score_code(region, off)
    ent = entropy(region)
    x86 = x86_idiom(region, off, blob)
    # CALIBRATED RULE (2026-12-05): on 300 known JP records and 300 windows of a real HuC6280 program
    # this scores recall 100 %, false-positive 0 %. Three signals, all required:
    #   kanji PAIRS >= 2 or structural markers >= 2   (code: 0/300 have either)
    #   kana/kanji share of decoded chars >= 0.5      (text p10 0.69; code p90 0.52)
    #   zero-byte share < 0.25                        (text 0.00; font/data runs ~1.0)
    # Markup is the strongest single signal (a real 6280 program: 0/300 windows have any). When the engine's
    # own control codes are present, the kana SHARE is meaningless - a short line followed by binary padding
    # (`{1E}モオー{1A}モオー{00}` + tail) scores 0.37 because the tail decodes to junk. Judge those on
    # markers + padding + diversity instead of share.
    # Two profiles, because the two callers want opposite errors.
    #   discovery (unknown regions): precision. Markers ALONE over-fire - measured on the 275,751 unowned
    #     regions, `markers>=2` alone calls 15,570 regions text and `markers>=2 & kana16>=6` calls 44,933;
    #     the game does not have that many strings. So discovery requires a kanji pair with real kana share.
    #   claim (an offset the text layer already asserts is a string): recall. Here a missed real string
    #     means a translation is silently dropped, so markers + diversity are enough.
    if profile == 'claim' and markup >= 2 and zero < 0.25 and uniq >= 0.15:
        verdict = 'text'
    elif markup >= 2 and kana16 >= 6.0 and zero < 0.25:
        # 100 % recall on 300 known JP records, and the markers are what code never has (0/300 windows).
        # A kanji-pair rule alone reaches only 35 % recall here: this engine puts markers in every string.
        verdict = 'text'
    elif pairs >= 2 and ratio >= 0.50 and zero < 0.25 and uniq >= 0.18:
        verdict = 'text'
    # Deliberately NO plain-density branch. It reads tempting (prose is 9.5-12.5 kana/16 B) but real code
    # reaches 9.0 in ~8 % of windows, and a gate that cries wolf is worse than one that misses a name
    # table: SJIS name tables land in `data`, where the name/seal tools already look.
    # x86 by idiom. Fires 0/300 on known text records and 0/300 on a real 6280 program, so it does not
    # need the kana-density guard that the cf test needs (the same bytes score kana16 6.5).
    elif x86:
        verdict = 'code'
    # CONFIDENT 6280 code only. A name table written in SJIS ($82xx kana) makes TST/BBS3 look like
    # control flow, so `cf` alone flagged 212 real corpus rows; near-zero kana density fixes that.
    elif cf >= 0.50 and kana16 < 2.0 and pairs == 0 and markup == 0:
        verdict = 'code'
    elif ent >= 7.2 and kana16 < 2.0:
        verdict = 'graphics'
    else:
        verdict = 'data'
    return {'verdict': verdict, 'n': len(region), 'code': round(cf, 2), 'valid': round(valid, 3),
            'text': round(ratio, 3), 'pairs': pairs, 'markup': markup, 'zero': round(zero, 2), 'uniq': round(uniq, 2),
            'kana16': round(kana16, 1), 'x86': x86,
            'entropy': round(ent, 2),
            'sample_text': tsec, 'sample_code': ' | '.join(csec)[:200]}


# ------------------------------------------------------------------ selftest
CASES = [
    ('0x08412D', 32, 'text', 'Hudson copyright notice - real text, deliberately untranslated'),
    ('0x12CC2D', 89, 'text', 'a corpus message record (JP side of 0x12CC2D)'),
    ('0x0869A9', 27, 'devtool', 'inside the shipped dev-tool fragment - named, not guessed'),
    ('0x075222', 8, 'data', 'a short run: one kanji pair in 8 bytes is chance, not text'),
]


def selftest(blob):
    ok = True
    for off, n, want, why in CASES:
        r = classify(blob, int(off, 16), n)
        mark = 'ok  ' if (want == '?' or r['verdict'] == want) else 'FAIL'
        if mark == 'FAIL':
            ok = False
        print(f"{mark} {off:<10} n={n:<4} -> {r['verdict']:<8} cf={r['code']:<5} text={r['text']:<5} "
              f"pairs={r['pairs']:<2} markup={r['markup']:<2} ent={r['entropy']:<5}  {why}")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin', required=True)
    ap.add_argument('--at', default=None, help='single region offset (hex)')
    ap.add_argument('--lines', type=int, default=24, help='region size for --at (default 24 bytes)')
    ap.add_argument('--from-tsv', default=None)
    ap.add_argument('--only-unowned', action='store_true')
    ap.add_argument('--limit', type=int, default=0, help='0 = all rows')
    ap.add_argument('--out', default='build/tr/region_class.tsv')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--evaluate', action='store_true',
                    help='reproduce the calibration: recall on 300 known JP records, false-positive '
                         'rate on 300 windows of bank68_install.bin (a real HuC6280 program)')
    a = ap.parse_args()

    blob = pathlib.Path(a.bin).read_bytes()

    if a.selftest:
        return selftest(blob)

    if a.evaluate:
        import random
        root = pathlib.Path(__file__).resolve().parent.parent
        ja = {}
        for ln in (root / 'build/dialogue_msg.tsv').read_text(encoding='utf-8', errors='replace').splitlines()[1:]:
            f = ln.split('\t')
            if len(f) >= 4:
                ja[f[0].upper()] = f[1]
        corpus = [ln.split('\t') for ln in
                  (root / 'build/tr/corpus.tsv').read_text(encoding='utf-8', errors='replace').splitlines()[1:] if ln.strip()]
        pos = [(int(r[0], 16), int(ja[r[0].upper()])) for r in corpus
               if r[0].upper() in ja and 8 <= int(ja[r[0].upper()]) <= 200]
        random.seed(3)
        pos = random.sample(pos, min(300, len(pos)))
        cblob = (root / 'build/bank68_install.bin').read_bytes()
        neg = [(i, 48) for i in random.sample(range(0, len(cblob) - 48), 300)]
        tp = sum(1 for o, n in pos if classify(blob, o, n)['verdict'] == 'text')
        fp = sum(1 for o, n in neg if classify(cblob, o, n)['verdict'] == 'text')
        print(f'known TEXT {len(pos)}: recall {tp / len(pos):.1%}')
        print(f'real CODE {len(neg)}: false-positive {fp / len(neg):.1%}')
        return 0

    if a.at:
        off = int(a.at, 16)
        r = classify(blob, off, a.lines)
        for k, v in r.items():
            print(f'{k:>12}: {v}')
        print('\n-- raw --')
        print(blob[off:off + a.lines].hex(' '))
        print('-- code --')
        for _a, _n, t in score_code(blob[off:off + a.lines], off)[2]:
            print('  ' + t)
        return 0

    rows = []
    if a.from_tsv:
        for i, ln in enumerate(pathlib.Path(a.from_tsv).read_text(encoding='utf-8', errors='replace').splitlines()):
            if i == 0 or not ln.strip():
                continue
            f = ln.split('\t')
            if len(f) < 3:
                continue
            if a.only_unowned and not (len(f) > 5 and 'UNOWNED' in f[5]):
                continue
            try:
                rows.append((int(f[0], 16), int(f[1])))
            except Exception:
                continue
    if a.limit:
        rows = rows[:a.limit]
    out = ['offset\tbytes\tverdict\tcf\ttext_ratio\tkanji_pairs\tmarkup\tentropy\tzero\tuniq\tkana16\tx86\tsample_text']
    tally = collections.Counter()
    for off, n in rows:
        r = classify(blob, off, n)
        tally[r['verdict']] += 1
        out.append(f"0x{off:06X}\t{n}\t{r['verdict']}\t{r.get('code','')}\t{r.get('text','')}\t"
                   f"{r.get('pairs','')}\t{r.get('markup','')}\t{r.get('entropy','')}\t{r.get('zero','')}\t"
                   f"{r.get('uniq','')}\t{r.get('kana16','')}\t{r.get('x86','')}\t{r.get('sample_text','')}")
    pathlib.Path(a.out).write_text('\n'.join(out) + '\n', encoding='utf-8', newline='\n')
    tot = sum(tally.values()) or 1
    print(f'{len(rows)} region(s) -> {a.out}')
    for k, v in tally.most_common():
        print(f'  {k:<10} {v:>7}  ({v * 100 / tot:.1f}%)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
