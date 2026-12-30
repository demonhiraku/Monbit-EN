"""Enumerate every cooked-stream `$FB` record and judge its column width (the pitch job).

Model (read out of the drawer and validated on the title, the battle row and the shop list):

    $6B5C cooks a source stream into work RAM $32D7 ($50 B max, terminates on $FE).
    $6C08 walks it, dispatching on the opcode:
        $21                     position marker -> $3522 += 3      (12 px inter-column gap)
        $FB <lo> <hi> <arg>     draw the whole string at
                                     X = TABLE[$3522 >> 1]         (TABLE = the $6DE9 ramp, PIXELS)
                                then $3522 += 3 * arg              (12 * arg px)

So `arg` is the JP label's cell count + 1, a record has room for `arg - 1` 12 px cells, our English
label overflows its column when

        reinsert.line_width(label) > 12 * (arg - 1)

and the length-neutral fix is `arg := ceil((width + 12) / 12)` - bounded by the next column, which is
why this is a per-screen list and not a global scale of the table.

Two facts this tool exists to enforce:

  * The self-check (`arg == glyphs(JP text) + 1`) must be read from the PRISTINE track.  Our own slots
    are already patched ("Mag " is 4 glyphs in an arg=3 record), so validating against our strings
    rejects every real stream.
  * The FINAL record of a stream carries a stale arg (the title's CONTINUE is arg 03 for an 8-glyph
    word) because nothing follows it.  It is skipped by the check, not treated as a failure.

Pointer -> file offset is per bank (the same logical pointer lands at a different file offset in the
title bank than in the menu bank), so bases are auto-fitted: for the stream's first record, every
NUL-terminated run of exactly `arg-1` glyphs in the code region yields `start - ptr` as a candidate.

    python build/pitch_measure.py build/t2_en_disc.bin                    # report
    python build/pitch_measure.py build/t2_en_disc.bin --tsv out.tsv
"""
import argparse
import pathlib
import sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))

CELL_PX = 12
BASE = 0x9A3B0
JP_DEFAULT = 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
TABLE_FILE = 0x99B09          # the 30-byte $6DE9 ramp, in pixel form
TABLE_LEN = 30
REGION = (0x080000, 0x140000)     # where the code/text banks live in the track dump
MAX_RUN = 48                      # longest plausible label, in bytes
KNOWN_BASES = [0x9A3B0, 0x102000]  # measured by hand; auto-fit candidates are added to these


def load_table(img):
    tab = img[TABLE_FILE:TABLE_FILE + TABLE_LEN]
    if len(tab) != TABLE_LEN:
        sys.exit('column table truncated')
    return list(tab)


def col_px(table, s3522):
    idx = (s3522 & 0xFF) >> 1
    if idx >= len(table):
        return None
    return table[idx]


def glyphs(text):
    """Cell count the drawer would give this string: SJIS pairs = 1, plain bytes = 1."""
    n = i = 0
    while i < len(text):
        b = text[i]
        if b == 0:
            break
        if b >= 0x80 and i + 1 < len(text) and text[i + 1] != 0:
            n += 1
            i += 2
        else:
            n += 1
            i += 1
    return n


def text_byte(b):
    """Could `b` be part of a normal (non-code) text run?"""
    return 0x20 <= b <= 0x7E or b >= 0x81


def read_cstr(img, off, limit=MAX_RUN):
    if off < 0 or off >= len(img):
        return None
    end = img.find(b'\x00', off, off + limit)
    if end < 0:
        return None
    return img[off:end]


def text_runs(ref, region=REGION):
    """{glyph_count: set(start)} for every NUL-terminated text run in `region`.

    Built from the ENDS (0x00 positions) walking backwards `g` glyphs, not with a leftmost regex: a
    regex over-merges and starts a run one string early whenever code or a width table sits in front
    of it, which silently loses the base for every bank but the one it happens to get right.
    """
    lo, hi = region
    out = {}
    for q in range(lo + 1, hi):
        if ref[q] != 0:
            continue
        g, p = 0, q
        while p > lo and g < MAX_RUN:
            b = ref[p - 1]
            if not text_byte(b):
                break
            step = 2 if (b >= 0x81 and p - 2 >= lo and ref[p - 2] >= 0x81) else 1
            g += 1
            p -= step
            out.setdefault(g, set()).add(p)
    return out


def bases_for(ref, ptr, arg, runs):
    """Every file offset that would put an (arg-1)-glyph string at `ptr`."""
    cands = set(s - ptr for s in runs.get(arg - 1, ()) if 0 <= s - ptr < len(ref))
    cands.update(KNOWN_BASES)
    return sorted(cands)


def _parse(img, start, table, jp, base):
    """Structural walk of one stream under one base candidate; None if it does not hold up."""
    recs, i, s3522 = [], start, 0
    while i < len(img):
        op = img[i]
        if op == 0xFE:
            break
        if i == start and op != 0x21:      # a cooked stream starts with a $21 position marker
            return None
        if op == 0x21:
            s3522 += 3
            i += 1
            continue
        if op in (0xFD, 0xFC):
            i += 3
            continue
        if op in (0xF4, 0xF2):
            i += 2
            continue
        if op != 0xFB:
            return None
        if i + 4 >= len(img):
            return None
        ptr = img[i + 1] | (img[i + 2] << 8)
        arg = img[i + 3]
        text = read_cstr(img, ptr + base)
        jtext = read_cstr(jp, ptr + base)
        if not text or not jtext:
            return None
        recs.append({'at': i, 'ptr': ptr, 'arg': arg, 'text': text, 'jp': jtext,
                     'col': col_px(table, s3522), 's3522': s3522 & 0xFF})
        s3522 += 3 * arg
        i += 4
    else:
        return None
    if not recs:
        return None
    # every record but the last must agree with the JP cell count; the last one's arg is unreachable
    # by the drawer's advance and is stale in the real streams (title CONTINUE is 03 for 8 glyphs)
    for r in recs[:-1]:
        if r['arg'] != glyphs(r['jp']) + 1:
            return None
    return recs


