"""Reinsert translated ASCII message bodies into the Track 2 image, in place.

A message on disc is `0x1E <body> 0x00`: the body is everything from `offset+1` up to the first
`0x00`, so `src_bytes` is a *measurement of the disc*, never a value to trust from a TSV.

THE TAG RULE (PAR-1, 2026-12-02 — this replaces "0x1B is stripped from English, not preserved")

A body byte in `0x1A..0x1F` is not control flow: `$7464` fetches the next byte, and for
`0x1A <= byte < 0x20` it indexes a 6-entry pointer table at `$750C` and draws THAT glyph
(`build/cdram_disasm.txt:6348-6379`). Decoded as cp932 the table is `　 ! ? ー 「 」` — one-byte
aliases for six punctuation glyphs, i.e. the engine's own 1-cell compression codes. No code on the
disc compares `0x1A` or `0x1B`; they are text, not structure.

So the rule the writer follows is positional and total:

    the run of glyph codes that ENDS the pristine body is the message's final punctuation and is
    preserved verbatim; the English is written first (with its own trailing glyph run replaced, never
    duplicated), the pristine run follows, and only THEN does surplus space become `0x20` padding.
    Padding never lands on a glyph. Glyph codes INSIDE the body are ordinary text cells the English
    replaces with its own punctuation (the corpus already emits `[1B]` for the JP's `!`).

If the English is so long that text + the pristine end run cannot fit the slot, the run is kept
from the terminator backwards and the shortfall is REPORTED per row (`tail_short`), never guessed at.

`--recheck-n` re-derives every row's `src_bytes` from the image before applying. Use it on any TSV
whose `src_bytes` column was hand-made or came from an old parser: a too-small `n` lands the
terminator check on the `0x1B`, which is exactly the 26 "slot errors" of the 13-row proof.

Inline glyph codes (`0x1A..0x1F`) are text, not markup to be dropped - see THE TAG RULE above.
The run at the end of the body is preserved; the ones inside it are replaced by the English's own
punctuation.

TSV input (tab separated, header optional):
    offset  src_bytes  en
`en` is ASCII; `\\n` (backslash-n) or `|` becomes 0x0D (newline). Anything else in
`{1A}`/`{1E}`/`0x` form is stripped. Non-ASCII is a hard error.

Usage:
  python build/reinsert.py --tsv build/tr_batch01.tsv --src build/t2_vwf.bin \
      --out build/t2_batch01.bin --fix-edc
  python build/reinsert.py --tsv ... --src ... --out ... --verify      # re-read and check
  python build/reinsert.py --tsv ... --budget                          # no image touched
"""
import argparse
import bisect
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import protected  # noqa: E402  (boot-sector ranges that must never be written)
import linear_view as L  # noqa: E402  (the loader's contiguous view: a message can cross a sector wall)

WIDTHS = HERE / 'vwf/fontwidth.bin'
ENGINE_WRAP = 0xC0     # helper_adv `advance`: wrap when the pen AFTER a glyph is >= $C0 (192)
PHASE = 3              # every line starts at pen 3 (tramp.asm `indent`, $7934)
# WRAP-EDGE-1 (s56): the text budget is 192 - 3 - 1 = 188 px. A 189-192 px line ends with the pen at
# >= 192, the engine auto-wraps, and the row's own CR then leaves a BLANK line (the elder-scene and
# chest "gap"). Proven on screen: build/tr/wrap_edge_s56/line188_no_gap.png vs line189_gap.png.
WRAP = ENGINE_WRAP - PHASE - 1
SECTOR = 2352          # raw MODE1 sector: 16 B header + 2048 B user data + 288 B EDC/ECC
HEADER = 16
DATA = 2048
EDCRE = HERE / 'vendor/edcre/edcre-v1.1.0-windows-x86_64-static/edcre.exe'


def advance_table():
    """96 per-code ADVANCE widths (px) for `line_width`.

    Not the encoder's table: `build/dte_table_rec.bin` is 192 B of 96 *pairs* for `encode_body_min`.
    Passing it here measures nonsense (a 3,000 px line looks like a fitter bug, not a caller bug).
    """
    t = pathlib.Path(WIDTHS).read_bytes()
    assert len(t) == 96, t[:4]
    return t


