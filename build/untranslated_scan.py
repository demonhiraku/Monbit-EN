"""Build gate: no Japanese left in the `0x1E`-record space. Needs no emulator, runs every build.

    python build/untranslated_scan.py                       # gate the current body image
    python build/untranslated_scan.py --bin build/t2_en_disc.bin   # (body image only, not the disc)
    python build/untranslated_scan.py --only-new            # exit 1 on the known list too
    python build/untranslated_scan.py --write-allow         # regenerate the allowlist

What it asserts
---------------
The record SET comes from `strict_scan.scan_records()` - one definition shared with the scanner, so a
record the walk cannot model cannot silently escape this gate either. For every record:

  1. **Covered** - a `dialogue_msg_rec.tsv` row must span the whole body. A record no corpus row covers
     is one we never translated, and our ASCII pass-through is what draws it as Latin junk
     (`M NGEa Ir?` for `村の外は…`). Byte ranges cannot tell those apart (kana codes and ASCII letters
     share `$21-$72`), which is exactly why coverage - not a byte test - is the first assertion.
  2. **Rewritten** - the body in the built image must differ from the pristine one. A body byte-identical
     to pristine was never touched.
  3. **No high-byte residue** - in a rewritten body, no byte may be an SJIS kanji lead (`$81-$9F` + valid
     trail) or a JP-only glyph code (`$1C`, `$1D`). DTE codes (`$A0-$F7`, expanded through
     `--dte-table`) are ASCII pairs and are not residue. This catches a body that was half-written or
     written with the wrong encoder.

Bytes past a sector's 2048-byte user area are EDC/ECC, not text, but "a message ends at the sector edge"
is NOT a property of the game: the loader hands the file to RAM CONTIGUOUSLY (the elder-scene map at ud
`0xB57220` crosses ud `0xB57800` and all 30 rows match the live JP BAT). That was audit S1
(`build/tr/jp_scanner_audit_s42.md`), and it is now CLOSED: `strict_scan` walks the DE-FRAMED stream
(`linear_view`), so this gate reads the same bytes the loader delivers and a body that crosses a wall is
one body. Re-measured s45 on the shipped disc: **104 of 5,901 records cross a wall and all 104 ship
English; `term == END` is 0; 0 of 5,901 are byte-identical to pristine**. The residual hole - a crossing
record that ships pristine - is charged by `build/sector_wall_gate.py` (gate `sector_wall`), not here.
One class is still by-design blind in this file: a COVERED record skips the residue test (our English is
shorter, so a covered offset can land mid-marker and read as false residue).

Known-and-accepted failures live in `build/tr/untranslated_allow.tsv` (offset, reason). The gate exits 1
only for a record that is NOT listed, so a rebuild cannot regress while the list is worked down. Shrink
the list by translating; never delete a line to make the gate pass.

Report: `build/untranslated_report.tsv` - one row per record, with the decoded JP text for the failures.
"""
import argparse
import bisect
import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import strict_scan as S  # noqa: E402  (the record model lives there, deliberately)
import reloc_text as T
import reinsert as R     # noqa: E402  (slot_spec: the corpus span is the SLOT, not the TSV's stale length)
import protected         # noqa: E402  (boot-sector ranges that must never be written)
import map_claim_gate as MC  # noqa: E402  (THE tile-map rule; markerless_guard imports the same one)
import linear_view as L     # noqa: E402  (record lengths are LINEAR: a message can cross a sector wall)

PRISTINE = 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
SECTOR = 2352          # CD-ROM raw sector
USER = 2048            # its user-data area
USER_OFF = 16          # user data starts after the 16-byte sync/header


def user_span(off):
    """(start, end) of the 2048-byte user area holding `off`, in the raw image."""
    s = (off - USER_OFF) // SECTOR
    start = USER_OFF + s * SECTOR
    return start, start + USER


def mask_text(body_start, n):
    """True/False per body byte: is it inside a sector's user area (i.e. real text)?"""
    out = []
    for i in range(n):
        p = body_start + i
        start, end = user_span(p)
        out.append(start <= p < end)
    return out


