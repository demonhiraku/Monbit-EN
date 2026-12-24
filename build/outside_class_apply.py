"""Write the `00`-headed OUTSIDE-CLASS: item-description records whose head byte is `00`.

WHY THIS CLASS EXISTS
  Six strings on the disc are item-description records (name + kana reading + effect line) that no
  writer can reach. Their head byte is `00` (the class's separator), not the usual `0x1E`, so
  `short_record_scan.py` treats that byte as a terminator and every record walk skips them; they are
  absent from every ledger. They sat byte-identical to the JP track while the build reported green,
  and the disc draws them as katakana junk (0xA0-0xE6 is the live DTE code space, so untranslated
  katakana paints as Latin garbage - the `junk-Latin` class).

THE FRAMING, MEASURED (2026-11-30) - AND WHY "PAD + NEXT CODE" WAS WRONG
  The first reading of `0x74BDB5` was `00 | text 27 B | F0 1B 90 20 | 00 x8 | next code`, i.e. text,
  then markup, then a pad run, then the next record. That is not what those bytes are:

    * a raw MODE1 sector is 16 B header + **2048 B user data** + 4 B EDC + **8 B reserved zeros** +
      276 B ECC, so the last user byte is at sector offset 2063 and the 4 bytes at 2064 are CHECKSUM;
    * `0x74BDB5` sits at sector offset 2037, so exactly **27 bytes** (the head + 26 text bytes) remain
      before the wall. The text ends ON the wall;
    * `F0 1B 90 20` is the sector's **EDC**. Proof: `edcre` rewrote exactly those 4 bytes when the
      sector's user data changed (`F0 1B 90 20` in the JP track, `CA 55 0B 8C` in the built disc) and
      left the next 8 bytes untouched - they are the Mode-1 RESERVED run, not pad;
    * the `00 00 00 00 00 00 00 00` the eye reads as a pad/terminator run is that reserved field, and
      what follows it is ECC P-parity, not "the next code".

  So this class has NO in-slot tail markup and NO in-slot pad. The string simply runs into the wall
  and CONTINUES at the next sector's user data start (a CD disc loads user areas contiguously, so in
  CDRAM the two halves are adjacent). Proof from the JP bytes: `0x74BDB5` ends `...装備す` and the
  next sector opens `ると{1A}防御力...` (`装備す|ると` = 装備すると); `0x7E4054` ends `...一瞬で地`
  and continues `上へ脱出できる...`; `0x7F13A7` ends `...·15·` and continues `·16·ポイントあがる`.

  That is also why these six are the pieces of descriptions that are COMPLETE and translated
  elsewhere in the same table (`0x132D77`, `0x132DE3`, `0x133384`, `0x133995` ...): those siblings
  show the correctly-written shape, `00 | <body> | 0x20 pad | 00`, all inside one user area.

  Therefore a slot here is: `slot_start = offset + head_len`, `slot_len = wall - slot_start`, and it is
  writable exactly as long as it stays inside this sector's user area. The remainder of the SAME
  string lives in the next sector and is (usually) already owned by another writer - reported, never
  silently rewritten.

WHAT THIS TOOL WRITES
  `enc_body(en)` compressed with the shipped 96-code table (`dte_fit.encoder`, i.e. the same
  line-start-safe encoder the fitter measures with, so a row that measures as fitting also renders),
  0x20-padded to `slot_len` (padding goes BEFORE a trailing 0x0D, so a padded line never becomes a
  spaced-out wrap), then read back and expanded.

  Optional `tail_len` / `tail_en`: the CONTINUATION'S first bytes at the next sector's user start
  (`wall + 304`). Only two rows use it, and only to BLANK JP residue (`tail_en` empty -> spaces) of a
  string whose sentence this row carries in full. It is refused for any span a `reinsert` row owns,
  because reinsert would overwrite it on the next build and `dte_gate` would then fail check 3.

    python build/outside_class_apply.py --measure                    # re-derive build/tr/outside_class_slots.tsv
    python build/outside_class_apply.py                              # dry run on the rec image
    python build/outside_class_apply.py --write
    python build/outside_class_apply.py --bin build/t2_en_disc.bin --write
    python build/outside_class_apply.py --write --reclaim            # re-tighten our own earlier draft
    python build/outside_class_apply.py --show                       # print written bytes + expand()

Draft columns: `offset  slot_len  en  [tail_len  tail_en]` (tail columns optional).
The draft file is named `build/tr/outside_class_draft.tsv`, NOT `draft*.tsv`: `rec_assemble.sh` step 0
merges every `build/tr/draft*.tsv` into the corpus work set, and these offsets are not corpus records,
so the merge emits `src_bytes = None` for them and `dte_fit` dies at step 1 on `int()`.
Any failure refuses the WHOLE run (exit 1, nothing written).
"""
from __future__ import annotations

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import dte_compress as D            # noqa: E402  (the authoritative encoder)
import dte_fit as F                 # noqa: E402  (the build's line-start-safe encoder)
import protected                    # noqa: E402  (boot-verified ranges a writer must never touch)
import reinsert as R                # noqa: E402  (line_width / WRAP: the gate's own measure)
from decode import Decoder, to_text  # noqa: E402  (JP decode, for the evidence columns)

