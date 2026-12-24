"""Enumerate MARKER-LESS text (no `0x1E`): from a live `.ggs`, or the whole class off the pristine track (`--scan-image`).

Why this exists
---------------
The corpus model is `1E <body> 00`. A large class of strings is drawn by the pump from a bare
pointer instead: `... 1B 00`, no box marker. Those are invisible to every corpus metric, and because
the shipped font is ASCII each one renders as broken Latin. Measured instance: the intro narration
(`0x250460`, three strings) and the battle/magic messages in the assembled scene bank, e.g.

    宝箱には モンビットの印が / 入っていた            -> disc 0x231b06
    ＠Ｍは モンビットの印を / 手に入れた              -> disc 0x12ea5c

Why the disc cannot be scanned for them
---------------------------------------
1. No `0x1E`, so no record model matches.
2. Byte shape alone over-generates catastrophically: this encoding gives kana to ~85% of byte
   values, so `markerless_scan.py` reports 28,244 candidates / 20,613 "messages" against 5,162 real
   records. Unusable as a work list.
3. The scene bank is an ASSEMBLED resource: the two strings above decode out of CDRAM bank `$85` at
   `+0x10E2` / `+0x10FB`, but their source bytes sit at disc `0x231b06` and `0x12ea5c` — 1.1 MB
   apart. Linear interpolation from the bank offset lands in bytecode, so "scan near the scene"
   cannot work.

The filter that does work: require the run to END in `1B 00`, to decode kana-dense, AND to exist
verbatim in the pristine image (that last test kills the code-as-kana false positives). Run it on a
state taken while the scene is loaded.

Usage
  python build/markerless_enumerate.py build/shots/s1.ggs --out build/tr/markerless_scene.tsv
  python build/markerless_enumerate.py build/shots/s1.ggs --show        # print, no file
  python build/markerless_enumerate.py --scan-image --out build/tr/markerless_full.tsv

`--scan-image` enumerates the whole class straight off the pristine track, no emulator needed. The
`1B 00` terminator is the sharp filter: it collapses the old byte-shape scan's 28,244 candidates /
20,613 "messages" down to **805 distinct bodies / 9,826 occurrences** (measured 2026-11-28), which is
finally a work list. It reports per-body status JP / EN by checking every copy against the built image.

Columns: offset, src_bytes, in_build, ja
  in_build = "JP"  -> the built image still carries the Japanese at that offset (untranslated)
             "EN"  -> the built image differs from the pristine track there (already translated)
For `--scan-image` the columns are: ja, copies, src_bytes, status, first_offset
"""
import argparse
import bisect
import csv
import hashlib
import os
import pathlib
import pickle
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import ggs_state          # noqa: E402
import rec_work as W      # noqa: E402
import region_classify as RC   # noqa: E402  named regions (the shipped dev-tool fragment)
import map_claim_gate as MC    # noqa: E402  THE tile-map rule (also imported by the guard and the gate)

PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
BUILT = ROOT / 'build/t2_en_dte_rec.bin'
TEXT_END = 0xE10000            # past this the image is audio, not text
SECTOR, HEADER, DATA = 2352, 16, 2048
MAX_BODY = 1024                # a message cannot exceed one user area; >1 KB is a data run
# A body with NO trailing `1B` still has to LOOK like a message: a line break, an inline tag, or the
# name marker `81 97`. Without this test every `00`-terminated kana run in graphics and item tables
# becomes a "string" (measured: 15,963 such runs, 4,871 distinct, against 338 real bodies).
MESSAGE_TOKENS = (0x0D, 0x1A, 0x1B)
NAME_MARKER = b'\x81\x97'
# A packed block separates its messages with a short prologue of `0D`/`1A` bytes (`markerless_runs.py`
# documents the same rule from the writer's side). The prologue is NOT part of any slot: book the body
# from the first real text byte, or two rows end up on the same bytes (measured: PASS 1 booking
# `0x2A208B` one byte before PASS 2's `0x2A208C`, both writable).
PROLOGUE = (0x0D, 0x1A)