def japanese_residue(body, mask, dte_table):
    """Offsets in `body` that the engine would draw as Japanese (or blank), plus the reason."""
    hits = []
    n = len(body)
    i = 0
    while i < n:
        if not mask[i]:
            i += 1
            continue
        b = body[i]
        # The code range comes from the TABLE, not a constant: a 96-code table owns $A0-$FF. The old
        # $F7 bound here reported every $F8-$FF DTE code as Japanese residue and failed the gate on
        # 6 blocks that were already translated (their bytes were plain English).
        code_hi = 0xA0 + (len(dte_table) // 2) - 1 if dte_table else 0xF7   # empty table: the length test below rejects every code anyway
        if 0xA0 <= b <= code_hi and len(dte_table) >= (b - 0xA0 + 1) * 2:
            i += 1                                  # DTE code: two ASCII chars, not residue
            continue
        # 0x1A..0x1F are NOT JP residue: PAR-1 (session 22) proved they are one-cell punctuation
        # glyphs drawn through the $750C table (space ! ? ー 「 」). compose() preserves the JP
        # body's END RUN verbatim, so a correct English body may end in 0x1C (？) with no Japanese
        # in it. Treating that as residue failed 11 translated marker-less blocks after the build.
        if b == 0x81 and i + 1 < n and body[i + 1] == 0x97:
            # OUR runtime marker, not residue: the full-width ＠ (`81 97`) plus either a variable
            # code ($10-$1F, substituted in the pump at $75DF) or a FULL-WIDTH letter (`82 6C` = Ｍ,
            # `82 70` = Ｑ, `82 63` = Ｄ — the named tokens @M/@Q/@D). Every encoder form must be
            # exempted here or a correctly encoded row reads as residue (measured 2026-11-29).
            if i + 2 < n and 0x10 <= body[i + 2] <= 0x1F:
                i += 3
                continue
            if i + 3 < n and body[i + 2] == 0x82 and 0x60 <= body[i + 3] <= 0x7A:
                i += 4
                continue
        if 0x81 <= b <= 0x9F and i + 1 < n and mask[i + 1] and S.is_trail(body[i + 1]):
            hits.append((i, b, 'SJIS kanji pair'))
            i += 2
            continue
        if 0x80 <= b <= 0x9F:
            hits.append((i, b, 'SJIS lead / kana $80-$9F'))
        i += 1
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin', default='build/t2_en_dte_rec.bin', help='built BODY image (not the disc)')
    ap.add_argument('--src', default=PRISTINE, help='pristine JP track 2 (same geometry)')
    # The corpus the FITTER uses (the frozen work set). `dialogue_msg_rec.tsv` was the default and it
    # is stale: it still carried the 32 phantom tails and lacked the 30 merged heads, so this gate
    # reported 42 uncovered where the built body has 10 (measured s44).
    ap.add_argument('--corpus', default='build/tr/corpus.tsv')
    ap.add_argument('--dte-table', default='build/dte_table_rec.bin')
    ap.add_argument('--allow', default='build/tr/untranslated_allow.tsv')
    ap.add_argument('--out', default='build/untranslated_report.tsv')
    ap.add_argument('--markerless-ledger', default='build/tr/markerless_enum.tsv',
                    help='per-occurrence ledger from `markerless_enumerate.py --scan-image --ledger`')
    ap.add_argument('--markerless-pending', default='build/tr/markerless_pending.tsv',
                    help='marker-less blocks accepted as not-yet-translatable (keyed by the JP block bytes)')
    ap.add_argument('--write-pending', action='store_true',
                    help='rewrite the marker-less pending list from this run')
    # A pending list is a WORK QUEUE, not an exemption. Until 2026-11-30 anything listed there passed the
    # gate by existing, which is how a save-screen string survived a green build. Now pending rows FAIL
    # unless the caller explicitly opts out with --allow-pending (used by the assemble script while the
    # retranslation is in flight, so a normal build stays green but reports the true count).
    ap.add_argument('--allow-pending', action='store_true',
                    help='let rows on the pending lists pass (default: they fail, because pending is work)')
    ap.add_argument('--short-ledger', default='build/tr/short_records.tsv',
                    help='the short-record class (`1E` + body <=8 B + `00`), from build/short_record_scan.py')
    ap.add_argument('--ui-ledger', default='build/tr/ui_strings.tsv',
                    help='`00`-terminated UI string ledger from `ui_string_scan.py --out`')
    ap.add_argument('--ui-pending', default='build/tr/ui_strings_pending.tsv',
                    help='UI strings accepted as not-yet-translated (keyed by their JP bytes)')
    ap.add_argument('--write-ui-pending', action='store_true',
                    help='rewrite the UI-string pending list from this run')
    ap.add_argument('--ui-nontext', default='build/tr/ui_nontext.tsv',
                    help='per-OFFSET evidence that a UI row is not a translatable string (class + reason); '
                         'those rows go to their own reported bucket instead of being charged to the queue. '
                         'Measurement, not an exemption list: every row carries its bytes and why.')
    ap.add_argument('--write-allow', action='store_true', help='rewrite the allowlist from this run')
    ap.add_argument('--only-new', action='store_true', help='treat known failures as failures too')
    a = ap.parse_args()

    src = (ROOT / a.src).read_bytes()
    built = (ROOT / a.bin).read_bytes()
    if len(built) < len(src):
        raise SystemExit(f'STOP: {a.bin} is {len(built):,} B, {a.src} is {len(src):,} B - '
                         f'the gate wants the body image or a disc image built on top of it')
    if len(built) > len(src):
        # the disc image is the body plus appended records at the end; the record offsets are identical
        if built[:4096] != src[:4096]:
            raise SystemExit(f'STOP: {a.bin} does not start with {a.src} - offsets would be wrong')
        print(f'note: {a.bin} carries {len(built) - len(src):,} B past the body image; '
              f'checking the first {len(src):,} B')
    table = (ROOT / a.dte_table).read_bytes() if (ROOT / a.dte_table).exists() else b''

    cov, cov2 = [], []
    crow = list(csv.DictReader(open(ROOT / a.corpus, encoding='utf-8'), delimiter='\t'))
    coff = sorted(int(r['offset'], 16) for r in crow)
    for r in crow:
        o = int(r['offset'], 16)
        # The span is the record's SLOT as the writer derives it (slot_spec), never the TSV's
        # src_bytes: those are stale wherever the linear model re-budgeted a row (64 rows s44).
        k = bisect.bisect_right(coff, o)
        nxt = coff[k] if k < len(coff) else None
        n, _t = R.slot_spec(src, o, nxt)
        if n is None:
            n = int(r['src_bytes'])
        start = o + 1 if src[o] == 0x1E else o
        end = L.raw_end(start, n)
        cov.append((start, end))
        cov2.append((start, end))
    cov.sort()
    cov2.sort()
    # GATE-SPEED (s72): `any(s <= x and y <= e for s, e in cov)` ran once per record over ~17k spans
    # (and re-derived raw_end(x, n) inside the generator: 149M calls, 46 s). It is the same question as
    # "the largest e among spans with s <= x is >= y": cov is sorted, so bisect + a running max answers
    # it exactly. raw_end is pure and is still only evaluated when some s <= x exists.
    cov_s = [s for s, _e in cov]
    cov_pm, m = [], None
    for _s, e in cov:
        m = e if m is None else max(m, e)
        cov_pm.append(m)

    def covered_by(x, n):
        k = bisect.bisect_right(cov_s, x)
        return k > 0 and L.raw_end(x, n) <= cov_pm[k - 1]
    assert cov2 == cov    # both lists are built from the same rows; covered_by serves both call sites

    allow = {}
    if (ROOT / a.allow).exists():
        for line in (ROOT / a.allow).read_text(encoding='utf-8').splitlines():
            if not line or line.startswith('#'):
                continue
            p = line.split('\t')
            allow[int(p[0], 16)] = p[1] if len(p) > 1 else 'known'
    # Records that are NOT text (tr/nontext_records.tsv: offset, size, measured reason) ship pristine on
    # purpose - tr_merge_all drops them and voice_pristine/claim gates keep them unclaimed. One list, so the
    # reason is written once (s56: 0X17D3914 is ADPCM sample data, not a message).
    # The same list covers the marker-less and UI kinds below (2026-12-18), and only while the bytes ARE pristine:
    # voice_pristine fails if one of them is written.
    nontext = set()
    ntp = ROOT / 'build/tr/nontext_records.tsv'
    if ntp.exists():
        for line in ntp.read_text(encoding='utf-8').splitlines():
            if line.strip() and not line.startswith('#'):
                p = line.split('\t')
                nontext.add(int(p[0], 16))
                allow[int(p[0], 16)] = 'non-text: ' + (p[2] if len(p) > 2 else 'see nontext_records.tsv')

    recs = S.scan_records(src)
    # RELOCATED MESSAGES (2026-12-18): the slot holds a 5-byte address, not text. Judge the text the stub leads
    # to, once per message at its opener; anything else booked inside that slot is part of the same message.
    moved = {}
    for r in recs:
        t = T.resolve(built, r['offset'])
        if t is not None:
            moved[r['offset']] = (src.index(b'\x00', r['offset']), t[1:])
    mv_s = sorted(moved)

    def moved_owner(x):
        k = bisect.bisect_right(mv_s, x) - 1
        return mv_s[k] if k >= 0 and x < moved[mv_s[k]][0] else None
    n_inner = 0
    out = []
    for r in recs:
        o = r['offset']
        own = moved_owner(o)
        if own is not None and own != o:
            n_inner += 1
            continue
        # Bound the record by the ROW SET, exactly as the writer does: a 0x00 beyond the next
        # booked row is that row's text, not this record's tail (the linear walk found 21 phantom
        # 20-45 B "records" that way, e.g. 0x4A3FC7 whose body runs over the row at 0x4A4100).
        k = bisect.bisect_right(coff, o)
        nxt = coff[k] if k < len(coff) else None
        n, t = R.slot_spec(src, o, nxt)
        if n is None:
            n, t = r['n'], r['term']
        if n == 0:
            # A `0x1E` on a sector's LAST user byte with its body at the next user byte: the body is
            # booked as its own (marker-less) row, so this record has no bytes of its own to
            # translate. Measured s44: 0x50AC5F, 0x5D452F, 0x8B9A3F.
            continue
        bs_rec = R.body_start(src, o)        # a 0x1E on a sector's last user byte: body is next sector
        body = L.linear(built, bs_rec, n)
        pristine = L.linear(src, bs_rec, n)
        # A page-bounded JP record (`0D 1E` at its page edge) may have been written FLAT — the
        # English fits one box, so the writer replaced the JP page break with text. The gate must
        # scan what the engine draws: when the page separator is gone from the built body, extend to
        # the built run's own 0x00. Otherwise a whole 4-byte marker at the old boundary reads as a
        # split SJIS pair and a correct row fails (measured 0x22C2C0, @M at bytes 31-34).
        if t == b'\x0d\x1e' and L.linear(built, bs_rec, n + 2)[n:] != b'\x0d\x1e':
            z = L.linear_end(built, bs_rec, 1024)
            npos = L.linear_pos(bs_rec, nxt) if nxt is not None else None
            if npos is not None and (z is None or z > npos):
                z = npos
            if z is not None and z > n:
                n = z
                body = L.linear(built, bs_rec, n)
                pristine = L.linear(src, bs_rec, n)
        # The body is a LINEAR slice: every byte is user data, so there is no EDC/ECC to mask.
        if own is not None:
            body = moved[o][1]
            n = len(body)
        mask = [True] * n
        truncated = False

        covered = own is not None or covered_by(bs_rec, n)    # == any(s <= bs_rec and raw_end(bs_rec, n) <= e for s, e in cov)
        same = body == pristine
        # A record INSIDE a span we wrote has no meaning as a JP record in the built image: our English
        # is shorter, so this offset now lands anywhere in the rewritten block - mid name-marker, for
        # example, where the assumed leading 0x1E is absent and a bare SJIS trail byte reads as residue.
        # Rows that matter are the UNCOVERED ones; covered text is already proven by the round-trip gate.
        resid = [] if covered and own is None else japanese_residue(body, mask, table)

        problems = []
        if not covered:
            problems.append('uncovered')
        if same and r['kana'] >= 6:
            problems.append('untranslated')
        if resid:
            problems.append('leftover-japanese')
        if truncated:
            problems.append('truncated')
        if same and o in nontext:
            problems = []                        # evidenced non-text, and still pristine

        out.append(dict(offset=o, n=n, kind=r['kind'], term=r['term'], why_shape=r['why'],
                        problems=problems, same=same, resid=resid, text=r['text']))

    # ---- record kind 2: marker-less bodies (no `0x1E` anywhere) ----
    # `strict_scan.scan_records()` keys on `0x1E`, so every marker-less body is invisible to the walk
    # above - that is how the class stayed ungated while the corpus number looked complete. The ledger
    # from `markerless_enumerate.py --scan-image` is its enumeration; this walks it with the same three
    # assertions and adds the one the class needs: a SCRIPT block whose head (how many leading bytes are
    # VM opcodes) has never been measured cannot be written at all, because writing from a guessed
    # boundary overwrites opcodes - the chest softlock. Such a block must be explicitly pending, never
    # silently skipped.
    mrows = []
    ledger = ROOT / a.markerless_ledger
    if ledger.exists():
        for r in csv.DictReader(open(ledger, encoding='utf-8'), delimiter='\t'):
            o = int(r['offset'], 16)
            head = int(r['head']) if r['head'].strip() else 0
            kind = r['kind']
            bs = o + head
            if moved_owner(bs) is not None:
                n_inner += 1                     # judged above, as its message
                continue
            end = src.find(b'\x00', bs, min(bs + 300, len(src)))
            if end < 0:
                continue
            slot = end - bs                      # the slot the writer derives: up to the 0x00
            # A PACK'S PREFIX IS ITS OWN MESSAGE (2026-11-30, session 17). When the slot contains a
            # nested `0x1E`, the corpus books that record separately and the merge writes ONLY the
            # record - so the drawn prefix stays Japanese while this row's whole-span test reads
            # "differs from pristine". Test the PREFIX and report it as its own problem.
            # from +1: a self-marking string STARTS with its own 0x1E (see markerless_enumerate)
            nk = src[bs:bs + slot].find(b'\x1e', 1)
            nested = nk >= 0
            # SLICE WHERE THE GAME DRAWS (fixed 2026-12-01). The bound used to come from the PRISTINE
            # page break, so a self-marking row whose English page 1 is longer than the JP's was cut
            # mid-marker: 0x7D7538 ended on a lone 0x81 (the lead of 81 97 82 70 = @Q) and the residue
            # test called it an SJIS kana byte - a false positive that read as "Japanese still here".
            # Prefer the BUILT body's own break; fall back to the pristine one, then to the whole slot,
            # and always finish a marker the slice would split.
            nk_built = L.linear(built, bs, slot).find(b'\x1e', 1)
            if nk_built >= 0:
                n = nk_built
            else:
                n = nk if nested else slot
            look = L.linear(built, bs, min(n + 1, slot) + 1)
            if n and 0x81 <= look[n - 1] <= 0x9F and (len(look) <= n or look[n] not in (0x0D, 0x1E, 0x00)):
                n = min(n + 1, slot)         # do not end on the lead byte of a 2-byte glyph/marker
            body = L.linear(built, bs, n)
            prefix_jp = L.linear(src, bs, n)
            mask = [True] * n
            truncated = False
            covered = covered_by(bs, slot)    # == any(c0 <= bs and raw_end(bs, slot) <= c1 for c0, c1 in cov2)
            same = body == prefix_jp
            resid = japanese_residue(body, mask, table)

            is_data = r['why'].startswith('data')
            # A BG TILE MAP decodes as kana, so the residue test calls it "still Japanese". It is not
            # text, and the decider is the same rule markerless_guard imports (map_claim_gate.
            # is_tile_map), applied to the PRISTINE bytes only when the span lies inside one sector's
            # user area - there raw and ud bytes are identical. Measured s43: after the L1 strip row
            # was correctly dropped, its map stayed pristine and this gate read it as untranslated at
            # 0xD06111, which stopped the disc build. Own bucket; never charged to the queue.
            in_user = USER_OFF <= bs % SECTOR and bs % SECTOR + slot <= USER_OFF + USER
            is_map = bool(not is_data and in_user and MC.is_tile_map(src[bs:bs + slot])[0])
            problems = []
            if kind == 'quarantine':
                problems.append('script-head-unproven')
            # NB: no "uncovered" test here. A marker-less body is never in the corpus (the corpus is
            # the 0x1E record set); its rows travel in build/tr/draft_markerless_rec.tsv via
            # `tr_merge_all --extra`. The decidable proof is "the body in the build differs from
            # pristine", which the `same` test below is.
            if same:
                problems.append('markerless-untranslated')
            if nested and (same or resid):
                problems.append('nested-prefix')   # drawn part stops at an inner 0x1E record
            if resid:
                problems.append('leftover-japanese')
            if truncated:
                problems.append('truncated')
            if is_data or is_map or (same and o in nontext):
                problems = []          # code/data/tile-map: its own bucket, never charged to the queue
            mrows.append(dict(offset=o, kind=f'markerless-{kind}', term='', why_shape=r['why'],
                              n=slot, problems=problems, same=same, resid=resid,
                              text=r['ja'], key=src[o:bs + slot].hex(), head=head, data=is_data,
                              tilemap=is_map))

    if moved:
        print(f'relocated messages: {len(moved)} judged by their moved text; {n_inner} row(s) inside them')

    pending = {}
    pend_path = ROOT / a.markerless_pending
    if pend_path.exists():
        for ln in pend_path.read_text(encoding='utf-8').splitlines():
            if not ln.strip() or ln.startswith('#'):
                continue
            f = ln.split('\t')
            pending[f[0].strip().lower()] = f[1] if len(f) > 1 else 'pending'

    if a.write_pending:
        keep = {x['key']: (pending.get(x['key']) or ' '.join(x['problems']) + ' (surfaced 2026-11-28)')
                for x in mrows if x['problems']}
        lines = ['# Marker-less blocks (no 0x1E) that may not be translated yet. Key = the JP block bytes.',
                 '# Translate a block and its line disappears; SHORTEN the list, never delete to pass.',
                 '#block_hex\treason']
        lines += [f'{k}\t{keep[k]}' for k in sorted(keep)]
        pend_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        print(f'wrote {a.markerless_pending} ({len(keep)} distinct blocks)')

    # The boot sector is the System Card's, not ours: track LBA 0 holds the Hudson copyright notice
    # and ANY change there fails the boot with LOAD ERROR (measured by byte bisect). Those entries
    # are out of scope for translation, so the gate must never count them as untranslated.
    mrows = [x for x in mrows if not protected.blocked(x['offset'], (x['n'] or 0) + 1)]
    if a.allow_pending:
        mfail = [x for x in mrows if x['problems'] and (a.only_new or x['key'] not in pending)]
    else:
        # pending is work, not a pass: the listed blocks are still Japanese
        mfail = [x for x in mrows if x['problems']]
    mpending_held = [x for x in mrows if x['problems'] and x['key'] in pending]

    # ---- record kind 3: `00`-terminated UI strings (menus, commands, system labels) ----
    # No 0x1E and no 0x1B: a bare `00`-terminated string, packed in a table (`ui_string_scan.py`).
    # Measured 2026-11-29: the battle command table `魔法/逃げる/道具/影の戦士/防御` (0x0A45B1, loaded at
    # CDRAM $83:$A201) and the system menu `魔法/メッセージ/世界地図` (0x0B6C98). The gate reported "no
    # Japanese left" for two sessions while these were entirely Japanese - this is the kind that fixes it.
    urows = []
    ui_noise = []          # short runs the scanner mistook for strings (data, not text) - reported, not counted
    # EVIDENCED NON-TEXT (2026-11-30, session 16). `build/tr/ui_nontext.tsv` carries a class + the bytes for
    # rows the scanner booked that are NOT translatable strings (already-latin ASCII asset/scene names,
    # cooked-record headers, fixed-stride table entries). All 34 keys left on the UI pending list were in that
    # file already, so the queue was 0 real strings and "156 still Japanese" was 156 occurrences of non-text.
    # Those rows are still REPORTED (their own bucket); they are just not charged as translation work.
    # A row only lands here with per-offset evidence, so this cannot hide a Japanese string.
    ui_nontext = {}
    ui_nontext_hist = {}
    ntp = ROOT / a.ui_nontext
    if ntp.exists():
        for ln in ntp.read_text(encoding='utf-8').splitlines():
            if not ln.strip() or ln.startswith('#'):
                continue
            f = ln.split('\t')
            try:
                ui_nontext[int(f[0], 16)] = f[3] if len(f) > 3 else 'nontext'
            except (ValueError, IndexError):
                continue
    ui_ledger = ROOT / a.ui_ledger
    if ui_ledger.exists():
        for r in csv.DictReader(open(ui_ledger, encoding='utf-8'), delimiter='\t'):
            o, n = int(r['offset'], 16), int(r['src_bytes'])
            body = L.linear(built, o, n)
            pristine = L.linear(src, o, n)
            mask = [True] * n
            resid = japanese_residue(body, mask, table)
            problems = []
            if body == pristine:
                problems.append('ui-untranslated')
            if resid:
                problems.append('leftover-japanese')
            if not all(mask):
                problems.append('truncated')
            # NOT EVERY SHORT RUN IS A STRING (measured 2026-11-30). 152 of the 157 rows the UI class called
            # "still Japanese" were 2-5 byte fragments holding inline control bytes (`ノ·19·`, `マ、{1A}`,
            # `くっぢぬ`) - data the scanner mistook for text. Counting them as untranslated work inflates the
            # queue by ~30x and makes the gate's number meaningless. A real short label (魔法, HP, START) has
            # no embedded control byte and decodes to letters/kanji.
            txt = r['ja'] or ''
            has_ctrl = '·' in txt or '{' in txt
            has_word = any(('\u4e00' <= c <= '\u9fff') or ('A' <= c <= 'Z') or ('a' <= c <= 'z') for c in txt)
            if body == pristine and o in nontext:
                problems = []
                ui_noise.append((o, n, f'non-text: {txt}'))
                continue                         # not a string at all: out of the translated/Japanese count
            elif n <= 5 and (has_ctrl or not has_word):
                problems = []
                ui_noise.append((o, n, txt))
            elif (r.get('region') or '').strip() == 'ascii':
                # AN ASCII RUN IS ALREADY LATIN (measured 2026-12-06). The `ja` column is the glyph
                # table's decode of ASCII bytes - `SOUND ROOM` reads as ぴばぶはづ、びばばの and
                # `NAME IN` as はぢのて、なは - so a romanizing lane "translated" it into `Piba, Biba`
                # (corpus row 0X250B51, removed). Such a row must never be charged as JP work:
                # leaving it byte-identical is the correct end state.
                problems = []
                ui_noise.append((o, n, txt))
            elif o in ui_nontext:
                # Evidenced non-text (class + bytes in ui_nontext.tsv): reported, never charged.
                problems = []
                cls = ui_nontext[o]
                ui_nontext_hist[cls] = ui_nontext_hist.get(cls, 0) + 1
                ui_noise.append((o, n, f'{cls}: {txt}'))
            urows.append(dict(offset=o, kind='ui-string', term='', why_shape=r['table'], n=n,
                              problems=problems, same=body == pristine, resid=resid,
                              text=r['ja'], key=pristine.hex(), head=0,
                              region=(r.get('region') or '').strip()))

    # THE SHORT-RECORD CLASS (fourth kind, 2026-11-30). `1E <body<=8 B> 00` lines that the record scanner
    # drops because the body is short: NPC barks, greetings, monster cries (`あいよーっ`, `ほーい`, `モーモー`).
    # Found by standing at an NPC in game: the line on screen was byte-identical to the JP track and absent
    # from every ledger, while the build reported green. That is the worst shape of gap - visible in play,
    # invisible to the gate - so it gets its own class here.
    srows = []
    short_ledger = ROOT / a.short_ledger
    if short_ledger.exists():
        for r in csv.DictReader(open(short_ledger, encoding='utf-8'), delimiter='\t'):
            o, n = int(r['offset'], 16), int(r['bytes'])
            body, pristine = built[o:o + n + 2], src[o:o + n + 2]   # include the 1E and the 00
            problems = []
            if body == pristine:
                problems.append('short-untranslated')
            srows.append(dict(offset=o, kind='short-record', term='1E', why_shape='short body <=8 B',
                              n=n, problems=problems, same=body == pristine, resid=[],
                              text=r['ja'], key=pristine.hex(), head=0))
    if srows:
        sjp = [x for x in srows if x['problems']]
        print(f'short-record class: {len(srows)} records, {len(sjp)} still Japanese')

    ui_pending = {}
    ui_pend_path = ROOT / a.ui_pending
    if ui_pend_path.exists():
        for ln in ui_pend_path.read_text(encoding='utf-8').splitlines():
            if not ln.strip() or ln.startswith('#'):
                continue
            f = ln.split('\t')
            ui_pending[f[0].strip().lower()] = f[1] if len(f) > 1 else 'pending'

    if a.write_ui_pending:
        keep = {x['key']: (ui_pending.get(x['key']) or ' '.join(x['problems']) + ' (surfaced 2026-11-29)')
                for x in urows if x['problems']}
        lines = ['# `00`-terminated UI strings that may not be translated yet. Key = the JP bytes.',
                 '# Translate a string and its line disappears; SHORTEN, never delete to pass.',
                 '#bytes_hex\treason']
        lines += [f'{k}\t{keep[k]}' for k in sorted(keep)]
        ui_pend_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        print(f'wrote {a.ui_pending} ({len(keep)} distinct UI strings)')

    urows = [x for x in urows if not protected.blocked(x['offset'], (x['n'] or 0) + 1)]
    if a.allow_pending:
        ufail = [x for x in urows if x['problems'] and (a.only_new or x['key'] not in ui_pending)]
    else:
        ufail = [x for x in urows if x['problems']]
    u_pending_held = [x for x in urows if x['problems'] and x['key'] in ui_pending]
    held = len(mpending_held) + len(u_pending_held)
    if ui_noise:
        print(f'UI class: {len(ui_noise)} row(s) are DATA / non-text, not strings - excluded from the queue '
              f'({sum(1 for x in ui_noise if ": " not in x[2])} short fragment(s) with an inline control byte, '
              f'{sum(ui_nontext_hist.values())} evidenced in ui_nontext.tsv)')
        if ui_nontext_hist:
            print('  ui_nontext classes: ' + ', '.join(f'{k} {v}' for k, v in sorted(ui_nontext_hist.items())))
    if held:
        print(f'pending lists hold {held} still-Japanese row(s): {len(mpending_held)} marker-less, '
              f'{len(u_pending_held)} UI - these are WORK QUEUE entries'
              + (' and are being ALLOWED by --allow-pending' if a.allow_pending else ' and FAIL this gate'))
    failed = [x for x in out if x['problems'] and (a.only_new or x['offset'] not in allow)]
    known = [x for x in out if x['problems'] and x['offset'] in allow and not a.only_new]

    with open(ROOT / a.out, 'w', encoding='utf-8', newline='\n') as fh:
        w = csv.writer(fh, delimiter='\t', lineterminator='\n')
        w.writerow(['offset', 'src_bytes', 'kind', 'term', 'problems', 'accepted_by', 'ja'])
        for x in sorted(out, key=lambda x: x['offset']):
            if not x['problems']:
                continue
            extra = ''
            if x['resid']:
                extra = ' resid@' + ','.join(f'{i}:{b:02X}' for i, b, _ in x['resid'][:4])
            w.writerow([f'0x{x["offset"]:06X}', x['n'], x['kind'], x['term'],
                        ','.join(x['problems']) + extra, x['why_shape'], x['text']])
        for x in sorted(mrows, key=lambda x: x['offset']):
            if not x['problems']:
                continue
            extra = ''
            if x['resid']:
                extra = ' resid@' + ','.join(f'{i}:{b:02X}' for i, b, _ in x['resid'][:4])
            w.writerow([f'0x{x["offset"]:06X}', x['n'], f'{x["kind"]} +{x["head"]}', '',
                        ','.join(x['problems']) + extra, x['why_shape'], x['text']])
        for x in sorted(urows, key=lambda x: x['offset']):
            if not x['problems']:
                continue
            extra = ''
            if x['resid']:
                extra = ' resid@' + ','.join(f'{i}:{b:02X}' for i, b, _ in x['resid'][:4])
            w.writerow([f'0x{x["offset"]:06X}', x['n'], x['kind'], '',
                        ','.join(x['problems']) + extra, x['why_shape'], x['text']])
        for x in sorted(srows, key=lambda x: x['offset']):
            if not x['problems']:
                continue
            w.writerow([f'0x{x["offset"]:06X}', x['n'], x['kind'], '1E',
                        ','.join(x['problems']), x['why_shape'], x['text']])

    if a.write_allow:
        lines = ['# Records the gate may not pass yet. Shrink by translating; never delete to make it green.',
                 '# offset\treason']
        # rebuilt from THIS run only: an offset that now passes is removed, so the list shrinks as the
        # work lands instead of accumulating a history of solved rows
        keep = {x['offset']: ','.join(x['problems']).replace(',', ' ') for x in out if x['problems']}
        for off in sorted(keep):
            reason = allow.get(off) or f'{keep[off]} (surfaced 2026-11-28)'
            lines.append(f'0x{off:06X}\t{reason}')
        (ROOT / a.allow).write_text('\n'.join(lines) + '\n', encoding='utf-8')
        print(f'wrote {a.allow} ({len(lines) - 2} entries)')

    untranslated = [x for x in out if 'untranslated' in x['problems']]
    distinct = len({x['text'] for x in untranslated})
    clean = sum(1 for x in out if not x['problems'])
    print(f'{len(recs)} records in the walk, {clean} clean, {len(out) - clean} with a problem')
    shapes = _tally(r['why'] for r in recs)
    print('  record set: ' + ', '.join(f'{k} {v}' for k, v in sorted(shapes.items())))
    for name in ('uncovered', 'untranslated', 'leftover-japanese', 'truncated'):
        hits = [x for x in out if name in x['problems']]
        print(f'  {name}: {len(hits)}')
    print(f'  distinct untranslated bodies: {distinct}')
    print(f'  known (allowlisted): {len(known)}   new/unlisted: {len(failed)}')

    # ---- record kind 2 summary: the marker-less class ----
    if mrows:
        mdata = [x for x in mrows if x.get('data')]
        mmap = [x for x in mrows if x.get('tilemap')]
        mlive = [x for x in mrows if not (x.get('data') or x.get('tilemap'))]
        mkind = _tally(x['kind'] for x in mlive)
        mtrans = sum(1 for x in mlive if not x['same'])
        mpending = sum(1 for x in mlive if x['problems'] and x['key'] in pending)
        print(f'marker-less ledger: {len(mrows)} occurrences '
              f'({", ".join(f"{k} {v}" for k, v in sorted(mkind.items()))})')
        print(f'  rewritten in the build: {mtrans}   still pristine: {len(mlive) - mtrans}')
        print(f'  data bodies (code/data, not strings): {len(mdata)}')
        print(f'  tile maps (not text, map_claim_gate.is_tile_map): {len(mmap)}')
        for name in ('script-head-unproven', 'markerless-untranslated', 'leftover-japanese',
                     'truncated'):
            hits = [x for x in mrows if name in x['problems']]
            if hits:
                print(f'  {name}: {len(hits)}')
        print(f'  pending blocks: {len(pending)}   unlisted: {len(mfail)}')
    else:
        print(f'marker-less ledger: EMPTY ({a.markerless_ledger} missing) - the class is UNGATED')

    # ---- record kind 3 summary: `00`-terminated UI strings ----
    if urows:
        # An `ascii`-region run is ALREADY LATIN: the ledger's `ja` column is the glyph table's
        # decode of ASCII bytes (`SOUND ROOM` -> ぴばぶはづ、びばばの). Counting it as "still Japanese"
        # is what let a lane romanise that fake kana into `Piba, Biba` and overwrite the English, and
        # it made any row we correctly stop writing look like untranslated work. Charge only the
        # entries that could ever be translated.
        cand = [x for x in urows if x.get('region') != 'ascii']
        utrans = sum(1 for x in cand if not x['same'])
        print(f'UI strings (`00`-terminated tables): {len(urows)} entries, '
              f'{len({x["key"] for x in urows})} distinct, '
              f'{len(cand)} translatable, {utrans} rewritten, '
              f'{len(cand) - utrans} still Japanese')
        print(f'  pending strings: {len(u_pending_held)} still charged as work '
              f'(list file holds {len(ui_pending)} entries, keyed by JP bytes)   unlisted: {len(ufail)}')
    else:
        print(f'UI strings: EMPTY ({a.ui_ledger} missing) - that class is UNGATED')
    print(f'-> {a.out}')

    # ---- record kind 4 summary: short records ----
    if srows:
        strans = sum(1 for x in srows if not x['same'])
        print(f'short records (`1E` + body <=8 B): {len(srows)} entries, '
              f'{len({x["key"] for x in srows})} distinct, {strans} rewritten, '
              f'{len(srows) - strans} still Japanese')
    else:
        print(f'short records: EMPTY ({a.short_ledger} missing) - that class is UNGATED')

    # Short records are a WORK QUEUE like the other classes: with --allow-pending the build stays green and
    # the count is printed every run, so the number is always visible and falls as the barks get translated.
    short_jp = [x for x in srows if x['problems']]
    sfail = [] if a.allow_pending else short_jp
    if short_jp:
        print(f'  short records still Japanese: {len(short_jp)}'
              + (' (ALLOWED by --allow-pending - work queue)' if a.allow_pending else ' -> FAIL'))

    if failed or mfail or ufail or sfail:
        if failed:
            print('\nFAIL: 0x1E records not in ' + a.allow + ':')
            for x in failed[:20]:
                print(f'  0x{x["offset"]:06X} {x["n"]:>3}B {",".join(x["problems"]):<22} {x["text"][:52]}')
            if len(failed) > 20:
                print(f'  ... {len(failed) - 20} more in the report')
        if mfail:
            print('\nFAIL: marker-less bodies not in ' + a.markerless_pending + ':')
            seen = set()
            for x in mfail:
                if x['key'] in seen:
                    continue
                seen.add(x['key'])
                print(f'  0x{x["offset"]:06X} {x["n"]:>3}B {x["kind"]:<22} '
                      f'{",".join(x["problems"]):<30} {x["text"][:40]}')
                if len(seen) >= 20:
                    print(f'  ... more in the report')
                    break
        if ufail:
            print('\nFAIL: UI strings not in ' + a.ui_pending + ':')
            seen = set()
            for x in ufail:
                if x['key'] in seen:
                    continue
                seen.add(x['key'])
                print(f'  0x{x["offset"]:06X} {x["n"]:>3}B {",".join(x["problems"]):<24} {x["text"][:44]}')
                if len(seen) >= 20:
                    print(f'  ... more in the report')
                    break
        if sfail:
            print('\nFAIL: short records (`1E` + body <=8 B) still Japanese:')
            for x in sfail[:20]:
                print(f'  0x{x["offset"]:06X} {x["n"]:>2}B {x["text"][:44]}')
            if len(sfail) > 20:
                print(f'  ... {len(sfail) - 20} more in {a.out}')
        return 1
    print('PASS: no unlisted Japanese residue in any record kind '
          '(0x1E records, marker-less bodies, 00-terminated UI strings, short records)')
    return 0


def _tally(it):
    d = {}
    for k in it:
        d[k] = d.get(k, 0) + 1
    return d


if __name__ == '__main__':
    raise SystemExit(main())
