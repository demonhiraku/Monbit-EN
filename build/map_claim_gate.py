#!/usr/bin/env python3
"""Gate `map_claim`: no text claim may sit on a BG tile map, and the elder-scene map must ship pristine.

WHY (session 41, 2026-12-06)
    The L1 strip in the elder cutscene was a corpus row, not a scroll bug. Corpus row `0XD06111`
    (raw 2352; = Track 2 user-data `0xB57261`, 63 B, owner `draft_markerless_rec.tsv`) sits inside
    BAT-map row 1 of the scene's background (ud `0xB57260-0xB5729F`). The markerless scanner read the
    map's palette byte `$71` as kana and the tile indices `$18/$19/$1F` as `[18]/[19]/[1F]` markers, a
    translation ("Wo[18] wo[19] wo, wo? ... hee hee hu hu e eh o") was written over the map, and the
    stock row uploader `80:4250` (dest `$0060` = BAT row 1, cols 32-63, on this 64x32 map) faithfully
    drew text bytes as tiles. Scroll path, BXR/BYR and the uploader are innocent: measured, the JP
    next-scene state carries the same map at the same BAT rows (0-11, cols 32-63) with row 1 intact.
    Evidence: `build/notes/archive/l1_strip_root_cause_s41.md`.

WHAT IT CHECKS
    A. signature  every corpus claim (raw offsets -> ud) whose PRISTINE bytes look like a tile map:
                  >=16 B, one byte value fills >=75 % of one parity lane, and that value is NOT a
                  Shift-JIS lead byte (0x81-0x9F, 0xE0-0xEF). This game's text mixes a 1-byte kana
                  table with SJIS kanji (pairs, lead byte repeats legitimately: item names are 100 % `$82`
                  in one lane), but no prose puts one NON-lead byte in every other position for 16+ B;
                  a tile map does (palette/bank byte). Measured: 1 hit in 17,202 claims and 1 in the
                  20,355 changed runs of the shipped body image - the strip.
    B. pin        the shipped disc's elder-scene map (ud 0xB57220, 30 rows x 64 B = 0x780 B) must be
                  byte-identical to the pristine track. Pinned extent verified row by row against the JP
                  live BAT in `build/scratch/s40_jp_transition_nextscene.ggs` (rows 30-31 differ: not map).
    C. states     (opt-in, `--states EN JP`) BAT rows 0-29, cols 32-63 of two states at this scene must
                  be equal. Only meaningful for a pair captured on the SAME scene; the EN state on disk
                  (`s40_strip_onscreen.ggs`) is the broken build, so C is red until a post-fix state exists.

WHAT GREEN PROVES / DOES NOT PROVE
    Proves: no current claim has the measured map signature, and the one map we have measured ships
    pristine. Does NOT prove other maps are clean (B pins one map), does NOT see a map whose palette
    byte happens to be an SJIS lead byte, and says nothing about the scroll path or audio.

USAGE
    python build/map_claim_gate.py                    # A + B (B skipped with a note if the disc is absent)
    python build/map_claim_gate.py --disc PATH        # B against another Track 2 image
    python build/map_claim_gate.py --states EN.ggs JP.ggs
    python build/map_claim_gate.py --selftest         # poison cases: each must fail, clean must pass
Exit 0 = pass, 1 = finding, 2 = an input is not what this gate assumes.
"""
import argparse
import csv
import os
import pathlib
import struct
import sys
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parent.parent
PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
DISC = ROOT / 'build/t2_en_disc.bin'
CORPUS = ROOT / 'build/tr/corpus.tsv'

MAP_UD, MAP_ROWS, MAP_STRIDE = 0xB57220, 30, 0x40     # elder-scene BG map, measured s41
MIN_LEN, MIN_FRAC = 16, 0.75
SJIS_LEAD = set(range(0x81, 0xA0)) | set(range(0xE0, 0xF0))
ALLOW = {}            # raw offset (int) -> reason. Empty: grow it only with a measured reason.


def raw2ud(r):
    s, m = divmod(r, 2352)
    return s * 2048 + (m - 16) if 16 <= m < 2064 else None


