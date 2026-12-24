"""Strict message scanner: the image's real record boundaries, not just the first 0x00.

`full_scan.py` found message bodies by taking the first `0x00` after every `0x1E`. Two things that
gets wrong, both measured on this image:

  1. **Bookkeeping** — it resumes at `end + 1`, which is an arbitrary byte, so a row can be recorded
     at an offset that is not a `0x1E` at all. 89 of the 2,194 non-corpus rows were like this
     (`slot_end` returned None). This scanner always re-searches for the marker.
  2. **Over-long slots** — a multi-page run is `1E <page1> 1B 0D 1E <page2> 1B 0D ... 1E ... 00`.
     Taking the first `0x00` makes page 1's slot span every later page, so page 1 overlaps the rows
     that already cover pages 2..N and gets dropped as "overlapping" — 242 rows, 166 of them pages of
     text that appear in no corpus at all.

The rule implemented here:

  * a body ends at the first `0x00` that comes before the next `0x1E`;
  * a `0x1E` inside a body is a PAGE BREAK (not a boundary) only when no `0x00` follows within 3
    bytes — i.e. a trailing `1E 00` is markup at the end of a body, not a new page;
  * otherwise the body ends at that `0x1E` (trailing `0D` trimmed, the `1B` before it kept), so a
    page-1 slot is `[off+1, next_1E-2)` and does not collide with the row that starts at `next_1E`.

The walk is a TOKEN walk, not a byte scan: each step is charged what the hybrid encoding says it costs
(1-byte kana/markup, 2-byte SJIS kanji), so a terminator can never be found inside a character.

Markup costs 1 byte — measured, not assumed (2026-11-28, eleventh session). `scanner_notes.md` §2 used
to say `1A`/`1B` charge their next byte as a parameter; that is wrong for this image and implementing it
would corrupt every record: **1,175 corpus rows end with a bare `1A` immediately before the `0x00`**, and
the village-exit NPC's second tag is `1A 92 B7` where `92 B7` is the kanji 長 — a charged parameter would
eat half of it and shift the rest of the line. The byte after a tag is ordinary text (the engine draws it,
which is why `{1A}` reads like a marker on the *following* character). Any tag that appears to be missing
its parameter is simply a tag at the end of a body, which is normal here.

What actually kept `0x22C0FB` out of the record set was the ACCEPTANCE test, not the span: it required
either a trailing `1B` or `>= 2` line breaks, and that record is a two-line box with one break. The test
is now `record_shape()` below, with each branch measured against the image.

Every candidate is then validated against the image: `offset` must hold `0x1E`, the body must decode
in the hybrid encoding and be message-shaped, and the slot may overlap neither another candidate nor
any row of the corpus it is checked against. Overlapping writes silently corrupt each other and
surface much later as "body does not decode back to the fitted English".

Usage:
  python build/strict_scan.py [--bin build/t2_vwf.bin] [--out build/messages_strict.tsv]
                              [--corpus build/dialogue_msg_ext.tsv] [--recover build/tr/recover.tsv]

Output TSV: offset  src_bytes  kind(run|page)  term(00|1E)  in_corpus(yes|no)  ja
--recover writes the rows that carry text no corpus row covers, with the reason.
"""
import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import linear_view as L  # noqa: E402  (the loader's contiguous view: a message can cross a sector wall)

ROOT = pathlib.Path(__file__).parent.parent
TABLE = json.loads((ROOT / 'build/table.json').read_text(encoding='utf-8'))

CODE = {}
for _grp in ('hiragana', 'katakana'):
    for _k, _v in TABLE[_grp].items():
        _c = int(_k, 16)
        if _v.get('char') and _c not in CODE:
            CODE[_c] = _v['char']
MARKUP = {0x0D: chr(92) + 'n', 0x1A: '{1A}', 0x1B: '{1B}', 0x1E: '{1E}',
          0x1C: '？', 0x1D: 'ー', 0x20: 'ぁ'}


def decode_body(body):
    """Hybrid decode; None if any byte is not kana / markup / var / a valid SJIS pair.

    Runtime-variable bytes (0x10-0x19, 0x1F = names and numbers the game substitutes) decode to
    `·XX·`. They used to reject the whole record, which silently hid every body that carried one:
    508 of the 783 uncovered records were invisible until this was fixed (2026-11-27).
    """
    out, i, n = [], 0, len(body)
    while i < n:
        b = body[i]
        if 0x10 <= b <= 0x19 or b == 0x1F:
            out.append('·%02X·' % b)
            i += 1
            continue
        if 0x81 <= b <= 0x9F and i + 1 < n:
            try:
                out.append(body[i:i + 2].decode('shift_jis'))
                i += 2
                continue
            except Exception:
                return None
        if b in CODE:
            out.append(CODE[b])
            i += 1
            continue
        if b in MARKUP:
            out.append(MARKUP[b])
            i += 1
            continue
        return None
    return ''.join(out)


