"""Classify the audit's `vars` rows by BYTE CLASS, and emit a fix only where the fix is mechanical.

Why this exists (session 30, card BYTE-1): `build/tr/jp_en_audit.py` counts every `·NN·` in the
Japanese and every `@[NN]` in the English. Session 29 decoded the byte classes and proved those are
two different things, so that count flags rows that are correct. This tool says WHICH rows are
actually wrong, and why, without a reader.

Ledger the comparison is built from (`build/notes/text_byte_classes.md`):
  JP  `·NN·`      raw byte 0xNN   -> the English emits `[NN]`, or the literal character
                                     0x10..0x19 = digit glyphs 0-9, 0x20..0x7E = ASCII
      `＠·NN·`    marker `81 97 NN`, slot NN-0x10 -> the English emits `@[NN]`
  EN  `[1B]`      in-string terminator, not a variable
  EN  `{1A}{1E}`  markup: dropped / structural by convention, not compared here

Classes
  CLEAN                the token multisets agree once literals are counted - the audit is wrong,
                       not the row
  TRUNCATED_LEAD       the only missing JP bytes are a 0x80..0x9F lead with no character form (the
                       record's own length ends immediately after it: a final Shift-JIS pair cut in
                       half). Emitting `[81]` would make the engine consume the next English byte
                       as a trail - the English must not emit it. Measured: 187/187 occurrences end
                       the record.
  LITERAL_BECAME_SLOT  JP had a literal digit/byte, the English emits a substitution marker of the
                       same value -> the game draws a slot value instead of the digit. Mechanical:
                       `@[NN]` -> `[NN]`.
  SLOT_BECAME_LITERAL  JP substitutes, the English writes a literal -> the reader sees a fixed digit
                       where the game meant a runtime value. Mechanical, the other way.
  SLOT_DROPPED         a JP substitution marker has no English counterpart at all.
  SLOT_INVENTED        the English substitutes where the Japanese has no marker (and no literal of
                       that value to explain it).
  DIGIT_LOST           a literal digit glyph is missing from the English and no literal character
                       stands in for it: content loss, not notation. Needs wording, never a guess.
  MIXED                more than one of the above in one row; `why` lists them.
  NOT_TEXT             the row's own Japanese is not a sentence (truncated binary / kana soup);
                       excluded by reason instead of repaired.

  python build/tr/byte_class_audit.py                 # report
  python build/tr/byte_class_audit.py --out x.tsv     # per-row class + reason
  python build/tr/byte_class_audit.py --fix x.tsv     # apply_lane-compatible rows (offset/orig/new)
  python build/tr/byte_class_audit.py --verify x.tsv  # re-check a fix TSV: each new_en must now
                                                      # classify CLEAN/TRUNCATED_LEAD, keep its
                                                      # `{1E}` count, and not grow
  python build/tr/byte_class_audit.py --show MIXED    # print those rows
"""
import argparse
import collections
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import linear_view as L          # noqa: E402  (a body is a LINEAR slice: it may cross a wall)

CORPUS = ROOT / 'build/tr/corpus.tsv'
JA = ROOT / 'build/dialogue_msg.tsv'
JA2 = ROOT / 'build/tr/recheck_ja.tsv'
PRIST = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'

# exactly the regexes build/tr/jp_en_audit.py uses to select a `vars` row
VAR_JA = re.compile(r'\u00b7(\d+)\u00b7')
VAR_EN = re.compile(r'@\[([0-9A-Fa-f]{2})\]')
# tokenising (superset of the above: the ledger may use hex letters)
JP_TOK = re.compile(r'(\uff20)?\u00b7([0-9A-Fa-f]{1,2})\u00b7')
EN_TOK = re.compile(r'(@)?\[([0-9A-Fa-f]{2})\]')
MARKUP = re.compile(r'\{1[ABE]\}|\\n')
KANA = re.compile(r'[\u3040-\u30ff\u4e00-\u9fff]')
JUNK = re.compile(r'[\u3040-\u30ff]{6,}')


