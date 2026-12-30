"""Refuse marker-less rows whose "body" is really VM script with a string on its tail.

The class, measured 2026-11-28 (the chest softlock)
--------------------------------------------------
A marker-less body is `<bytes> ... 00` with no `0x1E`. That shape also describes a **script**: the
game's VM opcodes (`E0 xx` sequences) followed by the string the engine prints. The enumeration that
produced `build/tr/draft_markerless_rec.tsv` read one such block as text:

    pristine 0x231AE7, 29 B:  e0 31 0b  e0 a4 02  51  e0 b0 01  e0 b0 d2  b0 | 81 97 82 6c 4e 0d 94 ...
                             [------ 14 bytes of opcodes ------]            [-- @Mは\n念波を使った --]

The engine does not point at 0x231AE7 - the live text pointer was `$B0D2` in CDRAM bank `$85`, which is
0x231AF5, i.e. **14 bytes into the block**. So the English went over the opcodes and the string's own
bytes became `0x20` padding:

    ours:  40 4d 20 ... "@M used\ntelepathy.[1B]" (DTE-coded)  +  16 x 20

Result: the box opens BLANK (the pointer lands in padding) and the game never resumes — at the stall the
CPU was alive but spinning in the BIOS `CMP $2241 / BEQ` vsync wait, dispatching raster IRQs to the
game's handler. Not a crash: a script whose completion never comes.

What this guard does
--------------------
Reads the draft + the pristine track and fails on any row whose body starts with the opcode byte `0xE0`
(optionally also `0xE1-0xEF` if a real script ever shows up that way). Those rows belong in
`build/tr/markerless_rejected.tsv` with a reason; translate them by writing into the *string part* and
leaving the opcode head untouched, or leave them Japanese.

    python build/markerless_guard.py            # exit 1 on any opcode-prefixed row
    python build/markerless_guard.py --quarantine   # move them to markerless_rejected.tsv

Third class - tile maps (session 41, 2026-12-06)
-----------------------------------------------
`0xD06111` (63 B) was not text: it is row 1 of the elder scene's BG map (pristine ud `0xB57261`,
`00 71 18 71 19 71 ...`). The palette byte `$71` read as kana and the tile indices as `[18]/[19]/[1F]`,
so English was written over the map and the stock uploader drew it as a band of garbage (the L1 strip).
The test is `map_claim_gate.is_tile_map` - imported, never copied, so the gate and the guard cannot drift.
"""
import argparse
import bisect
import pathlib

ROOT = pathlib.Path(__file__).parent.parent
PRISTINE = 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
OPCODES = (0xE0,)


