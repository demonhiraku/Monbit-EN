"""The text engine's own syntax, in one place, as executable gates.

Every rule below was established by observation on this disc, not by convention, so each one names the
evidence that put it there. The point of the module is that the gates, the compressor and the fitter all
agree: previously each tool carried its own private idea of what a "record" was, and the discs disagreed
with the engine.

THE GRAMMAR (PCE Monbit text records, established session 18-20)
-----------------------------------------------------------------
    <1E> content* [<1A>|<1B>]* <20>* <00>

  * 0x1E opens a record. 0x00 terminates it. Everything between is content.
  * 0x20 is the pad byte that fills the record's fixed slot. Slot width is a property of the slot, not
    of our text: the JP body's last non-pad byte position is the wall we must not cross.
  * 0x1A and 0x1B are *tags*, not decoration. Measured on the pristine track: 9,742 of the 17,209
    fitted bodies end with a run of 0x1B; ours reproduced 8,452 of them and silently dropped 1,290.
  * Records live in fixed-slot, NUL-terminated tables too (the item-name lists: `Vigor     \0`). Those
    entries must start and end at the same offsets as the Japanese, or the menu indexes into the middle
    of a name. Verified drift 0 across 147 entries in both tables.
  * The engine reaches data through 16-bit pointers: a routine at CDRAM 0x159B is entered by $359B
    built in code at $7CF7 as `LDA #$9B / STA $86 / LDA #$35 / STA $87`, and it programs VDC MAWR
    ($2214/$2215) before calling BIOS $E09F. So a record whose start moved is a pointer that now lands
    mid-string.

The four gates
--------------
  1. ENVELOPE     every write sits inside one record's content, leaving <1E> and <00> untouched.
  2. END PUNCT.   the body's final glyph run (the JP's last punctuation) is still there, or the row is
                  reported as having no room because the English fills its slot.
  3. GLYPH COUNT  0x1A..0x1F total per body — INFORMATIONAL. These are one-cell punctuation aliases
                  ($750C), i.e. text: a translation supplies its own punctuation. `--strict-glyphs`
                  restores the retired count rule for anyone re-measuring it.
  4. TABLE DRIFT  for every NUL-terminated fixed-slot table, entry starts and NUL positions are
                  unchanged.

Usage
    python build/engine_syntax.py --pristine JP.bin --built disc.bin
    python build/engine_syntax.py --pristine JP.bin --built disc.bin --limit 10
    python build/engine_syntax.py --pristine JP.bin --built body.bin \
        --allow build/tr/engine_syntax_allow.tsv --max-short 4500    # the build's veto form
    python build/engine_syntax.py --pristine JP.bin --built body.bin --selftest
Exit code 0 when every gate passes, 1 when any fails. `--selftest` corrupts one claim's
terminator in a temporary copy and asserts the gate notices it (a gate that cannot fail is not
a gate).
"""
import argparse
import pathlib
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import linear_view as L      # noqa: E402  (a slot is a LINEAR length: a message may cross a wall)

REC_START = 0x1E
TERM = 0x00
PAD = 0x20
TAGS = (0x1A, 0x1B)
# 0x1A..0x1F are NOT control codes. Printer $7464-$749F: for `0x1A <= byte < 0x20` it indexes a
# 6-entry pointer table at $750C (`81 40 / 81 49 / 81 48 / 81 5B / 81 75 / 81 76` = cp932
# `　 ! ? ー 「 」`) and draws that glyph (build/cdram_disasm.txt:6348-6379). They are one-cell
# punctuation aliases, i.e. TEXT. 0x1E is excluded here: it doubles as the record opener.
GLYPHS = (0x1A, 0x1B, 0x1C, 0x1D, 0x1F)
SECTOR = 2352      # raw MODE1: 16 B header + 2048 B user data + 288 B EDC/ECC
HEADER = 16
DATA = 2048


