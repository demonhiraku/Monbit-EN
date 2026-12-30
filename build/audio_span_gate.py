"""No text write may land on an audio-shaped span (ADPCM/sample/compressed data) in Track 2.

WHY
  `code_aware_gate` refuses claims that classify as CODE or GRAPHICS. It does NOT refuse a claim on
  high-entropy DATA - and ADPCM sample blocks are exactly that, so a text record aimed at one would be
  counted as a permitted "data" claim and every gate would stay green while the voices broke.

  CD-DA is safe by construction: the build rewrites Track 2 user data and its EDC/ECC only, and each
  audio track is a separate file that nothing opens for writing. This gate covers the other half - the
  sample/stream data that lives INSIDE Track 2.

WHAT IT MEASURES
  Shannon entropy (bits/byte) of the PRISTINE bytes under every claimed span. Measured 2026-12-05 on
  the 17,209 fitted claims: max 6.15, none above 6.5. Compressed/ADPCM data sits near 7.5-8.0, so a
  7.0 threshold has real headroom on both sides - it is a separation that exists in the data, not a
  preference. A claim at or above it is charged.

  Claims come from the writers' own output tables (the same three `write_invariant.py` reads):
    build/tr/dte_out_rec.tsv          (offset, src_bytes)
    build/tr/outside_class_slots.tsv  (slot_start, slot_len)
    build/tr/draft_short_records.tsv  (offset, src_bytes)

Usage
  python build/audio_span_gate.py                                  # report + verdict
  python build/audio_span_gate.py --ratchet build/gate_baselines.json
  python build/audio_span_gate.py --pristine <track2.bin> --top 5
Exit 1 when the count exceeds the baseline (0 = the done state).
"""
import argparse
import collections
import json
import math
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TR = ROOT / 'build/tr'
sys.path.insert(0, str(ROOT / 'build'))
import linear_view as L  # noqa: E402  (a claimed span is a LINEAR length)
PRIST = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
THRESHOLD = 7.0
TABLES = (('dte_out_rec.tsv', 0, 1), ('outside_class_slots.tsv', 0, 1),
          ('draft_short_records.tsv', 0, 1))


def entropy(b):
    if not b:
        return 0.0
    c = collections.Counter(b)
    n = len(b)
    return -sum((v / n) * math.log2(v / n) for v in c.values())


def claims():
    out = []
    for name, oi, ni in TABLES:
        p = TR / name
        if not p.exists():
            continue
        for ln in p.read_text(encoding='utf-8').splitlines()[1:]:
            f = ln.split('\t')
            if len(f) <= max(oi, ni):
                continue
            try:
                out.append((int(f[oi], 16), int(f[ni]), name))
            except ValueError:
                continue
    return out


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--pristine', default=str(PRIST))
    ap.add_argument('--threshold', type=float, default=THRESHOLD)
    ap.add_argument('--top', type=int, default=5)
    ap.add_argument('--ratchet', default=None, help='gate_baselines.json: fail when the count grows')
    a = ap.parse_args()

    img = pathlib.Path(a.pristine).read_bytes()
    rows = claims()
    scored = []
    for off, n, src in rows:
        if n <= 0 or off < 0 or L.in_user(off) is False or L.raw_end(off, n) > len(img):
            continue
        scored.append((entropy(L.linear(img, off, n)), off, n, src))
    over = [s for s in scored if s[0] >= a.threshold]
    scored.sort(reverse=True)

    print(f'claims checked: {len(scored)}   threshold {a.threshold:.1f} bits/byte   '
          f'over: {len(over)}')
    print(f'  highest claimed spans: ' + ', '.join(f'0x{o:06X} {e:.2f}' for e, o, _n, _s in scored[:a.top]))

    if a.ratchet:
        base = json.loads(pathlib.Path(a.ratchet).read_text(encoding='utf-8'))
        allow = base.get('audio_span_high_entropy')
        if allow is None:
            print(f'FAIL (ratchet): no audio_span_high_entropy baseline in {a.ratchet}')
            return 1
        if len(over) > allow:
            for e, o, n, src in over[:a.top]:
                print(f'  FAIL 0x{o:06X} ({n} B, {e:.2f} bits/byte) from {src}')
            print(f'FAIL (ratchet): {len(over)} > baseline {allow} claim(s) on audio-shaped data')
            return 1
        print(f'PASS (ratchet): {len(over)} <= baseline {allow} claim(s) on audio-shaped data'
              + (' - lower the baseline' if len(over) < allow else ''))
        return 0

    for e, o, n, src in over[:a.top]:
        print(f'  OVER 0x{o:06X} ({n} B, {e:.2f} bits/byte) from {src}')
    print('PASS: no claim sits on audio-shaped data' if not over
          else f'FAIL: {len(over)} claim(s) sit on audio-shaped data')
    return 0 if not over else 1


if __name__ == '__main__':
    sys.exit(main())