def line_width(s, tab):
    """Width of one display line; `[hex]` raw escapes cost 12 px per 2 bytes (SJIS glyph).

    `{1A}`/`{1B}` are MARKUP: `enc_body` drops them and they draw nothing, so they must cost 0 px here
    too. Charging them 4 characters each (~48 px) made rows unpassable that fit comfortably - the same
    bug class as counting markers in the BYTE budget. Measured 2026-11-29: a credits line measured
    471 px until the marker runs were skipped, then ~130 px.
    """
    w = 0
    i = 0
    while i < len(s):
        if s[i] == '{':
            j = s.find('}', i)
            if j > i and s[i + 1:j].upper() in ('1A', '1B'):
                i = j + 1                  # zero-width markup
                continue
        if s[i] == '[':
            j = s.find(']', i)
            if j > i:
                h = s[i + 1:j].replace(' ', '')
                try:
                    raw = bytes.fromhex(h)
                except ValueError:
                    raw = b''
                if raw and len(h) % 2 == 0:
                    # DIGIT-PX-1 (s62): digit bytes 0x10..0x19 draw as ASCII '0'..'9' and advance by
                    # their spleen width (tab[b]: 8 px, '1' 7) — not the 12 px SJIS cell.
                    if all(0x10 <= b <= 0x19 for b in raw):
                        w += sum(tab[b] for b in raw)
                    else:
                        w += 12 * ((len(raw) + 1) // 2)
                    i = j + 1
                    continue
        w += tab[max(0, min(95, ord(s[i]) - 0x20))]
        i += 1
    return w


def enc_body(text):
    """English -> body bytes. `{1E}` is a page break (0x1E), `{1A}`/`{1B}` are dropped, `\\n` and
    `|` become 0x0D. NOTE the slice is `text[i+1:j]`, not `text[i+1:i+j]` — markers occur mid-body."""
    out = bytearray()
    i = 0
    while i < len(text):
        if text[i] == '{':
            j = text.find('}', i)
            if j > i and text[i + 1:j].upper() == '1E':
                # The 0x0D BEFORE the page break is the JP separator and must be there: the engine
                # does NOT reset the pen on 0x1E, so a page break with no break before it continues
                # on the CURRENT line until the wrap fires. Measured 2026-12-06 on 0x2332B7: the
                # page-2 first line `Defeat 5 evil kings` drew ~17 chars past the box's right edge and
                # only its tail `gs` survived on screen (JP bytes at that spot are `0d 1e`). 199 rows
                # carry `{1E}` with no `\n` in front; this makes them `0D 1E` like the pristine.
                # ...but NOT after another page break: `{1E}{1E}` is already at a fresh page, and
                # inserting `0x0D` there produced `0D 1E 0D` (a break followed by a newline, which
                # dte_gate's own rule forbids and which draws a blank row at the top of the page).
                if out and out[-1] not in (0x0D, 0x1E):
                    out.append(0x0D)
                out.append(0x1E)          # page break: a new box of the same message (1 byte)
                i = j + 1
                # the fitter writes the token on its own line (`\n{1E}\n`) and sometimes with an
                # extra blank line after it (`{1E}\n\n`). The newlines AFTER a page break are not
                # part of the format - they draw blank lines at the top of the new box - so drop the
                # whole run. (The 0x0D BEFORE the page break is the JP separator and stays.)
                while i < len(text):
                    if text.startswith('\\n', i):
                        i += 2
                    elif text[i] == '|':
                        i += 1
                    elif text[i] == '{':
                        # markup costs no byte, but it BREAKS the newline run: `{1E}\n{1A}\n` left the
                        # second newline behind as 0x0D, which draws a blank line at the top of the new
                        # box (gate: "no page break followed by a newline", 5 rows, 2026-11-29).
                        j2 = text.find('}', i)
                        if j2 > i and text[i + 1:j2].upper() in ('1A', '1B'):
                            i = j2 + 1
                        else:
                            break
                    else:
                        break
                continue
            if j > i and text[i + 1:j].upper() in ('1A', '1B', '0D'):
                i = j + 1
                continue
        if text[i] == '|':
            out.append(0x0D)
            i += 1
            continue
        if text.startswith('\\n', i):
            out.append(0x0D)
            i += 2
            continue
        if text[i] == '@' and i + 1 < len(text) and text[i + 1] == '[':
            j = text.find(']', i + 2)
            if j > i:
                h = text[i + 2:j].replace(' ', '')
                try:
                    raw = bytes.fromhex(h)
                except ValueError:
                    raw = b''
                if len(raw) == 1 and len(h) == 2:
                    # The engine's runtime-variable marker is the FULL-WIDTH ＠ (`81 97`) plus the
                    # code byte, substituted in the pump (`$75DF`). ASCII '@' is drawn literally.
                    out.extend(b'\x81\x97')
                    out.extend(raw)
                    i = j + 1
                    continue
        if text[i] == '@' and i + 1 < len(text) and text[i + 1] in 'MQDS':
            # Named runtime markers are spelled @M/@Q/@D/@S in the drafts; the JP stores them as the
            # full-width ＠ (`81 97`) plus the SJIS FULL-WIDTH letter (`82 6C` = Ｍ, `82 72` = Ｓ).
            # Note the full-width form: 'M'.encode('cp932') is just 0x4D (ASCII), which draws literally.
            # @S added 2026-11-30: `dte_compress.enc_body` and THIS function are cross-checked by
            # rec_assemble ("enc_body disagrees"), so a marker supported in one must be added to both or
            # the build aborts on the first row that uses it.
            out.extend(b'\x81\x97')
            out.extend(chr(ord(text[i + 1]) + 0xFEE0).encode('cp932'))
            i += 2
            continue
        if text[i] == '[':
            j = text.find(']', i)
            if j > i:
                h = text[i + 1:j].replace(' ', '')
                try:
                    raw = bytes.fromhex(h)
                except ValueError:
                    raw = b''
                if raw and len(h) % 2 == 0:
                    out.extend(raw)
                    i = j + 1
                    continue
        c = ord(text[i])
        if c > 0x7F:
            raise ValueError(f'non-ASCII {text[i]!r} in: {text!r}')
        if c in (0x00, 0x1B):
            raise ValueError(f'control byte {c:#04x} in: {text!r}')
        out.append(c)
        i += 1
    return bytes(out)


def body_start(data: bytes, off: int) -> int:
    """Where a message's body begins: after the `0x1E` marker for a marked record, AT `off` for a
    marker-less one. The ONE place that knows the difference — writer, verifier and the gate all
    call this, so a change to the row model cannot leave half the pipeline behind."""
    return L.user_off(off + 1) if data[off] == 0x1E else L.user_off(off)


def slot_end(data: bytes, off: int, limit: int = 1024):
    """LINEAR body length of the message at `off`: user bytes from the body start to the first 0x00.

    0x1B/0x0D/0x1A/0x1E are ordinary body bytes here (markup, newline, tag, page break); the only
    structural byte is the 0x00 terminator. Counted in the loader's view (`linear_view.linear_end`):
    a message that reaches a sector wall continues at the next sector's first user byte, so the raw
    distance is longer by 304 B per wall. Returns None if the marker is wrong, the start is not in a
    user area, or no terminator is found inside `limit` user bytes.
    """
    if off >= len(data) or data[off] != 0x1E or not L.in_user(off + 1):
        return None
    return L.linear_end(data, off + 1, limit)


def _page_end(end: int, npos, lin: bytes) -> int:
    """A page-bounded body ends BEFORE its separator.

    `end` is either the 1E's own linear position or the next row's start. When it is the next row's
    start and the byte before is the 1E, the 1E belongs to the NEXT record, so step back onto it;
    then drop the 0x0D separator. Neither the 0D nor the 1E is body (measured: 0x8B9A1C n=33, with
    0D at 33 and 1E at 34 for a next row at 35)."""
    if npos is not None and end == npos and end > 0 and lin[end - 1] == 0x1E:
        end -= 1
    if end > 0 and lin[end - 1] == 0x0D:
        end -= 1
    return end


def slot_spec(data: bytes, off: int, next_off=None, limit: int = 1024):
    """(n, term) for the message at `off` — the image is the authority, the record set decides paging.

    `n` counts TEXT bytes in the LOADER'S LINEAR VIEW (`linear_view.linear`): a message that reaches a
    sector's last user byte continues at the next sector's first user byte, so `n` skips the 304 B of
    EDC/ECC + header between them. `body_start(data, off) + n` is therefore NOT a raw offset — use
    `linear_view.raw_end()` where a raw span is needed (overlap check, declared ranges). Measured on
    this disc: 56 records reach the wall, 55 continue, 25 tails had no row (audit S1).

    TWO ROW KINDS live on this disc, and the image alone decides which one applies:

    * `data[off] == 0x1E` — a marked record (`1E <body> ...`). `next_off` decides whether it is
      page-bounded; see the original rule below.
    * `data[off] != 0x1E` — a MARKER-LESS body: the pump is handed the pointer and starts drawing at
      the first byte, so there is no box marker to anchor on (disc 0x250460, the intro narration).
      The cell starts AT `off` and ends at its `0x00`; `term` is always `b'\\x00'`.

    term is `b'\\x00'` for a whole-run record (body ends at its 0x00 terminator) or `b'\\x0d\\x1e'`
    for a page-bounded record: one whose 0x00 span contains the NEXT record's 0x1E (a separate page
    the game addresses on its own). A page-bounded body ends just before that 0x1E, trimming a
    trailing 0x0D separator, and the bytes `0x0D 0x1E` are kept intact. A nested 0x1E that is NOT a
    record start (no row at that offset) stays an ordinary body byte inside a merged record.
    Returns (None, None) if `off` holds no message or no terminator/page bound is found.

    Changing this function changes EVERY row's budget, so gate any edit by re-deriving all rows and
    diffing against a saved baseline (`build/_base_slot_*.json`), not by eyeballing one row.
    """
    if off >= len(data):
        return None, None
    mk = 1 if data[off] == 0x1E else 0
    bs = L.user_off(off + mk)
    lin = L.linear(data, bs, limit + 1)
    if not lin:
        return None, None
    # Where the next row sits in this message's linear stream (None = not inside the readable span).
    npos = L.linear_pos(bs, next_off) if (next_off is not None and next_off > off) else None
    if npos is not None and npos > len(lin):
        npos = None
    if mk == 0:
        # MARKER-LESS body: no 0x1E, so the first 0x00 ends it - unless the next row starts inside
        # this span (the "pack" shape: a drawn message, `1B 0D 1A 0D`, then a separate 0x1E record).
        z = lin.find(b'\x00')
        if npos is not None and next_off is not None and data[next_off] == 0x1E and (z < 0 or npos <= z):
            return _page_end(npos, npos, lin), b'\x0d\x1e'
        if z <= 0:
            return None, None
        return z, b'\x00'
    z = lin.find(b'\x00')
    # The FIRST real page break (a 0x1E with no 0x00 within 3 bytes = not markup). It bounds the
    # record only when the next row starts on the byte after it, or when there is no 0x00 at all;
    # otherwise it is a page break INSIDE one merged record and stays an ordinary body byte (the
    # row set decides, exactly as the old sector-limited rule did).
    e = None
    k = 0
    while True:
        k = lin.find(b'\x1e', k + 1)
        if k < 0:
            break
        if b'\x00' in lin[k + 1:k + 4]:      # `1E 00` is markup, not a page break
            continue
        e = k
        break
    end = None
    term = None
    # Bound order (the row set decides, as the old sector-limited rule did):
    #   * a clean line/utterance boundary at the next row -> GROUP A: wall-length slot, term END,
    #     separator bytes pristine (handled below);
    #   * otherwise the earlier of its own 0x00 and the next row's start;
    #   * with no 0x00, the first real page break (1E not followed by 00 within 3), else the row.
    if z >= 0:
        end, term = (npos, b'\x0d\x1e') if (npos is not None and npos <= z) else (z, b'\x00')
    elif e is not None:
        end, term = e, b'\x0d\x1e'
    elif npos is not None:
        end, term = npos, b'\x0d\x1e'
    if end is None:
        # Nothing writable inside `limit` linear bytes.
        return None, None
    # GROUP A (8 of the 56): the next row starts just past the wall at a LINE/UTTERANCE boundary -
    # the head ends 1B/0D, or the bytes between are `0D 1A`/`1A`. The record keeps its wall-length
    # slot and writes no terminator (term `END` -> compose pads); the separator bytes stay pristine.
    if npos is not None and npos <= end:
        old_n = L.wall(bs) - bs                     # text bytes from the body start to the wall
        if 0 < old_n <= npos:
            between = lin[old_n:npos]
            last = lin[old_n - 1]
            clean = (npos == old_n and last in (0x1B, 0x0D)) or between in (b'\x0d\x1a', b'\x1a')
            if clean:
                return old_n, b'END'
    if term == b'\x0d\x1e':
        end = _page_end(end, npos, lin)
    return end, term


def expand_body(body, table):
    """Decode a DTE-compressed body. One implementation only: dte_compress.expand."""
    import dte_compress as D
    return D.expand(body, table)


# ---------------------------------------------------------------------------------------------------
# THE TAG RULE (PAR-1).  Printer $7464-$749F: a body byte in 0x1A..0x1F indexes a 6-entry pointer
# table at $750C (`81 40 / 81 49 / 81 48 / 81 5B / 81 75 / 81 76` = cp932 `　 ! ? ー 「 」`) and draws
# that glyph. They are one-cell punctuation codes, i.e. TEXT — no code on the disc compares them.
# 0x1E is excluded here on purpose: it doubles as the record opener / box marker, so it must never be
# cloned into a tail.
GLYPHS = (0x1A, 0x1B, 0x1C, 0x1D, 0x1F)
# The glyph each code draws (printer table $750C, decoded as cp932). One place, so the fitter can
# charge a run's width with the same table the writer preserves it from.
GLYPH_CHARS = {0x1A: '\u3000', 0x1B: '\uff01', 0x1C: '\uff1f', 0x1D: '\u30fc',
               0x1E: '\u300c', 0x1F: '\u300d'}


def tail_glyphs(span):
    """The glyph run that ends a body — the message's final punctuation, before the 0x20 pad/0x00."""
    k = len(span) - 1
    while k >= 0 and span[k] == 0x20:
        k -= 1
    end = k + 1
    while k >= 0 and span[k] in GLYPHS:
        k -= 1
    return span[k + 1:end]


def split_tail(body):
    """(text, trailing glyph run) of a translated body. The run is REPLACED by the pristine one, so an
    English body that already ends in `0x1B` cannot double the mark."""
    k = len(body)
    while k > 0 and body[k - 1] in GLYPHS:
        k -= 1
    return body[:k], body[k:]


def strip_line_leads(body, box_open=False):
    """Drop the control bytes that draw a stray indent at a line head.

    `0x1A` is not a control code: the printer maps it to cp932 `$8140` and draws an ideographic
    space, so in the JP script it is the continuation-line indent. The corpus inherited it on 1,010
    rows, which is why every English second/third line opened with a blank cell that our build then
    drew 3 px wide (the `$750C` table is patched to `$F9 = $20`), i.e. a stray indent no English line
    wants. `0x0D` at the very start of a body draws an empty first line (4 rows).

    Body-start `0x1A` runs are deliberately NOT touched: those are the UI/menu rows that right-align
    with ideographic spaces (`0xC00E5D` = 10 x `{1A}` + `Omagari`), and stripping them would move a
    label to the left edge. Only indents AFTER a line break go.

    A leading `0x0D`/`0x20` is dropped ONLY for a box-opening record (`box_open`, i.e. the body
    carries the `0x1E` opener). On a continuation slot that break is LAYOUT: `0x4DD7C0` is the
    second half of a sentence split across two slots, and its leading break is what separates
    `...seen:` from `Magic ring for`. Measured 2026-12-06: stripping it there made the fragment/pair
    gate fail with half a chest line reading mixed, so it stays on continuation slots.
    """
    out = bytearray()
    at_line_start = False                 # the body's first cell is left alone on purpose
    for b in body:
        if at_line_start and b == 0x1A:
            continue                      # flag stays set: a run of indents is still one indent
        if box_open and not out and b in (0x0D, 0x20):
            continue                      # box opener: an empty/indented first line is never wanted
        out.append(b)
        at_line_start = (b == 0x0D)
    return bytes(out)


def compose(pris, off, n, body, pad_zero=False):
    """The one place that lays a claim out. Returns (bytes_to_write, term_kind, short_tail).

    head(0x1E if the record has one) + English text + the PRISTINE end-punctuation run + 0x20 pad
    (+ 0x00 where the slot ends in a terminator). Padding is only ever written AFTER the preserved
    run — never over a glyph, which is what the old `bytes([0x20]) * (n - len(body))` did.

    term_kind is '00' (terminator at bs+n), '0d1e' (page bound: leave the two bytes alone) or 'EDGE'
    (body fills the sector's user area, nothing written past it). `short_tail` is True when the text
    left no room for the whole pristine run; the caller reports it by offset.
    """
    mk = 1 if pris[off] == 0x1E else 0
    bs = off + mk
    lin = L.linear(pris, bs, n + 2)
    kind = None
    if len(lin) > n:
        if lin[n] == 0x00:
            kind = '00'
        elif lin[n] == 0x0D and len(lin) > n + 1 and lin[n + 1] == 0x1E:
            kind = '0d1e'
    if kind is None and L.raw_end(bs, n) == L.wall(bs):
        # The slot fills the sector's user area and has no terminator of its own: the old EDGE
        # shape (now only the 8 "line/utterance boundary" records). English is padded, nothing else
        # is written; the separator bytes after the wall stay pristine.
        kind = 'EDGE'
    if mk and (off >= len(pris) or pris[off] != 0x1E) or kind is None:
        return None, None, False
    keep_all = tail_glyphs(L.linear(pris, bs, n))
    # Replace the text's own trailing run ONLY when the pristine has one to put in its place: a row
    # whose JP body ends on text keeps the English's own punctuation (the translator's `[1B]`).
    core = split_tail(body)[0] if keep_all else body
    core = strip_line_leads(core, box_open=bool(mk))   # no stray indent; empty 1st line only for a box
    room = n - len(core)
    if room < 0:
        return None, None, False
    keep = keep_all[len(keep_all) - room:] if room < len(keep_all) else keep_all
    pad = room - len(keep)
    head = bytes([0x1E]) if mk else b''
    if kind == '00':
        if pad_zero:
            # A/B alternative (`--pad-zero`): the terminator moves up behind the text and the rest of
            # the slot is zero-filled, so the 0x00 must still land at bs+n (pad+1 bytes of 0x00).
            out = head + core + keep + bytes([0x00]) * (pad + 1)
        else:
            out = head + core + keep + bytes([0x20]) * pad + bytes([0x00])
    else:
        # page-bounded (`0x0D 0x1E` follows) or sector-edge body: the slot stops at bs+n, no terminator
        out = head + core + keep + bytes([0x20]) * pad
    assert len(out) == n + mk + (1 if kind == '00' else 0), (len(out), n, mk, kind)
    return out, kind, len(keep) < len(keep_all)


HEX_ONLY = re.compile(r'^\[([0-9a-fA-F\s]+)\]$')


def rows(path, tab, dte=None):
    p = pathlib.Path(path)
    out = []
    for ln, line in enumerate(p.read_text(encoding='utf-8', errors='replace').splitlines()):
        if not line.strip():
            continue
        f = line.split('\t')
        if ln == 0 and f[0].lower().startswith('offset'):
            continue
        if len(f) < 3:
            print(f'  line {ln + 1}: only {len(f)} columns, skipped: {line[:60]!r}')
            continue
        off, n, en = int(f[0], 0), int(f[1]), f[2]
        m = HEX_ONLY.match(en.strip())
        if m:
            # a pre-compressed body (`[hex]` only): the bytes are the body, but width/line metrics
            # must come from the *expanded* text or the gates are measuring hex digits
            body = bytes.fromhex(m.group(1).replace(' ', ''))
            if dte is not None:
                plain = expand_body(body, dte)
                # a page break starts a new line too: split on 0x0D *and* 0x1E, or the first line of
                # the new box is measured together with the last line of the old one (that is how
                # 7 rows "overflowed" 192 px once the newline after a page break was dropped).
                parts = plain.replace(b'\x1e', b'\x0d').split(b'\x0d')
                lines = [x.decode('ascii', 'replace') for x in parts]
            else:
                lines = []
            wid = [line_width(s, tab) for s in lines]
            out.append(dict(off=off, n=n, en=en, body=body,
                            slack=n - len(body), px=max(wid) if wid else 0,
                            nlines=(len(lines) if lines
                                    else body.count(0x0D) + body.count(0x1E) + 1),
                            over=[w > WRAP for w in wid]))
            continue
        body = enc_body(en)
        lines = en.split('|')
        if len(lines) == 1:
            lines = en.replace('\\n', '\n').replace('{1E}', '\n').split('\n')
        wid = [line_width(s, tab) for s in lines]
        out.append(dict(off=off, n=n, en=en, body=body,
                        slack=n - len(body), px=max(wid) if wid else 0,
                        nlines=len(lines), over=[w > WRAP for w in wid]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tsv', required=True)
    ap.add_argument('--src', default='build/t2_vwf.bin')
    ap.add_argument('--out', default=None)
    ap.add_argument('--pad-zero', action='store_true',
                    help='terminator right after the text, pad 0x00 (A/B test)')
    ap.add_argument('--fix-edc', action='store_true', help='run edcre -k -s 230 on --out')
    ap.add_argument('--verify', action='store_true', help='re-read --out and check every slot')
    ap.add_argument('--verify-report', default='build/tr/verify_report.tsv',
                    help='where the abort reporter writes every failing slot (offset, reason, byte found/wanted, '
                         'and every other row whose span covers that offset)')
    ap.add_argument('--recheck-n', action='store_true',
                    help='re-derive each src_bytes from the image (first 0x00 after the 0x1E)')
    ap.add_argument('--budget', action='store_true', help='only report the budget')
    ap.add_argument('--dte-table', default=None,
                    help='DTE table: expand `[hex]` bodies to measure width/line count')
    ap.add_argument('--quiet', action='store_true')
    a = ap.parse_args()

    tab = advance_table()
    dte = pathlib.Path(a.dte_table).read_bytes() if a.dte_table else None
    rs = rows(a.tsv, tab, dte)

    # HARD GUARD: track LBA 0 (the copyright notice) and LBA 1 (the IPL block) are verified by the
    # System Card at boot — any byte change there prints LOAD ERROR and the disc never boots
    # (measured by byte bisect, build/protected.py). A merged TSV is not trusted to have dropped
    # them, so refuse here too.
    guarded = []
    for r in rs:
        why = protected.blocked(r['off'], (r['n'] or 0) + 1)
        if why:
            print(f'  PROTECTED 0x{r["off"]:06X}: not written — {why}')
            continue
        guarded.append(r)
    if len(guarded) != len(rs):
        print(f'  {len(rs) - len(guarded)} row(s) skipped in the boot sector')
    rs = guarded

    # The image is the authority on slot length. `--recheck-n` rewrites the TSV's n from the disc;
    # without it a TSV whose n is off by the trailing 0x1B silently lands the 0x00 check one byte early.
    src = pathlib.Path(a.src)
    data = bytearray(src.read_bytes())
    if a.recheck_n:
        fixed = 0
        bad_off = []
        offs = sorted(r['off'] for r in rs)
        import bisect
        for r in rs:
            k = bisect.bisect_right(offs, r['off'])
            nxt = offs[k] if k < len(offs) else None
            real, _term = slot_spec(data, r['off'], nxt)
            if real is None:
                bad_off.append(r['off'])
                continue
            if real != r['n']:
                fixed += 1
                if fixed <= 20:
                    print(f'  RECHECK 0x{r["off"]:06X}: n {r["n"]} -> {real}')
                r['n'] = real
                r['slack'] = real - len(r['body'])
        print(f'recheck: {fixed} of {len(rs)} src_bytes corrected from the image'
              + (f'; {len(bad_off)} offsets hold no 0x1E..0x00 message: '
                 + ', '.join(f'0x{o:06X}' for o in bad_off[:8]) if bad_off else ''))
        if bad_off:
            return 1

    bad = [r for r in rs if r['slack'] < 0 or any(r['over'])]

    print(f'{len(rs)} messages; {sum(1 for r in rs if r["slack"] >= 0)} fit the byte slot, '
          f'{sum(1 for r in rs if not any(r["over"]))} fit {WRAP} px per line')
    if not a.quiet:
        for r in rs[:400]:
            flag = 'OVER' if (r['slack'] < 0 or any(r['over'])) else 'ok  '
            print(f'  {flag} 0x{r["off"]:06X} body {len(r["body"]):3d}/{r["n"]:3d} B  '
                  f'{r["nlines"]} line(s) max {r["px"]:3d} px  {r["en"][:44]!r}')
    if a.budget:
        return 1 if bad else 0

    src = pathlib.Path(a.src)
    data = bytearray(src.read_bytes())
    applied = 0
    errors = []
    tail_short = []
    pris = bytes(data)      # pristine bodies: THE TAG RULE reads the end run from here
    # A nested 0x1E inside a slot (a page break of the same message) means the slot's English must
    # cover the whole span; if a *separate* row starts inside another row's slot, applying both
    # silently destroys the inner one. Refuse instead of guessing.
    def _end(off, n):
        """Raw offset just past the slot: the terminator, or the `0x0D 0x1E` page separator.

        The slot is measured in LINEAR bytes, so a crossing row's end is NOT `body_start + n`."""
        b = body_start(data, off)
        e = L.raw_end(b, n) if n else b
        if L.in_user(e) and e < len(data) and data[e] == 0x0D:
            e += 1
        return e

    spans = sorted((r['off'], _end(r['off'], r['n']), r['off']) for r in rs if r['n'] is not None)
    for (s1, e1, o1), (s2, e2, o2) in zip(spans, spans[1:]):
        if s2 < e1:
            errors.append(f'0x{o2:06X} starts inside the slot of 0x{o1:06X} '
                          f'({s1:#X}-{e1:#X}): nested/overlapping rows')
    for r in rs:
        off, n, body = r['off'], r['n'], r['body']
        if n is None:
            errors.append(f'0x{off:06X}: no slot')
            continue
        if len(body) > n:
            errors.append(f'0x{off:06X}: {len(body)} B of English > {n} B slot')
            continue
        # kind comes from the IMAGE: a marked record keeps its 0x1E, a marker-less body has none.
        r['mk'] = 1 if pris[off] == 0x1E else 0
        new, kind, short = compose(pris, off, n, body, pad_zero=a.pad_zero)
        if new is None:
            bs = off + r['mk']
            _lin = L.linear(pris, bs, n + 1)
            _found = _lin[n] if len(_lin) > n else -1
            errors.append(f'0x{off:06X}: expected 0x00 or 0x0D 0x1E at linear {n} of {bs:#X}, '
                          f'found {_found:#04x} (wrong src_bytes? try --recheck-n)')
            continue
        L.linear_write(data, off, new)
        if short:
            tail_short.append(off)
        applied += 1
    for e in errors[:20]:
        print(f'  SKIP {e}')
    print(f'applied {applied}/{len(rs)} messages -> {a.out}')
    print(f'tag rule: end punctuation kept on {applied - len(tail_short):,}/{applied:,} messages'
          + (f'; {len(tail_short):,} row(s) left it short for lack of room: '
             + ', '.join(f'0x{o:06X}' for o in tail_short[:6]) if tail_short else ''))

    if not a.out:
        return 0 if applied == len(rs) else 1
    pathlib.Path(a.out).write_bytes(bytes(data))

    if a.fix_edc:
        if not EDCRE.exists():
            raise SystemExit(f'edcre missing at {EDCRE}')
        up = subprocess.run([str(EDCRE), '-k', '-s', '230', a.out],
                            capture_output=True, text=True)
        out = (up.stdout or '') + (up.stderr or '')
        t = subprocess.run([str(EDCRE), '-t', '-k', '-s', '230', a.out],
                           capture_output=True, text=True)
        tout = (t.stdout or '') + (t.stderr or '')
        ok = 'already contain valid ECC/EDC' in tout and 'Found invalid EDC/ECC' not in tout
        print(f'  edcre: {"PASS" if ok else "FAIL"} | updated={("Updated EDC/ECC" in out)}')
        for line in out.strip().splitlines()[-3:]:
            print('   ', line)

    if a.verify:
        chk = pathlib.Path(a.out).read_bytes()
        # ---- ABORT REPORTER (2026-12-01): a slot error must be DIAGNOSABLE, not a puzzle ------------
        # The old loop printed the first 20 lines and an error count and stopped there, so a systemic
        # defect (126 slots, one cause) looked like 126 separate mysteries, and the first question -
        # "which other row wrote over this offset?" - took minutes of manual cross-referencing
        # (measured on `0x47747E`). Every failure is now written to a TSV with the byte found, the
        # byte expected, the owning row's first bytes and EVERY other row whose span covers that
        # offset, plus a reason histogram on stdout.
        spans = sorted((int(r['off']), L.raw_end(body_start(chk, int(r['off'])), int(r['n'])), int(r['off']))
                       for r in rs if r.get('n'))
        span_starts = [s[0] for s in spans]
        fails = []
        errs = 0

        def owners(off, skip):
            """rows whose span covers `off`, excluding the row itself"""
            out = []
            i = bisect.bisect_right(span_starts, off) - 1
            while i >= 0:
                s0, s1, so = spans[i]
                if s1 > off:
                    if so != skip:
                        out.append(so)
                    break
                i -= 1
            for s0, s1, so in spans[i + 1:]:
                if s0 > off:
                    break
                if s1 > off and so != skip:
                    out.append(so)
            return sorted(set(out))[:6]

        for r in rs:
            off, n, body = r['off'], r['n'], r['body']
            kind = 'marker-less' if r.get('mk') == 0 else 'record'
            if n is None:
                errs += 1
                fails.append(dict(offset=off, n=0, kind=kind, reason='no slot', byte_found=chk[off],
                                  expected=0, body_head=body[:6].hex(' '), owners=owners(off, off)))
                continue
            mk = r.get('mk', 1 if chk[off] == 0x1E else 0)
            if mk and chk[off] != 0x1E:
                errs += 1
                fails.append(dict(offset=off, n=n, kind=kind, reason='marker lost',
                                  byte_found=chk[off], expected=0x1E,
                                  body_head=body[:6].hex(' '), owners=owners(off, off)))
                continue
            # Byte-exact against the SAME function the writer used: the tail is no longer "pad the
            # rest", it is "the pristine end run, then pad", so a bespoke expectation here would drift
            # from the writer the first time the rule changes.
            want, wkind, _short = compose(pris, off, n, body, pad_zero=a.pad_zero)
            got = L.linear(chk, off, len(want or b''))
            if want is None or got != want:
                errs += 1
                bad = next((k for k in range(min(len(got), len(want or b'')))
                            if got[k] != want[k]), None)
                fails.append(dict(offset=off, n=n, kind=kind,
                                  reason='no writable slot' if want is None else
                                         ('body mismatch' if bad is not None and bad <= len(body) else 'tail mismatch'),
                                  byte_found=got[bad] if bad is not None and bad < len(got) else -1,
                                  expected=want[bad] if bad is not None and bad < len(want) else -1,
                                  body_head=body[:6].hex(' '), owners=owners(off, off)))
        rep = pathlib.Path(a.verify_report)
        with open(rep, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write('offset\tsrc_bytes\tkind\treason\tbyte_found\texpected\tbody_head\talso_written_by\n')
            for x in fails:
                fh.write(f'0x{x["offset"]:06X}\t{x["n"]}\t{x["kind"]}\t{x["reason"]}\t'
                         f'{x["byte_found"]:#04x}\t{x["expected"]:#04x}\t{x["body_head"]}\t'
                         f'{",".join(f"0x{o:06X}" for o in x["owners"])}\n')
        hist = {}
        for x in fails:
            key = (x['reason'], x['kind'])
            hist[key] = hist.get(key, 0) + 1
        if fails:
            print(f'  ABORT REPORT -> {a.verify_report} ({len(fails)} row(s))')
            for (reason, kind), c in sorted(hist.items(), key=lambda kv: -kv[1]):
                print(f'    {c:4d} x {reason:14s} ({kind})')
            for x in fails[:12]:
                own = ','.join(f'0x{o:06X}' for o in x['owners']) or '-'
                print(f'    0x{x["offset"]:06X} {x["n"]:>3}B {x["reason"]:14s} found {x["byte_found"]:#04x}'
                      f' want {x["expected"]:#04x}  also written by {own}')
        n_ml = sum(1 for r in rs if r.get('mk') == 0)
        print(f'  verify: {"PASS" if errs == 0 else f"{errs} slot error(s)"} '
              f'({len(rs)} slots, {n_ml} marker-less, pad={"0x00" if a.pad_zero else "0x20"})')
        return 0 if errs == 0 else 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