def records(buf, lo=0, hi=None):
    """Yield (start, term) for each 0x1E..0x00 record in [lo, hi). Cheap and forgiving: a record that
    runs off the end of the window is dropped rather than guessed at."""
    hi = len(buf) if hi is None else min(hi, len(buf))
    i = buf.find(bytes([REC_START]), lo, hi)
    while i >= 0:
        j = buf.find(bytes([TERM]), i + 1, hi)
        if j < 0:
            return
        if j > i + 1:
            yield i, j
        i = buf.find(bytes([REC_START]), j + 1, hi)


def body_start(buf, off):
    """Where the claim's body starts: after the 0x1E for a marked record, AT `off` otherwise.

    THE WINDOW MODEL (corrected 2026-12-02). The claim set's `src_bytes` is a BODY length measured from
    the body start, exactly as `reinsert.slot_spec` measures it — the terminator sits at
    `body_start + n`, not at `off + n`. Measured on the pristine: of 17,209 claims, 16,794 have their
    first 0x00 exactly at `body_start+n` and the other 415 are page-bounded (`0x1B 0x0D 0x1E`); there
    are no exceptions. The old code compared `pris[start:start+n]`, which for a marked record started at
    the opener and therefore stopped ONE BYTE SHORT of the terminator, silently moving the last body
    byte (usually the end punctuation) out of both windows and producing the 2,049 "no 0x00 within 32
    bytes after the claim in the pristine" envelope failures on bodies that are perfectly well formed.
    """
    return off + (1 if off < len(buf) and buf[off] == REC_START else 0)


def term_kind(buf, off, n):
    """What sits at `body_start + n` (LINEAR): the terminator, the page bound, the sector edge — or 'bad'."""
    bs = body_start(buf, off)
    e = L.raw_end(bs, n)                    # a crossing slot's terminator is 304 B further in raw
    if e >= len(buf):
        return 'truncated'
    if e != L.wall(bs) and buf[e] == TERM:      # at the wall buf[e] is the sector's EDC, which can be 00 by chance
        return '00'
    lin = L.linear(buf, bs, n + 2)
    if len(lin) > n + 1 and lin[n] == 0x0D and lin[n + 1] == REC_START:
        return '0d1e'
    if e == L.wall(bs):
        return 'edge'
    return 'bad'


def tail_run(buf, bs, n):
    """The glyph run that ends a body, and the index of the last non-pad byte before it."""
    span = L.linear(buf, bs, n)
    k = len(span) - 1
    while k >= 0 and span[k] == PAD:
        k -= 1
    end = k + 1
    while k >= 0 and span[k] in GLYPHS:
        k -= 1
    return span[k + 1:end], k


def gate_envelope(pris, built, claims):
    """Every claim's body sits in ONE slot, and the slot's ending is unchanged.

    The claim set mixes whole records (the opener is at the claim offset), fragments (a run of content
    inside a longer record) and markerless text. Classify first, then police each class by the rules of
    the window model above:

      whole record : the 0x1E opener survives and what sits at `body_start+n` is the same kind of
                     ending in both images (0x00 / 0x0D 0x1E page bound / sector edge)
      fragment     : must not gain or lose a marker byte (that would re-cut the enclosing record)
      markerless   : same marker rule; there is no envelope to protect
    """
    fails, classes = [], {'whole': 0, 'fragment': 0, 'markerless': 0}
    for start, n in sorted(claims):
        if n < 1:
            fails.append((start, n, 'empty claim'))
            continue
        mk = 1 if pris[start:start + 1] == bytes([REC_START]) else 0
        bs = start + mk
        if mk:
            classes['whole'] += 1
            if built[start:start + 1] != bytes([REC_START]):
                fails.append((start, n, 'built image lost the 0x1E opener'))
                continue
            tp, tb = term_kind(pris, start, n), term_kind(built, start, n)
            if tp != tb:
                fails.append((start, n, f'the slot ending moved: pristine {tp}, built {tb}'))
            continue
        # not a whole record: is it inside one at all?
        if REC_START in pris[max(0, start - 64):start]:
            classes['fragment'] += 1
        else:
            classes['markerless'] += 1
        if built[bs:bs + 1] == bytes([REC_START]) or L.linear(built, bs, n)[-1:] == bytes([TERM]):
            fails.append((start, n, 'a marker byte was written at the edge of a non-record claim'))
    return fails, classes


