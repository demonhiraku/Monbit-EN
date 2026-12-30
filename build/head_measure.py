"""MEASURE a marker-less script block's head length from a running scene. Measurement, not inference.

The head (how many leading bytes of a block are VM script, i.e. where the string the drawer points at
starts) cannot be derived from the image: opcode bytes decode as kana, and every byte inside the string
also starts a "pure text run", so a byte-shape split lands one to five bytes short - and writing from a
short boundary overwrites opcodes, which is the chest softlock (`markerless_notes.md` §ELEVENTH SESSION).

The measurement: a script block carries its own text pointer as `E0 hi lo`, a BIG-ENDIAN 16-bit CDRAM
address (the chest's `e0 b0 d2` = $B0D2, exactly the string that draws), and the block is copied
verbatim into CDRAM. So from one state with the scene loaded:

    1. locate the block's bytes in CDRAM        -> its CPU base
    2. every E0 inside the block whose operand lands inside [base, base+len) names a string start
    3. head = operand - base

    python build/head_measure.py build/states_in/chest_jp_open.ggs --write-heads
    python build/head_measure.py <state.ggs> --table-walk      # diagnostic only, see below

`--write-heads` appends the result to `build/tr/markerless_heads.tsv`, keyed by the block's JP bytes;
`markerless_enumerate.py --scan-image` reads that file as its measured override.

WHY THE `$2834`/`$2864` TABLE IS NOT THE AUTHORITY (measured 2026-11-28, chest scene): at rest the
drawer's pointer sits ONE PAST the message - ZP `$79/$7A` = start + slot, which at the chest is $B0E2 =
the terminating `00` - and table slots that are not in use hold stale code addresses ($B5BA, $CFBA).
Reading the table therefore yields the END of a message or garbage, never its start. `--table-walk`
prints both facts so the next session does not have to re-derive them.
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import ggs_state                                   # noqa: E402
import rec_work as W                               # noqa: E402
from markerless_enumerate import kana, TEXT_END    # noqa: E402

PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
SECTOR, HEADER, DATA = 2352, 16, 2048
TABLE_LO, TABLE_HI = 0x2834, 0x2864


def u(off):
    """raw image offset -> user-flat offset (CDRAM is contiguous in user data, headers stripped)."""
    s, r = divmod(off, SECTOR)
    return None if r < HEADER or r >= HEADER + DATA else s * DATA + (r - HEADER)


def block_heads(b, cdram):
    """(cdram_offset, [(head, target)]) for one body, or (None, []) when the block is not loaded.

    A loaded block sits contiguously, so its bytes are found verbatim; every `E0 hi lo` inside it whose
    big-endian operand lands inside the block names a string start.
    """
    c = cdram.find(b)
    if c < 0:
        return None, []
    base = 0xA000 + (c % 0x2000)
    hits = []
    for j in range(0, len(b) - 2):
        if b[j] != 0xE0:
            continue
        target = (b[j + 1] << 8) | b[j + 2]
        if base <= target < base + len(b):
            hits.append((target - base, target))
    return c, hits


def pass1_bodies(pris, min_kana=4):
    """Every `1B 00`-terminated marker-less body: {body: [disc offsets]}.

    This is exactly `image_bodies` PASS 1 (the fast half): the only pass that books the
    `script`/`quarantine` blocks whose `E0 hi lo` head this tool exists to measure.  `image_bodies`
    is unusable here because its PASS 2 (`any(s0 <= i < s1 ...)` over ~10k booked spans, once per
    `00`-terminated run across the whole 14 MB text window) is O(n^2) and measured >90 s = a hang.
    Replicated so a 65 KB CDRAM scan never re-enumerates the full image.
    """
    bodies = {}
    i = 0
    while True:
        e = pris.find(b'\x1b\x00', i, TEXT_END)
        if e < 0:
            break
        i = e + 2
        s = pris.rfind(b'\x00', 0, e)
        if s < 0:
            continue
        b = pris[s + 1:e]
        start = s + 1
        if not (4 <= len(b) <= 200):
            continue
        if b[0] == 0x1E:                        # a marked record: the corpus's class, not this one
            continue
        so = start % SECTOR
        if so < HEADER or so + len(b) + 1 > HEADER + DATA:
            continue
        txt = W.tolerant_decode(b)
        if not txt or kana(txt) < min_kana:
            continue
        bodies.setdefault(b, []).append(start)
    return bodies


def scan_blocks(cdram, min_kana=4):
    pris = PRISTINE.read_bytes()
    bodies = pass1_bodies(pris, min_kana)
    rows = []
    for b, offs in bodies.items():
        c, hits = block_heads(b, cdram)
        if c is None:
            continue
        rows.append(dict(body=b, offs=offs, cdram=c, bank=0x80 + c // 0x2000,
                         base=0xA000 + (c % 0x2000), heads=sorted({h for h, _t in hits}), hits=hits))
    rows.sort(key=lambda r: r['offs'][0])
    return rows, len(bodies)


def table_walk(blob):
    """Diagnostic: what the documented `$2834`/`$2864` table actually holds in this state."""
    f = ggs_state.fields(blob)
    wo, wsize = f['wram']
    wram = blob[wo:wo + wsize]
    co, csize = f['cdrom_ram']
    cdram = blob[co:co + csize]
    zp = (wram[0x7a] << 8) | wram[0x79]
    print(f'ZP $79/$7A (drawer pointer at rest) = ${zp:04X}')
    print('table $2834/$2864 (idx: ptr, decoded at the lowest bank that reads as text):')
    lo = wram[TABLE_LO - 0x2000:TABLE_LO - 0x2000 + 0x30]
    hi = wram[TABLE_HI - 0x2000:TABLE_HI - 0x2000 + 0x30]
    for i in range(0x30):
        ptr = (hi[i] << 8) | lo[i]
        if ptr < 0xA000:
            continue
        note = ''
        for bank in range(0x80, 0x88):
            off = (bank - 0x80) * 0x2000 + (ptr - 0xA000)
            if 0 <= off < len(cdram):
                run = cdram[off:cdram.find(b'\x00', off, min(off + 40, len(cdram)))]
                if run:
                    note = f'bank ${bank:02X}: {W.tolerant_decode(run)[:30]!r}'
                    break
        print(f'  {i:2d}: ${ptr:04X}  {note}')
    print('NOTE: a used slot holds start+slot (one past the `1B`/`00`); an unused slot holds stale code.')


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('state')
    ap.add_argument('--write-heads', nargs='?', const='build/tr/markerless_heads.tsv',
                    help='append measured heads to this TSV (keyed by the block JP bytes)')
    ap.add_argument('--table-walk', action='store_true', help='diagnostic dump of the $2834/$2864 table')
    ap.add_argument('--all', action='store_true', help='also list loaded blocks with no internal pointer')
    a = ap.parse_args()

    blob = pathlib.Path(a.state).read_bytes()
    f = ggs_state.fields(blob)
    co, csize = f['cdrom_ram']
    cdram = blob[co:co + csize]
    print(f'{pathlib.Path(a.state).name}: content_crc {f["content_crc"]:#010x}  '
          f'cdram {csize:,} B  mpr {" ".join(f"{b:02x}" for b in f["mpr"])}')

    if a.table_walk:
        table_walk(blob)
        return 0

    rows, nbodies = scan_blocks(cdram)
    from collections import Counter
    deltas = Counter(r['cdram'] - u(r['offs'][0]) for r in rows if u(r['offs'][0]) is not None)
    proven = [r for r in rows if r['heads']]
    print(f'{len(rows)} of {nbodies} marker-less bodies are LOADED here (bytes present in CDRAM); '
          f'{len(proven)} carry an E0 that points inside themselves')
    print(f'{"block":>10} {"n":>4} {"bank":>5} {"base":>6}  head  text')
    for r in rows:
        if not r['heads'] and not a.all:
            continue
        head = r['heads'][0] if len(r['heads']) == 1 else None
        if len(r['heads']) == 1:
            tag = ''
        elif r['heads']:
            tag = 'AMBIGUOUS ' + str(r['heads'])
        else:
            d = u(r['offs'][0])
            n = deltas.get(r['cdram'] - d, 0) if d is not None else 0
            # A body with no E0 that sits in a slab is the NORMAL case (the pointer lives outside the
            # body); only an isolated body with no pointer is the genuinely unexplained one.
            tag = f'headless-slab (delta x{n})' if n >= 2 else 'no internal pointer'
        ja = (W.tolerant_decode(r['body'][head:]) if head is not None else '') or ''
        first = ja.splitlines()[0] if ja else ''
        print(f'{r["offs"][0]:#10x} {len(r["body"]):>4} ${r["bank"]:02X}  ${r["base"]:04X}  '
              f'{"?" if head is None else head:>4}  {tag} {first[:34]!r}')

    if a.write_heads:
        path = ROOT / a.write_heads
        pris = PRISTINE.read_bytes()
        done = set()
        if path.exists():
            done = {ln.split('\t')[0].strip().lower()
                    for ln in path.read_text(encoding='utf-8').splitlines()
                    if ln.strip() and not ln.startswith('#')}
        lines = []
        for r in rows:
            if len(r['heads']) != 1:
                continue
            head = r['heads'][0]
            # A pointer that lands on undecodable bytes is a cursor, not a string start (measured:
            # 0x6B5596's 'head 37' decodes as <885C?>んお<E4?>). Never write such a head.
            ja = W.tolerant_decode(r['body'][head:]) or ''
            if '?' in ja:
                print(f'  SKIP {r["offs"][0]:#08x}: head {head} decodes with ? ({ja[:20]!r})')
                continue
            # key = the body bytes exactly as `scan_image` keys it (BEFORE the 1B), so the measured
            # override actually matches; the 1B is the terminator, not part of the body
            key = r['body'].hex()
            if key in done:
                continue
            ev = (f'{pathlib.Path(a.state).name}: block at CDRAM ${r["bank"]:02X}:${r["base"]:04X}, '
                  f'E0 operand -> base+{head}')
            lines.append(f'{key}\t{head}\t{ev}')
        if lines:
            new = not path.exists()
            with open(path, 'a', encoding='utf-8', newline='\n') as fh:
                if new:
                    fh.write('# MEASURED marker-less head lengths. key = the block JP bytes, hex.\n'
                             '#block_hex\thead\tevidence\n')
                fh.write('\n'.join(lines) + '\n')
        print(f'\n{len(lines)} measured head(s) appended to {a.write_heads}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
