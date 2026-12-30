"""Write the SHORT-RECORD class: `1E <body <= 8 B> 00` lines (NPC barks, greetings, cries).

These are records `strict_scan` / `messages_strict.tsv` do not book, so `reinsert.py` has no row for
them and the corpus path can never reach them: `モーモー`, `はーい`, `わんふ` sat byte-identical to the
JP track while the build reported green. `short_record_scan.py` enumerates them into
`build/tr/short_records.tsv`; this script is the missing writer.

    python build/short_record_apply.py --draft build/tr/draft_short_records.tsv            # dry run
    python build/short_record_apply.py --draft build/tr/draft_short_records.tsv --write
    python build/short_record_apply.py --draft ... --write --bin build/t2_en_disc.bin      # disc image

Draft columns: `offset  src_bytes  en` (`src_bytes` = the BODY length, exactly as the ledger's `bytes`).
A row is written as `enc_body(en)` padded with 0x20 to `src_bytes`, at `offset + 1`; the record's own
`0x1E` at `offset` and its `0x00` at `offset + 1 + src_bytes` must already be there and are not touched.

Assertions - any failure refuses the WHOLE run (exit 1, nothing written):
  1. the draft's `src_bytes` agrees with the ledger's `bytes` for that offset (stale-draft guard);
  2. `0 < len(enc_body(en)) <= src_bytes` (never over budget, never blank);
  3. `built[offset] == 0x1E`;
  4. `built[offset + 1 + src_bytes] == 0x00`;
  5. the record lies inside ONE sector's 2048-byte user area (see the parity case below);
  6. the current body is either the pristine JP body or already this row's target (span ownership:
     refuse to clobber a span another writer owns);
  7. the offset is not in `protected.py`'s boot-verified ranges;
  8. re-read after writing and compare byte for byte.

RECORD EDGE CASES HIT WHILE BUILDING THIS (2026-11-30)
  * `bytes` is the BODY length, not the record length. The record is `1E` + body + `00`, i.e.
    `src_bytes + 2` bytes, and the terminator is at `offset + 1 + src_bytes`.
  * THE SECTOR WALL. A raw MODE1 sector is 16 B header + 2048 B user data + 288 B EDC/ECC, so bytes at
    `sector*2352 + 2064` and beyond are checksum, never text. `short_record_scan.py` also matched
    `0x3625046` = `1E 6E 72 54 00`, which decodes as `わんふ` but sits 86 B into sector 24138's P-parity
    field (that sector's user data is all zeros). It CANNOT be translated: `edcre` recomputes the field
    from unchanged user data and writes the very same bytes back. This script refuses it by assertion 5;
    the scanner was corrected to stop proposing parity-area matches (it now skips them and says how many).
  * `{1A}` / `{1B}` cost ZERO bytes in both `enc_body` implementations, so `Moo{1A}` writes `Moo` (3 B)
    and pads 2 B. That is the same convention the already-translated neighbours in this class use
    (`0x80A0C5` JP `うりゃー{1B}` -> `Ryah ` + pad, written by `ui_msg_patch.py`), and it is why the JP
    `0x1A` separator inside `モー{1A}モー` is dropped rather than carried across.
  * Padding is 0x20, never 0x00: the engine stops at the first `0x00`, which would truncate the line.
  * The body is written UNCOMPRESSED plain ASCII. ASCII passes through the DTE decoder unchanged, so the
    row cannot depend on the frozen dictionary. The budget test is therefore the RAW `enc_body` length -
    stricter than `en_len.py`, which measures the compressed size (printed here for reference only).
  * A build that writes here must tell `dte_gate.py` these spans are ours (check 6 counts a changed user
    byte outside a known slot as a stray write); `rec_assemble.sh` passes `--short-draft` and re-runs
    `edcre` afterwards, because the write happens after `reinsert --fix-edc`.
"""
from __future__ import annotations

import argparse
import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import dte_compress as D    # noqa: E402  (the authoritative encoder)
import protected            # noqa: E402  (boot-verified ranges a writer must never touch)

REC = ROOT / 'build/t2_en_dte_rec.bin'
JP = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
LEDGER = ROOT / 'build/tr/short_records.tsv'
SECTOR = 2352
USER_OFF = 16
USER = 2048


def user_span(off: int) -> tuple[int, int]:
    """(start, end) of the 2048-byte user area holding `off`."""
    s = (off - USER_OFF) // SECTOR
    start = USER_OFF + s * SECTOR
    return start, start + USER