def gate_end_punctuation(pris, built, claims):
    """The body's FINAL GLYPH RUN is the message's last punctuation and must survive.

    This is the rule the writer implements (build/reinsert.py `compose`) and the one the end-marker
    class was always about: `text <glyphs> <20 pad> 00`. Two outcomes, and they are not the same:
      * room existed and the run was lost  -> a writer defect, must be zero
      * the English fills the slot          -> the fitter left no room; reported, per row
    """
    lost, short = [], []
    for start, n in sorted(claims):
        bs = body_start(pris, start)
        jp, _ = tail_run(pris, bs, n)
        if not jp:
            continue          # the JP ended on text: an English glyph here is the translator's punctuation
        ours, last = tail_run(built, bs, n)
        if jp == ours:
            continue
        room = (n - 1) - last        # pad bytes available after the text
        (short if room < len(jp) else lost).append((start, n, jp.hex(), ours.hex(), room))
    return lost, short


def gate_glyph_count(pris, built, claims):
    """INFORMATIONAL: rows whose total count of 0x1A..0x1F inside the body changed.

    Not a rule the engine has. A glyph code is a one-cell punctuation alias ($750C: `　 ! ? ー 「 」`),
    so the English supplies its own punctuation and its own `[1B]` where the JP had `!`; a body whose
    glyph count differs is a translation choice, not a broken record. `--strict-glyphs` turns this back
    into a failure, so the old 12,139-row number stays measurable.
    """
    bad = []
    for start, n in sorted(claims):
        bs = body_start(pris, start)
        p, b = L.linear(pris, bs, n), L.linear(built, bs, n)
        pc = sum(1 for x in p if x in GLYPHS)
        bc = sum(1 for x in b if x in GLYPHS)
        if pc != bc:
            bad.append((start, n, pc, bc))
    return bad


def tables(buf, lo=0, hi=None, min_run=8):
    """Find fixed-slot NUL-terminated tables: >=min_run consequtive short printable entries.

    Returns [(first_entry_start, [entry_starts], [nul_positions])].
    """
    hi = len(buf) if hi is None else min(hi, len(buf))
    out = []
    run = []
    i = lo
    while i < hi:
        j = buf.find(bytes([TERM]), i, hi)
        if j < 0 or j - i > 24:
            if len(run) >= min_run:
                out.append((run[0][0], [e[0] for e in run], [e[1] for e in run]))
            run = []
            i += 1
            continue
        seg = buf[i:j]
        printable = seg and all(0x20 <= c < 0x7F or 0xA0 <= c < 0xE0 for c in seg)
        if printable:
            run.append((i, j))
        else:
            if len(run) >= min_run:
                out.append((run[0][0], [e[0] for e in run], [e[1] for e in run]))
            run = []
        i = j + 1
    if len(run) >= min_run:
        out.append((run[0][0], [e[0] for e in run], [e[1] for e in run]))
    return out


def gate_table_drift(pris, built, lo=0, hi=None):
    """For each pristine table, the built image must have entries at identical offsets."""
    fails, checked = [], 0
    for _first, starts, nuls in tables(pris, lo, hi):
        for s, n in zip(starts, nuls):
            checked += 1
            if built[s:s + 1] == bytes([TERM]) or built[n:n + 1] != bytes([TERM]):
                fails.append((s, n))
    return fails, checked


def pointer_values(buf, lo=0, hi=None):
    """16-bit values that look like engine pointers (bank window 0x4000-0x7FFF or page 0x2000-0x3FFF)."""
    hi = len(buf) if hi is None else min(hi, len(buf))
    seen = []
    for i in range(lo, hi - 1, 2):
        v = buf[i] | (buf[i + 1] << 8)
        if 0x2000 <= v <= 0x7FFF:
            seen.append((i, v))
    return seen


