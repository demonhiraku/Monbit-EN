#!/usr/bin/env python3
"""Gate `claim_target`: a corpus claim must start where its message starts, and never on a refused head.

WHY (session 41, 2026-12-06) - three classes measured over all 17,202 claims while chasing the L1 strip
    1. REJECTED-BUT-SHIPPED. `markerless_rejected.tsv` refuses rows whose body is VM script (`E0 xx`
       opcodes) with the string on its tail - the measured chest softlock. `markerless_guard` only reads
       `draft_markerless_rec.tsv`, so **14 of the 16 refused rows came back** through
       `draft_manual_zzzzz_orphans.tsv` (which outranks every draft). `dte_out_rec.tsv` proves the head is
       overwritten: `0x25042B` (load-file prompt) ships `43 68 ...` where pristine has `E0 1D BB`.
    2. OPCODE HEAD, ANY DRAFT. 42 claims start on `E0` (24 orphans, 18 ui_rec) - same shape as class 1.
       Shape only: a row here is a suspect, not a measured softlock, until its head is proven live.
    3. SECTOR-CLIPPED HEAD. `markerless_enumerate` bounds a body "inside one sector's user area", but the
       game streams user data contiguously, so a message that crosses a sector boundary is booked from
       the sector start: its head (previous sector) stays Japanese and runs into the English, and when
       the cut splits an SJIS pair the orphan lead byte fuses with the first English byte
       (`0xA53B50`: JP `82 | 67 50` "ＨＰ" -> ships "YP became..."). 122 claims (98 markerless).
    Tile maps (the L1 strip itself) are `map_claim_gate.py`'s job, not this gate's.

WHAT IT CHECKS (pristine Track 2 vs `build/tr/corpus.tsv`, offsets RAW 2352 -> user data)
    rejected  every offset in `markerless_rejected.tsv` that is also a corpus claim
    opcode    every claim whose first pristine byte is `0xE0`
    clipped   every claim that starts at sector user-data offset 0 while the previous byte is not a `0x00`
              terminator and no other claim ends there (the message began in the previous sector)
    Each is a RATCHET: the count may only go down (CEILING below). Lower the ceiling when a fix lands;
    never raise it - a higher count is a new instance of a measured defect.

WHAT GREEN PROVES / DOES NOT PROVE
    Proves no class grew. Does NOT prove the remaining rows are harmless (they are known defects), does
    not see a message whose head shares a sector with another claim's tail, and reads the corpus, not
    the shipped disc - `declared_range`/`map_claim` own the disc side.

USAGE
    python build/claim_target_gate.py            # ratchet check, lists every row per class with --list
    python build/claim_target_gate.py --list
    python build/claim_target_gate.py --selftest # poison each class by one row; each must fail
Exit 0 = no class above its ceiling, 1 = a class grew, 2 = an input is not what this gate assumes.
"""
import argparse
import csv
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
CORPUS = ROOT / 'build/tr/corpus.tsv'
REJECTED = ROOT / 'build/tr/markerless_rejected.tsv'
PROVENANCE = ROOT / 'build/tr/corpus.provenance.tsv'
CEILING = {'rejected': 7, 'opcode': 7, 'clipped': 53}        # s59 2026-12-14 (the user OK'd): 35 bytecode claims reverted; 2026-12-07 (clipped 122 -> 89 by the
                                                             # linear slot model, s44); only ever lower these
SECTOR, HEADER, DATA = 2352, 16, 2048


def raw2ud(r):
    s, m = divmod(r, SECTOR)
    return s * DATA + (m - HEADER) if HEADER <= m < HEADER + DATA else None


