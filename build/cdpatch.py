"""Robust CDRAM patching for savestates: locate sites by their bytes, never by address math.

Why: the CPU <-> CDRAM offset mapping differs per 8 KB page (the code bank is mapped at
$4000 with page 0 at offset 0, while the script buffer at $B9xx sits at its own CPU address),
so `cdram_off = addr - 0x4000` is wrong for anything outside the code pages. Everything here
finds the target by its unique byte pattern instead.

Exports: cdram(blob), find(blob, pattern), patch(blob, pattern, data, at_relative=0)
"""
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import vram_dump as V


def cdram(blob):
    o = V.parse_vars(bytes(blob))['CDRAM'][0]
    return o


def cd_slice(blob):
    o = cdram(blob)
    return o, blob[o:o + 65536]


def find(blob, pattern, expect=1):
    """Return the CDRAM-relative offset of `pattern` (must be unique unless expect>1)."""
    _, d = cd_slice(blob)
    hits = []
    i = d.find(pattern)
    while i >= 0:
        hits.append(i)
        i = d.find(pattern, i + 1)
    if not hits:
        raise SystemExit(f'pattern {pattern.hex()} not found in CDRAM')
    if expect == 1 and len(hits) > 1:
        print(f'  warning: pattern {pattern.hex()} found {len(hits)}x at {[hex(h) for h in hits]}')
    return hits


def patch(blob, pattern, data, at_relative=0, expect=1):
    """Overwrite `pattern` (optionally offset by at_relative) with `data`."""
    hits = find(blob, pattern, expect)
    off = hits[0] + at_relative
    base = cdram(blob)
    blob[base + off:base + off + len(data)] = data
    return off