def is_trail(b):
    """Valid Shift-JIS trail byte (the second byte of a kanji pair)."""
    return 0x40 <= b <= 0xFC and b != 0x7F


def token_len(data, i, stop):
    """Bytes consumed by the text token at `i` under the hybrid encoding.

    1-byte: kana, macros, markup, runtime variables.  2-byte: an SJIS kanji pair, which is a lead in
    `0x81-$9F` followed by a valid trail. Nothing else in this encoding is longer, and no markup byte
    consumes the byte after it (see the module docstring for the measurement).
    """
    b = data[i]
    if 0x81 <= b <= 0x9F and i + 1 < stop and is_trail(data[i + 1]):
        return 2
    return 1


def _zero_ahead(data, i, stop, budget=3):
    """True if a `0x00` is reached within `budget` charged tokens starting at `i`."""
    used = 0
    while i < stop and used < budget:
        if data[i] == 0x00:
            return True
        i += token_len(data, i, stop)
        used += 1
    return False


def body_end(data, off, limit=900):
    """Strict end of the record at `off`. Returns (n, how) or (None, why).

    `n` counts TEXT bytes in the LOADER'S LINEAR VIEW (`linear_view.linear`): the CD hands the game
    user data contiguously, so a message that reaches a sector wall continues at the next sector's
    first user byte and `n` skips the 304 B of EDC/ECC + header between them. (Measured 2026-12-06:
    the elder map crosses `0xB57800` intact; 56 records reach the wall, 55 continue - audit S1.)

    how = '00'  the body ends at its 0x00 terminator (a whole run)
          '1E'  the body ends at the next 0x1E: it is page 1 (or page k) of a multi-page run
    """
    if off >= len(data) or data[off] != 0x1E:
        return None, 'not a 0x1E'
    lin = L.linear(data, L.user_off(off + 1), limit + 1)
    if not lin:
        return None, 'no terminator'
    i = 0
    while i < len(lin):
        b = lin[i]
        if b == 0x00:
            return i, '00'
        if b == 0x1E:
            # a page break only when no 0x00 follows within 3 bytes (a trailing "1E ... 00" is markup)
            if _zero_ahead(lin, i + 1, len(lin)):
                i += 1
                continue
            end = i
            if end > 0 and lin[end - 1] == 0x0D:   # the 0D that separates pages
                end -= 1
            return end, '1E'
        i += token_len(lin, i, len(lin))
    return None, 'no terminator'


def record_shape(body, kana, after_term, chain):
    """Why this body is a record, or None. Every branch is measured on `build/t2_vwf.bin` (2026-11-28).

    `after_term` = the body starts immediately after a `0x00` terminator (how records are packed).
    `chain` = and its own terminator is followed by the next record's `0x1E` (a block's last record
    fails this, so it is the stronger test, used only for single-line bodies).

    The old test was `ends with 0x1B or (>= 2 breaks and >= 10 kana)`, which dropped every two-line box
    that does not end with `1B` - the village-exit NPC at `0x22C0FB` is exactly that. Adding one line
    break gains 655 records (5,162 -> 5,817) and loses none of the old set:

      * 644 with exactly one break, all dialogue once `after_term` is required (`0x22C0FB`,
        `0x51D23F` `私ね{1A}伝説に聞いたことがあるわ`, `0xC39923`, `0x489BCA`);
      *  11 single-line packed bodies, all real (`0x262DBF` `ここは{1A}トコスの村です`, shop prompts).

    `after_term` is what keeps the noise out: 206 one-break bodies that do NOT start after a terminator
    are ECC/graphics that happen to decode as kana, and they repeat with a fixed shape through many
    banks (`づ藤そブっき\\n`, `ゾヂユヌぢぅちキ\\nャ`, `ソヤボめ\\nぱヨ？`). Without it the same walk admits
    those 206 and nothing else useful.
    """
    if body[-1] == 0x1B:
        return 'ends with 0x1B'
    brk = body.count(0x0D)
    if brk >= 2 and kana >= 10:
        return 'multi-line block'
    if after_term and brk >= 1:
        return 'line break after terminator'
    if chain:
        return 'packed single line'
    return None


def next_1e(img, start):
    """Next `0x1E` that sits in a sector's USER area. EDC/ECC bytes are not text and can hold a
    0x1E by chance, so a raw find alone can invent a record (measured class: the s41 sector sweep)."""
    p = start
    while True:
        p = img.find(b'\x1e', p)
        if p < 0 or L.in_user(p):
            return p
        p += 1


