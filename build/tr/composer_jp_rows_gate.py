"""MENU-KANA-2 gate: a composer row that still draws Japanese, and the cells we repainted under it.

TWO FAILURES, both about page-code rows (tile = byte + $80, the resident 8x8 page):

  1. JP-IDENTICAL ROW. A drawn row whose bytes are byte-identical to the JP track still spells the
     Japanese. That is the card's own subject: 30 rows were left that way (stats こうげき, the attack
     list, the attribute table, the magic list).
  2. REPAINTED CELL. Worse than Japanese: our build owns tiles $0E1-$0FA (the lowercase page), so every
     code $61-$7A now draws a LETTER. A row in that band is not "still Japanese", it is visibly broken
     (`0x89454` キック renders `wox`, `0x89501` ガッツ renders `o`). The s57 scan missed these because
     it filtered on "non-ASCII code" and `77 6f 78` reads as ASCII; this gate counts $61-$7A as non-ASCII
     for exactly that reason, and also compares the page cell itself so the next repaint cannot hide.

WHY IT IS NOT `composer_rows()`: that walker only knows three row openers and only walks CLUSTERS; it
does not handle `df 21 <text> FE` (its own docstring says so, and the shop rows hid there). This gate
walks all four openers over the clusters plus a window either side, and refuses to guess: an unknown
opcode ends the run as "not a row" instead of being read as text.

  python build/tr/composer_jp_rows_gate.py            # gate: exit 1 on an unlisted finding
  python build/tr/composer_jp_rows_gate.py --report   # rewrite tr/composer_jp_rows.tsv
  python build/tr/composer_jp_rows_gate.py --census   # print every row and its state

Evidence and the row list this was written from: tr/menu_kana2_rows_s58.tsv,
tr/menu_kana2_handback_answers.md (Claude s57, §B2 - the inverse census was his suggestion).
"""
import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import menu_labels_patch as M
import page_font as PF

ROOT = PF.ROOT
BUILT = ROOT / 'build/t2_en_disc.bin'
ALLOW = ROOT / 'build/tr/composer_jp_allow.tsv'
REPORT = ROOT / 'build/tr/composer_jp_rows.tsv'

# The two page-code clusters, widened: the blocks sit inside these, and a few KB either side costs
# nothing (one de-frame, a linear pass) while catching a block that moved.
WINDOWS = ((0x88000, 0x8A000), (0x8D000, 0x8F000))

# Row opcodes and their operand counts (same table as menu_labels_patch: one owner per fact).
OPS = M.ROW_OPS
TERM = M._TERM

# Codes that still draw their JP glyph shape but are LATIN to us: our lowercase page owns tiles
# $0E1-$0FA. A row may not use one of these in code space and call itself Japanese.
REPAINTED_CODES = range(0x61, 0x7B)


def walk(img, lo, hi):
    """[(ud, text, ts)] - every well-formed drawn row in [lo, hi). `ts` is where the text starts.

    `FE 21`      a plain row
    `FE <op>`    a row whose line opens with a flag test/string ref
    `21 <text>`  the first row of a block, straight after `FE FF`
    `df 21`      the shop rows (s56 blind spot)
    """
    out = []
    for i in range(lo, hi):
        b = img[i]
        if b == 0xFE:
            pass
        elif b == 0xDF and i + 1 < hi and img[i + 1] == 0x21:
            pass
        elif b == 0x21 and b'\xfe\xff' in img[max(lo, i - 16):i]:
            pass
        else:
            continue
        text = M._parse_row(img, i + 1, hi)
        if text:
            out.append((i, text, text_start(img, i)))
    return out


def text_start(img, ud):
    """First text byte of the row that opens at `ud` - past `FE`/`DF 21`/`21` and any leading opcode.

    The row span is not `len(text) + 3` unless the opener is a bare `FE 21`: a row that opens with
    `F9 lo hi ...` puts 6 bytes between the opener and the text, and a span that stops short of the
    text compares bytes the row does not own - which is how a written row went on reporting itself
    untouched in the first cut of this gate.
    """
    i = ud + 1
    if img[ud] == 0xDF:
        i = ud + 2
    for _ in range(8):
        if i >= len(img) or img[i] in (0xFE, 0xFF):
            return i
        if img[i] in OPS:
            i += 1 + OPS[img[i]]
        elif img[i] == 0x21:
            i += 1
        else:
            return i
    return i


def is_nonascii(c):
    """Does code `c` draw something other than an intended ASCII character?

    $20-$7E are the ASCII band, EXCEPT $61-$7A: those codes are lowercase to us (tiles $0E1-$0FA)
    but kana in the JP page, so a composer row that still uses one is drawing Latin where the JP
    drew a letter of a word. Counting them as non-ASCII is Claude's s57 §B correction.
    """
    if c in REPAINTED_CODES:
        return True
    return not 0x20 <= c <= 0x7E


