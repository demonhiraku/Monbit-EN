"""Measure LOADED SLABS: contiguous disc ranges copied verbatim into CDRAM by the scene loader.

The mapping that matters
------------------------
The image is raw Mode-1: 2352-byte sectors, 16-byte header + 2048 user + 4 EDC + 8 reserved + ECC.
The loader copies USER DATA only, so CDRAM is contiguous in *user-flat* space:

    u(off) = (off // 2352) * 2048 + (off % 2352 - 16)        # 16 <= off % 2352 < 2064

A slab is one contiguous user-flat run at one CDRAM base, so `cdram_offset - u(disc_off)` is constant
across it. Delta computed on RAW offsets is wrong the moment a run crosses a sector boundary (measured:
at raw 0x250980 the image shows the `00 FF ...` header while CDRAM continues with user data, so the
304-byte per-sector gap must be removed first).

What a slab row is, and is not
------------------------------
* EVIDENCE OF PRESENCE, not of drawing, and not of write-safety: two rows' spans may still overlap on
  disc (scanner_notes.md §8.5).
* The span covers the sampled anchors only; the run may extend past them. `bytes` is measured, not padded.
* IDENTICAL DISC COPIES ARE AMBIGUOUS: a scene duplicated on disc gives several spans for the same CDRAM
  bytes, all byte-verified (battle_jp: 77). Presence is still real; which copy was read is not knowable
  from the image alone, so `--write-targets` records the first.

Usage
  python build/slab_measure.py                     # all build/states_in/*.ggs -> build/tr/slabs.tsv
  python build/slab_measure.py --state X.ggs --show-members
  python build/slab_measure.py --write-targets     # drop `bank`, add slab/in_any_slab to the target ledger
"""
import argparse
import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import ggs_state  # noqa: E402

PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
TARGETS = ROOT / 'build/tr/quarantine_targets.tsv'
LEDGER = ROOT / 'build/tr/markerless_enum.tsv'
SLABS_OUT = ROOT / 'build/tr/slabs.tsv'
RAW, USER, HDR = 2352, 2048, 16


def u(off):
    """raw image offset -> user-flat offset (the space CDRAM is contiguous in), or None if not user data."""
    s, r = divmod(off, RAW)
    if r < HDR or r >= HDR + USER:
        return None
    return s * USER + (r - HDR)


def raw_of_u(x):
    s, r = divmod(x, USER)
    return s * RAW + HDR + r


def candidate_bodies(pris):
    """{disc_off: bytes} worth searching for in CDRAM: quarantine targets + long ledger bodies."""
    want = {}
    if TARGETS.exists():
        for ln in TARGETS.read_text(encoding='utf-8').splitlines():
            if not ln.strip() or ln.startswith('#'):
                continue
            f = ln.split('\t')
            if len(f) >= 2 and f[0].startswith('0x'):
                want[int(f[0], 16)] = int(f[1])
    if LEDGER.exists():
        for ln in LEDGER.read_text(encoding='utf-8').splitlines()[1:]:
            f = ln.split('\t')
            if len(f) < 5:
                continue
            try:
                off, n = int(f[0], 16), int(f[4] or 0)
            except ValueError:
                continue
            if n >= 12:
                want.setdefault(off, n)
    out = {}
    for off, n in want.items():
        if n < 8 or u(off) is None:
            continue
        body = pris[off:off + n]
        if len(body) == n:
            out[off] = body
    return out


def anchors_from_state(cdram, cand):
    """[(disc_off, cdram_flat, n)] where the body occurs exactly once in CDRAM (no ambiguous anchors)."""
    out = []
    for off, body in cand.items():
        c = cdram.find(body)
        if c < 0 or cdram.find(body, c + 1) >= 0:
            continue
        out.append((off, c, len(body)))
    return out


