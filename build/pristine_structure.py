"""Independent record structure, derived from the PRISTINE track only.

WHY THIS EXISTS (2026-12-01): `dte_gate.py` proves "no byte changed outside a message slot"
by building its allowlist out of the WRITERS' slot tables (`build/tr/outside_class_slots.tsv`,
the fitted hex table, the short-record draft). That is circular: if a writer's model of a
record is wrong, the gate is wrong in exactly the same way and the build goes green while the
image is broken. Measured instance: opening the field menu softlocked the game on a build whose
seventeen gates all passed.

This module answers the other question, from the bytes alone: **what IS a record, according to
the pristine image?** Then `write_invariant.py` can require that every claimed write fits inside
ONE of those records, without ever consulting a writer.

The model is deliberately narrow - it only claims what the bytes prove:
  * a record BODY is a maximal run of non-`0x00` bytes in the LOADER'S LINEAR VIEW: a run that
    reaches a sector wall continues at the next sector's first user byte, so one record may occupy
    two user areas. A `0x00` is a terminator; nothing may be written across it.
  * a run may begin with the marker byte `0x1E`; that is the ONLY structural head. `0x1A`/`0x1B` are
    not heads - they are inline tags *inside* the string (indent / wait / end), and a writer legitimately
    replaces them with translated text. Treating them as heads made this checker report five false
    positives on its first run (2026-12-01), so they are tracked as markup: reported when lost, never
    forbidden.
  * a run may be CUT by the sector wall (offset_in_sector 2064 = the EDC field); it continues at the
    next sector's user start (wall + 304). Bodies are (raw_start, LINEAR length, head) and a claim
    of a linear length may cross the wall when the pristine record does.

No heuristics beyond that: no kana density, no opcode tables, no "looks like text". Those belong
to the classifiers, and the point of this module is to be independent of them.
"""
import bisect
import pathlib

import linear_view as L

SECTOR = 2352
HEADER = 16
USER = 2048
EDC = HEADER + USER                 # 2064: first byte of the sector's EDC field = the wall
TO_NEXT_USER = SECTOR - EDC + HEADER  # 304: wall -> next sector's user start

MARKER = 0x1E                        # the only structural head
MARKUP = frozenset((0x1A, 0x1B))     # inline tags: body content a writer may replace


