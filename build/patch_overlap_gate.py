"""Every byte the build WRITES into the card or the disc must lie outside documented sensitive code.

WHY
  We ship into two code images and nothing counted where the patches landed. Two open bugs are
  exactly this shape:

    (a) L1 strip   - an elder cutscene draws 32 words of corrupt glyph cells at VRAM 0x0060-0x007F
                     (suspected lost VRAM destination high byte / a wrap).
    (b) audio      - the card holds an ADPCM driver at 0x133E-0x1800 and PSG/music drivers at
                     0x004CB2-0x004CFA, 0x0056B4-0x0056FC and 0x00405B-0x004072. A card patch that
                     lands inside one of those corrupts audio, and no gate would have said so.

  Neither bug is proven to come from an overlap. This gate does not claim they do - it removes the
  class of failure that would let both stay unproven for another session: a written byte sitting in
  the middle of a driver that must not be disturbed.

WHAT IT MEASURES (empirically, never from a hand list)
  The written set is derived by byte-diffing the shipped image against its pristine base:

    build/card_dte_rec.pce     vs build/card_noop.pce and vs build/carddir_trace/syscard3.pce
    build/t2_en_disc.bin       vs Games/... (Track 2).bin

  Every maximal contiguous run of differing bytes becomes a WRITTEN RUN (minimum length 1). A run
  is charged when it intersects a block from the map below - the block ends are inclusive, so one
  changed byte anywhere in a driver is enough.

  The card is diffed against BOTH bases and their runs are unioned, because card_noop.pce is not
  pristine: it already carries the harness hook and the misplaced trampoline at 0x5FB0. A write the
  two builds share is invisible in the noop diff alone, and diffing only the noop image reports
  0x5FB0-0x5FD6 as written when the shipped card has simply restored the padding there.

THE MAP
  Source: build/notes/engine.md, section 3 "Subsystem map - [static] (port-store clustering)",
  measured on build/card_dte_rec.pce (256 KB). The addresses there are FILE OFFSETS into the card
  image, which is why 0x02E060 (bank 23) can be expressed at all; the map is card-RAM only, so no
  block is applied to the disc image. `bank+0xNNNN` is printed alongside so a human can read the
  same byte in the CPU's 8 KB bank view (bank 0 = CPU $E000-$FFFF, bank 1 = CPU $C000-$DFFF).

ALLOW
  An intentional overlap must be DECLARED here, with a written reason, matching image + window:

      ALLOW = ({'image': 'card', 'first': 0x004CB2, 'last': 0x004CB4,
                'reason': 'trampoline stub proven to run only after the driver is unloaded'},)

  A run that overlaps the map and is not covered by an entry is a HARD failure. An entry that no
  longer overlaps anything is a WARNING (a stale allow is a lie about the image, not a failure).

Usage
  python build/patch_overlap_gate.py                 # audit + PASS/FAIL
  python build/patch_overlap_gate.py --runs          # also list every written run, in/out of map
  python build/patch_overlap_gate.py --selftest      # prove the detector fails on a synthetic image
  python build/patch_overlap_gate.py --skip-disc     # card only (fast)
Exit 0 only when every written run is outside the map or declared in ALLOW.
"""
import argparse
import hashlib
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CARD = ROOT / 'build/card_dte_rec.pce'
CARD_NOOP = ROOT / 'build/card_noop.pce'
# card_noop.pce is the base tam_guard uses, but it is NOT pristine: it already carries the harness
# hook (0x1F2D, 0x1F95-0x1FA6) plus the misplaced trampoline at 0x5FB0, so a write it shares with
# the shipped card would be invisible in that diff alone. The vendor dump is the real pristine, so
# both are diffed and the runs are unioned.
CARD_VENDOR = ROOT / 'build/carddir_trace/syscard3.pce'
CARD_FALLBACK = (ROOT / 'build/vendor/stocksys/syscard3.pce',)
DISC = ROOT / 'build/t2_en_disc.bin'
DISC_BASE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'