def verify_span(cdram, pris, u_lo, u_hi, delta, max_bad=4):
    """Count mismatches over the WHOLE span against the user-data stream.

    Anchors alone cannot tell a loader slab from a packed text buffer: a display buffer holding
    consecutive messages satisfies Dc == Du just as well (measured: nine 107-member "slabs" in one
    battle state, all in the same $B7AD-$BFFE window). A real copy matches every byte in between;
    a buffer does not. Reject on the first few mismatches.
    """
    bad = 0
    for x in range(u_lo, u_hi):
        c = x + delta        # delta = cdram - u(disc)
        if not (0 <= c < len(cdram)) or cdram[c] != pris[raw_of_u(x)]:
            bad += 1
            if bad >= max_bad:
                return bad
    return bad


def slabs_from_anchors(anchors, min_members=2):
    """Group by constant `cdram - u(disc)`, then keep runs where the relation actually holds."""
    groups = {}
    for off, c, n in anchors:
        groups.setdefault(c - u(off), []).append((off, c, n))
    slabs = []
    for delta, mem in groups.items():
        mem.sort(key=lambda m: m[1])
        run = [mem[0]]
        for m in mem[1:]:
            prev = run[-1]
            du, dp = u(m[0]), u(prev[0])
            if du is not None and dp is not None and m[1] - prev[1] == du - dp:   # Δcdram == Δuser-flat
                run.append(m)
            else:
                if len(run) >= min_members:
                    slabs.append((delta, run))
                run = [m]
        if len(run) >= min_members:
            slabs.append((delta, run))
    slabs.sort(key=lambda s: u(s[1][0][0]) or 0)
    return slabs