def load_ud(path):
    n = os.path.getsize(path)
    if n % SECTOR:
        raise SystemExit(f'claim_target: {path} is not a {SECTOR}-byte-sector image (exit 2)')
    out = bytearray()
    with open(path, 'rb') as f:
        for s in range(n // SECTOR):
            f.seek(s * SECTOR + HEADER)
            out += f.read(DATA)
    return bytes(out)


def read_claims(path):
    csv.field_size_limit(10 ** 8)
    out = []
    with open(path, encoding='utf-8') as f:
        for r in csv.reader(f, delimiter='\t'):
            try:
                out.append((int(r[0], 16), int(r[1]), r[2] if len(r) > 2 else ''))
            except (ValueError, IndexError):
                continue
    if len(out) < 10000:
        raise SystemExit(f'claim_target: {path} has {len(out)} claims; expected the full corpus (exit 2)')
    return out


def read_rejected(path):
    out = set()
    if not path.exists():
        return out
    for ln in path.read_text(encoding='utf-8').splitlines()[1:]:
        try:
            out.add(int(ln.split('\t')[0], 16))
        except (ValueError, IndexError):
            continue
    return out


def classify(claims, ud, rejected):
    found = {'rejected': [], 'opcode': [], 'clipped': []}
    starts, ends = set(), set()
    for raw, n, _ in claims:
        a = raw2ud(raw)
        if a is not None:
            starts.add(a)
            ends.add(a + n)
    for raw, n, en in claims:
        a = raw2ud(raw)
        if raw in rejected:
            found['rejected'].append((raw, n, en))
        if a is None:
            continue
        if ud[a] == 0xE0:
            found['opcode'].append((raw, n, en))
        if raw % SECTOR == HEADER and a > 0 and ud[a - 1] != 0x00 and a not in ends:
            found['clipped'].append((raw, n, en))
    return found


def report(found, prov=None, list_rows=False, ceiling=CEILING):
    bad = False
    for k in ('rejected', 'opcode', 'clipped'):
        n, cap = len(found[k]), ceiling[k]
        tag = 'FAIL (grew)' if n > cap else ('PASS - lower CEILING to %d' % n if n < cap else 'PASS')
        print(f'claim_target {k:8s}: {n:4d} (ceiling {cap})  {tag}')
        bad |= n > cap
        if list_rows or n > cap:
            for raw, ln, en in found[k][: (None if list_rows else 10)]:
                own = (prov or {}).get(f'0X{raw:06X}', '?')
                print(f'    0X{raw:06X} {ln:3d}  {own:40s} {en[:50]!r}')
    return bad


def selftest(claims, ud, rejected):
    ok = True
    base = classify(claims, ud, rejected)
    cap = {k: len(v) for k, v in base.items()}
    # poison 1: re-admit a refused offset that is not in the corpus (or a synthetic one)
    extra = 0x7005ED
    f = classify(claims + [(extra, 4, 'poison')], ud, rejected | {extra})
    ok &= len(f['rejected']) == cap['rejected'] + 1
    # poison 2: a claim on an E0 head
    e0 = next(i for i in range(0x100000, len(ud)) if ud[i] == 0xE0)
    raw_e0 = e0 // DATA * SECTOR + HEADER + e0 % DATA
    f = classify(claims + [(raw_e0, 4, 'poison')], ud, rejected)
    ok &= len(f['opcode']) == cap['opcode'] + 1
    # poison 3: a claim at a sector start whose previous byte is text
    s = next(s for s in range(200, len(ud) // DATA) if ud[s * DATA - 1] not in (0x00,)
             and s * DATA not in {raw2ud(r) for r, _, _ in claims if raw2ud(r) is not None})
    f = classify(claims + [(s * SECTOR + HEADER, 4, 'poison')], ud, rejected)
    ok &= len(f['clipped']) == cap['clipped'] + 1
    print('  selftest: one poison row per class, each counted exactly once:', 'OK' if ok else 'MISSED')
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pristine', default=str(PRISTINE))
    ap.add_argument('--corpus', default=str(CORPUS))
    ap.add_argument('--rejected', default=str(REJECTED))
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    ud = load_ud(a.pristine)
    claims = read_claims(a.corpus)
    rejected = read_rejected(pathlib.Path(a.rejected))
    if a.selftest:
        ok = selftest(claims, ud, rejected)
        print('claim_target selftest:', 'OK' if ok else 'FAILED')
        return 0 if ok else 1
    prov = {}
    if PROVENANCE.exists():
        for r in csv.reader(open(PROVENANCE, encoding='utf-8'), delimiter='\t'):
            if r:
                prov[r[0].upper()] = r[1] if len(r) > 1 else '?'
    bad = report(classify(claims, ud, rejected), prov, a.list)
    print('claim_target:', 'FAIL' if bad else 'PASS')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