def load_claims(path, lo=0, hi=None):
    """(offset, src_bytes) from the fitted-record table; the same measurement the writer uses."""
    out = []
    tsv = pathlib.Path(path)
    for line in tsv.read_text(encoding='utf-8').splitlines():
        f = line.split('\t')
        if not f or f[0].lower().startswith('offset') or f[0].startswith('#'):
            continue
        try:
            off, n = int(f[0], 0), int(f[1])
        except (ValueError, IndexError):
            continue
        if lo <= off and (hi is None or off < hi):
            out.append((off, n))
    return out


ALLOW_CLASSES = ('envelope', 'end_punct', 'drift', 'glyph')


def load_allow(path):
    """{(offset, class): reason} from a TSV of proven-unfixable residue (offset, class, reason, expiry).

    The ledger is an explicit, reviewed exemption: a row only passes if its offset AND class are
    listed. `--max-short` is the other bound: it stops the informational no-room class from growing
    silently. Expiry is documentary (`card`), not parsed.
    """
    allow = {}
    p = pathlib.Path(path)
    if not p.exists():
        return allow
    for ln in p.read_text(encoding='utf-8').splitlines():
        if not ln.strip() or ln.lstrip().startswith('#'):
            continue
        f = ln.split('\t')
        if len(f) < 2:
            continue
        try:
            off = int(f[0], 0)
        except ValueError:
            continue
        cls = f[1].strip()
        if cls in ALLOW_CLASSES:
            allow[(off, cls)] = f[2].strip() if len(f) > 2 else 'allowlisted'
    return allow