def self_test():
    """The one slab measured by hand must reproduce: disc 0x12A1B3 at CDRAM $A953, >=25 bodies."""
    pris = PRISTINE.read_bytes()
    cand = candidate_bodies(pris)
    blob = (ROOT / 'build/states_in/elder_cutscene_jp.ggs').read_bytes()
    f = ggs_state.fields(blob)
    co, csize = f['cdrom_ram']
    cdram = blob[co:co + csize]
    for delta, mem in slabs_from_anchors(anchors_from_state(cdram, cand)):
        offs = [m[0] for m in mem]
        if 0x12A1B3 not in offs:
            continue
        lo = min(m[1] for m in mem)
        us = min(u(o) for o in offs)
        ok = lo == 0xA953 and len(mem) >= 25 and us == u(0x12A1B3)
        print(f'  {"PASS" if ok else "FAIL"}  0x12A1B3 -> cdram ${lo:04X}, {len(mem)} members')
        return 0 if ok else 1
    print('  FAIL  no slab contains 0x12A1B3')
    return 1


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('states', nargs='*')
    ap.add_argument('--state', action='append', default=[])
    ap.add_argument('--show-members', action='store_true')
    ap.add_argument('--write-targets', action='store_true')
    ap.add_argument('--out', default=str(SLABS_OUT))
    ap.add_argument('--self-test', action='store_true')
    a = ap.parse_args()

    if a.self_test:
        raise SystemExit(self_test())
    paths = [pathlib.Path(x) for x in (a.states or a.state)]
    if not paths:
        paths = sorted((ROOT / 'build/states_in').glob('*.ggs'))
    pris = PRISTINE.read_bytes()
    cand = candidate_bodies(pris)
    targets = []
    if TARGETS.exists():
        for ln in TARGETS.read_text(encoding='utf-8').splitlines():
            if ln.strip() and not ln.startswith('#'):
                f = ln.split('\t')
                if len(f) >= 2 and f[0].startswith('0x'):
                    targets.append((int(f[0], 16), int(f[1])))
    print(f'{len(cand)} candidate bodies (>=8 B, user-data offsets), {len(targets)} quarantine targets')

    rows = []
    for p in paths:
        blob = p.read_bytes()
        f = ggs_state.fields(blob)
        co, csize = f['cdrom_ram']
        cdram = blob[co:co + csize]
        anchors = anchors_from_state(cdram, cand)
        slabs = slabs_from_anchors(anchors)
        rejected = 0
        for k, (delta, mem) in enumerate(slabs, 1):
            us = [x for x in (u(m[0]) for m in mem) if x is not None]
            if verify_span(cdram, pris, min(us), max(u(m[0]) + m[2] for m in mem), delta):
                rejected += 1
                continue
            r = dict(state=p.name, slab=f'{p.stem}#{k}', delta=delta,
                     u_lo=min(us), u_hi=max(u(m[0]) + m[2] for m in mem),
                     raw_lo=min(m[0] for m in mem), raw_hi=max(m[0] + m[2] for m in mem),
                     cdram_lo=min(m[1] for m in mem), cdram_hi=max(m[1] + m[2] for m in mem),
                     members=len(mem))
            rows.append(r)
            if a.show_members:
                print(f'  {r["slab"]}: u 0x{r["u_lo"]:06X}-0x{r["u_hi"]:06X} '
                      f'cdram ${r["cdram_lo"]:04X}-${r["cdram_hi"]:04X} x{len(mem)}')
                print('    ' + ' '.join('%06X' % m[0] for m in mem))
        print(f'{p.name}: {len(anchors)} unique anchors -> {len(slabs) - rejected} verified slab(s) '
              f'({rejected} rejected: packed buffer, not a copy)')

    spans = sorted({(r['u_lo'], r['u_hi']) for r in rows})
    merged = []
    for lo, hi in spans:
        if merged and lo <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    print(f'\n{len(rows)} slab rows, {len(merged)} distinct user-flat spans')
    inside = set()
    for lo, hi in merged:
        n = [o for o, _ in targets if u(o) is not None and lo <= u(o) < hi]
        inside.update(n)
        print(f'  u 0x{lo:06X}-0x{hi:06X} (raw 0x{raw_of_u(lo):06X}-0x{raw_of_u(hi - 1) + 1:06X})  '
              f'{hi - lo:6,} B  books {len(n):3d}/{len(targets)} targets')
    print(f'\ncoverage: {len(inside)}/{len(targets)} quarantine targets lie inside an observed slab '
          f'({len(targets) - len(inside)} unbooked)')

    with open(ROOT / a.out, 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh, delimiter='\t', lineterminator='\n')
        w.writerow(['state', 'slab', 'delta', 'u_lo', 'u_hi', 'raw_lo', 'raw_hi',
                    'cdram_lo', 'cdram_hi', 'members'])
        for r in rows:
            w.writerow([r['state'], r['slab'], '0x%X' % r['delta'], '0x%06X' % r['u_lo'],
                        '0x%06X' % r['u_hi'], '0x%06X' % r['raw_lo'], '0x%06X' % r['raw_hi'],
                        '$%04X' % r['cdram_lo'], '$%04X' % r['cdram_hi'], r['members']])
    print(f'-> {a.out}')

    if a.write_targets:
        lines = TARGETS.read_text(encoding='utf-8').splitlines()
        head = [ln for ln in lines if ln.startswith('#')]
        rows_in = [ln.split('\t') for ln in lines if ln.strip() and not ln.startswith('#')]
        slab_of = {}
        for lo, hi in merged:
            for o, _ in targets:
                if u(o) is not None and lo <= u(o) < hi:
                    slab_of.setdefault(o, f'0x{raw_of_u(lo):06X}-0x{raw_of_u(hi - 1) + 1:06X}')
        new = ['#offset\tbytes\tsignature\tloaded_in_state\tin_any_state\tslab\tin_any_slab']
        for r in rows_in:
            off = int(r[0], 16)
            s = slab_of.get(off, '')
            new.append('\t'.join([r[0], r[1], r[3], r[4] if len(r) > 4 else '',
                                  r[5] if len(r) > 5 else '', s, 'yes' if s else 'no']))
        TARGETS.write_text('\n'.join(head + new) + '\n', encoding='utf-8', newline='\n')
        print(f'-> quarantine_targets.tsv rewritten (bank dropped; '
              f'{sum(1 for r in rows_in if slab_of.get(int(r[0], 16)))}/{len(rows_in)} in a slab)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