# (image, driver, first, last, note) - file offsets, inclusive; engine.md section 3.
SENSITIVE = (
    ('card', 'ADPCM',        0x00133E, 0x001800, '1,219 B driver; 10 stores to $1808-$180B'),
    ('card', 'PSG/music',    0x00405B, 0x004072, '28 B'),
    ('card', 'PSG/music',    0x004CB2, 0x004CFA, '73 B driver 1 of 2'),
    ('card', 'PSG/music',    0x0056B4, 0x0056FC, '73 B driver 2 of 2'),
    ('card', 'CD/SCSI',      0x0008F7, 0x00097E, '136 B'),
    ('card', 'CD/SCSI',      0x001795, 0x0017F8, '100 B'),
    ('card', 'VDC/renderer', 0x000288, 0x000496, '527 B'),
    ('card', 'VDC/renderer', 0x00925F, 0x00958E, '816 B'),
    ('card', 'VDC/renderer', 0x02E060, 0x02E3E6, '903 B'),
    ('card', 'VDC/renderer', 0x02EC5D, 0x02EE89, '557 B'),
    ('card', 'timer/IRQ',    0x0006B9, 0x0006B9, 'single store site'),
    ('card', 'timer/IRQ',    0x008FC4, 0x008FC4, 'single store site'),
    ('card', 'timer/IRQ',    0x009450, 0x009450, 'single store site'),
)

# Declared intentional overlaps. EMPTY TODAY: nothing we write is inside a sensitive block.
# Format: {'image': 'card'|'disc', 'first': int, 'last': int, 'reason': str}
ALLOW = ()

DRIVER_ORDER = ('ADPCM', 'PSG/music', 'CD/SCSI', 'VDC/renderer', 'timer/IRQ')


def changed_runs(a, b, blk=1 << 16):
    """Maximal contiguous runs [start, end) where a differs from b. Returns (runs, appended).

    Runs are NOT split at scan-block boundaries: a differing byte at the end of one block and the
    start of the next is one run, because it is one write. `appended` is the tail of `a` past the
    end of `b` (the build grew the image); it is reported, never silently dropped.
    """
    n = min(len(a), len(b))
    out, cur, i = [], None, 0
    while i < n:
        j = min(i + blk, n)
        if a[i:j] == b[i:j]:
            if cur is not None:
                out.append((cur, i))
                cur = None
            i = j
            continue
        k = i
        while k < j:
            if a[k] != b[k]:
                if cur is None:
                    cur = k
            elif cur is not None:
                out.append((cur, k))
                cur = None
            k += 1
        i = j
    if cur is not None:
        out.append((cur, n))
    # A tail past the end of b is a region the build grew into; it is reported separately so it can
    # never be counted twice (once inside a run, once as appended).
    appended = (n, len(a)) if len(a) > len(b) else None
    return out, appended


def find_overlaps(runs, image):
    """[(image, run_start, run_end, driver, block_first, block_last, note)] for one image's runs."""
    blocks = sorted((b for b in SENSITIVE if b[0] == image), key=lambda b: b[2])
    hits = []
    for s, e in runs:
        for _img, drv, bs, be, note in blocks:
            if bs >= e:
                break
            if s <= be:
                hits.append((image, s, e, drv, bs, be, note))
    return hits


def stale_allows(allows, hits, images_seen):
    """ALLOW entries that cover no overlap any more."""
    out = []
    for a in allows:
        if a['image'] not in images_seen:
            out.append(a)
            continue
        if not any(h[1] >= a['first'] and h[2] - 1 <= a['last'] for h in hits):
            out.append(a)
    return out


def unallowed(hits, allows):
    """Overlaps whose run is not inside a declared ALLOW window."""
    bad, ok = [], []
    for h in hits:
        cover = [a for a in allows if a['image'] == h[0]
                 and a['first'] <= h[1] and h[2] - 1 <= a['last']]
        (ok if cover else bad).append(h)
    return bad, ok


