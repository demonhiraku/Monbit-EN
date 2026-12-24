"""pointer_crawl.py — measured heads from a savestate, offline.

The method that works: at draw time the drawer's pointers are plain 16-bit little-endian values in WRAM
pointing inside the loaded block. `head = pointer - block_base`. Breakpoints are useless on this
emulator (CDRAM reads are DMA; ZP writes are not trapped), so this scan is the instrument.

Efficient by construction: each ledger body is located once in CDRAM (11k finds, ~1 s), then the WRAM
values are mapped to blocks by binary search - NOT by trying every body for every pointer, and NEVER by
calling markerless_enumerate.image_bodies (its PASS 2 is O(n^2) and hangs for minutes).

Usage
  python build/pointer_crawl.py build/states_in/battle_attack_drawn_jp.ggs
  python build/pointer_crawl.py <state> --self-test     # known heads: 0x15A10D=0, 0x135E4D=10
  python build/pointer_crawl.py <state> --json out.json
"""
import argparse
import bisect
import csv
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import ggs_state  # noqa: E402
import rec_work as W  # noqa: E402
import strict_scan as S  # noqa: E402

PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
LEDGER = ROOT / 'build/tr/markerless_enum.tsv'
GLYPH = str.maketrans({})


def load_blocks(pris, cdram, min_bytes=8):
    """[(disc_off, cdram_base, n, kind, status)] for bodies that occur exactly once in CDRAM."""
    out = []
    for r in csv.DictReader(open(ROOT / LEDGER, encoding='utf-8'), delimiter='\t'):
        try:
            off, n = int(r['offset'], 16), int(r['slot_bytes'] or 0)
        except ValueError:
            continue
        if n < min_bytes:
            continue
        body = pris[off:off + n]
        c = cdram.find(body)
        if c < 0 or cdram.find(body, c + 1) >= 0:
            continue
        out.append((off, c, n, r['kind'], r['status']))
    return out


def crawl(pris, cdram, wram, blocks):
    """[(disc_off, cdram_base, head, ptr, ptr_addr, text, kind, status)] ordered by disc offset."""
    blocks.sort(key=lambda b: b[1])
    starts = [b[1] for b in blocks]
    hits = {}
    for a in range(len(wram) - 1):
        v = wram[a] | (wram[a + 1] << 8)
        if not (0xA000 <= v < 0xC000):
            continue
        i = bisect.bisect_right(starts, v) - 1
        if i < 0:
            continue
        off, c, n, kind, status = blocks[i]
        if not (c <= v < c + n):
            continue
        head = v - c
        tail = cdram[c + head:cdram.find(b'\x00', c + head, c + head + 200)]
        dec = S.decode_body(tail[:-1] if tail.endswith(b'\x1b') else tail) or ''
        key = (off, head)
        if key not in hits or len(dec) > len(hits[key][5]):
            hits[key] = (off, c, head, v, 0x2000 + a, dec, kind, status)
    return [hits[k] for k in sorted(hits)]


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('state')
    ap.add_argument('--min-bytes', type=int, default=8)
    ap.add_argument('--json')
    ap.add_argument('--self-test', action='store_true')
    a = ap.parse_args()

    blob = pathlib.Path(a.state).read_bytes()
    f = ggs_state.fields(blob)
    co, csize = f['cdrom_ram']
    cdram = blob[co:co + csize]
    wo, wsize = f['wram']
    wram = blob[wo:wo + wsize]
    pris = PRISTINE.read_bytes()
    blocks = load_blocks(pris, cdram, a.min_bytes)
    rows = crawl(pris, cdram, wram, blocks)

    print(f'{pathlib.Path(a.state).name}: {len(blocks)} loaded bodies (unique), '
          f'{len(rows)} measured head(s)')
    for off, c, head, v, pa, dec, kind, status in rows:
        print(f'  0x{off:06X} ${c:04X} head={head:3d} ptr=${v:04X}@${pa:04X} {kind:8s} {status:3s} '
              f'{dec[:44]!r}')

    if a.json:
        pathlib.Path(a.json).write_text(json.dumps(
            [dict(disc_off=f'0x{o:06X}', cdram=f'${c:04X}', head=h, ptr=f'${v:04X}',
                  ptr_addr=f'${pa:04X}', text=t, kind=k, status=st)
             for o, c, h, v, pa, t, k, st in rows], indent=1), encoding='utf-8')
        print(f'-> {a.json}')

    if a.self_test:
        # Key on head+text, not disc offset: duplicate disc copies are ambiguous (0x15A10D and
        # 0xDBD8A9 hold the same body, and the pointer is attributed to whichever ledger row matched).
        got = {(h, (t or '')[:8]) for o, c, h, v, pa, t, k, st in rows}
        bad = []
        if not any(h == 0 and tx.startswith('＠·10·の') for h, tx in got):
            bad.append('＠·10·の at head 0')
        if not any(o == 0x135E4D and h == 10 for o, c, h, v, pa, t, k, st in rows):
            bad.append('0x135E4D head 10')
        print('self-test:', 'PASS' if not bad else f'FAIL (missing {bad})')
        return 0 if not bad else 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
