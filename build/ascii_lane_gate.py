"""Gate: text the game draws WITHOUT DTE must ship as literal ASCII, never a DTE code.

WHY (measured 2026-12-06, session 34, shipped body `e15a14a8`):

The battle/script text lane does not expand the 96-code DTE table. Two string opcodes serve it, and
both are byte-per-tile:

  $FC (`FC lo hi x`, `$6D86`) walks the string to `$FF` and `$6C50` turns each byte into one BAT
      word: `byte + $80`, i.e. `$20-$7E` -> tiles `$A0-$FE` (the ASCII page).
  $FB (`FB lo hi n`, `$6DA3`) calls the 2-byte drawer `$76FE`, and OUR bank-$68 patch `$C800` maps
      any byte pair with byte0 < $80 to a single ASCII glyph with stride 1.

So a literal ASCII byte draws correctly on both, while a DTE code (`$A0-$FF`) does NOT: on `$FC` it
lands on tile `$120-$17F` (outside the ASCII page - the half-width-kana garbled box), and on `$FB`
`$C800` takes its `.blank` path (no ink, no pen advance, pointer still steps 2 = silent text loss).

Measured on the shipped body: **322 of the 17,210 rows are label/table strings** (pristine body is an
even-length run of pure SJIS bytes - item names, command labels, skill/shop strings) and **all 322
ship at least one byte >= $80**, i.e. the whole lane is in the broken class. They all fit as ASCII:
a pure-SJIS slot spends 2 B per glyph, ASCII 1 B.

A separate, smaller defect lives in the one player-visible plain-ASCII table: offset `0x250AF0`
holds 12 NUL-terminated strings that are ALREADY English (`GAME START`, `NAME IN`, `STATUS`,
`VILLAGE 1`, `SOUND ROOM`, ...) and our corpus row `0X250B51` overwrote `SOUND ROOM` with
`Piba` + DTE `$AB` (', ') + `Biba`. Nothing there needs translating, and the +$80 path cannot draw
`$AB`.

CLASSES:

  label_dte    HARD direction, ratcheted at the measured 322: a label/table row (pure-SJIS pristine
               body) whose SHIPPED body contains a byte >= $80. The fix is the writer's ascii lane
               (`enc_body_ascii`), never a fitter change; a pure-SJIS slot always has room.
  table_dte    must reach 0: a string inside a detected plain-ASCII table whose shipped bytes are
               no longer printable ASCII (a DTE byte, or any byte >= $80).
  table_claim  must reach 0: a corpus row whose offset falls inside a detected plain-ASCII table.
               The table is already English, so a row there can only make it worse.
  field_ascii  REPORTED ONLY, not gated: field-lane rows that happen to carry no byte >= $A0. 446
               of them are legitimately short (no dictionary pair applies), so a count here is not
               a defect and gating it would be a false alarm - the measurement, not a preference.

ASCII tables are detected on the PRISTINE image only (>= 5 NUL-terminated printable strings, >= 3 B
each, contiguous, span < 4096 B). Detecting on the shipped image is useless: our ASCII bodies create
hundreds of runs, and a 12-string table would be lost among them (626 false extents measured). The
CD-ROM2 BIOS credit block (`PRODUCER`, `CD-ROM SIMULATOR`, ...) is exempt: it is not game text.

  python build/ascii_lane_gate.py                     # pristine + shipped + corpus
  python build/ascii_lane_gate.py --out build/tr/ascii_lane_split.tsv
  python build/ascii_lane_gate.py --selftest          # clears the $AB and ASCII-izes a label row
  python build/ascii_lane_gate.py --ratchet build/gate_baselines.json

Exit 0 when every class is at or below its baseline, 1 otherwise.
"""
import argparse
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent

TERM = 0x1B
NUL = 0x00
MIN_STR = 3          # shortest string that counts inside a table
MIN_STRS = 5         # a table needs this many NUL-terminated strings
MAX_SPAN = 4096      # a "table" bigger than this is a data region, not a label block
EXEMPT = (b'PRODUCER', b'CD-ROM SIMULATOR')     # the CD-ROM2 BIOS credit block, not game text