def ui_spans(path):
    """[(start, end)] of the ui_strings spans, which already own those bytes.

    Measured 2026-11-30: 4 marker-less rows START INSIDE a ui_strings span (all four in the credits block).
    Both classes wrote the same bytes and the second write duplicated the text ->
    `Chiba\\rKeiichiChiba Keiichi\\rNakahara Kazuhiko` and `VERIFY 0xC00EB1: body mismatch` (6 slot errors).
    Only 4 of 11,232 marker-less rows overlap, so refusing them costs nothing.
    """
    out = []
    p = ROOT / path
    if not p.exists():
        return out
    import csv
    for r in csv.DictReader(open(p, encoding='utf-8'), delimiter='\t'):
        try:
            o = int(r['offset'], 16); n = int(r['src_bytes'])
        except (KeyError, TypeError, ValueError):
            continue
        if n > 0:
            out.append((o, o + n))
    out.sort()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--draft', default='build/tr/draft_markerless_rec.tsv')
    ap.add_argument('--reject', default='build/tr/markerless_rejected.tsv')
    ap.add_argument('--pristine', default=PRISTINE)
    ap.add_argument('--quarantine', action='store_true',
                    help='move offending rows out of the draft into the reject list')
    ap.add_argument('--ui-ledger', default='build/tr/ui_strings.tsv',
                    help='a marker-less row starting inside a ui_strings span duplicates that class\'s write')
    a = ap.parse_args()

    src = (ROOT / a.pristine).read_bytes()
    import sys
    sys.path.insert(0, str(ROOT / 'build'))
    import map_claim_gate as MC
    ud = MC.load_ud(ROOT / a.pristine)
    spans = ui_spans(a.ui_ledger)
    starts = [s for s, _ in spans]

    def inside_ui(off):
        j = bisect.bisect_right(starts, off) - 1
        return j >= 0 and spans[j][0] <= off < spans[j][1]

    p = ROOT / a.draft
    lines = p.read_text(encoding='utf-8').replace('\r', '').splitlines()
    if not lines:
        print(f'{a.draft} is empty')
        return 0
    head, rows = lines[0], [ln for ln in lines[1:] if ln.strip()]

    bad, good = [], []
    for ln in rows:
        f = ln.split('\t')
        off, n = int(f[0], 16), int(f[1])
        if src[off] in OPCODES:
            bad.append((off, n, ln, 'opcode'))
        elif inside_ui(off):
            bad.append((off, n, ln, 'ui-span'))
        elif MC.raw2ud(off) is not None and MC.is_tile_map(ud[MC.raw2ud(off):MC.raw2ud(off) + n])[0]:
            bad.append((off, n, ln, 'tile-map'))
        else:
            good.append((off, n, ln))

    if not bad:
        print(f'{len(rows)} marker-less rows: none opcode-prefixed, none inside a ui_strings span, '
              f'none on a tile map')
        return 0

    op = [b for b in bad if b[3] == 'opcode']
    ui = [b for b in bad if b[3] == 'ui-span']
    if op:
        print(f'{len(op)} marker-less row(s) start with a VM opcode - the string is their TAIL:')
        for off, n, ln, _ in op:
            print(f'  0x{off:06X} {n:>3}B  {src[off:off + 12].hex(" ")}  ->  {ln.split(chr(9))[2][:40]!r}')
    if ui:
        print(f'{len(ui)} marker-less row(s) start INSIDE a ui_strings span - that class already writes '
              f'these bytes, a second write duplicates the text:')
        for off, n, ln, _ in ui:
            print(f'  0x{off:06X} {n:>3}B  ->  {ln.split(chr(9))[2][:40]!r}')

    tm = [b for b in bad if b[3] == 'tile-map']
    if tm:
        print(f'{len(tm)} marker-less row(s) sit on a BG TILE MAP (map_claim_gate.is_tile_map) - not text:')
        for off, n, ln, _ in tm:
            print(f'  0x{off:06X} {n:>3}B  ->  {ln.split(chr(9))[2][:40]!r}')

    if not a.quarantine:
        print('these would overwrite the script; run with --quarantine (or fix them by hand)')
        return 1

    p.write_text('\n'.join([head] + [ln for _o, _n, ln in good]) + '\n',
                 encoding='utf-8', newline='\n')
    rp = ROOT / a.reject
    prev = rp.read_text(encoding='utf-8').splitlines() if rp.exists() else ['offset\tsrc_bytes\ten\treason']
    REASON = {
        'opcode': ('opcode-prefixed body: the first bytes are VM script opcodes (E0 xx), the string '
                   'is its tail - writing English over the head destroys the script'),
        'ui-span': ('starts inside a ui_strings span: that class already writes these bytes, a second '
                    'write duplicates the text (measured 2026-11-30, credits block)'),
        'tile-map': ('BG tile map, not text: a constant non-SJIS palette byte in one lane '
                     '(map_claim_gate.is_tile_map); English here draws as garbage tiles - the L1 strip, '
                     'measured 2026-12-06, notes/archive/l1_strip_root_cause_s41.md'),
    }
    for off, n, ln, why in bad:
        entry = f'{ln}\t{REASON[why]}'
        if not any(e.startswith(f'0x{off:06X}\t') for e in prev):
            prev.append(entry)
    rp.write_text('\n'.join(prev) + '\n', encoding='utf-8', newline='\n')
    print(f'quarantined -> {a.reject}  ({len(good)} rows left in {a.draft})')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