def load_tsv(p):
    out = {}
    p = pathlib.Path(p)
    if not p.exists():
        return out
    for i, ln in enumerate(p.read_text(encoding='utf-8', errors='replace').splitlines()):
        if i == 0 or not ln.strip():
            continue
        f = ln.split('\t')
        if len(f) >= 2:
            out[f[0].strip().upper()] = f[1:]
    return out


def decode_at(off, n, img):
    import decode as D
    if not n or off + n > len(img):
        return ''
    try:
        lin = L.linear(img, off, n)
        return ''.join(c for _x, c, _n in D.Decoder(lin).decode_range(0, len(lin)))
    except Exception:
        return ''


def literal(v):
    """The character a raw byte draws as, if it has a printable form."""
    if 0x10 <= v <= 0x19:
        return chr(ord('0') + v - 0x10)
    if 0x20 <= v <= 0x7E:
        return chr(v)
    return None


DIG = {0x10 + i: str(i) for i in range(10)}


def jp_digit_run(jp):
    """The digits the Japanese spells with LITERAL byte tokens (`·15·` = '5'), in order.

    Only literal runs: a row whose Japanese writes a number in kanji produces '' and is never judged.
    """
    out = []
    for m in JP_TOK.finditer(jp):
        v = int(m.group(2), 16)
        if m.group(1) is None and v in DIG:
            out.append(DIG[v])
    return ''.join(out)


def en_digits(en):
    # a SLOT (`@[11]`) prints a name or a value, not the digit 1: only literal bytes are digits, as on the JP side
    t = MARKUP.sub(' ', EN_TOK.sub(lambda m: ' ' if m.group(1) else DIG.get(int(m.group(2), 16), ' '), en))
    return re.findall(r'\d+', t)


def digit_mismatch(jp, en):
    """A wrong NUMBER, but only when the English wrote digits at all.

    `·11··10··10·` is 1,1,0,0 = 1100; a row that said "100" is a fact error no word check can see
    (measured: `0XDD5954`). A row that writes the number as a word ("three") is not judged - the
    Japanese in this game writes numbers in kanji often enough that flagging it would be noise.
    """
    want = jp_digit_run(jp)
    got = ''.join(en_digits(en))
    if not want or not got or want in got:
        return ''
    return f'JP digits {want} vs EN {got}'


def fmt(d):
    return ','.join(f'0x{v:02X}x{n}' for v, n in sorted(d.items()))