DEFAULT_JP = 'build/t2_vwf.bin'
DEFAULT_BIN = 'build/t2_en_disc.bin'
DEFAULT_CLAIMS = 'build/tr/dte_out_rec.tsv'
DEFAULT_CORPUS = 'build/tr/corpus.tsv'
DEFAULT_RATCHET = 'build/gate_baselines.json'

HARD = ('table_dte', 'table_claim')


def bodies(path):
    """(offset, src_bytes, shipped body) from dte_out_rec.tsv (the `en` column is hex in brackets)."""
    out = []
    for line in pathlib.Path(path).read_text(encoding='utf-8', errors='replace').splitlines():
        f = [x.strip() for x in line.split('\t')]
        if len(f) < 3 or not f[0].lower().startswith('0x'):
            continue
        try:
            out.append((int(f[0], 16), int(f[1]), bytes.fromhex(f[2].strip('[]'))))
        except ValueError:
            continue
    return out


def corpus_offsets(path):
    out = set()
    for line in pathlib.Path(path).read_text(encoding='utf-8', errors='replace').splitlines():
        f = [x.strip() for x in line.split('\t')]
        if f and f[0].upper().startswith('0X'):
            try:
                out.add(int(f[0], 16))
            except ValueError:
                continue
    return out


def pristine_body(image, off, n):
    b = image[off:off + n]
    for i, c in enumerate(b):
        if c in (TERM, NUL):
            return b[:i]
    return b


def is_sjis_run(body):
    """Even length and every PAIR a Shift-JIS character: lead $81-$9F/$E0-$FC, trail $40-$7E/$80-$FC.

    s59: the trail byte can be < $80 - fullwidth space `81 40`, long vowel `81 5B`. The old all-bytes-
    >= $80 test therefore missed every label holding one (0x0B6AC4 `　印の輪　` drew "Sigt").
    """
    if len(body) < 2 or len(body) % 2:
        return False
    return all((0x81 <= body[i] <= 0x9F or 0xE0 <= body[i] <= 0xFC)
               and (0x40 <= body[i + 1] <= 0x7E or 0x80 <= body[i + 1] <= 0xFC)
               for i in range(0, len(body), 2))


# s59 history: the six seal rows were the first rows proven past the old test ($FB records 0x0B6A79..0x0B6AB7,
# build/mode_panel_gate.py). Kept for the drawer-map selftest.
PROVEN_FB_LABELS = {0x0B6AC4, 0x0B6ACD, 0x0B6AD8, 0x0B6AE3, 0x0B6AEE, 0x0B6AF9}


def is_label_row(body, off=None):
    """A row the writer must put in the ASCII lane: a pure-SJIS pristine body.

    Old rule: every byte >= $80 (322 rows; also admits half-width-kana pairs such as ﾐﾙ). s59: OR a proper
    Shift-JIS run (`is_sjis_run`), which adds the labels holding `81 40` / `81 5B` - 1,018 more rows, all
    in tables whose other members were already old-rule labels (battle command copies, the name presets,
    the $C6xx status table, the hiragana item-name table) or in the unreachable dev-tool fragment.

    WHY NO DRAWER PROOF IS NEEDED: `$FB`/`$FC` draw literal bytes (no DTE), and the message pump draws a
    literal byte as itself too. Plain ASCII is correct under BOTH, so the lane can only cost compression,
    never correctness. A DTE byte, by contrast, garbles under `$FB` (0x0B6AC4 "Signet" drew "Sigt").
    `off` is accepted for callers' sake and unused. (A pointer-agreement drawer map was tried and failed its
    negative control - build/tr/ui_label_s59/drawer_map.py.)
    """
    if len(body) >= 2 and len(body) % 2 == 0 and all(b >= 0x80 for b in body):
        return True
    return is_sjis_run(body)


def is_blob_row(body):
    """A row aimed at binary data that merely happens to be printable: no space, >= 8 chars.

    Measured: of 17,209 rows, 7 have such a pristine body and every one is binary - the
    'BRRBHXXHJBZJBGGWNO' block (3 copies) and the percent/quote blob at 0x3E3EEE. Real labels at
    that length contain a space (exactly 1 row in the corpus is printable-ASCII WITH a space), so
    this separates the mis-targeted rows from real text without a list of offsets.
    """
    return (len(body) >= 8 and all(0x20 <= b <= 0x7E for b in body) and 0x20 not in body)