def parse_stream(img, start, table, jp, bases):
    for base in bases:
        recs = _parse(img, start, table, jp, base)
        if recs:
            return {'recs': recs, 'base': base}
    return None


def find_streams(img, table, jp):
    """Every cooked stream the drawer could actually walk.

    Deduped two ways: a candidate that starts *at* a record already owned by a longer stream is only
    a suffix of it, and the image carries byte-identical copies of some banks (same base, same
    pointer/arg sequence, different file offset).
    """
    runs = text_runs(jp)
    streams, owned, seen_keys = [], set(), {}
    needle = b'\x21\xfb'
    i = img.find(needle)
    while i != -1:
        if i not in owned and i + 4 < len(img):
            ptr = img[i + 1] | (img[i + 2] << 8)
            arg = img[i + 3]
            got = parse_stream(img, i, table, jp, bases_for(jp, ptr, arg, runs))
            if got:
                key = (got['base'], tuple((r['ptr'], r['arg']) for r in got['recs']))
                if key in seen_keys:
                    seen_keys[key]['copies'] += 1
                else:
                    entry = {'at': i, 'base': got['base'], 'recs': got['recs'], 'copies': 0}
                    seen_keys[key] = entry
                    streams.append(entry)
                for r in got['recs']:
                    owned.add(r['at'])
        i = img.find(needle, i + 1)
    return streams


def label_ascii(b):
    """Display form: printable ASCII as itself, every SJIS pair as a `[xxxx]` escape so that
    reinsert.line_width charges it the 12 px a cell really costs - the same function the 192 px
    gate uses, so a measurement and a gate verdict can never disagree."""
    out, i = [], 0
    while i < len(b):
        c = b[i]
        if c >= 0x80 and i + 1 < len(b):
            out.append(f'[{b[i]:02x}{b[i+1]:02x}]')
            i += 2
        else:
            out.append(chr(c) if 32 <= c < 127 else f'[{c:02x}]')
            i += 1
    return ''.join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('--tsv')
    ap.add_argument('--jp', default=JP_DEFAULT,
                    help='pristine JP track 2 dump; supplies the arg == glyphs+1 check')
    a = ap.parse_args()

    img = pathlib.Path(a.image).read_bytes()
    if not pathlib.Path(a.jp).exists():
        sys.exit(f'JP reference not found: {a.jp} (the arg check needs the unpatched strings)')
    jp = pathlib.Path(a.jp).read_bytes()
    table = load_table(img)
    import reinsert as R
    widths = R.advance_table()

    streams = find_streams(img, table, jp)
    rows = []
    print(f'{a.image}: {len(streams)} cooked streams validated')
    for s in streams:
        dup = f'  (+{s["copies"]} byte-identical copies)' if s['copies'] else ''
        print(f'\nstream @0x{s["at"]:06X}  base=0x{s["base"]:06X}  ({len(s["recs"])} $FB records){dup}')
        for k, r in enumerate(s['recs']):
            ascii_ = label_ascii(r['text'])
            w = R.line_width(ascii_, widths)
            # measured on screen 2026-11-29 (battle row, X = 12/60/108): a record's own advance is
            # 12*arg px, and the next column starts 12 px after that, i.e. a span of 12*(arg+1).
            # Collision needs width > span; width > 12*arg only eats into the gap ("tight").
            room = CELL_PX * (r['arg'] - 1)     # the string's own cells
            span = CELL_PX * (r['arg'] + 1)     # cells + the gap to the next column
            need = -(-(w + CELL_PX) // CELL_PX)
            last = k == len(s['recs']) - 1
            verdict = 'OVER' if w > span else ('tight' if w > CELL_PX * r['arg'] else 'ok')
            if last:
                verdict += '/last'
            print(f"  [{k}] @0x{r['at']:06X} ptr=${r['ptr']:04X} arg={r['arg']:2d} "
                  f"$3522={r['s3522']:3d} X={r['col']:3d}px  {ascii_:<22} "
                  f"w={w:3d} cells={room:3d} span={span:3d} {verdict}"
                  + (f' -> arg {r["arg"]}->{need}' if w > span else ''))
            rows.append({'stream': f'0x{s["at"]:06X}', 'index': k, 'at': f'0x{r["at"]:06X}',
                         'ptr': f'${r["ptr"]:04X}', 'arg': r['arg'], 's3522': r['s3522'],
                         'x_px': r['col'], 'text': ascii_, 'jp': label_ascii(r['jp']),
                         'width': w, 'room': room, 'span': span, 'verdict': verdict,
                         'arg_needed': need})

    over = [r for r in rows if r['verdict'].startswith('OVER')]
    print(f'\n{len(rows)} records, {len(over)} over their column')
    if a.tsv:
        keys = ['stream', 'index', 'at', 'ptr', 'arg', 's3522', 'x_px', 'text', 'jp',
                'width', 'room', 'span', 'verdict', 'arg_needed']
        with open(a.tsv, 'w', encoding='utf-8', newline='') as f:
            f.write('\t'.join(keys) + '\n')
            for r in rows:
                f.write('\t'.join(str(r[k]) for k in keys) + '\n')
        print(f'wrote {a.tsv}')


if __name__ == '__main__':
    main()