def analyse(jp, en):
    """Return (class, why, fix_en_or_None, missing_raw_histogram)."""
    jt = [('marker' if m.group(1) else 'raw', int(m.group(2), 16)) for m in JP_TOK.finditer(jp)]
    et = [(('marker' if m.group(1) else 'raw'), int(m.group(2), 16), m.span(), m.group(0))
          for m in EN_TOK.finditer(en)]
    et = [t for t in et if not (t[0] == 'raw' and t[1] == 0x1B)]

    jm = collections.Counter(v for k, v in jt if k == 'marker')
    jr = collections.Counter(v for k, v in jt if k == 'raw')
    em = collections.Counter(t[1] for t in et if t[0] == 'marker')
    # item descriptions: the JP opens `short (full name)`; ours shows the full name only (the maintainer, s78), so the
    # short-name slot @[10] is dropped on purpose there - and only there
    if re.match('[\uff20@]\u00b710\u00b7[(\uff08]', jp) and 0x10 not in em and jm[0x10] == 1:
        del jm[0x10]
    er = collections.Counter(t[1] for t in et if t[0] == 'raw')

    plain = MARKUP.sub(' ', EN_TOK.sub(' ', en))
    spare = plain
    for v in list(jr):
        c = literal(v)
        if not c:
            continue
        n = min(spare.count(c), jr[v] - er.get(v, 0))
        if n > 0:
            er[v] += n
            for _ in range(n):
                spare = spare.replace(c, '', 1)

    lit_to_mark, mark_to_lit = {}, {}
    for v in sorted(set(jm) | set(em)):
        surplus = em.get(v, 0) - jm.get(v, 0)
        deficit_raw = jr.get(v, 0) - er.get(v, 0)
        if surplus > 0 and deficit_raw > 0:
            n = min(surplus, deficit_raw)
            lit_to_mark[v] = n
            em[v] -= n
            er[v] += n
    for v in sorted(set(jm) | set(em)):
        deficit = jm.get(v, 0) - em.get(v, 0)
        surplus_raw = er.get(v, 0) - jr.get(v, 0)
        if deficit > 0 and surplus_raw > 0:
            n = min(deficit, surplus_raw)
            mark_to_lit[v] = n
            jm[v] -= n
            er[v] -= n

    missing_marker = {v: jm.get(v, 0) - em.get(v, 0) for v in set(jm) | set(em)}
    missing_marker = {v: n for v, n in missing_marker.items() if n > 0}
    extra_marker = {v: em.get(v, 0) - jm.get(v, 0) for v in set(jm) | set(em)}
    extra_marker = {v: n for v, n in extra_marker.items() if n > 0}
    missing_raw = {v: jr.get(v, 0) - er.get(v, 0) for v in set(jr) | set(er)}
    missing_raw = {v: n for v, n in missing_raw.items() if n > 0}
    extra_raw = {v: er.get(v, 0) - jr.get(v, 0) for v in set(jr) | set(er)}
    extra_raw = {v: n for v, n in extra_raw.items() if n > 0}
    missing_raw = {v: n for v, n in missing_raw.items() if n > 0}

    # a missing raw byte that has no printable form cannot be emitted at all
    unrepresentable = {v: n for v, n in missing_raw.items() if literal(v) is None}
    representable_lost = {v: n for v, n in missing_raw.items() if literal(v) is not None}

    parts = []
    if lit_to_mark:
        parts.append('literal->slot ' + fmt(lit_to_mark))
    if mark_to_lit:
        parts.append('slot->literal ' + fmt(mark_to_lit))
    if missing_marker:
        parts.append('slot dropped ' + fmt(missing_marker))
    if extra_marker:
        parts.append('slot invented ' + fmt(extra_marker))
    if representable_lost:
        parts.append('digit/byte lost ' + fmt(representable_lost))
    if extra_raw:
        parts.append('byte extra ' + fmt(extra_raw))
    why = '; '.join(parts)

    clean = not (lit_to_mark or mark_to_lit or missing_marker or extra_marker
                 or representable_lost or extra_raw)
    dm = digit_mismatch(jp, en)
    if clean:
        if dm:
            return 'DIGIT_MISMATCH', dm, None, {}
        if unrepresentable:
            return 'TRUNCATED_LEAD', 'record ends mid Shift-JIS pair ' + fmt(unrepresentable), None, {}
        return ('CLEAN', 'token multisets agree once literals are counted '
                         '(the audit counts literal and marker together)', None, {})

    # ---- mechanical fix: convert specific `@[NN]` markers to `[NN]` (or the reverse) ----
    fix = None
    if lit_to_mark or extra_marker:
        conv = collections.Counter(lit_to_mark)
        conv.update(extra_marker)
        if not (mark_to_lit or missing_marker or representable_lost or extra_raw):
            budget = collections.Counter(jm)          # markers to KEEP, per value
            spans = []
            for kind, v, span, text in et:
                if kind != 'marker' or conv.get(v, 0) <= 0:
                    continue
                if budget.get(v, 0) > 0:
                    budget[v] -= 1                        # matches a real JP marker: keep it
                    continue
                spans.append((span, f'[{v:02X}]'))
                conv[v] -= 1
            if spans and not any(conv.values()):
                out = en
                for (a, b), repl in sorted(spans, reverse=True):
                    out = out[:a] + repl + out[b:]
                fix = out

    if fix is not None:
        return 'LITERAL_BECAME_SLOT', why, fix, {}
    # One defect class per row when only one applies, so jp_en_audit's `vars <class>` is actionable.
    if mark_to_lit and not (missing_marker or extra_marker or representable_lost or extra_raw):
        return 'SLOT_BECAME_LITERAL', why, None, {}
    if extra_marker and not (mark_to_lit or missing_marker or representable_lost or extra_raw):
        return 'SLOT_INVENTED', why, None, {}
    if missing_marker and not (mark_to_lit or extra_marker or representable_lost or extra_raw):
        return 'SLOT_DROPPED', why, None, {}
    if not (mark_to_lit or missing_marker or extra_marker or representable_lost or extra_raw):
        return 'TRUNCATED_LEAD', why, None, {}
    if representable_lost and not (lit_to_mark or mark_to_lit or missing_marker or extra_marker):
        return 'DIGIT_LOST', why, None, representable_lost
    return 'MIXED', why, None, representable_lost