def bank_view(off):
    return f'bank{off >> 13}+0x{off & 0x1FFF:04X}'


def _rel(p):
    """Path relative to the repo root, for readable output."""
    try:
        return str(Path(p).resolve().relative_to(ROOT)).replace('\\', '/')
    except ValueError:
        return str(p).replace('\\', '/')


def print_map():
    total = sum(b[3] - b[2] + 1 for b in SENSITIVE)
    print(f'sensitive map: {len(SENSITIVE)} blocks / {total:,} B  '
          f'(card image file offsets; engine.md section 3)')
    for drv in DRIVER_ORDER:
        bs = sorted((b for b in SENSITIVE if b[1] == drv), key=lambda b: b[2])
        if not bs:
            continue
        spans = '  '.join(f'0x{b[2]:06X}-0x{b[3]:06X}' for b in bs)
        print(f'  {drv:12s} {spans}')
        print(f'  {"":12s} ' + ', '.join(bank_view(b[2]) for b in bs))
    # Blocks nest (a store site found by clustering can sit inside a bigger driver): say so, because
    # one written byte then appears in two FAIL lines.
    for a in SENSITIVE:
        for b in SENSITIVE:
            if a is not b and b[2] <= a[2] and a[3] <= b[3]:
                print(f'  note: {a[1]} 0x{a[2]:06X} sits inside {b[1]} '
                      f'0x{b[2]:06X}-0x{b[3]:06X}; a write there is charged twice')


def card_bases(explicit=None):
    """[(label, path)] for the card diff. Default: every pristine base that exists."""
    if explicit:
        return [('explicit', explicit)]
    out = []
    if CARD_NOOP.exists():
        out.append(('noop', CARD_NOOP))
    if CARD_VENDOR.exists():
        out.append(('vendor', CARD_VENDOR))
    for f in CARD_FALLBACK:
        if not out and f.exists():
            out.append(('vendor', f))
    return [(label, str(p)) for label, p in out]


def merge_runs(runs):
    """Sorted, coalesced union of run lists (overlapping or touching runs become one)."""
    out = []
    for s, e in sorted(runs):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(s, e) for s, e in out]


def audit(card_path, card_bases, disc_path, disc_base_path, allows):
    """card_bases: [(label, path)] - the card is diffed against EVERY base and the runs are
    unioned, because a base that already carries part of the patch would hide those writes."""
    card = Path(card_path).read_bytes()
    per_base = []
    for label, bp in card_bases:
        base = Path(bp).read_bytes()
        runs, app = changed_runs(card, base)
        per_base.append({'label': label, 'path': bp, 'runs': runs, 'appended': app,
                         'size': len(base)})
    card_runs = merge_runs([r for d in per_base for r in d['runs']])
    card_hits = find_overlaps(card_runs, 'card')

    disc_runs, disc_app, disc_hits, disc_size = [], None, [], 0
    if disc_path is not None:
        disc = Path(disc_path).read_bytes()
        disc_base = Path(disc_base_path).read_bytes()
        disc_runs, disc_app = changed_runs(disc, disc_base)
        disc_hits = find_overlaps(disc_runs, 'disc')
        disc_size = len(disc)

    hits = card_hits + disc_hits
    bad, allowed = unallowed(hits, allows)
    images = {h[0] for h in hits}
    images.update(k for k, v in (('card', card_path), ('disc', disc_path)) if v is not None)
    return {
        'card': {'path': card_path, 'bases': per_base, 'runs': card_runs,
                 'appended': None, 'hits': card_hits, 'size': len(card)},
        'disc': {'path': disc_path, 'base': disc_base_path, 'runs': disc_runs,
                 'appended': disc_app, 'hits': disc_hits, 'size': disc_size},
        'hits': hits, 'bad': bad, 'allowed': allowed,
        'stale': stale_allows(allows, hits, images),
        'bad_allows': [a for a in allows if not str(a.get('reason', '')).strip()],
    }