def wall(off: int) -> int:
    return (off // SECTOR) * SECTOR + EDC


def user_runs(data: bytes) -> list[tuple[int, int, int]]:
    """[(raw_start, LINEAR length, head_len)] for every non-empty run in the maintainer areas.

    `head_len` is how many bytes at raw_start are head bytes (0x1E / 0x1A / 0x1B); the writer
    may not touch them. A run cut at a sector wall continues at the next sector's first user byte
    and is STITCHED here into one run whose length is counted in user bytes.
    """
    per_sector = []                      # [(raw_start, raw_end, cut_at_wall)]
    total = len(data)
    sec = 0
    while sec * SECTOR + EDC <= total:
        u0 = sec * SECTOR + HEADER
        u1 = min(u0 + USER, total)
        p = u0
        while p < u1:
            # skip terminators and padding
            while p < u1 and data[p] == 0x00:
                p += 1
            if p >= u1:
                break
            start = p
            while p < u1 and data[p] != 0x00:
                p += 1
            per_sector.append((start, p, p >= u1))      # cut by the wall when p reached u1
        sec += 1

    runs = []
    i = 0
    while i < len(per_sector):
        start, end, cut = per_sector[i]
        length = end - start
        j = i
        # stitch: a run cut by the wall continues at the NEXT sector's first user area
        while per_sector[j][2] and j + 1 < len(per_sector):
            sec_next = per_sector[j][1] // SECTOR + 1
            if per_sector[j + 1][0] != sec_next * SECTOR + HEADER:
                break
            length += per_sector[j + 1][1] - per_sector[j + 1][0]
            j += 1
        runs.append((start, length, 1 if data[start] == MARKER else 0))
        i = j + 1
    return runs


_START_CACHE = {}


def _starts(runs):
    """`runs` start offsets, cached per list identity (17k claims x 500k runs is not affordable)."""
    key = id(runs)
    c = _START_CACHE.get(key)
    if c is None or c[3] != len(runs) or (runs and (c[1] != runs[0][0] or c[2] != runs[-1][0])):
        c = ([r[0] for r in runs], runs[0][0] if runs else -1, runs[-1][0] if runs else -1, len(runs))
        _START_CACHE[key] = c
    return c[0]


def run_containing(runs, off: int):
    """The run whose LINEAR span from its raw start contains `off`, or None."""
    if not runs:
        return None
    i = bisect.bisect_right(_starts(runs), off) - 1
    if i < 0:
        return None
    s, length, h = runs[i]
    pos = 0 if off == s else L.linear_pos(s, off)
    if pos is None or pos >= length:
        return None
    return runs[i]


def check_claim(pris: bytes, built: bytes, runs, start: int, length: int) -> tuple[bool, str]:
    """Does [start, start+length) - a LINEAR length - obey the record model?

    A claim may START on the record's head bytes (the corpus rows are keyed on the `0x1E`), but it
    may not CHANGE them - a rewritten head is how a record stops being found. It may not cross the
    terminator, and it may cross a sector wall when the pristine record does.
    """
    if length <= 0:
        return False, 'empty span'
    r = run_containing(runs, start)
    if r is None:
        return False, f'{start:#X} is not inside any record (terminator, pad or non-user data)'
    s, run_len, h = r
    pos = 0 if start == s else L.linear_pos(s, start)
    if pos is None:
        return False, f'{start:#X} is not in the loader stream of the record at {s:#X}'
    body_lo = s + h
    if pos + length > run_len:
        end = L.raw_end(s, run_len)
        return False, (f'exceeds the body: needs {length} B from {start:#X} (linear {pos}), '
                       f'body is {run_len} B at {s:#X}..{end:#X}')
    if start < body_lo:
        if pris[s:body_lo] != built[s:body_lo]:
            return False, (f'rewrites the record head {s:#X}..{body_lo:#X} '
                           f'(pristine ' + pris[s:body_lo].hex(' ') + ', built ' + built[s:body_lo].hex(' ') + ')')
    e = L.raw_end(s, run_len)
    if e < len(pris) and pris[e] == 0x00:
        if built[e] != 0x00:
            return False, f'terminator at {e:#X} is gone in the built image ({built[e]:#04x})'
    return True, ''


def lost_markup(pris: bytes, built: bytes, runs, start: int, length: int) -> str:
    """Inline tags (0x1A/0x1B) the pristine record carried that the built one no longer does.

    NOT an error: replacing a tag with translated text is normally correct. It is REPORTED because a tag
    is engine syntax (indent / wait / string end), and dropping one changes what the box does without
    changing a single gate's verdict. Empty string = nothing lost.
    """
    r = run_containing(runs, start)
    if r is None:
        return ''
    s, run_len, _h = r
    was = {b: 0 for b in MARKUP}
    now = {b: 0 for b in MARKUP}
    for b in L.linear(pris, s, run_len):
        if b in MARKUP:
            was[b] += 1
    for b in L.linear(built, s, run_len):
        if b in MARKUP:
            now[b] += 1
    lost = {b: was[b] - now[b] for b in MARKUP if was[b] > now[b]}
    if not lost:
        return ''
    # 0x1B is the string TERMINATOR, 0x1A is an indent/pause: losing a 1B is far more serious than a 1A.
    parts = []
    if lost.get(0x1B):
        parts.append(f'{lost[0x1B]} x 1B (string end)')
    if lost.get(0x1A):
        parts.append(f'{lost[0x1A]} x 1A (indent/pause)')
    return f'dropped from the record at {s:#X}: ' + ', '.join(parts)


def describe(runs, off: int, n: int = 0) -> str:
    r = run_containing(runs, off)
    if r is None:
        return 'no record'
    s, length, h = r
    return (f'body {s:#X}..{L.raw_end(s, length):#X} ({length} linear B) head={h} '
            + ('CUT at wall' if length == wall(s) - s else 'terminated'))