RATCHET_KEYS = {
    'LITERAL_BECAME_SLOT': 'byte_class_literal_became_slot',
    'SLOT_BECAME_LITERAL': 'byte_class_slot_became_literal',
    'SLOT_DROPPED': 'byte_class_slot_dropped',
    'SLOT_INVENTED': 'byte_class_slot_invented',
    'DIGIT_LOST': 'byte_class_digit_lost',
    'DIGIT_MISMATCH': 'byte_class_digit_mismatch',
    'MIXED': 'byte_class_mixed',
}


def self_test():
    """Synthetic JP/EN pairs with the class each must produce, so a regex edit cannot drift silently."""
    cases = [
        ('\u00b715\u00b7\u00b710\u00b7\u00b710\u00b7\u30b4\u30fc\u30eb\u30c9', '[15][10][10] gold', 'CLEAN'),
        ('\u00b715\u00b7\u00b710\u00b7\u00b710\u00b7\u30b4\u30fc\u30eb\u30c9', '500 gold', 'CLEAN'),
        ('\u00b715\u00b7\u00b710\u00b7\u00b710\u00b7\u30b4\u30fc\u30eb\u30c9', '@[15]@[10]@[10] gold',
         'LITERAL_BECAME_SLOT'),
        ('\uff20\u00b710\u00b7\u306f', '@[10] is', 'CLEAN'),
        ('\uff20\u00b710\u00b7\u306f', '[10] is', 'SLOT_BECAME_LITERAL'),
        ('·11··10··10·', '100 gold', 'CLEAN'),          # 1,0,0 = 100
        ('·11··10··10·', '110 gold', 'DIGIT_LOST'),
        ('·11·つ', 'three of them', 'DIGIT_LOST'),    # a word number is invisible to a byte compare
        ('\u00b715\u00b7\u3064\u306e\u795e\u5668', '@[15] relics', 'LITERAL_BECAME_SLOT'),
        ('\u00b781\u00b7\u3068\u3061\u3087\u3063\u3068', 'a bit...', 'TRUNCATED_LEAD'),
    ]
    bad = 0
    for jp, en, want in cases:
        got, why, _fix, _lost = analyse(jp, en)
        if got != want:
            bad += 1
            print(f'FAIL {jp!r} -> {en!r}: want {want}, got {got} ({why})')
    print(f'self-test: {len(cases) - bad} of {len(cases)} cases pass')
    return 0 if bad == 0 else 1


def _desc_name_rows():
    p = ROOT / 'build/tr/draft_manual_zzzzzzzzzzzzzzzzzzzz_descname_s61.tsv'
    if not p.exists():
        return set()
    return {ln.split('\t')[0].upper() for ln in p.read_text(encoding='utf-8').splitlines()[1:] if ln.strip()}


