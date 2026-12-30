#!/usr/bin/env python3
"""Comprehensive pristine-disc untranslated-Japanese scanner.

Why this exists
---------------
Every earlier scanner had a blind spot:
  * strict_scan.py only accepts records with >= 6 kana -> misses cow barks.
  * short_record_scan.py only scans raw offsets >= 0x800000 -> misses low banks.
  * jp_string_census.py drops short/control-heavy pieces and pieces with
    <unknown>/name markers, so it reports a tiny false-positive-only JP list.
  * ui_string_scan / markerless_enumerate / outside_class_work only inspect
    their own class and trust class-specific ledgers.

This scanner deliberately starts from the pristine Track 2 bytes and the
built EN Track 2 bytes, with no address-range, minimum-length or
"must be in a ledger" filter.  It extracts candidates with independent
detectors:

  record  - every 0x1E byte whose 00-terminated body decodes cleanly
  string  - every clean token run inside every 00-terminated user-data piece
  table   - every entry in a contiguous run of clean 00-terminated entries
  sjis    - every contiguous 2+-char Shift-JIS Japanese run

The EN disc is compared at the exact same linear user-data offset.  Identical
bytes mean the pristine JP string was never changed (untranslated); changed
bytes mean the slot was touched (EN or partial).  Output is one TSV with
every candidate and a summary of untranslated-high-confidence sites.

Also performs built-in verification (pristine-side recall only):
  - every known real corpus record (messages_strict + dialogue_msg_rec) must
    be covered by a candidate;
  - known previously-missed sites (Dewgrass desc, party join, cow barks) must
    be found; their EN-side status and snapped start are reported, not required.

Revised 2026-12-16 after build/tr/jp_fullscan_audit.md: snapped text starts
(`text_off`, `start_how`), exclusion spans (dev screens, voice clips,
nontext_records, untranslated_skip), overlap-based ledger lookup incl.
dialogue_msg_rec, JP / PARTIAL / EN status on the text bytes, and a
`_distinct.tsv` with one row per distinct text + copies + a `live` column that
only a runtime read fills (tr/jp_fullscan_live.tsv).

Outputs: tr/jp_pristine_fullscan.tsv (all candidates, ~28 MB, gitignored),
         tr/jp_pristine_fullscan_high.tsv, tr/jp_pristine_fullscan_distinct.tsv.
Not a gate: it is a census.  Its `walk` starts are evidence, never a patch site.
"""
import argparse, bisect, collections, csv, math, re, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
sys.path.insert(0, str(BUILD))
import decode as D  # noqa: E402

SECTOR = 2352
HDR = 16
USER = 2048
JP_DEFAULT = ROOT / "Games" / "Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin"
EN_DEFAULT = BUILD / "t2_en_disc.bin"
OUT_DEFAULT = BUILD / "tr" / "jp_pristine_fullscan.tsv"

MARKUP = {"\\n", "{1A}", "{1B}", "{1E}"}
# Real in-string runtime placeholders are 0x10-0x19 (and 0x1F).  Other bytes
# shown as ·XX· by the decoder are opcodes/data, not transparent text.
TEXT_VAR_RE = re.compile(r"^·(1[0-9]|1F)·$")
UNKNOWN_RE = re.compile(r"^[<⟨].*[>⟩]$")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
KANA_RE = re.compile(r"[\u3040-\u30ff]")
FULL_PUNCT = set("（）、。…！？「」『』〜－・　：；＠ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ０１２３４５６７８９")
MARKUP_BYTES = {0x0D, 0x1A, 0x1B, 0x1E, 0x1C}


def make_user(raw: bytes) -> bytes:
    """Concatenate the 2048-byte user areas of every raw 2352-byte sector."""
    n = len(raw) // SECTOR
    return b"".join(raw[s * SECTOR + HDR:s * SECTOR + HDR + USER] for s in range(n))