def scan_records(img, min_kana=6, limit=900):
    """The image's record set: every `1E <body> 00` (or page `1E <body> 1E`) that decodes as text.

    `n` is a LINEAR length (`linear_view`): a record that crosses a sector wall includes no EDC/ECC
    bytes. Returns a list of dicts with offset / n / kind (run|page) / term (00|1E) / text / why / kana.
    One definition, shared by this scanner, `untranslated_scan.py` and the audit tools.
    """
    rows = []
    off = next_1e(img, 0)
    while off >= 0:
        if not L.in_user(off):
            # A 0x1E inside EDC/ECC is random syndrome data, not a box marker. Without this the
            # linear walk invented 21 JP-looking records out of checksums (measured s44: 0x4A3FC7).
            off = next_1e(img, off + 1)
            continue
        n, how = body_end(img, off, limit)
        if n is not None and n >= min_kana:
            body = L.linear(img, off + 1, n)
            txt = decode_body(body)
            if txt is not None:
                kana = sum(1 for ch in txt if '\u3040' <= ch <= '\u30ff' or '\u4e00' <= ch <= '\u9fff')
                term = L.raw_end(off + 1, n)          # raw index of the terminator / page-break 0x1E
                after_term = L.linear_before(img, off, 1) == b'\x00'
                chain = (after_term and how == '1E') or (
                    after_term and L.linear(img, term + 1, 1) == b'\x1e')
                why = record_shape(body, kana, after_term, chain) if kana >= min_kana else None
                if why:
                    rows.append(dict(offset=off, n=n, kind='run' if after_term else 'page',
                                     term=how, text=txt, why=why, kana=kana))
                    off = next_1e(img, term + 1)
                    continue
        off = next_1e(img, off + 1)
    return rows



def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin', default='build/t2_vwf.bin')
    ap.add_argument('--out', default='build/messages_strict.tsv')
    ap.add_argument('--corpus', default='build/dialogue_msg_ext.tsv')
    ap.add_argument('--recover', default='build/tr/recover.tsv')
    ap.add_argument('--min', type=int, default=6)
    a = ap.parse_args()

    img = (ROOT / a.bin).read_bytes()
    cov = []                                   # (start, end) of every corpus row
    for ln in (ROOT / a.corpus).read_text(encoding='utf-8').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) >= 2:
            o = int(f[0], 16)
            cov.append((o, o + 1 + int(f[1])))
    cov.sort()

    rows = scan_records(img, min_kana=a.min)

    # validation: no candidate may overlap another candidate
    spans = sorted((r['offset'], L.raw_end(r['offset'] + 1, r['n'])) for r in rows)
    overlaps = [(a0, b0) for (a0, a1), (b0, _b1) in zip(spans, spans[1:]) if a1 > b0]

    out_rows = []
    for r in rows:
        o, n, txt = r['offset'], r['n'], r['text']
        end = L.raw_end(o + 1, n)
        hit = any(not (end <= s or o >= e) for s, e in cov)
        out_rows.append((o, n, r['kind'], r['term'], 'yes' if hit else 'no', txt))

    with open(ROOT / a.out, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('offset\tsrc_bytes\tkind\tterm\tin_corpus\tja\n')
        for o, n, kind, how, flag, txt in out_rows:
            fh.write(f'0x{o:06X}\t{n}\t{kind}\t{how}\t{flag}\t{txt}\n')

    # recovery report: records whose bytes no corpus row covers, plus run heads that carry a row
    # starting after them (page 1 of a multi-page run, text that no row translates)
    rec = []
    for o, n, kind, how, flag, txt in out_rows:
        if flag == 'no':
            rec.append((o, n, kind, how, 'uncovered', txt))
    for r in rows:
        o, n, kind = r['offset'], r['n'], r['kind']
        if kind != 'run':
            continue
        end = o + 1 + n
        inner = [s for s, e in cov if o < s < e <= end]
        if inner and not any(s == o for s, e in cov):
            rec.append((o, n, kind, r['term'], f'head, rows inside: {",".join(hex(s) for s in inner)}',
                        r['text']))
    with open(ROOT / a.recover, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('offset\tsrc_bytes\tkind\tterm\treason\tja\n')
        for o, n, kind, how, why, txt in rec:
            fh.write(f'0x{o:06X}\t{n}\t{kind}\t{how}\t{why}\t{txt}\n')

    runs = sum(1 for r in rows if r['kind'] == 'run')
    print(f'{len(rows)} records: {runs} run-shaped (0x1E after 0x00), {len(rows) - runs} page-shaped')
    print(f'  terminator 0x00: {sum(1 for r in rows if r["term"] == "00")}   '
          f'boundary 0x1E: {sum(1 for r in rows if r["term"] == "1E")}')
    shapes = {}
    for r in rows:
        shapes[r['why']] = shapes.get(r['why'], 0) + 1
    print('  accepted by: ' + ', '.join(f'{k} {v}' for k, v in sorted(shapes.items())))
    print(f'  covered by {a.corpus}: {len(rows) - sum(1 for r in out_rows if r[4] == "no")}, '
          f'not covered: {sum(1 for r in out_rows if r[4] == "no")}')
    print(f'  candidate overlaps: {len(overlaps)}'
          + (f'  {overlaps[:3]}' if overlaps else ''))
    print(f'  recoverable: {len(rec)} -> {a.recover}')
    print(f'-> {a.out}')
    return 0 if not overlaps else 1


if __name__ == '__main__':
    raise SystemExit(main())