SECTOR = 2352
HEADER = 16
USER = 2048
EDC = HEADER + USER               # 2064: first byte of EDC, i.e. the end of the user area
ECC_SKIP = SECTOR - EDC           # 288: EDC(4) + reserved(8) + P(172) + Q(104)
TO_NEXT_USER = ECC_SKIP + HEADER   # 304: from the EDC start to the next sector's user data

REC = ROOT / 'build/t2_en_dte_rec.bin'
JP = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
DRAFT = ROOT / 'build/tr/outside_class_draft.tsv'
SLOTS = ROOT / 'build/tr/outside_class_slots.tsv'
WROTE = ROOT / 'build/tr/outside_class_written.tsv'
FIT = ROOT / 'build/tr/en_all_rec.cfit.tsv'
MARKERLESS = ROOT / 'build/tr/draft_markerless_rec.tsv'
TABLE = ROOT / 'build/tr/dte_dict_rec96.bin'
WIDTHS = ROOT / 'build/vwf/fontwidth.bin'


# ---------------------------------------------------------------- geometry
def user_span(off: int) -> tuple[int, int]:
    """(start, end) of the 2048-byte user area holding `off`."""
    s = (off - HEADER) // SECTOR
    start = HEADER + s * SECTOR
    return start, start + USER


def wall(off: int) -> int:
    """First byte of the sector's EDC field - the end of its user data."""
    return (off // SECTOR) * SECTOR + EDC


def linear(data: bytes, off: int, nbytes: int) -> bytes:
    """The loader's view: user areas concatenated, EDC/ECC skipped."""
    out = bytearray()
    p = off
    while len(out) < nbytes:
        sec = p // SECTOR
        u0 = sec * SECTOR + HEADER
        u1 = u0 + USER
        if p < u0:
            p = u0
        if p >= u1:                    # skip EDC/ECC + the next sector's header
            p = (sec + 1) * SECTOR + HEADER
            continue
        take = min(u1 - p, nbytes - len(out))
        out += data[p:p + take]
        p += take
    return bytes(out)


def head_len(img: bytes, off: int, pris: bytes | None = None) -> int:
    """1 for a bare `00` head, 2 for `1B 00` / `1A 00`; anything else is not this class.

    `1A 00` added 2026-12-01: three wall-cut fragments (0x3A101C, 0x8BA364, 0x3DAFF4) are recorded
    one byte before an `1A` inline tag - the tag is markup drawn by the previous line, and the
    string starts after it, exactly like the `1B 00` case. Without this the class reported them
    `head is 0x1a ... not a 00-head record` and nothing could ever write that half, so the pair drew
    half JP / half English (fragment_gate.py).

    `20 00` added the same day, for the same three offsets: reinsert rewrote the PREVIOUS record and
    its shorter English padded the JP `1A` tag with `20` (measured: 0x3A101C JP `1A 00 91 e5...` ->
    built `20 00 91 e5...`, and identically at 0x8BA364). The anchor is still the previous record's
    pad + terminator and the text still starts at `off+2`, so this is the same shape - but it is only
    accepted when the PRISTINE byte proves it was an `1A` tag, never on a bare pad byte.
    """
    if img[off] == 0x00:
        return 1
    if img[off] in (0x1A, 0x1B) and img[off + 1] == 0x00:
        return 2
    if (img[off] == 0x20 and img[off + 1] == 0x00 and pris is not None
            and pris[off:off + 2] == b'\x1a\x00'):
        return 2
    return 0


def as_text(exp: bytes) -> str:
    """Render an expanded body as one TSV cell: 0x0D -> \\n, control bytes -> {XX}."""
    out = []
    for b in exp:
        if b == 0x0D:
            out.append('\\n')
        elif 0x20 <= b <= 0x7E:
            out.append(chr(b))
        else:
            out.append(f'{{{b:02X}}}')
    return ''.join(out)


def dec(b: bytes) -> str:
    d = Decoder(b)
    return to_text(d.decode_range(0, len(b)))


# ---------------------------------------------------------------- span catalogues
def load_spans(path: pathlib.Path, ncol: str = 'src_bytes') -> list[tuple[int, int]]:
    """(offset, length) rows of a TSV, used to prove a span is NOT another writer's."""
    if not path.exists():
        return []
    out = []
    for ln, line in enumerate(path.read_text(encoding='utf-8', errors='replace').splitlines()):
        f = line.split('\t')
        if ln == 0 or len(f) < 2 or not f[0].strip().lower().startswith('0x'):
            continue
        try:
            out.append((int(f[0].strip(), 16), int(f[1].strip())))
        except ValueError:
            continue
    return out


def owner_of(off: int, n: int, spans: list[tuple[int, int]]) -> str:
    """Name of the first catalogue span that intersects [off, off+n), else ''."""
    for s, ln in spans:
        if s < off + n and off < s + ln:
            return f'{s:#X}+{ln}'
    return ''


# ---------------------------------------------------------------- draft / slots io
def read_draft(path: pathlib.Path) -> list[dict]:
    rows = []
    for ln, line in enumerate(path.read_text(encoding='utf-8').replace('\r', '').splitlines()):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        f = line.split('\t')
        if f[0].strip().lower() == 'offset':
            continue
        if len(f) < 3:
            raise SystemExit(f'STOP: {path.name}:{ln + 1}: expected offset<TAB>slot_len<TAB>en'
                             f'[<TAB>tail_len<TAB>tail_en]')
        rows.append(dict(off=int(f[0].strip(), 16), n=int(f[1].strip()), en=f[2],
                         tail_n=int(f[3].strip()) if len(f) > 3 and f[3].strip() else 0,
                         tail_en=f[4] if len(f) > 4 else '', line=ln + 1))
    return rows


def read_slots(path: pathlib.Path) -> dict[int, dict]:
    if not path.exists():
        return {}
    out = {}
    for ln, line in enumerate(path.read_text(encoding='utf-8', errors='replace').splitlines()):
        f = line.split('\t')
        if ln == 0 or len(f) < 4:
            continue
        try:
            out[int(f[0], 16)] = dict(start=int(f[1], 16), n=int(f[2]))
        except ValueError:
            continue
    return out


# ---------------------------------------------------------------- encode
def encode(text: str, n: int, table: bytes, widths: bytes, comp,
           blank_ok: bool = False) -> tuple[bytes, list[str]]:
    """enc_body -> DTE -> 0x20 pad. Returns (bytes, problems).

    `blank_ok` is for the CONTINUATION span only: an empty `tail_en` means "blank this span with
    spaces", which is how a row whose sentence this slot carries in full erases JP residue that
    would otherwise draw as katakana/DTE junk after the English.
    """
    body = D.enc_body(text)
    enc = comp(body)
    if not enc:
        if blank_ok:
            return b' ' * n, []
        return b'', ['encodes to 0 bytes (a blank box)']
    if len(enc) > n:
        return enc, [f'encodes to {len(enc)} B > {n} B slot']
    pad = n - len(enc)
    # padding goes BEFORE a trailing newline: a padded line must not become a wrapped one
    out = (enc[:-1] + b' ' * pad + b'\x0d') if (pad and enc.endswith(b'\x0d')) else (enc + b' ' * pad)
    probs = []
    if b'\x00' in out:
        probs.append('body contains 0x00 (the string would end early)')
    lines = D.expand(out, table).split(b'\x0d')
    wide = [(len(l), l[:20]) for l in lines if R.line_width(l.decode('latin-1'), widths) > R.WRAP]
    if wide:
        probs.append(f'{len(wide)} display line(s) over {R.WRAP} px: {wide}')
    if len(lines) > 6:
        probs.append(f'{len(lines)} display lines (> 6 per box)')
    return out, probs


# ---------------------------------------------------------------- measure
def measure(off: int, img: bytes, pris: bytes, draft: dict | None, comp, table, widths,
            fits: list, ml: list) -> dict:
    """Slot facts for one record.

    `structural` problems make the slot UNWRITABLE (the boundary model does not hold); `fit`
    problems only mean this draft does not fit yet.
    """
    hl = head_len(img, off, pris)
    row = dict(off=off, head_bytes='', slot_start=0, slot_len=0, text_len=0, verdict='unwritable',
               jp_text='', jp_full_len=0, cont_offset='', cont_len=0, cont_owner='', cont_jp='',
               evidence='', structural=[], fit=[], body=b'', tail_body=b'', tail_n=0, tail_off=0,
               concat='')
    if not hl:
        row['structural'].append(f'head is {img[off]:#04x} at {off:#X} - not a 00-head record')
        row['evidence'] = 'head byte is not 00 / 1B 00'
        return row

    row['head_bytes'] = img[off:off + hl].hex(' ').upper()
    start = off + hl
    w = wall(off)
    row['slot_start'] = start
    row['slot_len'] = w - start
    row['text_len'] = row['slot_len']
    if row['slot_len'] <= 0:
        row['structural'].append('no room between the head and the sector wall')
        row['evidence'] = f'head at {off:#X} sits on the wall {w:#X}'
        return row

    # STRUCTURAL PROOF that `w` is the end of the user area: at a raw MODE1 sector's 2064 the layout
    # is EDC(4) + 8 RESERVED ZEROS + P(172) + Q(104). The 8 zeros are the ones that read like a pad.
    edc = img[w:w + 4]
    reserved = img[w + 4:w + 12]
    ev = [f'sector pos {start - (off // SECTOR) * SECTOR}/{SECTOR} (user data {HEADER}..{EDC})',
          f'wall {w:#X} = sector {(off // SECTOR)}+2064',
          f'EDC {edc.hex(" ").upper()} (JP track {pris[w:w + 4].hex(" ").upper()})',
          f'reserved {reserved.hex(" ").upper()}']
    if reserved != b'\x00' * 8:
        row['structural'].append(f'bytes at {w + 4:#X} are not the Mode-1 reserved zeros '
                                 f'({reserved.hex(" ")}) - the wall model does not hold')
    if edc != pris[w:w + 4]:
        ev.append('the 4 bytes after the text changed with the sector (EDC, recomputed by edcre)')

    # The slot must be a CUT: the string continues past the wall. If a 0x00 appears before it, the
    # record ends inside the sector and writing the whole span would eat its terminator.
    full = linear(pris, start, USER)
    z = full.find(b'\x00')
    row['jp_full_len'] = z if z >= 0 else -1
    if z < 0:
        row['structural'].append('no 0x00 in one sector of user data - not a terminated string')
    elif z < row['slot_len']:
        row['structural'].append(f'the string ends at +{z}, INSIDE the slot ({row["slot_len"]} B): '
                                 f'this record is not cut at the wall - wrong model/offset')
    else:
        ev.append(f'string runs past the wall ({z} B of text in total)')

    row['jp_text'] = dec(pris[start:start + row['slot_len']])
    cont_n = max(0, row['jp_full_len'] - row['slot_len'])
    row['cont_len'] = cont_n
    if cont_n:
        coff = w + TO_NEXT_USER
        row['cont_offset'] = f'{coff:#X}'
        row['cont_jp'] = dec(linear(pris, coff, cont_n))
        probe = min(cont_n, 8)
        o = owner_of(coff, probe, fits)
        if o:
            row['cont_owner'] = f'reinsert-row {o}'
        else:
            o = owner_of(coff, probe, ml)
            row['cont_owner'] = f'markerless-draft {o}' if o else 'free'
        ev.append(f'continuation at {coff:#X}+{cont_n} (next sector user start, first {probe} B '
                  f'{row["cont_owner"]})')
        deep = owner_of(coff, cont_n, fits)
        if deep and deep != row['cont_owner'].split()[-1]:
            ev.append(f'a reinsert row starts inside the continuation at {deep}')

    who = owner_of(start, row['slot_len'], fits)
    if who:
        row['structural'].append(f'slot intersects a reinsert row at {who}')

    if draft:
        row['tail_n'] = draft['tail_n']
        body, probs = encode(draft['en'], row['slot_len'], table, widths, comp)
        row['body'] = body
        row['enc_len'] = len(comp(D.enc_body(draft['en'])))
        row['fit'] += probs
        if draft['n'] and draft['n'] != row['slot_len']:
            row['fit'].append(f'draft slot_len {draft["n"]} != measured {row["slot_len"]} '
                              f'(stale draft?)')
        if draft['tail_n']:
            row['tail_off'] = w + TO_NEXT_USER
            tbody, tprobs = encode(draft['tail_en'], draft['tail_n'], table, widths, comp,
                                   blank_ok=True)
            row['tail_body'] = tbody
            row['fit'] += [f'continuation: {p}' for p in tprobs]
            if owner_of(row['tail_off'], draft['tail_n'], fits):
                row['structural'].append('continuation span is a reinsert row (another writer owns it)')

    # what the screen shows: this slot + the string's continuation. Where the draft blanks the
    # continuation, its own bytes are used; everywhere else the LIVE image is used, so this is the
    # real post-write text rather than an assumption.
    if row['body'] and row['jp_full_len'] > 0:
        concat = D.expand(row['body'], table)
        tail_n = row['tail_n']
        if tail_n:
            concat += D.expand(row.get('tail_body', b''), table)
        rest = row['jp_full_len'] - row['slot_len'] - tail_n
        if rest > 0:
            coff = w + TO_NEXT_USER + tail_n
            concat += D.expand(bytes(img[coff:coff + rest]), table)
        row['concat'] = as_text(concat)

    if row['structural']:
        row['verdict'] = 'unwritable'
    elif row['fit']:
        row['verdict'] = 'needs-shorten'
    else:
        row['verdict'] = 'fits'
    row['evidence'] = '; '.join(ev)
    return row


# ---------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--draft', default=str(DRAFT), help='offset  slot_len  en  [tail_len  tail_en]')
    ap.add_argument('--bin', default=str(REC), help='image to patch (default: the rec-stage image)')
    ap.add_argument('--jp', default=str(JP), help='pristine JP track (string + ownership reference)')
    ap.add_argument('--refusal-allow', default='build/tr/outside_refusals_allow.tsv',
                    help='offset<TAB>reason rows whose CONTINUATION is owned by another writer; only the '
                         'continuation reasons are waived, every other refusal still fails the run')
    ap.add_argument('--refusal-log', default='build/tr/outside_refusals.tsv',
                    help='every refused row with its slot, the continuation span, WHO OWNS that span '
                         'and the byte currently there (refusals are fail-closed)')
    ap.add_argument('--slots', default=str(SLOTS), help='measured slot table (cross-checked)')
    ap.add_argument('--fit', default=str(FIT), help='reinsert row set - spans this tool must not own')
    ap.add_argument('--markerless', default=str(MARKERLESS), help='marker-less draft (continuation owners)')
    ap.add_argument('--table', default=str(TABLE), help='shipped DTE table (96 codes)')
    ap.add_argument('--write', action='store_true', help='apply (default is a dry run)')
    ap.add_argument('--measure', action='store_true', help='(re)derive the slot table')
    ap.add_argument('--reclaim', action='store_true',
                    help='allow rewriting a span that already holds our own earlier output '
                         '(recorded in outside_class_written.tsv, or exactly this target)')
    ap.add_argument('--show', action='store_true', help='print the bytes written and their expand()')
    a = ap.parse_args()

    img_p = pathlib.Path(a.bin)
    img = bytearray(img_p.read_bytes())
    pris = pathlib.Path(a.jp).read_bytes()
    if len(img) < len(pris):
        raise SystemExit(f'STOP: {img_p} is {len(img):,} B, shorter than the pristine track '
                         f'({len(pris):,} B) - offsets would not line up')

    table = pathlib.Path(a.table).read_bytes()
    widths = pathlib.Path(WIDTHS).read_bytes()
    comp = F.encoder(table)
    fits = load_spans(pathlib.Path(a.fit))
    ml = load_spans(pathlib.Path(a.markerless))

    draft_p = pathlib.Path(a.draft)
    drafts = {r['off']: r for r in read_draft(draft_p)} if draft_p.exists() else {}
    if not drafts and not a.measure:
        raise SystemExit(f'STOP: {draft_p} missing or empty')

    slots = read_slots(pathlib.Path(a.slots))
    rows = []
    for off in sorted(drafts):
        rows.append(measure(off, bytes(img), pris, drafts[off], comp, table, widths, fits, ml))

    # ---- measure mode: write the evidence table and stop ----------------------
    if a.measure:
        cols = ['offset', 'slot_start', 'slot_len', 'head_bytes', 'tail_bytes', 'text_len', 'verdict',
                'jp_text', 'jp_full_len', 'cont_offset', 'cont_len', 'cont_owner', 'cont_jp',
                'en', 'enc_bytes', 'concat_en', 'evidence',
                # `offset` is the RECORDED base and on 15+3 fragments it sits on a separator
                # (`00` / `1A 00`), so it is not where the text starts. `offset_anchor` names what
                # that byte is and `text_start` (= slot_start) is the first text byte: a reader can
                # no longer translate a terminator by mistake (fragment_gate.py, 2026-12-01).
                'offset_anchor', 'text_start']
        with open(a.slots, 'w', encoding='utf-8', newline='\n') as f:
            f.write('\t'.join(cols) + '\n')
            for r in rows:
                en = drafts.get(r['off'], {}).get('en', '').replace('\t', ' ')
                f.write('\t'.join([
                    f'{r["off"]:#X}', f'{r["slot_start"]:#X}', str(r['slot_len']), r['head_bytes'],
                    ('EDC ' + img[r['slot_start'] + r['slot_len']:r['slot_start'] + r['slot_len'] + 4].hex(' ').upper()
                     + ' + reserved 00x8 + ECC (not slot bytes)') if r['slot_len'] else '',
                    str(r['text_len']), r['verdict'], r['jp_text'], str(r['jp_full_len']),
                    r['cont_offset'], str(r['cont_len']), r['cont_owner'], r['cont_jp'],
                    en, str(r.get('enc_len', '')), r.get('concat', ''),
                    r['evidence'],
                    (f'separator {r["head_bytes"]}' if r['head_bytes'] else 'not this class'),
                    f'{r["slot_start"]:#X}']) + '\n')
        print(f'-> {a.slots}  ({len(rows)} slot(s))')
        for r in rows:
            print(f'  {r["off"]:#08X}  slot {r["slot_start"]:#08X}+{r["slot_len"]:<3d} '
                  f'{r["verdict"]:13s} cont {r["cont_offset"] or "-"}+{r["cont_len"]:<3d} '
                  f'{r["cont_owner"] or "-"}')
            for p in r['structural'] + r['fit']:
                print(f'      ! {p}')
        return 0

    # ---- plan ---------------------------------------------------------------
    plan, refused = [], 0
    # REFUSAL LOG (2026-12-01): a refusal is fail-closed - nothing is written - so the reason has to
    # outlive the console. Every refused row lands in a TSV with its slot, its continuation span and
    # the row that OWNS that span (that ownership is the fact this stage exists to protect: another
    # writer would overwrite the continuation on the next build).
    refusals = []
    allow = {}
    ap_path = pathlib.Path(a.refusal_allow)
    if ap_path.exists():
        for ln in ap_path.read_text(encoding='utf-8').splitlines():
            if not ln.strip() or ln.startswith('#'):
                continue
            f = ln.split('\t')
            try:
                allow[int(f[0], 16)] = f[1].strip() if len(f) > 1 else 'allowed'
            except ValueError:
                continue
        if allow:
            print(f'  refusal allowlist: {len(allow)} row(s) from {a.refusal_allow}')

    def refuse(off, r, d, reason, detail=''):
        nonlocal refused
        refused += 1
        refusals.append(dict(off=off, slot=f'{r.get("slot_start", 0):#X}+{r.get("slot_len", 0)}',
                             reason=reason, detail=detail, en=d.get('en', ''),
                             cont=f'{r.get("cont_offset", "")}+{r.get("cont_len", "")}',
                             owner=r.get('cont_owner', ''),
                             cur=bytes(img[r.get('slot_start', 0):r.get('slot_start', 0) + 8]).hex(' ')))
        print(f'REFUSE {off:#08X}  {d.get("en", "")!r}')
        if detail:
            print(f'        - {detail}')
    wrote_log = {}
    if pathlib.Path(WROTE).exists():
        for ln, line in enumerate(pathlib.Path(WROTE).read_text(encoding='utf-8').splitlines()):
            f = line.split('\t')
            if ln and len(f) >= 4:
                try:
                    wrote_log.setdefault(int(f[0], 16), set()).add(bytes.fromhex(f[3]))
                except ValueError:
                    pass

    for r in rows:
        off = r['off']
        d = drafts[off]
        why = r['structural'] + r['fit']
        # stale-draft guard: the measured table is the definition of the slot
        if slots and off in slots:
            if slots[off]['n'] != r['slot_len'] or slots[off]['start'] != r['slot_start']:
                why.append(f'{pathlib.Path(a.slots).name} says slot {slots[off]["start"]:#X}+'
                           f'{slots[off]["n"]}, image measures {r["slot_start"]:#X}+{r["slot_len"]} '
                           f'(stale table - re-run --measure)')
        elif slots:
            why.append('offset absent from the measured slot table')
        if why:
            # A row whose slot we CAN write while its continuation belongs to another writer needs an
            # explicit decision, never a silent write: the CONTINUATION reasons only are waived for an
            # offset listed in `--refusal-allow` (offset<TAB>reason). Every other refusal still stands.
            if off in allow:
                keep = [w for w in why if 'continuation' not in w.lower()]
                if len(keep) != len(why):
                    print(f'  ALLOWED {off:#08X}: continuation owned by {d.get("cont_owner") or "another row"}'
                          f' ({allow[off]})')
                    why = keep
        if why:
            refuse(off, r, d, 'structural/fit', ' | '.join(why))
            for w in why:
                print(f'        - {w}')
            continue

        start, n = r['slot_start'], r['slot_len']
        body = r['body']
        target = body
        # ownership: pristine, exactly this target, or (--reclaim) our own recorded earlier output
        cur = bytes(img[start:start + n])
        ok_pristine = cur == pris[start:start + n]
        ok_target = cur == target
        ok_ours = cur in wrote_log.get(off, set())
        if not (ok_pristine or ok_target or (a.reclaim and ok_ours)):
            refuse(off, r, d, 'span-not-ours',
                   f'span {start:#X}+{n} is neither pristine nor this target'
                   + ('' if a.reclaim else ' (use --reclaim for our own earlier draft)')
                   + f'; current {cur[:16].hex(" ")}')
            continue
        if b'\x00' in target:
            refuse(off, r, d, 'body-has-nul', 'body would contain 0x00 (the string would end early)')
            continue
        pb = protected.blocked(off, n + 1)
        if pb:
            refuse(off, r, d, 'protected', f'protected range ({pb})')
            continue
        tail, cur_tail = b'', b''
        if r.get('tail_n'):
            ts, tn = r['tail_off'], r['tail_n']
            tail = r['tail_body']
            cur_tail = bytes(img[ts:ts + tn])
            # A row on `--refusal-allow` has its continuation written by OUR marker-less row on
            # purpose, so its bytes are neither pristine nor this tool's tail: accept them and say so
            # (the pair is logged in build/tr/fragment_pairs.tsv and gated by fragment_gate.py).
            if off in allow:
                print(f'  ALLOWED {off:#08X}: continuation {ts:#X}+{tn} left to {r.get("cont_owner") or "its owner"}')
            elif not (cur_tail == pris[ts:ts + tn] or cur_tail == tail
                    or (a.reclaim and cur_tail == b'\x20' * tn)):
                refuse(off, r, d, 'continuation-not-ours',
                       f'continuation {ts:#X}+{tn} is neither pristine nor this target '
                       f'({cur_tail.hex(" ")}); owner {r.get("cont_owner", "-")}')
                continue
            tp = protected.blocked(ts, tn)
            if tp:
                refuse(off, r, d, 'continuation-protected', f'continuation is protected ({tp})')
                continue
        plan.append(dict(r=r, target=target, tail=tail, cur=cur, cur_tail=cur_tail))

    print()
    for p in plan:
        r, start, n = p['r'], p['r']['slot_start'], p['r']['slot_len']
        state = 'already written' if p['cur'] == p['target'] else 'to write'
        extra = f'  + tail {r["tail_off"]:#X}+{r["tail_n"]}' if r.get('tail_n') else ''
        print(f'  {r["off"]:#08X}  slot {start:#08X}+{n:<3d} enc {r["enc_len"]:>2}/{n} B '
              f'(pad {n - r["enc_len"]})  {drafts[r["off"]]["en"]!r}  {state}{extra}')
    rep = pathlib.Path(a.refusal_log)
    with open(rep, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('offset\tslot\treason\tcontinuation\towner\tdetail\ten\tcurrent_head\n')
        for x in refusals:
            fh.write(f'0x{x["off"]:06X}\t{x["slot"]}\t{x["reason"]}\t{x["cont"]}\t{x["owner"]}\t'
                     f'{x["detail"]}\t{x["en"]}\t{x["cur"]}\n')
    print(f'\n{len(plan)} writes, {refused} refusals' + ('' if a.write else '  (dry run)'))
    if refusals:
        hist = {}
        for x in refusals:
            hist[x['reason']] = hist.get(x['reason'], 0) + 1
        print('  REFUSAL LOG -> ' + a.refusal_log + f' ({len(refusals)} row(s)): '
              + ', '.join(f'{k} {v}' for k, v in sorted(hist.items(), key=lambda kv: -kv[1])))
    if refused:
        print('REFUSED ROWS: nothing was written. Fix the draft and re-run.')
        return 1
    if not a.write:
        return 0

    # ---- write, then prove every row ----------------------------------------
    for p in plan:
        r = p['r']
        img[r['slot_start']:r['slot_start'] + r['slot_len']] = p['target']
        if r.get('tail_n'):
            img[r['tail_off']:r['tail_off'] + r['tail_n']] = p['tail']
    img_p.write_bytes(bytes(img))

    check = img_p.read_bytes()
    bad = 0
    log = []
    for p in plan:
        r = p['r']
        got = check[r['slot_start']:r['slot_start'] + r['slot_len']]
        exp = D.expand(got, table)
        ok = (got == p['target'] and b'\x00' not in got
              and all(0x20 <= b <= 0x7E or 0x0D == b or 0xA0 <= b <= 0xFF or b in (0x15, 0x16)
                      for b in got)
              and (not r.get('tail_n') or check[r['tail_off']:r['tail_off'] + r['tail_n']]
                   == p['tail']))
        if not ok:
            bad += 1
            print(f'FAIL verify {r["off"]:#08X}: read back {got.hex(" ")} != {p["target"].hex(" ")}')
        log.append(f'{r["off"]:#X}\t{r["slot_start"]:#X}\t{r["slot_len"]}\t{p["target"].hex()}')
        if True:
            print(f'\n{r["off"]:#08X}  slot {r["slot_start"]:#08X}+{r["slot_len"]}')
            print(f'  written  {got.hex(" ")}')
            print(f'  expand() {exp.decode("latin-1")!r}')
            if r.get('tail_n'):
                tb = check[r['tail_off']:r['tail_off'] + r['tail_n']]
                print(f'  tail {r["tail_off"]:#X}+{r["tail_n"]}  {tb.hex(" ")}  '
                      f'expand() {D.expand(tb, table).decode("latin-1")!r}')
    with open(WROTE, 'w', encoding='utf-8', newline='\n') as f:
        f.write('offset\tslot_start\tslot_len\tbody_hex\n')
        f.write('\n'.join(log) + '\n')
    print(f'\n-> {img_p}  {len(plan)} row(s) written, {bad} failed read-back  (log: {WROTE.name})')
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main())
