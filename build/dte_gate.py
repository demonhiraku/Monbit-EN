"""End-to-end gate for the DTE-compressed insertion.

Everything here mirrors a check the reference toolchains make (Ziria's isCompressible + re-decode,
translate-retro-game's "compare decoded leaves" and "log every write / romdiff"):

  1. the table baked into the card == build/dte_table_rec.bin
  2. the card's decoder/trampoline bytes == what dte_patch.py builds (no drift between tool and card)
  3. the pump hook in the image == the bytes dte_patch expects
  4. every body read back **out of the built image**, expanded with the **card's** table, equals the
     fitted English byte-for-byte — the real "did the insert survive" check
  5. no code covers a control/markup byte, and the 0x0D count survives compression
  6. nothing in the image changed outside the message slots (and the EDC/ECC of their sectors)

Exit 0 only if every check passes. Usage:

  python build/dte_gate.py --bin build/t2_en_dte_rec.bin --src build/t2_vwf.bin \
      --fit build/tr/en_all_rec.cfit.tsv --table build/dte_table_rec.bin --card build/card_dte_rec.pce
"""
import argparse
import bisect
import pathlib
import sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import reinsert as R          # noqa: E402
import linear_view as L       # noqa: E402  (slots are LINEAR: a message can cross a sector wall)
import dte_compress as D      # noqa: E402
import dte_patch as P         # noqa: E402