def read_draft(path: pathlib.Path) -> list[dict]:
    rows = []
    for ln, line in enumerate(path.read_text(encoding='utf-8').replace('\r', '').splitlines()):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        f = line.split('\t')
        if ln == 0 or f[0].strip().lower().startswith('offset'):
            continue
        if len(f) < 3:
            raise SystemExit(f'STOP: {path.name}:{ln + 1}: expected offset<TAB>src_bytes<TAB>en')
        rows.append(dict(off=int(f[0].strip(), 16), n=int(f[1].strip()), en=f[2].strip(),
                         line=ln + 1))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--draft', required=True, help='offset  src_bytes  en')
    ap.add_argument('--bin', default=str(REC), help='image to patch (default: the rec-stage image)')
    ap.add_argument('--jp', default=str(JP), help='pristine JP track (span-ownership reference)')
    ap.add_argument('--ledger', default=str(LEDGER),
                    help='short_record_scan ledger, used to cross-check src_bytes (never its status)')
    ap.add_argument('--write', action='store_true', help='apply (default is a dry run)')
    ap.add_argument('--reclaim', action='store_true',
                    help='allow rewriting a span that already holds our own ASCII output from an earlier '
                         'draft (tightening a translation); never foreign text')
    a = ap.parse_args()

    img_p = pathlib.Path(a.bin)
    img = bytearray(img_p.read_bytes())
    pris = pathlib.Path(a.jp).read_bytes()
    if len(img) < len(pris):
        raise SystemExit(f'STOP: {img_p} is {len(img):,} B, shorter than the pristine track '
                         f'({len(pris):,} B) - offsets would not line up')

    led = {}
    led_p = pathlib.Path(a.ledger)
    if led_p.exists():
        for r in csv.DictReader(open(led_p, encoding='utf-8'), delimiter='\t'):
            led[int(r['offset'], 16)] = int(r['bytes'])
    else:
        print(f'note: {led_p.name} not found - src_bytes will not be cross-checked '
              f'(run `python build/short_record_scan.py` to regenerate it)')

    rows = read_draft(pathlib.Path(a.draft))
    if not rows:
        raise SystemExit('STOP: the draft has no rows')

    plan, refused = [], 0
    why_reclaim = []
    reclaim = bool(getattr(a, 'reclaim', False))
    for r in rows:
        off, n, en = r['off'], r['n'], r['en']
        why = []
        try:
            enc = D.enc_body(en)
        except ValueError as e:                      # non-ASCII leaks from a lane
            enc, why = b'', [f'encoder rejected the text ({e})']
        body = enc + b'\x20' * max(0, n - len(enc))
        target = b'\x1e' + body + b'\x00'

        # 1. stale-draft guard: the ledger is the definition of the class (offset + BODY length)
        if led and off not in led:
            why.append(f'not a short record in {led_p.name} (no row for this offset)')
        elif led and led[off] != n:
            why.append(f'src_bytes {n} disagrees with ledger bytes {led[off]} (stale draft?)')
        # 2. budget
        if not enc:
            why.append('encodes to 0 bytes')
        elif len(enc) > n:
            why.append(f'encodes to {len(enc)} B > {n} B budget ({en!r})')
        # 3/4. the record frame must be there, untouched
        if not (0 <= off < len(img)):
            why.append('offset outside the image')
        else:
            if img[off] != 0x1E:
                why.append(f'no 0x1E at {off:#X} (found {img[off]:#04x})')
            if off + 1 + n >= len(img):
                why.append('record runs past the end of the image')
            elif img[off + 1 + n] != 0x00:
                why.append(f'no 0x00 terminator at {off + 1 + n:#X} '
                           f'(found {img[off + 1 + n]:#04x}) - wrong src_bytes?')
        # 5. the sector wall: a body may never run into EDC/ECC
        if 0 <= off < len(img):
            u0, u1 = user_span(off)
            if off < u0 or off + 1 + n + 1 > u1:
                inside = (off - u0) if off >= u0 else -1
                why.append(f'record {off:#X}..{off + 1 + n + 1:#X} is not inside one sector user '
                           f'area ({u0:#X}..{u1:#X}; user data ends {inside} B in) - those bytes are '
                           f'EDC/ECC, edcre would overwrite the write')
        # 6. span ownership: pristine JP, already our target, or (with --reclaim) ours from a previous draft.
        #    --reclaim exists because tightening a draft (e.g. `Moo{1A}` -> `Moo[1A]`) lands the span in a third
        #    state: written by THIS class, so neither pristine nor the new target. Reclaiming is only allowed
        #    when the current body is our own ASCII output - never when it holds foreign text.
        cur_body = img[off + 1:off + 1 + n]
        ours_before = all(b == 0x20 or 0x21 <= b <= 0x7E or b == 0x1A or b == 0x1B for b in cur_body)
        if not why and img[off:off + n + 2] not in (pris[off:off + n + 2], target):
            if reclaim and ours_before and img[off] == 0x1E:
                why_reclaim.append(f'{off:#X}')
            else:
                why.append(f'body at {off:#X} is neither pristine nor this target - '
                           f'another writer owns the span')
        # 7. never the boot-verified sectors
        pb = protected.blocked(off, n + 2)
        if pb:
            why.append(f'offset is protected: {pb}')

        if why:
            refused += 1
            print(f'REFUSE 0x{off:06X}  {en!r}')
            for w in why:
                print(f'        - {w}')
        else:
            plan.append((off, n, en, enc, target))

    # ---- report ----------------------------------------------------------------
    print()
    for off, n, en, enc, target in plan:
        state = 'already written' if img[off:off + n + 2] == target else 'to write'
        print(f'  0x{off:06X}  {n} B budget  {len(enc):>2}/{n} B encoded  {en!r:14s} {state}')
    print(f'\n{len(plan)} writes, {refused} refusals' + ('' if a.write else '  (dry run)'))
    if refused:
        print('REFUSED ROWS: nothing was written. Fix the draft (or the ledger) and re-run.')
        return 1
    if not a.write:
        return 0

    # ---- write, then prove each row --------------------------------------------
    for off, n, en, enc, target in plan:
        img[off:off + n + 2] = target
    img_p.write_bytes(bytes(img))

    check = img_p.read_bytes()
    bad = 0
    for off, n, en, enc, target in plan:
        got = check[off:off + n + 2]
        ok = (got == target and got[0] == 0x1E and got[-1] == 0x00
              and got[1:-1] == enc + b'\x20' * (n - len(enc)))
        if not ok:
            bad += 1
            print(f'FAIL verify 0x{off:06X}: read back {got.hex(" ")} != {target.hex(" ")}')
    print(f'-> {img_p}  {len(plan)} row(s) written, {bad} failed read-back')
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main())