def selftest(pris_path, built_path, claims_path):
    """Negative test: break one claim's terminator in a temp copy and require a FAIL verdict."""
    pris = pathlib.Path(pris_path).read_bytes()
    built = bytearray(pathlib.Path(built_path).read_bytes())
    claims = load_claims(claims_path, 0, len(pris))
    pick = None
    for off, n in sorted(claims):
        # a WHOLE record: gate_envelope compares term_kind() only for claims with the 0x1E opener
        if (n >= 2 and pris[off] == REC_START and term_kind(pris, off, n) == '00'
                and off + n < len(built)):
            pick = (off, n)
            break
    if not pick:
        print('FAIL: no 0x00-terminated claim to corrupt')
        return 1
    off, n = pick
    bs = body_start(pris, off)                 # the terminator lives at body_start + n
    built[bs + n] = 0x41                       # 'A' where the terminator must be
    tmp = pathlib.Path(tempfile.gettempdir()) / '_engine_syntax_selftest.bin'
    tmp.write_bytes(bytes(built))
    try:
        r = subprocess.run([sys.executable, str(pathlib.Path(__file__).resolve()),
                            '--pristine', str(pris_path), '--built', str(tmp),
                            '--claims', str(claims_path), '--lo', hex(off),
                            '--hi', hex(min(len(pris), off + n + 0x200))],
                           capture_output=True, text=True, timeout=300)
    finally:
        tmp.unlink(missing_ok=True)
    ok = r.returncode != 0
    print(('PASS: the gate fails a deliberately broken row '
           f'(0x{off:06X} terminator -> 0x41, exit {r.returncode})') if ok else
          'FAIL: the gate did NOT notice a broken terminator (a gate that cannot fail)')
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description='Engine-syntax gates for the Monbit text records')
    ap.add_argument('--pristine', required=True)
    ap.add_argument('--built', required=True)
    ap.add_argument('--lo', default='0')
    ap.add_argument('--hi', default=None)
    ap.add_argument('--claims', default='build/tr/dte_out_rec.tsv')
    ap.add_argument('--limit', type=int, default=6)
    ap.add_argument('--strict-glyphs', action='store_true',
                    help='fail on any change in the whole-body 0x1A..0x1F count (the retired rule)')
    ap.add_argument('--allow', default='build/tr/engine_syntax_allow.tsv',
                    help='TSV of reviewed exemptions: offset, class, reason, expiry (class in '
                         + '|'.join(ALLOW_CLASSES) + ')')
    ap.add_argument('--max-short', type=int, default=None,
                    help='fail if more than N END PUNCT no-room rows appear (the FIT-TAIL bound)')
    ap.add_argument('--selftest', action='store_true',
                    help='negative test: corrupt one claim terminator and require a FAIL verdict')
    a = ap.parse_args()
    if a.selftest:
        return selftest(a.pristine, a.built, a.claims)
    lo = int(a.lo, 0)
    hi = int(a.hi, 0) if a.hi else None
    pris = pathlib.Path(a.pristine).read_bytes()
    built = pathlib.Path(a.built).read_bytes()
    if hi is None:
        hi = min(len(pris), len(built))
    else:
        hi = min(hi, len(pris), len(built))

    # The claim set is the fitted-record table, not a byte scan: (offset, src_bytes) where offset is the
    # claim start (the 0x1E opener for a whole record) and src_bytes is the BODY length from body_start
    # to the terminator — the same measurement `reinsert.slot_spec` makes and the writer uses.
    claims = load_claims(a.claims, lo, hi)
    print(f'pristine {a.pristine}  built {a.built}')
    print(f'window {lo:#x}..{hi:#x}  written records in the claim set: {len(claims):,}\n')

    allow = load_allow(a.allow)
    allowed = {'n': 0}

    def filt(rows, cls):
        if not allow:
            return rows
        keep = []
        for r in rows:
            if (r[0], cls) in allow:
                allowed['n'] += 1
            else:
                keep.append(r)
        return keep

    fails, classes = gate_envelope(pris, built, claims)
    fails = filt(fails, 'envelope')
    print(f"1. ENVELOPE     {len(fails)} violation(s)   [claims: {classes['whole']:,} whole records, "
          f"{classes['fragment']:,} fragments, {classes['markerless']:,} markerless]")
    for s, n, why in fails[:a.limit]:
        print(f'     {s:#08x}+{n} - {why}')

    lost, short = gate_end_punctuation(pris, built, claims)
    lost = filt(lost, 'end_punct')
    print(f'2. END PUNCT.   {len(lost)} row(s) lost the body\'s final glyph run with room to keep it '
          f'(a writer defect); {len(short)} more had no room (the English fills the slot)')
    for s, n, jp, our, room in (lost + short)[:a.limit]:
        print(f'     {s:#08x}+{n} jp={jp or "-"} ours={our or "-"} room={room}')
    short_over = a.max_short is not None and len(short) > a.max_short
    if a.max_short is not None:
        print(f'2b. END PUNCT BOUND  {len(short)} no-room row(s) vs allowance {a.max_short}'
              + ('  OVER - the FIT-TAIL class grew, do not ship' if short_over else ''))

    tags = gate_glyph_count(pris, built, claims)
    if a.strict_glyphs:
        tags = filt(tags, 'glyph')
    print(f'3. GLYPH COUNT  {len(tags)} row(s) differ in 0x1A..0x1F '
          f'({"FAILING: --strict-glyphs" if a.strict_glyphs else "informational: 1-cell punctuation aliases, $750C"})')
    for s, n, pc, bc in tags[:a.limit]:
        print(f'     {s:#08x}+{n} pristine={pc} built={bc}')

    drift, checked = gate_table_drift(pris, built, lo, hi)
    drift = filt(drift, 'drift')
    print(f'4. TABLE DRIFT  {len(drift)} of {checked} table entries moved or lost their NUL')
    for s, n in drift[:a.limit]:
        print(f'     entry at {s:#08x} nul {n:#08x}')

    ptrs = pointer_values(built, lo, hi)
    print(f'5. POINTERS     {len(ptrs):,} engine-pointer-shaped words in the window '
          f'(informational: a moved record start retargets these)')
    if allowed['n']:
        print(f'   allowed by {a.allow}: {allowed["n"]} row(s)')

    bad = bool(fails or lost or drift or (tags and a.strict_glyphs) or short_over)
    print('\n' + ('FAIL - do not ship' if bad else 'PASS - the engine grammar holds'))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
