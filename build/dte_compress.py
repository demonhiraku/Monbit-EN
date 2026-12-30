"""DTE (digraph) compression for Monbit English text.

Adapted from Tengai Makyou Ziria's scriptbuilder (tenma_scriptbuild.cpp, the
`generateCompressionDictionary` / `applyDictionaryEntry` pair) and its HuC6280 decoder
(main.s `doDteLookup`). The scheme: a global 2-byte dictionary — each code byte expands to
exactly two ASCII bytes. A message is compressed *in place* (its compressed bytes still sit in
the fixed `src_bytes` slot), so no pointer table or disc layout changes.

Byte semantics (Monbit, ASCII text engine):
   0x00      = message terminator        (never compressed)
   0x0D      = newline                   (never compressed)
   0x20-0x7E = literal ASCII             (the compressible alphabet)
   0xA0-0xFF = 96 dictionary codes       (each -> 2 ASCII bytes; 0x80-0x9F is the pump's kanji path)

Dictionary codes start at 0xA0, not 0x80: the pump's byte dispatch keeps 0x80-0x9F as the two-byte
SJIS kanji lead path, so the decoder's range is 0xA0-0xF7 (Ziria used 0x68-0xDF because its text
alphabet sits at 0x08-0x67 and it has no kanji path).

Usage:
  python build/dte_compress.py --work <offset,src_bytes,en TSV> --out-dict build/dte_table.bin \
      --out <compressed TSV> [--verify]

NOTE: `main()` is dictionary EXPLORATION only - never a build input. Release bytes come from
`build/dte_fit.py` + `encode_body_min`.
"""
import argparse
import pathlib
import re
import sys
from collections import Counter

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))

CODE_LO = 0xA0          # first dictionary code (0x80-0x9F is the pump's SJIS kanji-lead path)
CODE_HI = 0xFF          # last  (0xA0..0xFF = 96 codes). NOTE: $F8-$FF are NOT empty in the JP image -
                        # measured 2026-12-01: 1,722 such bytes inside the 17,197 corpus slots. Claiming
                        # them is safe only because every one of those slots is rewritten, and because
                        # untranslated_scan treats $F8-$FF as residue (it only exempts $A0-$F7).
CONTROL = {0x00, 0x0D, 0x1A, 0x1B, 0x1E}   # never part of a compressible pair

# Only plain printable ASCII may live inside a dictionary code. This is Ziria's `isCompressible`
# rule (tenma_scriptbuild.cpp: every byte of the entry must be a text char, never an op):
#   * 0x00/0x0D/0x1A/0x1B/0x1E are structure/markup — a code must never swallow them, and no code
#     may straddle a newline;
#   * 0x01..0x1F are the engine's single-byte glyph codes (0x10-0x19 = ０..９, the runtime-variable
#     tails, e.g. `@\x10`), so they stay literal;
#   * 0x40 '@' is the name-marker lead: the pump substitutes the byte that *follows* it, so neither
#     the '@' nor the byte right after it may be hidden inside a code.
PAIRABLE = frozenset(range(0x20, 0x7F)) - {0x40}


def pair_ok(prev, a, b):
    """May (a,b) become one dictionary code, given the byte before it (`prev`, None at body start)?"""
    return a in PAIRABLE and b in PAIRABLE and prev != 0x40


def _normalize(en: str) -> str:
    """Normalise an `en` field the way reinsert.py encodes it: smart quotes -> ASCII,
    `·NN·` runtime-variable markers -> `[NN]`, then drop any stray non-ASCII (MT leaks)."""
    for a, b in (('\u2019', "'"), ('\u2018', "'"), ('\u201c', '"'), ('\u201d', '"'),
                 ('\u2026', '...'), ('\u2013', '-'), ('\u2014', '-'), ('\u00a0', ' '),
                 ('\uff20', '@'), ('\u00e9', 'e'), ('\u00b7', '\u00b7')):
        en = en.replace(a, b)
    en = re.sub(r'\u00b7(\d+)\u00b7', r'[\1]', en)   # ·10· -> [10]
    en = en.encode('ascii', 'ignore').decode()        # drop remaining non-ASCII
    return en