def ascii_tables(image):
    """Plain-ASCII tables in the PRISTINE image: runs of NUL-terminated printable strings."""
    out = []
    i, n = 0, len(image)
    while i < n:
        if 0x20 <= image[i] <= 0x7E:
            strs, j = [], i
            while j < n:
                k = j
                while k < n and 0x20 <= image[k] <= 0x7E:
                    k += 1
                if k < n and image[k] == NUL and k - j >= MIN_STR:
                    strs.append((j, k - j))
                    j = k + 1
                    if j < n and not 0x20 <= image[j] <= 0x7E:
                        break
                else:
                    break
            if len(strs) >= MIN_STRS and strs[-1][0] + strs[-1][1] + 1 - i <= MAX_SPAN:
                span = image[strs[0][0]:j - 1]
                if not any(tag in span for tag in EXEMPT):
                    out.append((strs[0][0], j - 1, len(strs)))
                i = j
            else:
                i += 1
        else:
            i += 1
    return out


def audit(jp, shipped, claims, corpus):
    label = [r for r in claims if is_label_row(pristine_body(jp, r[0], r[1]), r[0])]
    label_set = {r[0] for r in label}
    rows = []
    counts = {'label_dte': 0, 'field_ascii': 0, 'table_dte': 0, 'table_claim': 0, 'row_blob': 0}
    for off, n, body in claims:
        pristine = pristine_body(jp, off, n)
        # The IMAGE is authoritative for what ships: battle_fight_patch.py writes the command table
        # directly, so 2 of these rows are already ASCII in the image but still DTE in the claims
        # file (measured 2026-12-06: 322 claims, 320 in the image).
        shipped_body = pristine_body(shipped, off, n)
        if is_blob_row(pristine):
            counts['row_blob'] += 1
            rows.append(('row_blob', off, pristine))
        if off in label_set:
            if any(b >= 0x80 for b in shipped_body):
                counts['label_dte'] += 1
                rows.append(('label_dte', off, body))
        elif body and not any(b >= 0xA0 for b in body):
            counts['field_ascii'] += 1                      # reported, never charged
    tables = ascii_tables(jp)
    for a, b, _k in tables:
        i = a
        while i < b:
            k = i
            while k < b and shipped[k] != NUL:
                k += 1
            s = shipped[i:k]
            if s and any(x >= 0x80 for x in s):
                counts['table_dte'] += 1
                rows.append(('table_dte', i, s))
            i = k + 1
    for off in sorted(corpus):
        for a, b, _k in tables:
            if a <= off < b:
                counts['table_claim'] += 1
                rows.append(('table_claim', off, corpus_row_text(off)))
                break
    return counts, rows, tables, len(label)


_CORPUS_TEXT = {}