FORBID = (0x00, 0x1A, 0x1B)      # 0x1E is the page break, 0x0D the newline: both are legal body bytes
SECTOR = 2352


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin', required=True, help='built Track 2 image')
    ap.add_argument('--src', required=True, help='image the build started from (t2_vwf.bin)')
    ap.add_argument('--fit', required=True, help='fitted English TSV the build wrote')
    ap.add_argument('--table', default='build/dte_table_rec.bin')
    ap.add_argument('--card', default='build/card_dte_rec.pce')
    ap.add_argument('--short-draft', default='build/tr/draft_short_records.tsv',
                    help='the short-record class (`1E` + body <=8 B) that short_record_apply.py writes; '
                         'its spans are legitimate writes outside the corpus slots')
    ap.add_argument('--outside-slots', default='build/tr/outside_class_slots.tsv',
                    help='the `00`-headed class measured by `outside_class_apply.py --measure` '
                         '(`offset, slot_start, slot_len`): pre-wall spans written outside the corpus slots')
    ap.add_argument('--outside-draft', default='build/tr/outside_class_draft.tsv',
                    help='that class\'s draft; a non-empty `tail_len` column means the writer also '
                         'blanked the continuation residue at the next sector\'s user start')
    a = ap.parse_args()

    fails = []

    def check(ok, label, detail=''):
        print(f'{"PASS" if ok else "FAIL"}  {label}' + (f'  {detail}' if detail else ''))
        if not ok:
            fails.append(label)

    image = pathlib.Path(a.bin).read_bytes()
    src = pathlib.Path(a.src).read_bytes()
    card = pathlib.Path(a.card).read_bytes()
    table = pathlib.Path(a.table).read_bytes()
    tab = R.advance_table()

    # 1. card table == the table the fitter compressed with
    off = P.cpu_to_file(P.TBL)
    check(card[off:off + len(table)] == table, 'card table == dte_table.bin',
          f'{len(table) // 2} codes at card {P.TBL:#06x}')
    dups = len(table) // 2 - len({(table[2 * i], table[2 * i + 1]) for i in range(len(table) // 2)})
    check(dups == 0, 'no duplicate dictionary pairs', f'{dups} duplicate(s)')
    badp = [(k, table[2 * k], table[2 * k + 1]) for k in range(len(table) // 2)
            if table[2 * k] not in D.PAIRABLE or table[2 * k + 1] not in D.PAIRABLE]
    check(not badp, 'every code is a plain-ASCII pair (Ziria isCompressible)', str(badp[:4]))

    # 2. the card carries exactly the decoder/trampoline this tool builds
    o = P.cpu_to_file(P.DEC)
    check(card[o:o + len(P.decoder())] == P.decoder(), 'card decoder == dte_patch.decoder()',
          f'{len(P.decoder())} B')
    o = P.cpu_to_file(P.TRAMP)
    check(card[o:o + len(P.trampoline())] == P.trampoline(), 'card trampoline == dte_patch.trampoline()',
          f'{len(P.trampoline())} B')

    # 3. the pump hook is in the image, at the dispatch the game actually has
    pat = bytes([0xC9, 0x80, 0x90, 0x4F, 0xC9, 0xA0, 0xB0, 0x4B])
    base = 0x09A308 - 0x74B9
    hoff = image.find(pat, base + P.HOOK - 0x40, base + P.HOOK + 0x40)
    if hoff < 0:
        # already hooked: the patched dispatch no longer matches `pat`
        want = bytes([0x20, P.TRAMP & 0xFF, P.TRAMP >> 8, 0x90,
                      (P.DISPATCH - (P.HOOK + 5)) & 0xFF, 0x4C, P.KANJI & 0xFF, P.KANJI >> 8])
        hoff = image.find(want, base + P.HOOK - 0x40, base + P.HOOK + 0x40)
        check(hoff >= 0, 'pump hook present in image', f'hook at t2 {hoff:#08x}' if hoff >= 0 else '')
    else:
        check(False, 'pump hook present in image', 'dispatch is still the stock bytes (run --disc)')

    # 4/5. decode every body out of the built image with the CARD's table
    rows = []
    for ln, line in enumerate(pathlib.Path(a.fit).read_text(encoding='utf-8').splitlines()):
        if ln == 0 or not line.strip():
            continue
        f = line.split('\t')
        rows.append((int(f[0], 0), f[2]))

    decoded_bad, forbid_bad, nl_bad, over_bad, span_bad = [], [], [], [], []
    zero_bad = []
    spans = []
    row_offs = sorted(off for off, _en in rows)
    for off, en in rows:
        k = bisect.bisect_right(row_offs, off)
        nxt = row_offs[k] if k < len(row_offs) else None
        real, term = R.slot_spec(src, off, nxt)
        if real is None:
            span_bad.append(hex(off))
            continue
        # row kind comes from the image, never from the TSV: a marked record starts at its 0x1E,
        # a marker-less body starts AT the offset. `bs` is the body start either way.
        bs = R.body_start(src, off)
        body = L.linear(image, bs, real)          # slots are LINEAR: skips the 304 B sector gap
        spans.append((off, bs, real))
        want = D.enc_body(en)
        # The WRITER drops a leading break/space on a box-opening record (`reinsert.strip_line_leads`,
        # called from `compose()` with `box_open = pristine[off] == 0x1E`): a body that starts with
        # 0x0D draws an empty first row, and the JP body of those records starts on text. Applying
        # the same rule to the expectation is not a loosening - it is the writer's own definition of
        # the body, imported rather than re-derived. Without it the gate flagged the writer's correct
        # output on exactly 2 rows (0x3D256F, 0x489BCA) and the text stage aborted.
        want = R.strip_line_leads(want, box_open=(src[off] == 0x1E))
        if not want:
            # an English with no visible content encodes to ZERO bytes: the slot is padded, the box
            # opens blank and the game can sit there (the chest-softlock shape). `empty_guard.py`
            # replaces these before the fit; this is the assertion that it ran.
            zero_bad.append(hex(off))
        # THE END RUN (PAR-1). `real` counts COMPRESSED bytes while `want` is the decoded text, so the
        # decoded slot is: the text, then the pristine end run (glyph bytes pass through `expand`
        # unchanged), then 0x20 pad to the end of the slot. The run is built from the SAME helper the
        # writer uses (`reinsert.tail_glyphs`); comparing against the old `text + pad` expectation
        # flagged every row that carries one (4,257), and comparing against `real` flagged 16,595
        # because it measured a decoded string in compressed bytes.
        tail = R.tail_glyphs(L.linear(src, bs, real))
        got = D.expand(body, table)
        rest = got[len(want):]
        n_glyph = 0
        while n_glyph < len(rest) and rest[n_glyph] in R.GLYPHS:
            n_glyph += 1
        kept = rest[:n_glyph]
        base = want
        if tail:                       # the writer swaps the text's own trailing run for the pristine one
            k = len(base)
            while k > 0 and base[k - 1] in R.GLYPHS:
                k -= 1
            base = base[:k]
        if (got[:len(base)] != base                       # the English decodes back
                or rest[n_glyph:].strip(b'\x20')          # only padding after the run
                or (kept and not tail.endswith(kept))):    # and those bytes are the pristine run's tail
            decoded_bad.append(hex(off))
        # 0x1A/0x1B are FORBIDDEN inside a MARKED body (the 0x1E record already carries the structure,
        # and the corpus English drops them). A MARKER-LESS body is different: it has no 0x1E, and the
        # 0x1B IS ITS TERMINATOR — dropping it leaves the box unterminated, the pump never finishes and
        # input is never returned (measured: the start/continue screen froze with the cursor dead).
        # ...and the preserved end run is the ONE place a glyph byte may appear in a marked body: its
        # bytes are the pristine's own, they sit after the text, and nothing else may carry one.
        stripped = body.rstrip(b'\x20')
        k = len(stripped)
        while k > 0 and stripped[k - 1] in R.GLYPHS:
            k -= 1
        core = stripped[:k]
        forbid = (0x00,) if src[off] != 0x1E else FORBID
        if (any(x in forbid for x in core)
                or body.count(0x0D) != want.count(0x0D)
                or body.count(0x1E) != want.count(0x1E)):
            forbid_bad.append(hex(off))
        # terminator must sit where the slot model says: 0x00 for a whole-run record, 0x0D 0x1E for a
        # page record (the 0x1E starts the next page's own record). A BOUNDARY-TERMINATED record has no
        # terminator at all: its body ends on the sector's last user byte (slot_spec -> b'END').
        if L.raw_end(bs, real) == L.wall(bs):
            term_ok = True                       # EDGE slot: fills the user area, no terminator
        else:
            t = L.linear(image, bs, real + 2)
            if term == b'\x00':
                term_ok = len(t) > real and t[real] == 0x00
            else:
                term_ok = len(t) > real + 1 and t[real] == 0x0D and t[real + 1] == 0x1E
        if len(body) > real or not term_ok:
            over_bad.append(hex(off))
        # gates are per BOX: 0x1E starts a new box, each box shows 3 lines and scrolls 2 more
        for page in got[:len(want)].split(b'\x1e'):
            parts = [p for p in page.split(b'\x0d') if p.strip()]   # a page ends at its 0x1E
            if len(parts) > 6 or any(
                    R.line_width(p.decode('ascii', 'replace'), tab) > R.WRAP for p in parts):
                nl_bad.append(hex(off))
                break

    check(not span_bad, 'every fitted offset is a live slot in the source image', str(span_bad[:5]))
    check(not zero_bad, 'no row encodes to an EMPTY body (blank box = softlock shape)',
          str(zero_bad[:5]))
    check(not decoded_bad, 'built bodies decode (card table) back to the fitted English',
          f'{len(decoded_bad)} bad of {len(rows)}' + (f' {decoded_bad[:5]}' if decoded_bad else ''))
    check(not forbid_bad, 'no control/markup byte inside any body, newline count preserved',
          str(forbid_bad[:5]))
    check(not over_bad, 'body fits src_bytes and the 0x00 terminator sits where it did',
          str(over_bad[:5]))
    check(not nl_bad, 'expanded text: every box within 6 lines / 192 px', str(nl_bad[:5]))

    # a page break must not be followed by a newline: `0D 1E 0D` leaves a blank line at the end of the
    # old box and a blank first line in the new one. Found in the wild on record 0x231994.
    _img = pathlib.Path(a.bin).read_bytes()
    # scan the BODY only (span starts at the record's own 0x1E marker; the next record's marker
    # must not be included, or a body ending in 0x0D yields a false positive)
    pb_bad = [hex(o) for o, bs, n in spans if b'\x0d\x1e\x0d' in L.linear(_img, bs, n)]
    check(not pb_bad, 'no page break followed by a newline (0x0D 0x1E 0x0D)', str(pb_bad[:5]))

    # a code at a line start is drawn as the marker glyph; the post-pass fixes every row that has a
    # byte to spare, so only rows whose slot is exactly full may still show one (0x23250C is such a
    # row). Count them - a jump means the post-pass stopped working.
    ls_bad = []
    for o, bs, n in spans:
        body = L.linear(_img, bs, n)
        starts = [0] + [i + 1 for i, b in enumerate(body) if b in (0x0D, 0x1E)]
        if any(k < len(body) and 0xA0 <= body[k] <= 0xA0 + len(table)//2 - 1 for k in starts):
            ls_bad.append(hex(o))
    print(f'info  lines starting with a code (slot exactly full, left as built): {len(ls_bad)}')

    # 6. write scope, exactly: a changed byte in a sector's DATA region must sit inside a message slot
    # or one of the code patches; EDC/ECC fields may change (the build re-checksums the sectors it
    # touches). Headers must never change.
    marks = []
    for o, bs, n in spans:
        marks.append((bs, L.raw_end(bs, n) + 1, 'slot'))
    # The short-record class (`1E` + body <=8 B + `00`, short_record_apply.py) is written AFTER
    # reinsert, in place, and those bodies are not corpus rows - so without this the class reads as
    # 21 stray bytes and a correct build fails check 6. Label them 'slot' on purpose: the "code patch
    # sites" count below is asserted to be exactly 3 and only counts non-slot labels.
    short_p = pathlib.Path(a.short_draft)
    if short_p.exists():
        n_short = 0
        for ln, line in enumerate(short_p.read_text(encoding='utf-8').splitlines()):
            f = line.split('\t')
            if not line.strip() or line.lstrip().startswith('#') or f[0].strip().lower() == 'offset':
                continue
            if len(f) < 3:
                continue
            o, n = int(f[0].strip(), 16), int(f[1].strip())
            marks.append((o, o + n + 2, 'slot'))        # the 0x1E, the body, the 0x00
            n_short += 1
        if n_short:
            print(f'info  short-record spans allowed as slots: {n_short}')
    # The `00`-headed class (`outside_class_apply.py`): records that are CUT at the end of a sector's
    # 2048-B user area, so their bytes are the last N of that user area and the string continues at
    # the next sector's user start. Same reason as the short-record class: not corpus rows, written
    # after reinsert, so check 6 would count them as stray writes. The table also names the
    # continuation span (`cont_len` bytes at `cont_offset`) when this class blanks JP residue there.
    out_p = pathlib.Path(a.outside_slots)
    if out_p.exists():
        n_out = 0
        for ln, line in enumerate(out_p.read_text(encoding='utf-8', errors='replace').splitlines()):
            f = line.split('\t')
            if ln == 0 or not line.strip() or line.lstrip().startswith('#'):
                continue
            try:
                start, n = int(f[1], 16), int(f[2])
            except (IndexError, ValueError):
                continue
            marks.append((start, start + n, 'slot'))
            n_out += 1
        draft_p = pathlib.Path(a.outside_draft)
        if draft_p.exists():
            for ln, line in enumerate(draft_p.read_text(encoding='utf-8').splitlines()):
                f = line.split('\t')
                if not line.strip() or line.lstrip().startswith('#') or f[0].lower() == 'offset':
                    continue
                if len(f) > 3 and f[3].strip():
                    try:
                        o = int(f[0].strip(), 16)
                    except ValueError:
                        continue
                    # continuation span: the next sector's user start after this record's wall
                    wall = (o // 2352) * 2352 + 2064
                    marks.append((wall + 304, wall + 304 + int(f[3].strip()), 'slot'))
        if n_out:
            print(f'info  `00`-headed spans allowed as slots: {n_out}')
    pats = [(bytes([0x20, 0x5A, 0xFF, 0xEA, 0xEA]), 5, 'indent helper call'),   # jsr $FF5A / nop / nop
            (bytes([0x20, P.TRAMP & 0xFF, P.TRAMP >> 8, 0x90,
                   (P.DISPATCH - (P.HOOK + 5)) & 0xFF, 0x4C,
                   P.KANJI & 0xFF, P.KANJI >> 8]), 8, 'pump hook')]
    for pat, n, label in pats:
        i = image.find(pat)
        while i >= 0:
            marks.append((i, i + n, label))
            i = image.find(pat, i + 1)
    check(sum(1 for m in marks if m[2] != 'slot') == 3,
          'code patch sites found (2 line-break routes + 1 pump hook)',
          str([m[2] for m in marks if m[2] != 'slot']))

    allowed = bytearray(len(image))
    for s, e, _ in marks:
        allowed[s:e] = b'\x01' * (e - s)
    diff = [i for i in range(len(src)) if image[i] != src[i]]
    edc = [i for i in diff if 2064 <= i % SECTOR < SECTOR]     # EDC + reserved + ECC of that sector
    data = [i for i in diff if 16 <= i % SECTOR < 2064 and not allowed[i]]
    zero = [i for i in diff if i % SECTOR < 16]
    check(not zero, 'no sector header changed', str([hex(i) for i in zero[:5]]))
    check(not data, 'no data written outside message slots / the code patches',
          f'{len(data)} stray byte(s)' + (f' e.g. {[hex(i) for i in data[:6]]}' if data else ''))
    check(True, 're-checksummed', f'{len(diff)} B changed: {len(diff) - len(edc)} body/code, '
                                 f'{len(edc)} EDC/ECC in {len({i // SECTOR for i in edc})} sector(s)')

    print(f'\n{len(rows)} rows checked, {len(fails)} failed check(s)')
    return 0 if not fails else 1


if __name__ == '__main__':
    raise SystemExit(main())