def report(res, show_runs=False, top=3):
    print_map()
    print()
    print('written ranges (byte diff vs pristine, minimum run 1 B):')
    c = res['card']
    print(f"  card  {_rel(c['path'])}")
    for d in c['bases']:
        nbytes = sum(e - s for s, e in d['runs'])
        print(f"        vs {_rel(d['path']):46s} {len(d['runs']):6d} runs  {nbytes:8,d} B")
        if d['size'] != c['size']:
            print(f"        WARNING card is {c['size']:,} B but this base is {d['size']:,} B")
    nbytes = sum(e - s for s, e in c['runs'])
    print(f"        union of bases, checked against the map      {len(c['runs']):6d} runs  "
          f"{nbytes:8,d} B")
    big = sorted(c['runs'], key=lambda x: x[1] - x[0], reverse=True)[:top]
    if big:
        print(f"        largest: " + ', '.join(
            f'0x{s:06X}-0x{e - 1:06X} ({e - s} B)' for s, e in big))

    r = res['disc']
    if r['path'] is not None:
        nbytes = sum(e - s for s, e in r['runs'])
        tail = f"  +{r['appended'][1] - r['appended'][0]:,} B appended " \
               f"0x{r['appended'][0]:06X}-0x{r['appended'][1] - 1:06X}" if r['appended'] else ''
        print(f"  disc  {_rel(r['path'])}")
        print(f"        vs {_rel(r['base']):46s} {len(r['runs']):6d} runs  {nbytes:8,d} B{tail}")
        base_size = Path(r['base']).stat().st_size
        if r['size'] < base_size:
            print(f"        WARNING disc is {r['size']:,} B but its base is {base_size:,} B: the "
                  f"dropped tail cannot be expressed as a written run")
        big = sorted(r['runs'], key=lambda x: x[1] - x[0], reverse=True)[:top]
        if big:
            print(f"        largest: " + ', '.join(
                f'0x{s:06X}-0x{e - 1:06X} ({e - s} B)' for s, e in big))

    print()
    print(f"overlaps with the sensitive map: {len(res['hits'])} "
          f"({len(res['allowed'])} allowed by ALLOW, {len(res['bad'])} unallowed)")
    if res['disc']['runs']:
        lo = res['disc']['runs'][0][0]
        hi = max(b[3] for b in SENSITIVE)
        print(f'  map scope: all {len(SENSITIVE)} blocks are card-RAM, so none applies to the disc; '
              f'lowest disc run 0x{lo:06X} vs highest map byte 0x{hi:06X}'
              + (' (above it - no same-offset overlap either way)' if lo > hi else ''))
    for img, s, e, drv, bs, be, note in res['bad']:
        loc = f' ({bank_view(s)})' if img == 'card' else ''
        print(f"  FAIL {img} 0x{s:06X}-0x{e - 1:06X} ({e - s} B){loc} is inside "
              f"{drv} 0x{bs:06X}-0x{be:06X} ({note})")
    for img, s, e, drv, bs, be, _note in res['allowed']:
        print(f"  ALLOWED {img} 0x{s:06X}-0x{e - 1:06X} inside {drv} 0x{bs:06X}-0x{be:06X}")
    for a in res['stale']:
        print(f"  WARNING stale ALLOW {a['image']} 0x{a['first']:06X}-0x{a['last']:06X}: "
              f"no written run overlaps it any more")
    for a in res['bad_allows']:
        print(f"  FAIL ALLOW {a['image']} 0x{a['first']:06X}-0x{a['last']:06X} has no reason; "
              f"an intentional overlap must be justified in the source")

    if show_runs:
        print()
        for key in ('card', 'disc'):
            r = res[key]
            if r['path'] is None:
                continue
            print(f"all written runs, {key}:")
            hit_runs = {(s, e) for _i, s, e, *_ in r['hits']}
            for s, e in r['runs']:
                print(f"  {'IN-MAP ' if (s, e) in hit_runs else 'outside'} "
                      f"0x{s:06X}-0x{e - 1:06X} ({e - s} B)")
            if r['appended']:
                s, e = r['appended']
                print(f"  appended 0x{s:06X}-0x{e - 1:06X} ({e - s} B)")

    print()
    total_runs = sum(len(res[k]['runs']) for k in ('card', 'disc'))
    card_n = sum(e - s for s, e in res['card']['runs'])
    disc_n = sum(e - s for s, e in res['disc']['runs'])
    if res['bad'] or res['bad_allows']:
        print(f'FAIL: {len(res["bad"]) + len(res["bad_allows"])} written region(s) violate the '
              f'sensitive map out of {total_runs:,} runs')
        return 1
    where = f'{card_n:,} B card + {disc_n:,} B disc'
    print(f'PASS: {total_runs:,} written runs ({where}) all outside the sensitive map'
          + (f', {len(res["allowed"])} declared in ALLOW' if res['allowed'] else ''))
    return 0