def enc_body(text: str) -> bytes:
    """Mirror reinsert.enc_body: \\n and | -> 0x0D, {1E} -> 0x1E page break, drop {1A}/{1B}/{0D}, [hex] raw."""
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
                out.append(0x1E)          # page break (1 B at a line start, 2 B mid-line: enc_body
                                      # writes the 0x0D the engine needs - it does not
                                      # reset the pen on 0x1E)
                i = j + 1
                # mirror reinsert.enc_body: swallow the whole run of newlines after the token
                while i < len(text):
                    if text.startswith('\\n', i):
                        i += 2
                    elif text[i] == '|':
                        i += 1
                    elif text[i] == '{':
                        # markup is zero bytes but it BREAKS the newline run: `{1E}\n{1A}\n` otherwise
                        # keeps the second newline as 0x0D and the new box opens with a blank line.
                        # Both encoders must agree here - the fitter writes the hex that is written
                        # into the image, so patching only reinsert fixed nothing (measured
                        # 2026-11-29: 5 rows still failed the 0x0D 0x1E 0x0D gate).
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
            out.append(0x0D); i += 1; continue
        if text.startswith('\\n', i):
            out.append(0x0D); i += 2; continue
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
                    # code byte, substituted at draw time in the pump (`$75DF`: `cmp #$81 / cmp #$97`).
                    # ASCII '@' (0x40) is NOT a marker - the pump draws it literally, which is why
                    # `@[11]` rendered as "@1" (measured live 2026-11-29).
                    out.extend(b'\x81\x97')
                    out.extend(raw)
                    i = j + 1
                    continue
        if text[i] == '@' and i + 1 < len(text) and text[i + 1] in 'MQDS':
            # Named runtime markers are spelled @M/@Q/@D/@S in the drafts; the JP stores them as the
            # full-width ＠ (`81 97`) plus the SJIS FULL-WIDTH letter (`82 6C` = Ｍ, `82 72` = Ｓ).
            # Note the full-width form: 'M'.encode('cp932') is just 0x4D (ASCII), which draws literally.
            # @S was MISSING until 2026-11-30: a draft saying "@S used" encoded as ASCII `40 53` and drew
            # the two characters "@S" on screen, so a translator working around it substituted @M instead -
            # which silently swapped the player-name token into a slot that never had one (JP `81 97 82 72`).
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
                    out.extend(raw); i = j + 1; continue
        c = ord(text[i])
        if c > 0x7F:
            raise ValueError(f'non-ASCII {text[i]!r} in: {text!r}')
        out.append(c); i += 1
    return bytes(out)


def read_rows(path):
    p = pathlib.Path(path)
    rows = []
    for ln, line in enumerate(p.read_text(encoding='utf-8', errors='replace').splitlines()):
        if not line.strip():
            continue
        f = line.split('\t')
        if ln == 0 and f[0].lower().startswith('offset'):
            continue
        if len(f) < 3:
            continue
        off, n, en = int(f[0], 0), int(f[1]), _normalize(f[2])
        rows.append(dict(off=off, n=n, en=en, body=enc_body(en)))
    return rows


def _count_pairs(seqs):
    pc = Counter()
    for s in seqs:
        for i in range(len(s) - 1):
            prev = s[i - 1] if i else None
            a, b = s[i], s[i + 1]
            if not pair_ok(prev, a, b):
                continue
            if a >= CODE_LO or b >= CODE_LO:
                continue
            pc[(a, b)] += 1
    return pc


def build_dictionary(bodies, n_codes=120, min_uses=3):
    """Iterative greedy: repeatedly replace the most-frequent 2-byte pair. Returns
    list of (code, b1, b2) and the compressed bodies (bytearrays)."""
    seqs = [bytearray(b) for b in bodies]
    entries = []
    for i in range(n_codes):
        pc = _count_pairs(seqs)
        if not pc:
            break
        (a, b), c = pc.most_common(1)[0]
        if c < min_uses:
            break
        code = CODE_LO + i
        entries.append((code, a, b))
        for s in seqs:
            out = bytearray()
            j = 0
            while j < len(s):
                prev = s[j - 1] if j else None
                if (j < len(s) - 1 and s[j] == a and s[j + 1] == b
                        and pair_ok(prev, s[j], s[j + 1])):
                    out.append(code); j += 2
                else:
                    out.append(s[j]); j += 1
            s[:] = out
    return entries, seqs