def corpus_row_text(off):
    return _CORPUS_TEXT.get(off, b'')


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--jp', default=DEFAULT_JP)
    ap.add_argument('--bin', default=DEFAULT_BIN)
    ap.add_argument('--claims', default=DEFAULT_CLAIMS)
    ap.add_argument('--corpus', default=DEFAULT_CORPUS)
    ap.add_argument('--ratchet', default=None)
    ap.add_argument('--out', default=None)
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    jp = pathlib.Path(a.jp).read_bytes()
    shipped = pathlib.Path(a.bin).read_bytes()
    claims = bodies(a.claims)
    for line in pathlib.Path(a.corpus).read_text(encoding='utf-8', errors='replace').splitlines():
        f = [x.strip() for x in line.split('\t')]
        if len(f) >= 3 and f[0].upper().startswith('0X'):
            try:
                _CORPUS_TEXT[int(f[0], 16)] = f[2].encode('ascii', 'replace')
            except ValueError:
                continue
    corpus = set(_CORPUS_TEXT)

    if a.selftest:
        return selftest(jp, shipped, claims, corpus)

    counts, rows, tables, n_label = audit(jp, shipped, claims, corpus)
    print(f'gate 23 ascii_lane  (pristine {a.jp}, shipped {a.bin})')
    print(f'  label rows (pure-SJIS pristine body): {n_label}')
    print(f'  label_dte   {counts["label_dte"]:4d}  label rows shipping a byte >= $80 '
          '(the battle/menu text bug)   ratcheted')
    print(f'  table_dte   {counts["table_dte"]:4d}  DTE/high bytes inside a plain-ASCII table   must be 0')
    print(f'  table_claim {counts["table_claim"]:4d}  corpus rows inside a plain-ASCII table      must be 0')
    print(f'  row_blob    {counts["row_blob"]:4d}  rows aimed at a printable-ASCII BINARY blob (no space)   ratcheted')
    print(f'  field_ascii {counts["field_ascii"]:4d}  field rows with no >= $A0 byte   REPORTED ONLY (not charged)')
    for a0, b0, k in tables:
        print(f'  ascii table 0x{a0:06X}-0x{b0:06X}  {k} string(s)')

    if a.out:
        out = pathlib.Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open('w', encoding='utf-8', newline='\n') as fh:
            fh.write('class\toffset\tbytes_or_text\n')
            for cls, off, val in sorted(rows, key=lambda r: (r[0], r[1])):
                fh.write(f'{cls}\t0x{off:06X}\t{val.hex() if isinstance(val, bytes) else val}\n')
        print(f'  -> {a.out} ({len(rows)} rows)')

    if not a.ratchet:
        return 0
    base = json.loads(pathlib.Path(a.ratchet).read_text(encoding='utf-8'))
    bad = 0
    for cls, key in (('label_dte', 'ascii_label_dte'), ('table_dte', 'ascii_table_dte'),
                     ('table_claim', 'ascii_table_claim'), ('row_blob', 'ascii_row_blob')):
        allowed = base.get(key)
        if allowed is None:
            print(f'  FAIL ratchet has no `{key}` baseline (add it: {counts[cls]})')
            bad = 1
        elif counts[cls] > allowed:
            print(f'  FAIL {cls} {counts[cls]} > baseline {allowed}')
            bad = 1
        else:
            print(f'  ok   {cls} {counts[cls]} <= baseline {allowed}')
    return bad


def selftest(jp, shipped, claims, corpus):
    """Prove both defects are seen: clear the table's $AB, and ASCII-ize one label row."""
    counts0, _rows, tables, _n = audit(jp, shipped, claims, corpus)
    if not tables:
        print('FAIL: no ASCII table detected - cannot prove table_dte fires')
        return 1
    a, b, _k = tables[0]
    bad = bytearray(shipped)
    bad[a + 3] = 0xAB            # poison a DTE byte into the table (what 0X250B51 did)
    counts1, _r, _t, _n = audit(jp, bytes(bad), claims, corpus)
    ok1 = counts1['table_dte'] == counts0['table_dte'] + 1
    print(('PASS' if ok1 else 'FAIL') +
          f': poisoned 0x{a + 3:06X} inside the ASCII table -> table_dte {counts0["table_dte"]}'
          f'->{counts1["table_dte"]}')

    # label_dte reads the SHIPPED IMAGE (battle_fight_patch.py writes rows outside the claims), so the
    # poison must go into the image, not into the claims list.
    victim = next(r for r in claims
                  if is_label_row(pristine_body(jp, r[0], r[1]))
                  and not any(b >= 0x80 for b in pristine_body(shipped, r[0], r[1])))
    bad2 = bytearray(shipped)
    bad2[victim[0] + 1] = 0xE4                 # a DTE code where a literal ASCII byte belongs
    counts2, _r, _t, _n = audit(jp, bytes(bad2), claims, corpus)
    ok2 = counts2['label_dte'] == counts0['label_dte'] + 1
    print(('PASS' if ok2 else 'FAIL') +
          f': poisoned label row 0x{victim[0]:06X} with $E4 -> label_dte {counts0["label_dte"]}'
          f'->{counts2["label_dte"]}')
    return 0 if (ok1 and ok2) else 1


if __name__ == '__main__':
    raise SystemExit(main())