def user_spans(n):
    """(start, end) of every sector's 2,048-byte user area."""
    out = []
    for s in range(n // SECTOR + 1):
        a = HEADER + s * SECTOR
        if a >= n:
            break
        out.append((a, min(a + DATA, n)))
    return out


def kana(chars):
    return sum(1 for ch in chars if '\u3040' <= ch <= '\u30ff' or '\u4e00' <= ch <= '\u9fff'
               or ch in '·{}＠Ｍ')


def in_user_area(off, n):
    """A string must not cross a sector's 2,048-byte user area (EDC/ECC follows it)."""
    so = off % SECTOR
    return so >= HEADER and so + n <= HEADER + DATA


# The pump's own dispatch table (renderer_notes.md §2) decides what is text: 0x01-0x0C and 0x0E-0x0F
# are "dropped, no glyph", 0x80 is neither a kanji lead nor kana, and 0xE7-0xFF is past the katakana
# range. A body holding one of those cannot be a plain string: it begins with VM script opcodes
# (markerless_notes.md §ELEVENTH SESSION).
INVALID = frozenset([*range(0x01, 0x0D), 0x0E, 0x0F, 0x80, *range(0xE7, 0x100)])


def text_run(b, min_kana=4):
    """True when `b` is entirely text tokens and reads as kana - i.e. a message, not a script."""
    i, n = 0, len(b)
    while i < n:
        x = b[i]
        if 0x81 <= x <= 0x9F:                      # kanji / full-width: lead + valid trail
            if i + 1 >= n or not (0x40 <= b[i + 1] <= 0xFC and b[i + 1] != 0x7F):
                return False
            i += 2
            continue
        if x in INVALID:
            return False
        i += 1
    return kana(W.tolerant_decode(b) or '') >= min_kana


def self_marker(b, limit=200, min_kana=4):
    """(head, why): the text start marks ITSELF, so the head is PROVEN, not inferred.

    A quarantined block is opcodes + string with no proving pointer. But two starts are unambiguous
    from the bytes alone:

      * `0x1E` — a box/page record marker. The string begins right after it (the marker itself is
        part of the record and is never overwritten), so head = p + 1.
      * `81 97` — the name/entity call. It is the first byte of the string, so head = p.

    Both are only accepted when the whole remainder passes `text_run`, which is what makes this proof
    rather than another guess: 136 of 469 quarantined blocks (2026-11-30) resolve this way, 27 via
    `81 97`, leaving 306 with no self-marking start. Measured heads still win - see `load_heads`.
    """
    def clean_text(x):
        # text_run alone is too loose: 0x6B5596's 7-byte tail passes it but decodes with TWO
        # undecodable bytes ('<885C?>んお<E4?>'), i.e. data with a coincidental 0x1E. Requiring a
        # '?'-free decode is what separates the 41 real heads from that one false positive.
        return text_run(x, min_kana) and '?' not in (W.tolerant_decode(x) or '')

    for p in range(1, min(limit, max(0, len(b) - 4))):
        # A marker INSIDE a message is not a start: if the bytes before it are themselves a clean
        # text run, this is a page break / name call mid-string. Measured 2026-11-30: 42 quarantine
        # bodies have long opcode prologues (66-169 B) and no prefix decodes, so the wider window is
        # safe for them and the guard rejects the internal-marker case (0 of 42 rejected).
        if text_run(b[:p], min_kana):
            continue
        if b[p] == 0x1E and clean_text(b[p + 1:]):
            return p + 1, '0x1E record marker (marker kept, body follows)'
        if b[p] == 0x81 and b[p + 1] == 0x97 and clean_text(b[p:]):
            return p, '81 97 name call (first byte of the string)'
    return None, None


def split_head(b, min_kana=4, limit=200):
    """(head, candidates, why): how many leading bytes are VM script, if that is PROVABLE.

    A marker-less body is either a plain string or a script whose TAIL is the string the drawer points
    at (markerless_notes.md §ELEVENTH SESSION: 0x231AE7 = 14 opcode bytes + the string, and the engine
    points 14 bytes in, from the work-RAM pointer table `$2834/$2864`). Measured opcode shape: `E0 hi lo`
    costs three bytes and carries a big-endian address (`e0 b0 d2` = $B0D2, the live chest pointer),
    every other byte costs one.

    The head is NOT derivable from the bytes, and this function does not pretend otherwise. Two things
    stop it: (1) opcode bytes land in the kana ranges, so a head byte decodes as text (0xB0, 0x51); and
    (2) every byte inside the string also starts a "pure text run", so the earliest text-run boundary is
    a LOWER bound, not the answer - the chest's is 13 against a measured 14, and writing from 13 would
    overwrite the last opcode byte (`b0` of `e0 b0 d2`). Guessing there is the chest softlock.

    So: `head = 0` when the body is all text; otherwise None, with the candidate boundaries recorded as
    a hint. A real head comes from `build/tr/markerless_heads.tsv`, which is MEASURED (the drawer's live
    pointer, or the drawn screen), never inferred. `candidates[0]` is the safe lower bound to start a
    measurement from.
    """
    if text_run(b, min_kana):
        return 0, [0], 'plain string (no opcode byte)'
    sm, sm_why = self_marker(b, limit, min_kana)
    if sm is not None:
        return sm, [sm], 'self-marking: ' + (sm_why or '')
    bounds, i = [], 0
    while i < len(b):
        bounds.append(i)
        i += 3 if b[i] == 0xE0 else 1
    cands = [p for p in bounds
             if 0 < p <= limit and 4 <= len(b) - p and text_run(b[p:], min_kana)]
    if not cands:
        return None, [], 'no text run at any opcode boundary (not a message)'
    return None, cands, (f'script head unproven: {len(cands)} text-run boundaries, earliest '
                         f'boundary {cands[0]} is a lower bound only')


def load_heads(path):
    """Measured head lengths, keyed by the JP bytes of the whole block: `hex<TAB>head<TAB>evidence`."""
    heads = {}
    p = ROOT / path
    if not p.exists():
        return heads
    for ln in p.read_text(encoding='utf-8').replace('\r', '').splitlines():
        if not ln.strip() or ln.startswith('#'):
            continue
        f = ln.split('\t')
        if len(f) >= 2:
            heads[f[0].strip().lower()] = int(f[1])
    return heads


def body_ok(b, min_kana=4):
    """Strict test for a body discovered WITHOUT the trailing `1B 00` shape (see `image_bodies`).

    The discriminator is a **strong marker** plus enough kana to be a sentence, because byte shape
    alone cannot separate this class from graphics. Measured on the 1,651 rows the first cut of this
    pass booked: `0x1A 0x1B 0x0D` alone admit tile/graphics runs (`{1B}ぼげイ`, `かくぢぴの\\n`,
    `ゾ·10·{1A}`), while every real row carries the pump's own inline tag or the name marker and reads
    as >= 5 kana (`＠·11·が落ちていた`, `＠·11·を\\n＠·10·の道具袋にしまった`,
    `オーラ\\n影の戦士を{1A}呼び出しますか？`).
    """
    if not (2 <= len(b) <= MAX_BODY):
        return False, f'len {len(b)} outside 2..{MAX_BODY}'
    if b[0] == 0x1E:
        # A body that STARTS with `0x1E` is a page-led run inside a marked/marker-less block, and
        # `markerless_runs.py` already books runs 2..N of those (with its own prologue rule). Booking
        # them here too would put two rows on the same bytes.
        return False, 'starts 0x1E (runs 2..N own it)'
    if NAME_MARKER not in b and 0x1A not in b:
        return False, 'no strong token (marker/1A)'
    if not text_run(b, min_kana):
        return False, 'not one pure text run'
    k = kana(W.tolerant_decode(b) or '')
    if k < 5:
        return False, f'kana {k} < 5'
    return True, 'message'


CACHE_DIR = ROOT / 'build/.cache'


def _marked_spans(pris):
    """[(raw_start, raw_end)] of every MARKED record's linear body (strict_scan is image-only)."""
    import strict_scan as S
    import linear_view as L
    spans = []
    for r in S.scan_records(pris):
        spans.append((r['offset'], L.raw_end(r['offset'] + 1, r['n'])))
    spans.sort()
    return spans


def _drop_inside_marked(bodies, pris):
    """Drop bodies that start INSIDE a marked record's linear body.

    MERGE (s44): the loader streams one string, so the old per-sector walk booked the continuation of
    a marked record as a new "marker-less body" at the next sector's first byte (measured: 32 phantom
    tails, e.g. 0x136A80 inside the record at 0x13694C). Two rows could then claim one byte, and the
    marked head's slot was capped at 3-9 B by the phantom row.
    """
    spans = _marked_spans(pris)
    if not spans:
        return bodies
    starts = [s for s, _e in spans]
    out, dropped = {}, 0
    for b, offs in bodies.items():
        keep = []
        for o in offs:
            j = bisect.bisect_right(starts, o) - 1
            if j >= 0 and starts[j] < o < spans[j][1]:
                dropped += 1
                continue
            keep.append(o)
        if keep:
            out[b] = keep
    if dropped:
        print(f'info  marker-less walk: {dropped} body offset(s) sit inside a marked record and were dropped')
    return out


def _drop_folded_tails(bodies):
    """Drop the wall tails of MARKER-LESS strings now owned from their head (s57d WALL-HEADS).

    Same class as `_drop_inside_marked`, for marker-less strings: the per-sector walk books a string
    that crosses a wall as a body at the next sector's first user byte. tr/wall_heads_s57d.py moved
    each such row to the string's true start; its ledger (tr/s57d_wall_heads.tsv, `tail_off`) names
    the tails, so the gate stops charging bytes that the head row now writes (or, for 0xAE58F0 /
    0xC65230, the 5 table bytes in front of the text that no row may write).
    """
    led = ROOT / 'build/tr/s57d_wall_heads.tsv'
    if not led.exists():
        return bodies
    tails = {int(l.split('\t')[0], 16) for l in led.read_text(encoding='utf-8').split('\n')[1:] if l.strip()}
    out, dropped = {}, 0
    for b, offs in bodies.items():
        keep = [o for o in offs if o not in tails]
        dropped += len(offs) - len(keep)
        if keep:
            out[b] = keep
    if dropped:
        print(f'info  marker-less walk: {dropped} wall tail(s) folded into their head rows (s57d_wall_heads.tsv)')
    return out


_OPC = None


def _opcode_bodies():
    """Pristine body bytes (hex) measured as VM script calls, not text - tr/markerless_opcode_bodies.tsv."""
    global _OPC
    if _OPC is None:
        p = ROOT / 'build' / 'tr' / 'markerless_opcode_bodies.tsv'
        _OPC = {l.split('\t')[0] for l in p.read_text(encoding='utf-8').splitlines()
                if l and not l.startswith('#')} if p.exists() else set()
    return _OPC


def _image_bodies_walk(pris, min_kana=4, rejected=None):
    """Every marker-less body in the pristine image -> {body: [offsets]}.

    A body is the text run BETWEEN TWO `0x00` TERMINATORS inside one sector's user area. **`0x1B` is
    optional and is not the discovery key**: measured 2026-11-29 (session 8, `scanner_notes.md` §7), of
    every `1B` whose preceding 16 bytes read as text, 9,773 are followed by `00` and 2,695 by `0D` (a
    page break), and whole bodies exist with no `1B` at all. Keying discovery on the literal pair
    `1B 00` skipped 338 distinct bodies / 867 copies - the inventory-full message (x147), the Aura
    summon prompt (x75), three-line item descriptions (x28), the 350-byte ending speech - none of which
    appeared in any ledger, so `untranslated_scan.py` could not report them and the gate said
    `0 unlisted`.

    Two passes, so the diff against every earlier ledger is auditable:

      PASS 1 - the ORIGINAL shape, unchanged: a body ending `1B 00`, from the previous `0x00`, 4..200 B,
      kana-dense, not starting `0x1E`. This is what books the `script`/`quarantine` blocks (the
      `E0 hi lo` heads that must be MEASURED) and it must keep booking all 10,349 rows it booked
      before - dropping one is a recall regression, not a precision win. Its acceptance stays loose on
      purpose: byte shape cannot enumerate that class, so a kana-dense run ending `1B 00` is booked and
      a real head is measured later, never inferred.

      PASS 2 - the MISSED shapes, strict: any other run between two `00` terminators inside one user
      area (so it does not end with `1B`, or it ends with `1B`+`0D`/`1A` page breaks). Here the
      discriminator is a message token - a line break, an inline tag, a page/message end, or the name
      marker `81 97` - plus one pure text run under the pump's dispatch table. Without the token test
      every `00`-terminated kana run in graphics and item tables becomes a "string" (measured: 15,963
      uncovered runs / 4,871 distinct against 338 real bodies).

    A body that STARTS with a name marker is modelled here, not quarantined (§6 requirement 1).
    `rejected` (a Counter) collects the PASS 2 reason histogram when a caller wants it.
    """
    bodies = {}

    # ---- PASS 1: the original `1B 00` walk, kept byte-for-byte in behaviour -------------------------
    booked = set()
    booked_spans = []                       # [(start, end)] of PASS 1 bodies, to keep PASS 2 off them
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
        booked.add(start)
        booked_spans.append((start, start + len(b)))

    # ---- PASS 2: the shapes `1B 00` cannot see -----------------------------------------------------
    # PASS 1 books ~10k (start, end) spans. Testing every candidate with
    # `any(s0 <= i < s1 for s0, s1 in booked_spans)` was O(spans x candidates). The spans are
    # disjoint and appended in ascending start order, so one sorted start list + a binary search
    # gives the containing interval in O(log n) with an explicit end check. Overlapping spans are
    # merged into their union, which is exactly the set the original `any` skipped: a candidate was
    # skipped when ANY span contained it. The merge uses strict overlap (<), never <=, so two spans
    # that merely touch still leave the second span's start indexable - touching is not containment.
    _span_starts, _span_ends = [], []
    for _s0, _s1 in sorted(booked_spans):
        if _span_starts and _s0 < _span_ends[-1]:
            _span_ends[-1] = max(_span_ends[-1], _s1)
        else:
            _span_starts.append(_s0)
            _span_ends.append(_s1)
    _bisect_right = bisect.bisect_right

    for a, b_end in user_spans(min(len(pris), TEXT_END)):
        i = a
        while i < b_end:
            if i != a and pris[i - 1] != 0x00:       # a body starts only after a terminator
                i += 1
                continue
            e = pris.find(b'\x00', i, b_end)
            if e < 0:
                break
            body = pris[i:e]
            start = i
            while body and body[0] in PROLOGUE:  # block separator: not part of any slot
                body = body[1:]
                start += 1
            # O(log n) containment instead of the O(len(booked_spans)) scan: the last span that
            # starts at or before `i` is the only one that can contain it (spans are disjoint).
            _j = _bisect_right(_span_starts, i) - 1
            if start in booked or (_j >= 0 and i < _span_ends[_j]):
                # PASS 1 owns these bytes already; booking again would put two rows on one slot
                # (measured: 0x2A208C was booked a second time one byte after PASS 1's 0x2A208B)
                i = e + 1
                continue
            ok, why = body_ok(body, min_kana)
            if ok:
                bodies.setdefault(body, []).append(start)
            elif rejected is not None:
                rejected[why] += 1
            i = e + 1
    return _drop_inside_marked(bodies, pris)


def image_bodies(pris, min_kana=4, rejected=None):
    """`_image_bodies_walk`, memoised on the PRISTINE track's sha256 (build_speed_plan item 3).

    The walk is a pure function of the pristine image: two linear passes over 60 MB. PASS 2's containment
    test is a bisect over PASS 1's booked spans, so the walk takes ~1.4s for the whole image (536.76s
    -> 1.26s on the first 12 MB) instead of minutes, and it is re-run after every classifier edit even
    though nothing about the image changed.
    The SCORING pass in `scan_image` (built image vs pristine) stays live and must stay live - it is what
    the ledger reports - so only the walk is cached.

    A caller that passes `rejected` wants PASS 2's reason histogram and is never served from cache (the
    pickle does not carry it); that caller pays the walk, which is the honest trade for the diagnostic.
    Cache lives in `build/.cache/` (gitignored), keyed by sha + min_kana, written atomically. A corrupt or
    stale entry is a MISS, never an error: the walk simply runs again.
    """
    if rejected is not None:
        return _drop_folded_tails(_image_bodies_walk(pris, min_kana, rejected))
    h = hashlib.sha256(pris).hexdigest()
    p = CACHE_DIR / f'image_bodies-v2-{h[:16]}-k{min_kana}.pkl'
    if p.exists():
        try:
            data = pickle.loads(p.read_bytes())
            if data.get('sha') == h and data.get('min_kana') == min_kana:
                # the fold ledger is NOT part of the pristine image, so it is applied after the cache
                # (s57d: inside the cached walk, a new ledger entry never took effect)
                return _drop_folded_tails(data['bodies'])
        except (OSError, pickle.UnpicklingError, EOFError, AttributeError, KeyError):
            pass
    bodies = _image_bodies_walk(pris, min_kana)
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + '.tmp')
        tmp.write_bytes(pickle.dumps({'sha': h, 'min_kana': min_kana, 'bodies': bodies},
                                     protocol=4))
        os.replace(tmp, p)
    except OSError:
        pass
    return _drop_folded_tails(bodies)