def load_ud(path):
    n = os.path.getsize(path)
    if n % 2352:
        raise SystemExit(f'map_claim: {path} is not a 2352-byte-sector image (exit 2)')
    out = bytearray()
    with open(path, 'rb') as f:
        for s in range(n // 2352):
            f.seek(s * 2352 + 16)
            out += f.read(2048)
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
        raise SystemExit(f'map_claim: {path} has {len(out)} claims; expected the full corpus (exit 2)')
    return out


def map_shape(b):
    """(fraction, value) of the most common byte in the denser parity lane, or (0, None)."""
    best = (0.0, None)
    for par in (0, 1):
        lane = b[par::2]
        if not lane:
            continue
        v, n = Counter(lane).most_common(1)[0]
        if n / len(lane) > best[0]:
            best = (n / len(lane), v)
    return best


def is_tile_map(b):
    """THE tile-map test (imported by `markerless_guard.py`): (verdict, fraction, value)."""
    if len(b) < MIN_LEN:
        return False, 0.0, None
    f, v = map_shape(b)
    return (f >= MIN_FRAC and v not in SJIS_LEAD), f, v


def check_signature(claims, ud):
    bad = []
    for raw, n, en in claims:
        a = raw2ud(raw)
        if a is None or raw in ALLOW:
            continue
        hit, f, v = is_tile_map(ud[a:a + n])
        if hit:
            bad.append((raw, a, n, f, v, en[:60]))
    return bad


def check_pin(disc_ud, ud):
    lo, hi = MAP_UD, MAP_UD + MAP_ROWS * MAP_STRIDE
    return [(o, ud[o], disc_ud[o]) for o in range(lo, hi) if disc_ud[o] != ud[o]]


def check_states(en_ggs, jp_ggs):
    sys.path.insert(0, str(ROOT / 'build'))
    import ggs_render
    rows = []
    bats = [struct.unpack_from('<2048H', ggs_render.load(p)[0], 0) for p in (en_ggs, jp_ggs)]
    for r in range(MAP_ROWS):
        a = bats[0][r * 64 + 32:r * 64 + 64]
        b = bats[1][r * 64 + 32:r * 64 + 64]
        if a != b:
            rows.append((r, sum(x != y for x, y in zip(a, b))))
    return rows


def run(claims, ud, disc_ud, states=None, quiet=False):
    fail = False
    sig = check_signature(claims, ud)
    say = (lambda *a: None) if quiet else print
    say(f'map_claim A signature: {len(claims)} claims, {len(sig)} on a tile map')
    for raw, a, n, f, v, en in sig:
        say(f'  FAIL 0X{raw:06X} ud 0x{a:X} +{n}: {f:.0%} of a lane is 0x{v:02X} (not SJIS lead)  "{en}"')
        fail = True
    if disc_ud is None:
        say('map_claim B pin: SKIPPED (no disc image) - not a pass for B')
    else:
        d = check_pin(disc_ud, ud)
        say(f'map_claim B pin: ud 0x{MAP_UD:X}+0x{MAP_ROWS*MAP_STRIDE:X} -> {len(d)} B differ from pristine')
        if d:
            fail = True
            rows = sorted({(o - MAP_UD) // MAP_STRIDE for o, _, _ in d})
            say(f'  FAIL map rows {rows}; first 0x{d[0][0]:X}: pristine {d[0][1]:02X} disc {d[0][2]:02X}')
    if states:
        r = check_states(*states)
        say(f'map_claim C states: {len(r)} of {MAP_ROWS} BAT map rows differ ({r[:6]})')
        fail |= bool(r)
    return fail


def selftest(claims, ud):
    """Each poison must FAIL; the clean pin must PASS. Poisons OVERWRITE, never delete (rules.md)."""
    ok = True
    clean = [c for c in claims if raw2ud(c[0]) is None or not (MAP_UD <= raw2ud(c[0]) < MAP_UD + 0x780)]
    # 1. the measured defect: a claim on map row 1 must be found
    row1_raw = (MAP_UD + 0x41) // 2048 * 2352 + 16 + (MAP_UD + 0x41) % 2048
    hit = check_signature(clean + [(row1_raw, 63, 'poison')], ud)
    ok &= any(h[0] == row1_raw for h in hit)
    print(f'  selftest poison-claim (row 1, 63 B): {"FAIL as required" if hit else "MISSED - gate is blind"}')
    # 2. the pin with a clean disc must pass, and one overwritten byte must fail
    good = bytearray(ud)
    ok &= not check_pin(good, ud)
    good[MAP_UD + 0x41] ^= 0xFF
    d = check_pin(good, ud)
    ok &= len(d) == 1
    print(f'  selftest poison-pin (1 B at row 1): {len(d)} B flagged (need 1)')
    # 3. real SJIS text with a constant lead byte must NOT be flagged
    txt = bytes([0x82, 0xA0, 0x82, 0xA2, 0x82, 0xA4, 0x82, 0xA6] * 3)
    ok &= map_shape(txt)[1] in SJIS_LEAD
    print(f'  selftest sjis-text exemption: lead 0x{map_shape(txt)[1]:02X} exempt')
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pristine', default=str(PRISTINE))
    ap.add_argument('--disc', default=str(DISC))
    ap.add_argument('--corpus', default=str(CORPUS))
    ap.add_argument('--states', nargs=2, metavar=('EN', 'JP'))
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    ud = load_ud(a.pristine)
    claims = read_claims(a.corpus)
    if a.selftest:
        ok = selftest(claims, ud)
        print('map_claim selftest:', 'OK' if ok else 'FAILED')
        return 0 if ok else 1
    disc_ud = load_ud(a.disc) if os.path.exists(a.disc) else None
    fail = run(claims, ud, disc_ud, a.states)
    print('map_claim:', 'FAIL' if fail else 'PASS')
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