def raw_of(lin: int) -> int:
    return (lin // USER) * SECTOR + HDR + (lin % USER)


def raw_to_lin(raw: int):
    sec, off = divmod(raw, SECTOR)
    if HDR <= off < HDR + USER:
        return sec * USER + (off - HDR)
    return None


def is_kana(c):
    return len(c) == 1 and "\u3040" <= c <= "\u30ff"


def is_kanji(c):
    return len(c) == 1 and "\u4e00" <= c <= "\u9fff"


def is_content(c):
    # Decoder emits single-character tokens for every rendered glyph
    # (kana, kanji, fullwidth punctuation, symbols). Multi-character tokens are
    # markup ({1A}, \n), runtime vars (·10·), unknown <...>, or control ·XX·.
    return len(c) == 1


def token_kind(c):
    if c in MARKUP:
        return "markup"
    if TEXT_VAR_RE.match(c):
        return "var"
    if is_content(c):
        return "content"
    return "control"


# ---------------------------------------------------------------- scoring model
def build_bigram_model():
    """Character bigram + trigram + unigram model trained on all real JP text."""
    bi = collections.Counter()
    tri = collections.Counter()
    uni = collections.Counter()

    def add_text(s):
        clean = re.sub(r"\{[0-9A-Fa-f]{2}\}|\\n|·[0-9A-Fa-f]{2}·|<[^>]*>", "", s)
        prev2 = None
        prev = None
        for ch in clean:
            if not (is_kana(ch) or is_kanji(ch)):
                prev2 = prev = None
                continue
            uni[ch] += 1
            if prev is not None:
                bi[prev + ch] += 1
            if prev2 is not None:
                tri[prev2 + prev + ch] += 1
            prev2, prev = prev, ch

    def add_tsv(path, cols, pred=None):
        p = Path(path)
        if not p.exists():
            return
        with p.open(encoding="utf-8", errors="replace") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                if pred and not pred(row):
                    continue
                for c in cols:
                    if c in row and row[c]:
                        add_text(row[c])

    add_tsv(BUILD / "dialogue_msg_rec.tsv", ["ja"])
    add_tsv(BUILD / "messages_strict.tsv", ["ja"])
    add_tsv(BUILD / "tr" / "markerless_enum.tsv", ["ja"], lambda r: r.get("status") == "EN")
    add_tsv(BUILD / "tr" / "ui_strings.tsv", ["ja"], lambda r: r.get("status") == "EN")
    add_tsv(BUILD / "tr" / "short_records.tsv", ["ja"])
    # Japanese source names known to be real item/menu strings.
    try:
        import item_names_patch as INP  # type: ignore
        for k in getattr(INP, "NAMES", {}):
            add_text(k)
    except Exception:
        pass
    return bi, tri, uni


class Scorer:
    def __init__(self):
        self.bi, self.tri, self.uni = build_bigram_model()

    def score(self, chars):
        """Fraction of adjacent kana/kanji bigrams attested >=2 in real text."""
        chars = [c for c in chars if is_kana(c) or is_kanji(c)]
        if not chars:
            return 0.0
        if len(chars) == 1:
            return 0.15 if self.uni[chars[0]] >= 5 else 0.0
        n = 0
        hit = 0
        for a, b in zip(chars, chars[1:]):
            n += 1
            if self.bi[a + b] >= 2:
                hit += 1
        sc = hit / n if n else 0.0
        # penalize strings with unseen/very rare content chars inside
        if len(chars) >= 4:
            rare = sum(1 for c in chars if self.uni[c] < 3)
            sc *= max(0.0, 1.0 - rare / len(chars))
        return sc

    def logprob(self, chars):
        """Average smoothed character trigram log-probability of kana/kanji."""
        chars = [c for c in chars if is_kana(c) or is_kanji(c)]
        if not chars:
            return -99.0
        total = sum(self.uni.values())
        V = len(self.uni) or 1
        s = 0.0
        prev2 = prev = None
        for ch in chars:
            if prev2 is not None and self.tri[prev2 + prev + ch] > 0:
                p = self.tri[prev2 + prev + ch] / max(1, self.bi[prev2 + prev])
                s += math.log(max(p, 1e-5))
            elif prev is not None and self.bi[prev + ch] > 0:
                p = self.bi[prev + ch] / max(1, self.uni[prev])
                s += math.log(max(p, 1e-5))
            else:
                p = (self.uni[ch] + 1) / (total + V)
                s += math.log(p)
            prev2, prev = prev, ch
        return s / len(chars)


# ------------------------------------------------------------- token analysis
class Analysis:
    __slots__ = ("raw", "decoded", "tokens", "chars", "n_content", "n_kanji",
                 "has_unknown", "has_control", "markup_seen", "n_name")

    def __init__(self, raw):
        self.raw = raw
        self.tokens = D.Decoder(raw).decode_range(0, len(raw))
        self.decoded = "".join(c for _, c, _ in self.tokens)
        self.chars = []
        self.n_content = 0
        self.n_kanji = 0
        self.has_unknown = False
        self.has_control = False
        self.markup_seen = 0
        self.n_name = 0
        for _, c, _ in self.tokens:
            k = token_kind(c)
            if k == "content":
                self.n_content += 1
                self.chars.append(c)
                if is_kanji(c):
                    self.n_kanji += 1
                if c == "＠":
                    self.n_name += 1
            elif k == "markup":
                self.markup_seen += 1
            elif k == "var":
                pass
            else:
                if UNKNOWN_RE.match(c):
                    self.has_unknown = True
                else:
                    self.has_control = True

    @property
    def clean(self):
        return not self.has_unknown and not self.has_control


def find_records(ujp, scorer, add):
    """Detector 1: every 0x1E head + 00-terminated record body (any length)."""
    i = ujp.find(b"\x1e")
    n = 0
    while i >= 0:
        e = ujp.find(b"\x00", i + 1, i + 901)
        if e > i + 1:
            raw = ujp[i:e]
            a = Analysis(raw)
            if a.clean and (a.n_content >= 1 or a.n_name >= 1) and len(raw) <= 901:
                add(i, e, "record", "1E", a, scorer.score(a.chars))
                n += 1
        i = ujp.find(b"\x1e", i + 1)
    return n


def iter_pieces(ujp):
    """Yield (start, end) for every non-empty 00-terminated linear user piece."""
    i = 0
    L = len(ujp)
    while i < L:
        j = ujp.find(b"\x00", i)
        if j < 0:
            j = L
        if j > i:
            yield i, j
        i = j + 1


class SimpleAnalysis:
    """Lightweight Analysis from an already-decoded token list (no re-decode)."""
    def __init__(self, raw, tokens):
        self.raw = raw
        self.tokens = tokens
        self.decoded = "".join(c for _, c, _ in tokens)
        chars = [c for _, c, _ in tokens if token_kind(c) == "content"]
        self.chars = chars
        self.n_content = len(chars)
        self.n_kanji = sum(1 for c in chars if is_kanji(c))
        self.n_name = sum(1 for c in chars if c == "＠")
        self.markup_seen = sum(1 for _, c, _ in tokens if token_kind(c) == "markup")
        self.has_unknown = False
        self.has_control = False
        for _, c, _ in tokens:
            if token_kind(c) == "control":
                if UNKNOWN_RE.match(c):
                    self.has_unknown = True
                else:
                    self.has_control = True

    @property
    def clean(self):
        return not self.has_unknown and not self.has_control


def _clean_run(tokens):
    for _, c, _ in tokens:
        if token_kind(c) == "control":
            return False
    return True


def find_strings(ujp, scorer, add):
    """Detector 2: every clean token run inside every 00-terminated piece."""
    n = 0
    for ps, pe in iter_pieces(ujp):
        piece = ujp[ps:pe]
        toks = D.Decoder(piece).decode_range(0, len(piece))
        cur = None

        def score_tokens(tk):
            chars = [c for _, c, _ in tk if token_kind(c) == "content"]
            return chars, scorer.score(chars)

        def flush(cur):
            nonlocal n
            if not cur:
                return
            start = ps + cur["start"]
            end = ps + cur["end"]
            tk = cur["tokens"]
            raw = ujp[start:end]
            chars, sc = score_tokens(tk)
            n_content = len(chars)
            if n_content < 1:
                return
            has1e = b"\x1e" in raw
            n_kanji = sum(1 for c in chars if is_kanji(c))
            n_name = sum(1 for c in chars if c == "＠")
            markup = any(b in raw for b in (0x0D, 0x1A, 0x1B))
            lp = scorer.logprob(chars)
            plen = pe - ps
            accept = False
            if has1e:
                accept = n_content >= 1
            elif n_name and n_content >= 1 and (sc >= 0.35 or n_content >= 3):
                accept = True
            elif markup and n_content >= 2 and (
                    sc >= 0.50 or (n_kanji >= 1 and sc >= 0.35) or
                    (n_kanji >= 2 and n_content >= 4 and lp >= -4.0) or
                    (n_content >= 8 and sc >= 0.30 and lp >= -3.5)):
                accept = True
            elif n_kanji >= 2 and n_content >= 3 and (sc >= 0.40 or lp >= -3.5):
                accept = True
            elif n_kanji >= 1 and n_content >= 2 and sc >= 0.50:
                accept = True
            elif n_kanji == 1 and n_content == 1 and len(raw) == 2 and end < len(ujp) and ujp[end] == 0:
                accept = True
            elif n_content >= 6 and sc >= 0.65:
                accept = True
            elif plen <= 32 and n_content >= 3 and sc >= 0.80:
                accept = True
            if accept:
                a = SimpleAnalysis(raw, tk)
                add(start, end, "string", "string", a, sc)
                n += 1
            # A lone kanji label glued to the tail of a binary/opcode run and
            # terminated by 00 is still a real entry (e.g. 前 in the battle table).
            if tk:
                p0, c0, w0 = tk[-1]
                # audit #6: the label path skipped every acceptance test; require a kanji
                # that real text uses (>= 5 times) so arbitrary byte pairs before 00 drop out
                if token_kind(c0) == "content" and is_kanji(c0) and scorer.uni[c0] >= 5:
                    s2 = ps + p0
                    e2 = s2 + w0
                    if e2 == end and e2 < len(ujp) and ujp[e2] == 0 and s2 < e2:
                        add(s2, e2, "string", "label", SimpleAnalysis(ujp[s2:e2], [tk[-1]]),
                            scorer.score([c0]))
                        n += 1
            if accept:
                # A name marker inside a larger kana/opcode blob is a reliable
                # start anchor (e.g. markerless item descriptions, party join).
                if n_name:
                    for idx, (pos, c, w) in enumerate(tk):
                        if c == "＠" and idx > 0:
                            sub_tk = tk[idx:]
                            sub_raw = ujp[ps + pos:end]
                            sub_chars, sub_sc = score_tokens(sub_tk)
                            if len(sub_chars) >= 1:
                                sa = SimpleAnalysis(sub_raw, sub_tk)
                                add(ps + pos, end, "string", "name", sa, sub_sc)
                                n += 1

        for pos, c, w in toks:
            k = token_kind(c)
            if k == "control":
                flush(cur)
                cur = None
                continue
            if cur is None:
                cur = {"start": pos, "end": pos + w, "tokens": []}
            cur["end"] = pos + w
            cur["tokens"].append((pos, c, w))

        flush(cur)
    return n


def find_tables(ujp, scorer, add):
    """Detector 3: contiguous runs of clean 00-terminated short entries."""
    n = 0
    pieces = []  # (start,end) for non-empty pieces, preserving gaps
    i = 0
    L = len(ujp)
    while i < L:
        j = ujp.find(b"\x00", i)
        if j < 0:
            j = L
        if j > i:
            pieces.append((i, j))
        i = j + 1

    good = []
    for s, e in pieces:
        if e - s > 64:
            good.append(None)
            continue
        raw = ujp[s:e]
        a = Analysis(raw)
        if not a.clean or a.n_content < 1:
            good.append(None)
            continue
        sc = scorer.score(a.chars)
        # Table entries are short clean labels; require either a well-attested
        # bigram string or a plural-char kanji/kana entry with some evidence.
        ok = (a.n_content >= 2 and sc >= 0.45) or (a.n_kanji >= 1 and a.n_content >= 2 and sc >= 0.25) or (a.n_content >= 1 and sc >= 0.55) or (a.n_content == 1 and a.n_kanji == 1) or (a.n_content == 1 and is_kana(a.chars[0]))
        good.append((s, e, a, sc) if ok else None)

    # group consecutive pieces separated by exactly one 0x00
    run = []

    def emit(run):
        nonlocal n
        if len(run) < 2:
            return
        # Require some table-level Japanese texture: average score or at least
        # one multi-content entry.  This rejects accidental runs of random data.
        mean = sum(x[3] for x in run) / len(run)
        if mean < 0.55 and not any(x[2].n_content >= 2 and x[3] >= 0.6 for x in run):
            return
        for s, e, a, sc in run:
            add(s, e, "table", "table", a, sc)
            n += 1

    for idx, item in enumerate(good):
        if item is None:
            emit(run)
            run = []
            continue
        if run and item[0] != run[-1][1] + 1:
            emit(run)
            run = []
        run.append(item)
    emit(run)
    return n


def find_sjis(ujp, scorer, add):
    """Detector 4: contiguous 2+-char Shift-JIS Japanese runs (fixed tables)."""
    pat = re.compile(rb"(?:[\x81-\x9f][\x40-\x7e\x80-\xfc]){2,}")
    n = 0
    for m in pat.finditer(ujp):
        raw = m.group(0)
        try:
            text = raw.decode("shift_jis")
        except Exception:
            continue
        if len(text) < 2:
            continue
        if not all(is_kana(c) or is_kanji(c) or c in FULL_PUNCT or c in "ー−" for c in text):
            continue
        if not any(is_kanji(c) or is_kana(c) for c in text):
            continue
        a = SimpleAnalysis(raw, D.Decoder(raw).decode_range(0, len(raw)))
        if not a.clean:
            continue
        sc = scorer.score(a.chars)
        if sc >= 0.50 and a.n_content >= 2:
            add(m.start(), m.end(), "sjis", "sjis", a, sc)
            n += 1
    return n


# ------------------------------------------------------------ text-start snap
def snap_start(raw, scorer):
    """(offset_in_span, how) of where the TEXT starts inside a candidate span.

    A span can begin with VM bytecode that happens to decode as kana (`ロゾぃ·13·…`);
    its offset is then not a text start, and patching from it overwrites operands
    (the FIELD-CAST-1 / `vm_operand` class).  Rules, in order:
      1E    - the first 0x1E box marker in the span (vm_head_scan's self-marking start)
      name  - the first `81 97` name call
      walk  - otherwise walk LEFT from the end of the span over content that is attested
              as Japanese: a char joins if its bigram with the char to its right occurs
              >= 2 times in the ledgered JP text (fullwidth punctuation always joins); a
              run that begins after markup joins on a char seen >= 5 times; a runtime var
              joins only right after `＠`.  The first rejected token ends the walk.
    Heuristic: offsets from `walk` are evidence for a human or a runtime read, not a patch site.
    """
    i1, i2 = raw.find(b"\x1e"), raw.find(b"\x81\x97")
    marks = [(x, how) for x, how in ((i1, "1E"), (i2, "name")) if x >= 0]
    if marks:
        return min(marks)
    toks = D.Decoder(raw).decode_range(0, len(raw))
    start = len(toks)      # committed start (token index)
    pending = None         # a tentatively joined token after one miss
    right = None
    k = len(toks) - 1
    while k >= 0:
        p, c, w = toks[k]
        kind = token_kind(c)
        if kind == "control":
            break
        if kind == "markup":
            hit, cand = True, True
            right_next = None
        elif kind == "var":
            # runtime digit/subst byte: real text uses them (·11· button glyph), so do bytecode
            # prefixes (·14·); it joins only if the token to its left is attested text
            hit, cand = False, True
            right_next = None
        else:
            punct = c in FULL_PUNCT or c in "ー−"
            if right is None:
                hit = punct or scorer.uni[c] >= 5 or c == "＠"
            else:
                hit = punct or right in FULL_PUNCT or scorer.bi[c + right] >= 1
            cand = hit or is_kanji(c) or scorer.uni[c] >= 5   # one unseen pair is tolerated
            right_next = c
        if hit:
            start, pending = k, None
        elif cand and pending is None:
            pending = k            # tentatively joined; a second miss in a row reverts it
        else:
            break
        right = right_next
        k -= 1
    # text does not begin with a line/page control
    while start < len(toks) and token_kind(toks[start][1]) == "markup" and toks[start][1] != "{1E}":
        start += 1
    if start >= len(toks):
        return 0, "none"
    return toks[start][0], "walk"


# ------------------------------------------------------------ exclusions
DEV_SPAN = (0x090000, 0x094000)   # raw; dev text-editor/GREP screens (notes/rules.md "Dev/GREP tool
                                  # screens"); this scan measured its strings at 0x900DD-0x93F88


def load_exclusions():
    """Raw-offset spans that are not player text, from files that already record why."""
    spans = [(DEV_SPAN[0], DEV_SPAN[1], "dev-tool screens (rules.md)")]
    clips = BUILD / "tr" / "voice_clips.tsv"
    if clips.exists():
        for r in csv.DictReader(clips.open(encoding="utf-8"), delimiter="\t"):
            sec, n = int(r["sector"]), int(r["length"])
            spans.append((sec * SECTOR, (sec + n) * SECTOR, f"voice clip LBA {r['lba']} (voice_clips.tsv)"))
    nt = BUILD / "tr" / "nontext_records.tsv"
    if nt.exists():
        for ln in nt.read_text(encoding="utf-8").splitlines():
            f = ln.split("\t")
            if ln.startswith("#") or len(f) < 2:
                continue
            o = int(f[0], 16)
            spans.append((o, o + max(1, int(f[1])), "nontext_records.tsv"))
    sk = BUILD / "tr" / "untranslated_skip.tsv"
    if sk.exists():
        for r in csv.DictReader(sk.open(encoding="utf-8"), delimiter="\t"):
            o = int(r["offset"], 16)
            spans.append((o, o + 1, "untranslated_skip.tsv"))
    spans.sort()
    starts = [s for s, _, _ in spans]
    maxlen = max(e - s for s, e, _ in spans)

    def why(raw_s, raw_e):
        lo = bisect.bisect_left(starts, raw_s - maxlen)
        hi = bisect.bisect_left(starts, raw_e)
        for s, e, reason in spans[lo:hi]:
            if s < raw_e and e > raw_s:
                return reason
        return ""
    return why


# --------------------------------------------------------- existing ledgers
def load_ledgers():
    intervals = []

    def add_file(name, path, offcol, lencols, headcol=None):
        """Interval = raw offset .. + head + length (the head prefix belongs to the row too)."""
        p = Path(path)
        if not p.exists():
            return
        with p.open(encoding="utf-8", errors="replace") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                v = r.get(offcol)
                if not v:
                    continue
                try:
                    raw = int(v, 16)
                    ln = int(float(r.get(headcol) or 0)) if headcol else 0
                    ln += max(int(float(r.get(c) or 0)) for c in lencols)
                except Exception:
                    continue
                lin = raw_to_lin(raw)
                if lin is None:
                    continue
                intervals.append((lin, lin + max(1, ln), name))

    add_file("messages_strict", BUILD / "messages_strict.tsv", "offset", ["src_bytes"])
    add_file("dialogue_msg_rec", BUILD / "dialogue_msg_rec.tsv", "offset", ["src_bytes"])
    add_file("markerless_enum", BUILD / "tr" / "markerless_enum.tsv", "offset",
             ["slot_bytes", "string_bytes", "body_bytes"], headcol="head")
    add_file("ui_strings", BUILD / "tr" / "ui_strings.tsv", "offset", ["src_bytes"])
    add_file("short_records", BUILD / "tr" / "short_records.tsv", "offset", ["bytes"])
    add_file("outside_class", BUILD / "tr" / "outside_class_slots.tsv", "offset", ["slot_len"])
    intervals.sort()
    starts = [x[0] for x in intervals]
    maxlen = max((e - s for s, e, _ in intervals), default=0)

    def owner(lin, lin_end):
        """Every ledger whose interval OVERLAPS [lin, lin_end) (audit #3: was start-only,
        16-entry lookback, +8 slop, and dialogue_msg_rec missing)."""
        lo = bisect.bisect_left(starts, lin - maxlen)
        hi = bisect.bisect_left(starts, lin_end)
        names = sorted({nm for s, e, nm in intervals[lo:hi] if s < lin_end and e > lin})
        return "+".join(names) or "UNLEDGERED"

    return owner


def verify_known(cands):
    """Recall fixture, measured on the PRISTINE side only. Returns (ok, lines).

    Fails only when the scanner MISSES a known site (no candidate holds its fragment) or a
    corpus record start is uncovered.  The EN-side status of a known site is reported, never
    required: translating one of them must not turn this scanner red (audit 2026-12-16 #1).
    The snapped text start is compared with the fixture offset and reported (exact / delta).
    """
    lines = []
    ok = True
    # Build per-start index for coverage; a candidate may span the target.
    ivals = sorted(cands.keys())
    ivals = [(s, e) for (s, e), r in sorted(cands.items()) if r["status"] in ("JP", "PARTIAL", "EN", "NO_EN")]
    starts = [x[0] for x in ivals]

    def covering(lin):
        i = bisect.bisect_right(starts, lin) - 1
        # walk back while intervals could still cover lin (bounded)
        checked = 0
        while i >= 0 and checked < 2000:
            s, e = ivals[i]
            if s <= lin < e:
                return (s, e)
            checked += 1
            i -= 1
        return None

    for label, path, pred, headcol in [
        ("messages_strict", BUILD / "messages_strict.tsv", None, None),
        ("dialogue_msg_rec", BUILD / "dialogue_msg_rec.tsv", None, None),
        ("ui_strings(EN)", BUILD / "tr" / "ui_strings.tsv", lambda r: r.get("status") == "EN", None),
        ("markerless(EN)", BUILD / "tr" / "markerless_enum.tsv", lambda r: r.get("status") == "EN", "head"),
        ("short_records(EN)", BUILD / "tr" / "short_records.tsv", lambda r: r.get("status") == "EN", None),
    ]:
        missing = 0
        total = 0
        examples = []
        with open(path, encoding="utf-8", errors="replace") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                if pred and not pred(r):
                    continue
                try:
                    raw = int(r["offset"], 16)
                    if headcol and r.get(headcol):
                        raw += int(r[headcol])
                except Exception:
                    continue
                lin = raw_to_lin(raw)
                if lin is None:
                    continue
                total += 1
                if covering(lin) is None:
                    missing += 1
                    if len(examples) < 5:
                        examples.append(r.get("offset"))
        lines.append(f"verify {label}: {total - missing}/{total} covered; missing={missing}" + (f" e.g. {examples}" if examples else ""))
        if missing and label in ("messages_strict", "dialogue_msg_rec"):
            ok = False

    known_sites = [
        (0x132CE4, "ひかりのつゆくさ", "Dewgrass item description"),
        (0x2F56FB, "旅の仲間に加わった", "party-join line"),
        (0x2759BF, "モー", "cow bark (low bank)"),
        (0x2759C7, "モォー", "cow bark (low bank)"),
        (0x2D1865, "モー", "cow bark (low bank copy)"),
        (0x2D186D, "モォー", "cow bark (low bank copy)"),
        (0x4D3918, "モー", "cow bark (low bank copy)"),
        (0x131F98, "ＨＰ全回復", "untranslated magic description copy"),
        (0x262B4E, "お元気ですか", "playable-char greeting record"),
        (0x2AC236, "占い師が", "Kabachi village record"),
        (0x440C81, "上の溶岩", "lava prompt record"),
        (0x642D21, "ううーん", "short interjection record"),
        (0x7F0D25, "ププ", "short FX/noise record"),
        (0x281151, "ププ", "short FX/noise record copy"),
        (0x25036E, "バックアップＲＡＭ", "boot backup-RAM warning (code-prefixed)"),
        (0x7D7466, "セイドンの親子", "Tarla village advance line"),
        (0xB125A1, "邪悪の軍団", "evil army ambush line"),
        (0x3AD6CD, "温泉の薬", "hot-spring medicine line"),
        (0xB287BB, "ふっと", "snap-out-of-it line"),
        (0x45B24C, "ここでは", "cannot-use-here line"),
        (0x130639, "つかえない", "cannot-use-now line"),
        (0x12E5FF, "つかえない", "cannot-use-now line copy"),
        (0x0841D5, "法により", "legalWarning line"),
        (0x888F28, "プピ", "short squeak record"),
        (0x12A464, "エフェクトに変わります", "music-room UI entry"),
        (0x12A471, "カーソルの上下", "music-room help text"),
        (0x376200, "子供の泣き声", "child-crying inline line"),
        (0xB5D2B, "前", "battle UI single-kanji label"),
        (0xB5D2E, "後", "battle UI single-kanji label"),
        (0xB5D31, "横", "battle UI single-kanji label"),
        (0xB6C93, "道具", "menu label behind control bytes"),
    ]
    for raw, frag, desc in known_sites:
        lin = raw_to_lin(raw)
        # Prefer an exact-start candidate; otherwise any covering candidate.
        hits = [(s, e) for (s, e), r in cands.items()
                if s <= lin < e and frag in r["decoded"]]
        if not hits:
            lines.append(f"verify KNOWN {hex(raw)} MISSED ({desc})")
            ok = False
            continue
        # prefer a candidate whose SNAPPED text start is the fixture offset
        hits.sort(key=lambda se: (cands[se]["text_start"] != lin, se[0] != lin, se[0], se[1]))
        key = hits[0]
        v = cands[key]
        ts = v["text_start"]
        where = "exact" if ts == lin else f"delta={ts - lin:+d}"
        lines.append(f"verify KNOWN {hex(raw)} {desc}: text_start={hex(raw_of(ts))} {where} "
                     f"(span {hex(raw_of(key[0]))}, {v['start_how']}) EN-status={v['status']} "
                     f"text={v['text'][:60]!r}")
    return ok, lines


def D_text(buf, s, e):
    return "".join(c for _, c, _ in D.Decoder(buf[s:e]).decode_range(0, e - s))


def make_ja_column(text):
    return text.replace("\t", " ").replace("\n", "\\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jp", default=str(JP_DEFAULT))
    ap.add_argument("--en", default=str(EN_DEFAULT))
    ap.add_argument("--out", default=str(OUT_DEFAULT))
    ap.add_argument("--max-write", type=int, default=0, help="limit rows written for debug")
    args = ap.parse_args()

    t0 = time.time()
    jp_raw = Path(args.jp).read_bytes()
    en_raw = Path(args.en).read_bytes()
    ujp = make_user(jp_raw)
    uen = make_user(en_raw)
    scorer = Scorer()
    print(f"loaded JP user={len(ujp):,} EN user={len(uen):,} model={time.time()-t0:.1f}s")

    cands = collections.OrderedDict()
    count = collections.Counter()

    def add(start, end, detector, anchor, a, sc):
        if start >= end:
            return
        key = (start, end)
        rec = cands.get(key)
        if rec is None:
            rec = {
                "start": start,
                "end": end,
                "detectors": set(),
                "anchors": set(),
                "raw": a.raw,
                "decoded": a.decoded,
                "score": sc,
                "lp": scorer.logprob(a.chars),
                "n_content": a.n_content,
                "n_kanji": a.n_kanji,
                "n_name": a.n_name,
                "chars": list(a.chars),
            }
            cands[key] = rec
        rec["detectors"].add(detector)
        rec["anchors"].add(anchor)
        if sc > rec["score"]:
            rec["score"] = sc
        count[detector] += 1

    t = time.time()
    n_rec = find_records(ujp, scorer, add)
    print(f"record detector raw additions={n_rec} ({time.time()-t:.1f}s)")
    t = time.time()
    n_str = find_strings(ujp, scorer, add)
    print(f"string detector raw additions={n_str} ({time.time()-t:.1f}s)")
    t = time.time()
    n_tab = find_tables(ujp, scorer, add)
    print(f"table  detector raw additions={n_tab} ({time.time()-t:.1f}s)")
    t = time.time()
    n_sjis = find_sjis(ujp, scorer, add)
    print(f"sjis   detector raw additions={n_sjis} ({time.time()-t:.1f}s)")
    print(f"unique candidate spans: {len(cands)}")

    # Drop SJIS-only candidates that are merely substrings of a larger
    # record/string/table candidate already emitted.
    other = sorted((s, e) for (s, e), r in cands.items() if r["detectors"] != {"sjis"})
    if other:
        ostarts = [x[0] for x in other]
        for key in list(cands.keys()):
            rec = cands[key]
            if rec["detectors"] != {"sjis"}:
                continue
            s, e = key
            i = bisect.bisect_right(ostarts, s) - 1
            drop = False
            while i >= 0 and other[i][0] <= s:
                if other[i][0] <= s and other[i][1] >= e:
                    drop = True
                    break
                # stop once intervals are far in the past
                if other[i][1] < s - 512:
                    break
                i -= 1
            if drop:
                del cands[key]
    print(f"after sjis containment prune: {len(cands)} unique spans")

    owner = load_ledgers()

    excl = load_exclusions()

    # Text start, status, exclusions + ledger annotation
    for (start, end), rec in cands.items():
        off, how = snap_start(rec["raw"], scorer)
        ts = start + off
        rec["text_start"] = ts
        rec["start_how"] = how
        tdec = D.Decoder(ujp[ts:end]).decode_range(0, end - ts)
        rec["text"] = "".join(c for _, c, _ in tdec)
        jp = ujp[ts:end]
        en = uen[ts:end] if end <= len(uen) else None
        # audit #4: identical / mostly-identical / changed, measured on the TEXT bytes
        if en is None:
            status, same = "NO_EN", 0.0
        else:
            # sameness over GLYPH bytes only: name calls (81 97 NN), markup and vars must stay
            # identical in a translation, so counting them made translated rows look PARTIAL
            glyphs = [(p, w) for p, c, w in tdec if token_kind(c) == "content" and c != "＠"]
            same = (sum(jp[p:p + w] == en[p:p + w] for p, w in glyphs) / len(glyphs)) if glyphs else 0.0
            status = "JP" if en == jp else ("PARTIAL" if same >= 0.5 else "EN")
        rec["status"] = status
        rec["same"] = same
        rec["len"] = end - start
        rec["raw_start"] = raw_of(start)
        rec["raw_text"] = raw_of(ts)
        rec["excl"] = excl(raw_of(ts), raw_of(max(ts, end - 1)) + 1)
        rec["ledger"] = owner(ts, end)
        rec["det"] = "+".join(sorted(rec["detectors"]))
        rec["anchor"] = "+".join(sorted(rec["anchors"]))

    # Confidence heuristic (does not change status; used only for summary/report)
    for rec in cands.values():
        reasons = []
        raw = rec["raw"]
        sc = rec["score"]
        nc = rec["n_content"]
        det = rec["detectors"]
        if "record" in det or b"\x1e" in raw:
            reasons.append("record")
        if b"\x81\x97" in raw or rec["n_name"]:
            reasons.append("name")
        if any(b in raw for b in (0x0D, 0x1A, 0x1B)):
            reasons.append("markup")
        if rec["n_kanji"] >= 1:
            reasons.append("kanji")
        if sc >= 0.50 and nc >= 4:
            reasons.append("score")
        if "table" in det and sc >= 0.50 and nc >= 2:
            reasons.append("table")
        hi = False
        lp = rec["lp"]
        content_chars = list(rec["chars"])
        distinct = len(set(content_chars))
        varied = nc <= 4 or (distinct >= 3 and distinct / max(1, nc) >= 0.20)
        if "record" in det:
            all_kana = nc >= 2 and all(is_kana(c) for c in content_chars)
            hi = nc >= 3 and (lp >= -5.0 or (all_kana and nc <= 16 and lp >= -5.8)) or (
                "markup" in reasons and sc >= 0.65 and nc >= 3 and lp >= -4.0)
        if rec["n_name"] and sc >= 0.45 and nc >= 2 and lp >= -3.8:
            hi = True
        if "markup" in reasons and nc >= 4 and (
                (rec["n_kanji"] >= 2 and lp >= -4.5) or (sc >= 0.65 and lp >= -3.8)):
            hi = True
        if rec["n_kanji"] >= 1 and sc >= 0.65 and nc >= 3 and lp >= -3.8:
            hi = True
        if sc >= 0.78 and nc >= 8 and lp >= -3.5:
            hi = True
        if "table" in det and sc >= 0.75 and nc >= 2 and lp >= -3.5 and (nc >= 3 or rec["n_kanji"] >= 1):
            hi = True
        if det == {"sjis"}:
            hi = False
        if len(raw) >= 5 and not any(b >= 0x80 for b in raw):
            # Low-byte-only runs are script bytecode / font tables; rendered
            # Japanese text uses multi-byte kanji or >0x80 kana/punctuation.
            hi = False
        if not varied:
            hi = False
        rec["conf"] = "high" if hi else ("medium" if ("kanji" in reasons or sc >= 0.45) else "weak")
        rec["reasons"] = "+".join(reasons) or "-"

    # Sort by linear offset for deterministic TSV
    ordered = sorted(cands.items(), key=lambda kv: (kv[0][0], kv[1]["len"]))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cols = ["offset", "text_off", "start_how", "lin", "bytes", "lin_end", "status", "same", "conf",
            "det", "anchor", "reasons", "score", "lp", "n_content", "n_kanji", "ledger", "excl",
            "ja", "raw_hex"]

    def row(start, end, rec, hexcap):
        return [
            f"0x{rec['raw_start']:08X}", f"0x{rec['raw_text']:08X}", rec["start_how"], start, rec["len"], end,
            rec["status"], f"{rec['same']:.2f}", rec["conf"], rec["det"], rec["anchor"], rec["reasons"],
            f"{rec['score']:.3f}", f"{rec['lp']:.2f}", rec["n_content"], rec["n_kanji"], rec["ledger"],
            rec["excl"], make_ja_column(rec["text"]), rec["raw"][:hexcap].hex(),
        ]

    with out.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(cols)
        for n, ((start, end), rec) in enumerate(ordered):
            if args.max_write and n >= args.max_write:
                break
            w.writerow(row(start, end, rec, 512))
    print(f"wrote {len(ordered)} rows -> {out} ({time.time()-t0:.1f}s)")

    def is_target(rec):
        return rec["status"] in ("JP", "PARTIAL") and rec["conf"] == "high" and not rec["excl"]

    outp = Path(str(out).replace(".tsv", "_high.tsv"))
    with outp.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(cols)
        for (start, end), rec in ordered:
            if is_target(rec):
                w.writerow(row(start, end, rec, 4096))
    print(f"wrote high-confidence JP rows (not excluded) -> {outp}")

    # Distinct texts: overlapping spans merged, then one row per distinct JP text byte string
    # with its copy count (audit #7).  `live` is never inferred: it is read from
    # tr/jp_fullscan_live.tsv (text_off, live, evidence) which only a runtime read may fill.
    live = {}
    lp_ = BUILD / "tr" / "jp_fullscan_live.tsv"
    if lp_.exists():
        for r in csv.DictReader(lp_.open(encoding="utf-8"), delimiter="\t"):
            live[r["text_off"].upper().replace("0X", "0x")] = (r.get("live", ""), r.get("evidence", ""))
    tgt = sorted((((rec["text_start"], e), rec) for (s, e), rec in cands.items() if is_target(rec)),
                 key=lambda x: x[0])
    merged = []   # [ts, end, best_rec]
    for (ts, e), rec in tgt:
        if merged and ts < merged[-1][1]:
            m = merged[-1]
            m[1] = max(m[1], e)
            if rec["len"] > m[2]["len"]:
                m[2] = rec
        else:
            merged.append([ts, e, rec])
    groups = collections.OrderedDict()
    for ts, e, rec in merged:
        key = ujp[ts:e]
        groups.setdefault(key, []).append((ts, e, rec))
    outd = Path(str(out).replace(".tsv", "_distinct.tsv"))
    with outd.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["text_off", "copies", "bytes", "start_how", "status", "ledger", "live", "live_evidence",
                    "ja", "copy_offsets"])
        for key, items in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[1][0][0])):
            ts, e, rec = items[0]
            to = f"0x{raw_of(ts):08X}"
            lv, ev = live.get(to, ("unmeasured", ""))
            w.writerow([to, len(items), e - ts, rec["start_how"],
                        "+".join(sorted({x[2]["status"] for x in items})),
                        "+".join(sorted({x[2]["ledger"] for x in items})), lv, ev,
                        make_ja_column(D_text(ujp, ts, e)),
                        " ".join(f"0x{raw_of(x[0]):08X}" for x in items[:24]) + (" …" if len(items) > 24 else "")])
    print(f"wrote distinct texts -> {outd}")

    # Summary
    by_status = collections.Counter(r["status"] for r in cands.values())
    by_conf_status = collections.Counter((r["conf"], r["status"]) for r in cands.values())
    print("status counts:", dict(by_status))
    for conf in ("high", "medium", "weak"):
        print(f"  {conf:6s}:", dict((s, by_conf_status[(conf, s)]) for s in ("JP", "PARTIAL", "EN", "NO_EN")))
    hi_jp = [r for r in cands.values() if r["status"] in ("JP", "PARTIAL") and r["conf"] == "high"]
    print(f"high-confidence JP/PARTIAL rows={len(hi_jp)}; excluded={sum(1 for r in hi_jp if r['excl'])} "
          f"{dict(collections.Counter(r['excl'].split(' (')[0] for r in hi_jp if r['excl']))}")
    print(f"targets: rows={len(tgt)} merged spans={len(merged)} distinct texts={len(groups)} "
          f"UNLEDGERED distinct={sum(1 for v in groups.values() if all(x[2]['ledger'] == 'UNLEDGERED' for x in v))}")
    print("text start rule (targets):", dict(collections.Counter(r["start_how"] for _, r in tgt)))

    ok, vlines = verify_known(cands)
    for ln in vlines:
        print(ln)
    print("VERIFY:", "PASS" if ok else "FAIL")
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
