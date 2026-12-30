"""Expand a marker-less draft to EVERY copy, and put the terminator back where the engine needs it.

Two things a lane answer cannot get right on its own:

1. **`{1B}` is not `[1B]`.** `reinsert.enc_body` DROPS `{1A}`/`{1B}` (they cost zero bytes, which is
   correct for a `0x1E` record whose structure is supplied by the marker). In a marker-less body the
   `0x1B` IS the message terminator - drop it and the box never closes and input dies - so it has to
   travel as the raw escape `[1B]`. Lanes echo the `{1B}` the brief shows them, so this converts, and
   appends `[1B]` when the slot ends in `0x1B` and the answer lost it.

2. **One row per COPY.** A message is duplicated per scene bank (the battle families run 70-77 copies
   each), and the writer works per offset. A draft keyed by the text has to be expanded to every ledger
   occurrence or only one bank gets translated and the rest keep drawing Japanese.

Usage
  python build/markerless_expand.py --draft build/tr/draft_battle.tsv                  # dry run
  python build/markerless_expand.py --draft build/tr/draft_battle.tsv --write
  python build/markerless_expand.py --draft ... --write --out build/tr/draft_markerless_rec.tsv

Existing rows in `--out` are kept and overridden per offset (the file is also the recovery log for
earlier passes), matching `rec_fold.py`'s accumulate rule.
"""
import argparse
import bisect
import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'


def fix_markers(en, slot_end_byte):
    """`{1B}` -> `[1B]` (a real byte), and make sure the terminator is present when the slot has one."""
    out = en.replace('{1B}', '[1B]').replace('{1b}', '[1B]')
    if slot_end_byte == 0x1B and '[1B]' not in out:
        out = out.rstrip() + '[1B]'
    return out


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--draft', required=True, help='offset src_bytes en (a tr_api output)')
    ap.add_argument('--ledger', default='build/tr/markerless_enum.tsv')
    ap.add_argument('--out', default='build/tr/draft_markerless_rec.tsv')
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--status', default='JP', help='expand occurrences of this ledger status (JP)')
    ap.add_argument('--ui-ledger', default='build/tr/ui_strings.tsv',
                    help='ui_strings ledger; a marker-less row starting inside one of its spans is SKIPPED '
                         '(both classes write the same bytes and the second write duplicates the text)')
    a = ap.parse_args()

    pris = PRISTINE.read_bytes()
    led = list(csv.DictReader(open(ROOT / a.ledger, encoding='utf-8'), delimiter='\t'))
    by_off = {int(r['offset'], 16): r for r in led}

    draft = {}
    for ln in (ROOT / a.draft).read_text(encoding='utf-8').replace('\r', '').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) < 3 or not f[2].strip():
            continue
        draft[int(f[0], 16)] = f[2].strip()
    print(f'{len(draft)} translations in {a.draft}')

    # text -> answer, from the ledger's `ja` at the draft's own offsets
    ans_by_text = {}
    for off, en in draft.items():
        r = by_off.get(off)
        if r is None:
            print(f'  WARN {off:#08X} is not in the ledger - skipped')
            continue
        ans_by_text[r['ja']] = en

    rows, skipped = [], 0
    # A marker-less row whose OFFSET STARTS INSIDE a ui_strings span must not be written: ui_strings already
    # covers those bytes, and writing again duplicates the text. Measured 2026-11-30 — 4 such rows, all in the
    # credits block, produced `Chiba\rKeiichiChiba Keiichi\rNakahara Kazuhiko` and broke the build with
    # `VERIFY 0xC00EB1: body mismatch` (6 slot errors). Only 4 rows in 11,232 overlap, so this is a scalpel.
    ui_spans = []
    ui_p = ROOT / a.ui_ledger
    if ui_p.exists():
        for r in csv.DictReader(open(ui_p, encoding='utf-8'), delimiter='\t'):
            try:
                o = int(r['offset'], 16); n = int(r['src_bytes'])
            except (KeyError, TypeError, ValueError):
                continue
            if n > 0:
                ui_spans.append((o, o + n))
        ui_spans.sort()
    ui_starts = [s for s, _ in ui_spans]
    covered_by_ui = 0

    for r in led:
        if r['status'] != a.status or not r['slot_bytes']:
            continue
        en = ans_by_text.get(r['ja'])
        if en is None:
            skipped += 1
            continue
        off = int(r['offset'], 16) + (int(r['head']) if r['head'].strip() else 0)
        # The ledger's offset is the BODY start; for a measured-head `script` body the writable
        # string begins `head` bytes later. Writing at the body start overwrites the VM opcode
        # prologue (the chest-softlock class). Measured 2026-11-30: the chest rows `0x231AE7`/
        # `0x231C16` live in `draft_markerless_rec.tsv` at `body+head` (0x231AF5/0x231C1C), which is
        # why that file's offsets are shifted - a manual draft had to do the arithmetic by hand
        # because this line did not.
        j = bisect.bisect_right(ui_starts, off) - 1
        if j >= 0 and ui_spans[j][0] <= off < ui_spans[j][1]:
            covered_by_ui += 1
            continue
        slot = int(r['slot_bytes'])
        # A NESTED `0x1E` INSIDE THE SLOT IS A RECORD, NOT PART OF THIS MESSAGE (2026-11-30, session 17).
        # The pack's drawn message ends at the `0D 1E` that starts the next record; writing the whole
        # slot would overwrite that record's marker (and reinsert's verify then reports `marker lost`).
        # Write the prefix only: the body ends just before the 0x0D separator, which reinsert's
        # page-record branch preserves as `0D 1E`.
        _k = pris.find(b'\x1e', off, off + slot)
        if _k > off:
            slot = _k - off - 1 if pris[_k - 1] == 0x0D else _k - off
        rows.append((off, slot, fix_markers(en, pris[off + slot - 1])))

    print(f'{len(rows)} occurrences expand from {len(ans_by_text)} texts '
          f'({skipped} JP occurrences have no answer yet, {covered_by_ui} skipped: inside a ui_strings span)')
    if rows:
        for off, slot, en in rows[:5]:
            print(f'  {off:#08X} slot {slot:3d}  {en[:60]!r}')

    if not a.write:
        print('\n(dry run - pass --write to fold)')
        return 0

    out = ROOT / a.out
    prev = {}
    if out.exists():
        for ln in out.read_text(encoding='utf-8').replace('\r', '').splitlines()[1:]:
            f = ln.split('\t')
            if len(f) >= 3 and f[2].strip():
                prev[int(f[0], 16)] = (int(f[1]), f[2].strip())
    before = len(prev)
    for off, slot, en in rows:
        prev[off] = (slot, en)
    with open(out, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('offset\tsrc_bytes\ten\n')
        for off in sorted(prev):
            n, en = prev[off]
            fh.write(f'0x{off:06X}\t{n}\t{en}\n')
    print(f'\n{out.name}: {before} -> {len(prev)} rows (+{len(prev) - before})')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