def looks_like_data(b, min_kana=4):
    """True when a head-less body is code/data: no text marker AND no 8+ glyph decode from ANY offset.

    Measured 2026-11-30: 116 of the 130 remaining quarantine bodies are this class. The exception is
    deliberate - a body that yields a clean 8+ glyph run from some offset stays `suspect` so a string
    cannot be hidden by the relabel (0x88504D is the only such case today).
    """
    if b'\x1e' in b or b'\x81\x97' in b:
        return False
    for s in range(0, max(1, len(b) - 7)):
        d = W.tolerant_decode(b[s:]) or ''
        if '?' not in d and kana(d) >= 8:
            return False
    return True


def scan_image(out, ledger=None, min_kana=4, heads=None):
    """Enumerate the whole marker-less class off the pristine track (no emulator needed).

    `--out` is the aggregated WORK LIST (one row per distinct body, still-Japanese bodies first by
    copy count; bodies a corpus row already covers are skipped there). `--ledger` is the per-OCCURRENCE
    list the build gate walks - it keeps every copy, covered or not, because the gate's job is to prove
    each one is either translated or explicitly pending.
    """
    pris = PRISTINE.read_bytes()
    built = BUILT.read_bytes()
    cov = []
    with open(ROOT / 'build/dialogue_msg_rec.tsv', encoding='utf-8') as fh:
        for r in csv.DictReader(fh, delimiter='\t'):
            o = int(r['offset'], 16)
            cov.append((o, o + int(r['src_bytes']) + 1))
    cov.sort()
    starts = [c[0] for c in cov]

    def covered(o):
        i = bisect.bisect_right(starts, o) - 1
        return i >= 0 and cov[i][0] <= o < cov[i][1]

    bodies = image_bodies(pris, min_kana)
    # REGION VETO (2026-12-05). `region_classify.DEVTOOL` is Hudson's PC-98 GREP utility shipped as data
    # (0x08539E-0x092000). Its compiled 16-bit code decodes as kana and manufactures 'bodies' on every
    # scan - measured: 0x08E1F7 is `74 DC` (JZ) + `3D 1A 00` (CMP AX,1Ah), and nothing can ever draw it
    # (0 pointer refs, 0 of 307 measured slabs). Dropping it at the scan, not at the gate, is what stops
    # the class re-booking it every build. Offsets are filtered per copy, so a body that ALSO occurs in
    # real text keeps its live copies.
    _dv_removed = _dv_trimmed = 0
    for _b in list(bodies):
        _keep = [o for o in bodies[_b] if not RC.in_devtool(o, len(_b))]
        if not _keep:
            del bodies[_b]
            _dv_removed += 1
        elif len(_keep) != len(bodies[_b]):
            bodies[_b] = _keep
            _dv_trimmed += 1
    if _dv_removed or _dv_trimmed:
        print(f'  dev-tool fragment excluded: {_dv_removed} body shape(s) dropped, '
              f'{_dv_trimmed} trimmed to their real copies')

    # A BG TILE MAP DECODES AS KANA and manufactures a 'body' — that is the L1 strip (0xD06111, the
    # elder scene's map row 1). Drop it at the SCAN, with the same rule the guard and the map_claim
    # gate already use, so the ledger never books it as a JP text row and no downstream consumer has
    # to remember to subtract it (S5, build/tr/jp_scanner_audit_s42.md). Dropped at the body, not per
    # copy: is_tile_map is a bytes test, so a copy elsewhere with the same bytes is the same map.
    _tm_removed = 0
    for _b in list(bodies):
        if MC.is_tile_map(_b)[0]:
            del bodies[_b]
            _tm_removed += 1
    if _tm_removed:
        print(f'  BG tile map excluded: {_tm_removed} body shape(s) (map_claim_gate.is_tile_map) - not text')

    heads = heads or {}
    rows, occ = [], []
    for b, offs in bodies.items():
        head, cands, why = split_head(b, min_kana)
        # A self-marking boundary PROVES where the string starts. Emit the row at the string start
        # (after a 0x1E marker, at the 81 97) with head 0, so `markerless_expand.py` — which writes at
        # the row offset — cannot clobber the opcode/marker prefix. Measured heads still win.
        selfmark = head not in (None, 0) and why.startswith('self-marking')
        if b.hex() in heads:
            head, why = heads[b.hex()], 'measured head (markerless_heads.tsv)'
            selfmark = False
        kind = 'plain' if (head == 0 or selfmark) else ('script' if head is not None else 'quarantine')
        nstr = None if head is None else len(b) - head
        # A BODY CAN CONTAIN ITS OWN RECORDS (measured 2026-11-30, session 17). Many bodies are a PACK:
        # a drawn message, then `1B 0D 1A 0D`, then the next `0x1E` record, which the corpus books
        # separately. The merge then writes ONLY the record (the pack row never reaches the write set),
        # so the pack's own leading message stays Japanese - while this row read `EN` because the status
        # was measured over the whole span and the record's English changed it. Measured: 144 such
        # bodies, 75 with >=3 kana still byte-identical to JP in the built image, e.g. `0x1366CD`
        # `クグツーバは\n戦いの{1A}かまえをとった{1B}`. The status, the `ja` a gate reads and the row's
        # own text are the PREFIX, i.e. the bytes before the nested `0x1E`.
        # NB: search from head+1. A SELF-MARKING body's string begins AT the 0x1E (head points at
        # it), so find() from head returned head itself, nstr became 0 and every such row read
        # 'JP' forever with an empty ja (measured 2026-12-01: ~60 rows flagged nested-prefix).
        nk = b.find(b'\x1e', head + 1) if head is not None else -1
        nested = nk >= 0
        if nested:
            nstr = nk - head                      # the DRAWN part: prefix only
        ja = W.tolerant_decode(b[head:head + nstr]) or '' if head is not None else (W.tolerant_decode(b) or '')
        if nested:
            # A prefix with no message terminator is NOT a message. Measured 2026-11-30: 14 of the 144
            # nested bodies are 3-11 B frames (`ゾグゾ`, `ゾわゾ`, `ロゾゲ{1A}ゾ<D3?>チンッ`) that decode as
            # kana - the session-13 lesson again ("a kana run selects DATA"). Book them `data` so the
            # queue charges only the real sentences.
            _pre = b[head:head + nstr]
            _txt = W.tolerant_decode(_pre) or ''
            _no_term = not (_pre.endswith(b'\x1b') or _pre.endswith(b'\x0d'))
            _word = any(('\u4e00' <= c <= '\u9fff') or ('A' <= c <= 'Z') or ('a' <= c <= 'z') for c in _txt)
            if _no_term and (not _word or '?' in _txt or len(_pre) <= 3):
                why = 'data (nested record; the prefix before the 0x1E is not a message)'
            elif len(_pre) <= 3:
                # A 1-3 byte run cannot hold a message: measured 2026-11-30, `0xA2A5D0` is ONE glyph +
                # `1B` and `0xC25F90` is one glyph - the translator answers them with a single letter,
                # which the validator refuses (`empty-after-tags`) and which draws as junk. Not text.
                why = 'data (nested record; 1-3 B prefix is a fragment, not a message)'
            elif _pre[0] >= 0xE0:
                # The prefix STARTS WITH A VM OPCODE (`0x283542` = `e0 b0 a4 1a ...`, `0x53929C`), so it
                # is script bytes whose tail decodes as kana - translating it would overwrite a script
                # (rec_assemble step 0c catches exactly this). Not a message prefix.
                why = 'data (nested record; prefix starts with a VM opcode)'

        if b.hex() in _opcode_bodies():
            # s59 GATE-AUDIT-1: the un-nested twin of the rule above, as a MEASURED LIST
            # (tr/markerless_opcode_bodies.tsv), not a byte test: E0 is also the glyph ロ, so `ロードしました`
            # (real text) starts with the same byte. Each listed body is a VM script call whose operands
            # decode as kana. 35 of them had been "translated" into
            # romanized junk (`Ro Genzu[14]`, 19x `Lojelo kud`), destroying the opcode; their pristine
            # siblings sat in the pending queue as "untranslated". Not a message.
            why = 'data (no marker; body is a VM opcode with no message terminator)'

        def base_of(o):
            return o + head if selfmark else o

        if head is not None:
            # status is measured on the STRING part: the opcode head stays Japanese forever, so
            # comparing the whole block would report 'mixed' for every translated script.
            # `offs` are BODY starts, so both the string and the built image's copy of it begin at
            # o + head. Using `base_of(o)` here compared the OPCODE PROLOGUE against the string and
            # booked every measured-head `script` body as 'EN' (measured 2026-11-30: the four q13
            # bodies 0x13592D/0x13668A/0xD840A7/0xD95A81 were still JP but reported EN, so
            # `markerless_expand.py` skipped them - it only expands rows with status JP).
            same = [o for o in offs if built[o + head:o + head + nstr] == b[head:head + nstr]]
            status = 'JP' if len(same) == len(offs) else ('EN' if not same else 'mixed')
        else:
            status = 'quarantine'
            if looks_like_data(b, min_kana):
                why = 'data (no marker; undecodable from every offset)'
        for o in offs:
            base = base_of(o)
            hb = 0 if selfmark else (head or 0)
            # src_bytes = the slot the writer will derive: up to the first 0x00, so a `1B` that
            # terminates the string is included (chest: 15 text bytes + 1B = 16). The search must span
            # MAX_BODY: a 200-byte cap left the longest real body (the 351-byte ending speech) with an
            # EMPTY slot, which is what the writer and the coverage checks read.
            end = pris.find(b'\x00', base + hb, min(base + MAX_BODY + 1, TEXT_END))
            slot = None if end < 0 else end - (base + hb)
            occ.append((base, 0 if selfmark else head, kind, nstr, slot, status, why, cands, ja, len(b)))
        open_offs = [o for o in offs if not covered(base_of(o))]
        if open_offs:
            rows.append((ja, len(offs), nstr, status, base_of(offs[0]), 0 if selfmark else head, kind))

    rows.sort(key=lambda r: -r[1])
    jp = [r for r in rows if r[3] == 'JP']
    print(f'{len(rows)} distinct marker-less bodies, {sum(r[1] for r in rows)} occurrences; '
          f'{len(jp)} bodies still Japanese ({sum(r[1] for r in jp)} copies)')
    kinds = {}
    for r in rows:
        kinds[r[6]] = kinds.get(r[6], 0) + 1
    print('  bodies by kind: ' + ', '.join(f'{k} {v}' for k, v in sorted(kinds.items())))
    if out:
        with open(out, 'w', encoding='utf-8', newline='') as fh:
            w = csv.writer(fh, delimiter='\t', lineterminator='\n')
            w.writerow(['ja', 'copies', 'src_bytes', 'status', 'first_offset', 'head', 'kind'])
            for ja, copies, n, status, first, head, kind in rows:
                w.writerow([ja, copies, '' if n is None else n, status, f'{first:#08x}',
                            '' if head is None else head, kind])
        print(f'-> {out}')
    if ledger:
        # ATOMIC WRITE + FRESHNESS STAMP (2026-12-01). This ledger is read by markerless_expand,
        # coverage_gate, dte_gate and outside_class_apply --measure, and the scan takes ~13 minutes -
        # so a consumer that runs during a rescan could read a half-written file. Write to a sidecar
        # temp and rename onto the real path (atomic on NTFS), then stamp what was read and how many
        # rows came out, so freshness is decidable instead of guessed.
        import hashlib
        import os
        import time
        lp = pathlib.Path(ledger)
        tmp = lp.with_name(lp.name + '.tmp')
        with open(tmp, 'w', encoding='utf-8', newline='') as fh:
            w = csv.writer(fh, delimiter='\t', lineterminator='\n')
            w.writerow(['offset', 'head', 'kind', 'string_bytes', 'slot_bytes', 'status', 'why',
                        'candidates', 'ja', 'body_bytes'])
            for o, head, kind, nstr, slot, status, why, cands, ja, blen in sorted(occ):
                w.writerow([f'{o:#08x}', '' if head is None else head, kind,
                            '' if nstr is None else nstr, '' if slot is None else slot,
                            status, why, ','.join(str(c) for c in cands), ja, blen])
        os.replace(tmp, lp)
        stamp = lp.with_name(lp.stem + '.stamp')
        stamp.write_text(
            f'time={time.strftime("%Y-%m-%dT%H:%M:%S")}\n'
            f'images_sha256={hashlib.sha256(pris).hexdigest()}\n'
            f'rows={len(occ)}\n', encoding='utf-8')
        print(f'-> {ledger} ({len(occ)} occurrences)  [{stamp.name}]')
    if not out:
        for ja, copies, n, status, first, head, kind in rows[:40]:
            print(f'  x{copies:3d} {"" if n is None else n:>3}B {status:10s} {kind:10s} '
                  f'{first:#08x}  {ja.splitlines()[0][:40]!r}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('state', nargs='?')
    ap.add_argument('--out')
    ap.add_argument('--show', action='store_true')
    ap.add_argument('--min-len', type=int, default=6)
    ap.add_argument('--scan-image', action='store_true')
    ap.add_argument('--ledger', help='per-occurrence TSV the build gate walks (with --scan-image)')
    ap.add_argument('--heads', default='build/tr/markerless_heads.tsv',
                    help='measured head lengths, keyed by the JP bytes of the block')
    a = ap.parse_args()
    if a.scan_image:
        return scan_image(a.out, a.ledger, heads=load_heads(a.heads))
    if not a.state:
        ap.error('a .ggs state is required unless --scan-image is given')

    blob = pathlib.Path(a.state).read_bytes()
    f = ggs_state.fields(blob)
    cd, cds = f['cdrom_ram']
    cdram = blob[cd:cd + cds]
    pris = PRISTINE.read_bytes()[:TEXT_END]
    built = BUILT.read_bytes()

    rows = []
    for bank in range(0x80, 0x88):
        base = (bank - 0x80) * 0x2000
        data = cdram[base:base + 0x2000]
        i = 0
        while True:
            e = data.find(b'\x1b\x00', i)
            if e < 0:
                break
            s = data.rfind(b'\x00', 0, e)
            seg = data[s + 1:e] if s >= 0 else data[:e]
            if a.min_len <= len(seg) <= 200:
                txt = W.tolerant_decode(seg) or ''
                if kana(txt) >= 5:
                    tail = seg[-16:] if len(seg) >= 16 else seg
                    d = pris.find(tail)
                    if d >= 0:
                        off = d - (len(seg) - len(tail))
                        if off >= 0 and pris[off:off + len(seg)] == seg and in_user_area(off, len(seg)):
                            state = 'JP' if built[off:off + len(seg)] == seg else 'EN'
                            rows.append((off, len(seg), state, txt, bank, s))
            i = e + 2

    rows.sort()
    seen = set()
    uniq = []
    for r in rows:
        if r[0] in seen:
            continue
        seen.add(r[0])
        uniq.append(r)
    jp = [r for r in uniq if r[2] == 'JP']
    print(f'{len(uniq)} marker-less strings in the loaded banks; {len(jp)} still Japanese')
    if a.show or not a.out:
        for off, n, st, txt, bank, s in uniq:
            print(f'  {off:#08x} {n:3d} {st}  bank {bank:02X}+{s:#06x}  {txt.splitlines()[0][:44]!r}')
    if a.out:
        with open(a.out, 'w', encoding='utf-8') as fh:
            fh.write('offset\tsrc_bytes\tin_build\tja\n')
            for off, n, st, txt, bank, s in uniq:
                fh.write(f'{off:#08x}\t{n}\t{st}\t{txt}\n')
        print(f'-> {a.out}')


if __name__ == '__main__':
    main()