def dict_table(entries):
    """Flatten entries into the 2-byte-per-code lookup table the decoder reads (192 B = 96 codes as shipped)."""
    table = bytearray()
    for code, b1, b2 in entries:
        table += bytes((b1, b2))
    return bytes(table)


def expand(body: bytes, table: bytes) -> bytes:
    """Decode a compressed body using the flat 2-byte table (verification / offline)."""
    out = bytearray()
    for c in body:
        if CODE_LO <= c <= CODE_LO + len(table) // 2 - 1:
            idx = (c - CODE_LO) * 2
            out.append(table[idx])
            out.append(table[idx + 1])
        else:
            out.append(c)
    return bytes(out)


def encode_body(body, table):
    """Canonical encoder: greedy left-to-right over the flat 2-byte table.

    NOTE: this does NOT avoid codes at a line start. Forcing that here costs one byte per line and
    makes the fitter re-cut 682 records (it drops whole clauses rather than a character), so the
    line-start rule is applied by `build/fix_line_starts.py` AFTER the fit: it expands a line-initial
    code only where the slot has the byte to spare, and leaves the rest as they are.

    It is the exact inverse of `expand`, so `expand(encode_body(b)) == b` for any body. It applies
    `pair_ok`, so no code ever covers a control byte, a single-byte glyph code, or the byte after an
    '@' name marker.

    WARNING - the FITTER does not use this function. `dte_fit.encoder()` measures with
    `encode_body_min`, which also keeps a DTE code out of a line start (the engine's line-start path
    draws such a byte as the marker glyph). Measured 2026-12-01: 13,558 of the 17,197 shipped rows
    encode differently under the two, so a patcher that predicts its own bytes with `encode_body`
    and compares them to the image will disagree ~79 % of the time (that is what broke
    `ui_msg_patch.py`). Either encode with `encode_body_min`, or - better - compare through
    `expand(body, table)`.
    """
    pair2code = {}
    for k in range(len(table) // 2):
        pair2code.setdefault((table[2 * k], table[2 * k + 1]), CODE_LO + k)
    out = bytearray()
    i, L = 0, len(body)
    while i < L:
        # A runtime marker is ATOMIC: 81 97 + code (3 B) or 81 97 82 xx (4 B, the named forms).
        # No DTE pair may START inside it — the tail byte of 82 6C is 'l' and would otherwise pair
        # with the following ASCII char, swallowing the marker's second half (measured 2026-11-29).
        if body[i] == 0x81 and i + 1 < L and body[i + 1] == 0x97:
            ml = 4 if (i + 2 < L and body[i + 2] == 0x82) else 3
            ml = min(ml, L - i)
            out += body[i:i + ml]
            i += ml
            continue
        if i + 1 < L:
            prev = body[i - 1] if i else None
            c = pair2code.get((body[i], body[i + 1]))
            if c is not None and pair_ok(prev, body[i], body[i + 1]):
                out.append(c)
                i += 2
                continue
        out.append(body[i])
        i += 1
    return bytes(out)


def encode_body_min(body, table):
    """Shortest encoding that keeps every line start a literal (no code as the first byte of a line).

    Greedy left-to-right can be one byte worse than optimal when a code sits at a line start: forcing
    the first character to a literal can shift the pairing for the rest of the line, and a shifted
    pairing sometimes saves that byte back (e.g. [th][at] -> [t][ha][t] is the same length when both
    "ha" and "th" are in the dictionary). A 1-D DP over positions gives the true minimum, so the rows
    whose slot is exactly full get a chance to satisfy the constraint instead of staying broken.

    Returns bytes, or None when the body cannot be encoded at all (never happens for our alphabet).
    """
    pair2code = {}
    for k in range(len(table) // 2):
        pair2code.setdefault((table[2 * k], table[2 * k + 1]), CODE_LO + k)
    L = len(body)
    best = [0] * (L + 1)          # best[i] = bytes needed for body[i:]
    pick = [None] * L             # (token_len, code_or_None)
    for i in range(L - 1, -1, -1):
        # Runtime markers are atomic atoms: 81 97 + code (3 B) or 81 97 82 xx (4 B). Jumping the
        # whole marker stops the DP from starting a pair inside it (the 'l' of 82 6C would pair
        # with the next ASCII char and swallow the marker's second half).
        if body[i] == 0x81 and i + 1 < L and body[i + 1] == 0x97:
            ml = 4 if (i + 2 < L and body[i + 2] == 0x82) else 3
            ml = min(ml, L - i)
            pick[i] = (ml, None)
            best[i] = ml + best[i + ml]
            continue
        line_start = i == 0 or body[i - 1] in (0x0D, 0x1E)
        one = 1 + best[i + 1]
        pick[i] = (1, None)
        if not line_start and i + 1 < L:
            prev = body[i - 1] if i else None
            c = pair2code.get((body[i], body[i + 1]))
            if c is not None and pair_ok(prev, body[i], body[i + 1]):
                two = 1 + best[i + 2]
                if two < one:                    # strictly better: keep the code
                    pick[i] = (2, c)
                    one = two
        best[i] = one
    out = bytearray()
    i = 0
    while i < L:
        n, c = pick[i]
        if c is not None:
            out.append(c)
        else:
            out += body[i:i + n]        # raw token: one byte, or a whole marker (3/4 B)
        i += n
    return bytes(out)


def main():
    """Dictionary EXPLORATION only - never a build input.

    Release bytes come from `dte_fit` + `encode_body_min`; this tool's job is to show what a rebuild
    of the dictionary from the current corpus would buy, and every number it prints (and the `--out`
    hex) is re-encoded through `encode_body_min` so it matches the release encoder, not
    `build_dictionary`'s unguarded `seqs`.
    """
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', required=True, help='TSV: offset, src_bytes, en')
    ap.add_argument('--out-dict', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--codes', type=int, default=96)   # 96 = the shipped table ($A0-$FF); 88 was the pre-session-12 size
    ap.add_argument('--verify', action='store_true')
    a = ap.parse_args()

    rows = read_rows(a.work)
    bodies = [r['body'] for r in rows]
    raw_total = sum(len(b) for b in bodies)

    entries, _ = build_dictionary(bodies, n_codes=a.codes)
    table = dict_table(entries)
    # EXPLORATION ONLY - never a build input. `build_dictionary`'s seqs have no atomic-marker rule, so
    # they are NOT release bytes. Re-encode every body with the release encoder.
    seqs = [encode_body_min(b, table) for b in bodies]
    pathlib.Path(a.out_dict).write_bytes(table)

    comp_total = sum(len(s) for s in seqs)
    print(f'{len(rows)} messages; {len(entries)} dict codes')
    print(f'raw {raw_total} B -> compressed {comp_total} B '
          f'({comp_total / raw_total * 100:.1f}%, saves {(raw_total - comp_total) / raw_total * 100:.1f}%)')

    # per-message budget check
    over = [(r, len(s)) for r, s in zip(rows, seqs) if len(s) > r['n']]
    print(f'{len(over)} messages over their src_bytes slot'
          + (f', total overflow {sum(clen - r["n"] for r, clen in over)} B' if over else ''))

    # write compressed TSV: offset, src_bytes, compressed_hex
    with open(a.out, 'w', encoding='utf-8') as f:
        f.write('offset\tsrc_bytes\thex\n')
        for r, s in zip(rows, seqs):
            f.write(f'0x{r["off"]:06X}\t{r["n"]}\t{s.hex()}\n')

    if a.verify:
        bad = 0
        for r, s in zip(rows, seqs):
            if expand(bytes(s), table) != r['body']:
                print(f'  ROUND-TRIP FAIL 0x{r["off"]:06X}')
                bad += 1
        print(f'round-trip: {"PASS" if bad == 0 else f"{bad} FAIL"}')


if __name__ == '__main__':
    main()