def _scratch_card(src_bytes, patches, path):
    buf = bytearray(src_bytes)
    for off, val in patches:
        buf[off] = val
    Path(path).write_bytes(bytes(buf))
    return path


def selftest():
    """Prove the detector can fail, without touching the real images."""
    bases = card_bases()
    if not bases:
        print('FAIL selftest: no pristine card found')
        return 1
    print('selftest — the detector must catch a synthetic 1-byte write and clear the real images')
    before = hashlib.sha256(CARD.read_bytes()).hexdigest()
    tmp = Path(tempfile.mkdtemp(prefix='patch_overlap_'))
    ok_all = True

    def check(name, cond, detail=''):
        nonlocal ok_all
        ok_all &= bool(cond)
        print(f"  {'ok  ' if cond else 'FAIL'} {name}{(' — ' + detail) if detail else ''}")

    # 1. the real images must pass.
    real = audit(CARD, bases, DISC if DISC.exists() else None, DISC_BASE, ALLOW)
    check('real card has no overlap', not real['card']['hits'],
          f"{len(real['card']['runs'])} runs")
    if real['disc']['path'] is not None:
        check('real disc has no overlap', not real['disc']['hits'],
              f"{len(real['disc']['runs']):,} runs")
    check('real images PASS', not real['bad'])
    u = {i for s, e in real['card']['runs'] for i in range(s, e)}
    check('union covers every base diff',
          all(i in u for d in real['card']['bases'] for s, e in d['runs'] for i in range(s, e)),
          f"{len(real['card']['bases'])} base(s), {len(real['card']['runs'])} union runs")
    check('union runs are coalesced',
          all(a[1] < b[0] for a, b in zip(real['card']['runs'], real['card']['runs'][1:])))

    # 2. one byte inside the ADPCM driver must be caught and named.
    src = CARD.read_bytes()
    p = _scratch_card(src, [(0x1500, src[0x1500] ^ 0xFF)], tmp / 'onebyte.pce')
    r = audit(p, bases, None, None, ALLOW)
    hits = r['card']['hits']
    check('1 byte at 0x1500 caught',
          len(hits) == 1 and hits[0][1] == 0x1500 and hits[0][2] == 0x1501,
          f'{len(hits)} hit(s)')
    check('0x1500 named as ADPCM', bool(hits) and hits[0][3] == 'ADPCM'
          and hits[0][4] == 0x00133E, str(hits[0][3]) if hits else 'none')
    check('1 byte at 0x1500 FAILS the gate', bool(r['bad']))

    # 3. boundaries: the map is inclusive on both ends, exclusive just outside.
    p2 = _scratch_card(src, [(0x133E, 0x00), (0x1800, 0x00)], tmp / 'bounds_in.pce')
    r2 = audit(p2, bases, None, None, ALLOW)
    check('0x133E and 0x1800 both charged (inclusive ends)', len(r2['card']['hits']) == 2,
          f"{len(r2['card']['hits'])} hit(s)")
    p3 = _scratch_card(src, [(0x133D, 0x00), (0x1801, 0x00)], tmp / 'bounds_out.pce')
    r3 = audit(p3, bases, None, None, ALLOW)
    check('0x133D and 0x1801 clear (one byte outside)', not r3['card']['hits'],
          f"{len(r3['card']['hits'])} hit(s)")

    # 4. three drivers in one image, one byte each: every one named.
    p4 = _scratch_card(src, [(0x4CB2, 0xEA), (0x925F, 0xEA), (0x8FC4, 0xEA)],
                       tmp / 'three.pce')
    r4 = audit(p4, bases, None, None, ALLOW)
    got = sorted(h[3] for h in r4['card']['hits'])
    check('PSG + VDC + IRQ 1-byte writes all charged',
          got == ['PSG/music', 'VDC/renderer', 'timer/IRQ'], ', '.join(got))

    # 4b. blocks nest: the IRQ site 0x009450 sits inside VDC 0x00925F-0x00958E, so one byte
    # there is charged against both. Deterministic double-report, not a duplicate bug.
    p4b = _scratch_card(src, [(0x9450, 0xEA)], tmp / 'nested.pce')
    r4b = audit(p4b, bases, None, None, ALLOW)
    check('a byte at nested 0x9450 is charged to VDC and timer/IRQ',
          sorted(h[3] for h in r4b['card']['hits']) == ['VDC/renderer', 'timer/IRQ'])

    # 5. a declared ALLOW silences exactly its window, and stays honest about the rest.
    allow = ({'image': 'card', 'first': 0x1500, 'last': 0x1500, 'reason': 'selftest'},)
    r5 = audit(p, bases, None, None, allow)
    check('ALLOW with a reason clears the hit',
          not r5['bad'] and len(r5['allowed']) == 1 and not r5['stale'])
    allow_bad = ({'image': 'card', 'first': 0x4A00, 'last': 0x4A10, 'reason': 'selftest'},)
    r6 = audit(p, bases, None, None, allow_bad)
    check('stale ALLOW is a WARNING, not a pass-through',
          len(r6['stale']) == 1 and bool(r6['bad']))
    allow_noreason = ({'image': 'card', 'first': 0x1500, 'last': 0x1500, 'reason': '  '},)
    r7 = audit(p, bases, None, None, allow_noreason)
    check('ALLOW without a reason is itself a failure', len(r7['bad_allows']) == 1)

    check('real images untouched (card sha256 unchanged)',
          hashlib.sha256(CARD.read_bytes()).hexdigest() == before)
    for f in tmp.glob('*.pce'):
        f.unlink()
    tmp.rmdir()
    print('PASS: detector fails on a synthetic overlap, names the block, clears the real images'
          if ok_all else 'FAIL: selftest')
    return 0 if ok_all else 1


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--card', default=str(CARD))
    ap.add_argument('--card-base', default=None)
    ap.add_argument('--disc', default=str(DISC))
    ap.add_argument('--disc-base', default=str(DISC_BASE))
    ap.add_argument('--skip-disc', action='store_true', help='card image only')
    ap.add_argument('--runs', action='store_true', help='list every written run')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    bases = card_bases(a.card_base)
    if not bases:
        print(f'FAIL: no pristine card to diff against (looked for {CARD_NOOP}, {CARD_VENDOR}, '
              f'{CARD_FALLBACK[0]})')
        return 2
    for _label, p in bases:
        if not Path(p).exists():
            print(f'FAIL: missing image {p}')
            return 2
    if not Path(a.card).exists():
        print(f'FAIL: missing image {a.card}')
        return 2
    disc = None if a.skip_disc else a.disc
    if disc is not None and (not Path(disc).exists() or not Path(a.disc_base).exists()):
        print(f'FAIL: missing image {disc} or {a.disc_base}')
        return 2

    res = audit(a.card, bases, disc, a.disc_base, ALLOW)
    return report(res, show_runs=a.runs)


if __name__ == '__main__':
    sys.exit(main())