def state(jp, en, ud, text, ts):
    """('jp'|'ours', [codes whose page cell we repainted])."""
    end = ts + len(text) + 2                # the text, plus `FE` and the terminator that follows it
    identical = jp[ud:end] == en[ud:end]
    bad = [] if not identical else [c for c in text if PF.page_cell(jp, c) != PF.page_cell(en, c)]
    return ('jp' if identical else 'ours'), bad


def allow():
    ok = {}
    if ALLOW.exists():
        for line in ALLOW.read_text(encoding='utf-8').splitlines():
            if not line.strip() or line.startswith('#'):
                continue
            p = line.split('\t')
            ok[int(p[0], 16)] = p[1] if len(p) > 1 else ''
    return ok


def scan():
    jp = M.deframe(PF.JP_TRACK)
    en = M.deframe(BUILT)
    rows, seen = [], set()
    for lo, hi in WINDOWS:
        for ud, text, ts in walk(en, lo, hi):
            if ud in seen:
                continue
            seen.add(ud)
            st, bad = state(jp, en, ud, text, ts)
            rows.append((ud, text, st, bad))
    rows.sort()
    return rows, jp, en


def reading(text):
    return ''.join(PF.known_code(c) or '' for c in text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--report', action='store_true')
    ap.add_argument('--census', action='store_true')
    ap.add_argument('--ratchet', default=None,
                    help='gate_baselines.json to ratchet against (the sweep passes it)')
    a = ap.parse_args()

    rows, jp, en = scan()
    ok = allow()

    jp_rows = [r for r in rows if r[2] == 'jp']
    findings = [r for r in jp_rows if any(is_nonascii(c) for c in r[1]) and r[0] not in ok]

    if a.report or a.census:
        lin = ['# MENU-KANA-2: every composer row this gate walks. `state` = byte-identical to the JP',
               '# track (jp) or already ours (ours). `kana` = codes that are not intended ASCII (a row',
               '# with any is untranslated); `repaint` = codes whose page cell our build changed, so the',
               '# row draws our glyph over the JP one. Rewritten by',
               '# build/tr/composer_jp_rows_gate.py --report, kept so the card has one list to work from.',
               'ud\tcells\tstate\thex\treading\tkana\trepaint\tnote']
        for ud, text, st, bad in rows:
            kana = ','.join(f'{c:02X}' for c in text if is_nonascii(c))
            lin.append(f'0x{ud:06X}\t{len(text)}\t{st}\t{text.hex(" ")}\t{reading(text)}\t{kana}\t'
                       f'{",".join(f"{c:02X}" for c in bad)}\t{ok.get(ud, "")}')
        if a.report:
            REPORT.write_text('\n'.join(lin) + '\n', encoding='utf-8', newline='\n')
            print(f'{REPORT.relative_to(ROOT)}: {len(rows)} rows, {len(jp_rows)} JP-identical, '
                  f'{len(findings)} still drawing Japanese')
        if a.census:
            for ud, text, st, bad in rows:
                mark = 'JP' if ud in {r[0] for r in findings} else ''
                print(f'0x{ud:06X} {len(text)}c {st:4} {text.hex(" "):<40} '
                      f'{reading(text):<14} {mark}')

    if a.ratchet:
        import json
        base = json.loads(pathlib.Path(a.ratchet).read_text(encoding='utf-8')).get('composer_jp_rows')
        if base is None:
            print(f'FAIL composer_jp: {a.ratchet} has no composer_jp_rows baseline')
            return 1
        for ud, text, st, bad in findings:
            print(f'  row 0x{ud:06X} {text.hex(" ")}  {reading(text)}')
        if len(findings) > base:
            print(f'FAIL (ratchet): {len(findings)} > baseline {base} composer row(s) still draw Japanese')
            return 1
        print(f'PASS (ratchet): {len(findings)} <= baseline {base} row(s) still draw Japanese'
              + (' - lower the baseline' if len(findings) < base else ''))
        return 0

    if not findings:
        print(f'PASS composer_jp: 0 of {len(rows)} rows draw Japanese')
        return 0
    for ud, text, st, bad in findings:
        print(f'FAIL 0x{ud:06X} {text.hex(" ")}  {reading(text)}')
    print(f'FAIL composer_jp: {len(findings)} of {len(rows)} rows still draw Japanese '
          f'(non-text rows belong in tr/composer_jp_allow.tsv)')
    return 1


if __name__ == '__main__':
    sys.exit(main())