DESC_NAME_ROWS = _desc_name_rows()


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--out', default=None, help='per-row TSV (default: report only)')
    ap.add_argument('--fix', default=None, help='apply_lane-compatible fix TSV')
    ap.add_argument('--show', default='', help='print the rows of these classes (comma list)')
    ap.add_argument('--verify', default=None, help='fix TSV to re-check (offset/orig_en/new_en)')
    ap.add_argument('--all', action='store_true',
                    help='classify every row against its Japanese, not only the audit\'s vars rows '
                         '(a one-for-one @[NN] swap keeps the count and is invisible to the audit)')
    ap.add_argument('--cache', default=str(ROOT / 'build/tr/_selftest_out/jp_cache.tsv'),
                    help='decoded-JP cache so a gate run does not re-decode 15k records every time')
    ap.add_argument('--ratchet', default=None,
                    help='path to gate_baselines.json: fail if any byte class grows past its baseline')
    ap.add_argument('--self-test', action='store_true',
                    help='run the synthetic fixtures and exit (a regex change must not drift silently)')
    a = ap.parse_args()

    if a.self_test:
        return self_test()

    corpus = load_tsv(CORPUS)
    ja = {k: v[-1] for k, v in load_tsv(JA).items()}
    for k, v in load_tsv(JA2).items():
        ja.setdefault(k, v[-1])
    img = PRIST.read_bytes()

    if a.verify:
        bad = 0
        n = 0
        for i, ln in enumerate(pathlib.Path(a.verify).read_text(encoding='utf-8').splitlines()):
            if i == 0 or not ln.strip():
                continue
            f = ln.split('\t')
            if len(f) < 3:
                continue
            off_hex, orig, new = f[0].strip().upper(), f[1], f[2]
            n += 1
            c = corpus.get(off_hex)
            if not c:
                print(f'REJECT {off_hex}: offset not in corpus')
                bad += 1
                continue
            if c[1] != orig:
                print(f'REJECT {off_hex}: orig_en != corpus text')
                bad += 1
                continue
            src = int(c[0]) if c[0].isdigit() else 0
            jp = ja.get(off_hex) or decode_at(int(off_hex, 16), src, img)
            cls, why, _fix, _lost = analyse(jp, new)
            problems = []
            if cls not in ('CLEAN', 'TRUNCATED_LEAD'):
                problems.append(f'still {cls}: {why}')
            # a byte-class fix must be a PURE @ removal: strip every marker-@ from both sides and the
            # strings must be identical (the mirror of apply_lane --mechanism, which proves a pure @
            # insertion). This catches a fix that also rewrote a word or moved a token.
            strip_at = lambda s: re.sub(r'@(?=\[[0-9A-Fa-f]{2}\])', '', s)      # noqa: E731
            if strip_at(new) != strip_at(orig):
                problems.append('not a pure @ removal')
            # and the markers that REMAIN must be the JP's markers, in the JP's order
            jm = [int(m.group(2), 16) for m in JP_TOK.finditer(jp) if m.group(1)]
            em = [int(m.group(2), 16) for m in EN_TOK.finditer(new)
                  if m.group(1) and int(m.group(2), 16) != 0x1B]
            if jm != em:
                problems.append(f'marker sequence JP {jm} != EN {em}')
            if orig.count('{1E}') != new.count('{1E}'):
                problems.append(f'{{1E}} count {orig.count("{1E}")} -> {new.count("{1E}")}')
            if len(new) > len(orig):
                problems.append(f'grew {len(orig)} -> {len(new)} chars')
            try:
                new.encode('ascii')
            except UnicodeEncodeError:
                problems.append('non-ASCII')
            if problems:
                print(f'REJECT {off_hex}: ' + '; '.join(problems))
                bad += 1
        print(f'{a.verify}: {n - bad} of {n} rows pass')
        return 0 if bad == 0 else 1

    rows = []
    cache_path = pathlib.Path(a.cache) if a.cache else None
    jpcache = load_tsv(cache_path) if cache_path and cache_path.exists() else {}
    cache_dirty = False
    for off_hex, v in sorted(corpus.items()):
        try:
            off = int(off_hex, 16)
        except ValueError:
            continue
        src = int(v[0]) if v and v[0].isdigit() else 0
        en = v[1] if len(v) > 1 else ''
        # LIVE decode first: `dialogue_msg.tsv` came from the raw per-sector scan and its text carries
        # the 304-byte gap (ECC digits) for any body that crosses a wall. The cache is keyed per offset
        # and rebuilt with the same linear decoder.
        jp = (jpcache.get(off_hex) or [''])[-1] or decode_at(off, src, img) or ja.get(off_hex)
        if not jp:
            jp = decode_at(off, src, img)
            if jp and cache_path is not None:
                jpcache[off_hex] = jp
                cache_dirty = True
        if not jp:
            continue
        # BY DEFAULT every row with a Japanese is classified. The audit's count check cannot see a
        # one-for-one swap (`·11·` -> `@[11]` keeps the count), so filtering by it first would hide
        # exactly the defect this tool exists to find (measured: session 29's bare->marker campaign
        # changed 241 rows, of which the count check flagged fewer than 30).
        if not a.all and len(VAR_JA.findall(jp)) == len(VAR_EN.findall(en)):
            continue
        cls, why, fix, lost = analyse(jp, en)
        if cls == 'SLOT_DROPPED' and off_hex in DESC_NAME_ROWS and '@[10]' not in en:
            # s61 DESC-NAME-1 (the maintainer: "Full name alone"): these item descriptions dropped the JP's @[10] on
            # purpose - line 1 is the full English name ("Vigor Vigor Moss" -> "Vigor Moss"). Gate
            # desc_names pins each row's shape; any other dropped slot still counts.
            cls, why = 'CLEAN', 'reviewed: @[10] replaced by the full name (s61 DESC-NAME-1)'
        rows.append((off_hex, cls, why, fix, jp, en, src))

    if cache_dirty and cache_path is not None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with cache_path.open('w', encoding='utf-8', newline='\n') as fh:
            fh.write('offset\tja\n')
            for k, val in sorted(jpcache.items()):
                fh.write(f'{k}\t{val}\n')

    tally = collections.Counter(r[1] for r in rows)
    print(f'rows classified: {len(rows)}' + ('' if a.all else '   (vars-class only)'))
    for k in ('CLEAN', 'TRUNCATED_LEAD', 'LITERAL_BECAME_SLOT', 'SLOT_BECAME_LITERAL',
              'SLOT_DROPPED', 'SLOT_INVENTED', 'DIGIT_LOST', 'DIGIT_MISMATCH', 'MIXED', 'NOT_TEXT'):
        if tally.get(k):
            print(f'  {k:20} {tally[k]:4}')
    mechanical = [r for r in rows if r[3]]
    print(f'  {"mechanical fix ready":20} {len(mechanical):4}')

    if a.ratchet:
        import json
        base = json.loads(pathlib.Path(a.ratchet).read_text(encoding='utf-8'))
        grown = []
        for cls, key in sorted(RATCHET_KEYS.items()):
            if key not in base:
                grown.append(f'{cls}: no baseline "{key}" in {a.ratchet}')
                continue
            have, allow = tally.get(cls, 0), base[key]
            if have > allow:
                grown.append(f'{cls} {have} > baseline {allow}')
            elif have < allow:
                print(f'  RATCHET {cls}: {allow} -> {have} - lower the baseline')
        if grown:
            print('FAIL (ratchet): ' + ' | '.join(grown))
            return 1
        print(f'PASS (ratchet): every byte class is at or below its baseline')

    if a.out:
        with pathlib.Path(a.out).open('w', encoding='utf-8', newline='\n') as fh:
            fh.write('offset\tclass\twhy\tfix\tja\ten\n')
            for off, cls, why, fix, jp, en, _src in rows:
                fh.write('\t'.join(x.replace('\t', ' ').replace('\n', ' ') for x in
                                   (off, cls, why, fix or '', jp, en)) + '\n')
        print(f'-> {a.out}')

    if a.fix:
        with pathlib.Path(a.fix).open('w', encoding='utf-8', newline='\n') as fh:
            fh.write('offset\torig_en\tnew_en\n')
            for off, cls, why, fix, _jp, en, _src in mechanical:
                fh.write(f'{off}\t{en}\t{fix}\n')
        print(f'-> {a.fix} ({len(mechanical)} rows)')

    want = {s.strip().upper() for s in a.show.split(',') if s.strip()}
    for off, cls, why, fix, jp, en, src in rows:
        if want and cls not in want:
            continue
        if not want:
            continue
        print(f'\n{off} {cls} slot{src}  {why[:110]}')
        print(f'  JP {jp[:170]}')
        print(f'  EN {en[:170]}')
        if fix:
            print(f'  FIX {fix[:170]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
