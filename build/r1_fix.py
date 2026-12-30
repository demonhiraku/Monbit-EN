"""R1 — restore the item menu's two columns (position table $90A5) in a Track-02 image.

THE DEFECT (measured, build/tr/r1_item_menu.md + build/tr/r1_fix_plan.md)
    The item window's slot->position table at CPU `$90A5` is JP data that the English build never
    re-expressed in the units its own renderer uses:

        JP  drawer: cell = (3 * X) >> 1        ($78D9 in the JP image, file 0x9A865)
                    X advances by ONE per glyph (`inc $7b` at $771C)
                    -> slot 1 (X=1)  = cell 1,  slot 2 (X=8) = cell 12   <- two real columns
        EN  drawer: cell = X >> 3              (patched $78E7, and `jsr $7919` at $771C advances X
                    by the glyph's WIDTH IN PIXELS, because the VWF draws at pixel granularity)
                    -> slot 1 (X=1)  = cell 0,  slot 2 (X=8) = cell 1    <- 7 px apart, they collide

    So the second item is painted over the first, and the first 7 px of the earlier name survive in
    the cell the later one does not reach (`DDragonEgg` in the QA state).  Nothing clears that cell:
    the text area is a linear tile map, the only BAT clear in the window is the cursor cell.

THE FIX
    Put the table in the renderer's units: X_pixels = 8 * cell, with the cells the JP game uses
    (1 and 12).  Slot 0 is the JP slot whose X is 8 -> cell 12 -> 96 px, NOT 8 px (slot 0 sits alone
    in the RIGHT column of the first row on JP; a first release of this fix left it at 8 px = cell 1,
    in the left column where the JP cursor highlight sits).  `$90A5` becomes

        60 00 | 08 01 | 60 01 | 08 02 | 60 02        (96,0) (8,1) (96,1) (8,2) (96,2)

    Every drawn cell is then the JP cell: names start at text columns 1 and 12, columns 0 and 11
    stay free for the cursor, and the widest English name in the translated tables (10 characters,
    "Magic Dice" / "Trip Knife") ends exactly on column 10 / 21 of the 22-column text area.

ANCHORING
    The table is code-adjacent data: it sits at prologue+0xA5, where the prologue is the 16-byte
    run at `$9000` (`stz $385E / stz $358E / jsr $904D / lda #$AF / ldx #$90 / jsr $668F`).
    That block is duplicated per scene bank: 77 identical copies in the user-data stream of the
    Track-02 image, every copy sector-aligned so the 10-byte site starts at user-data offset 165 of
    its 2048-byte block (never crosses a boundary).  All 77 must be patched: which copy is resident
    depends on the scene.  Nothing is patched by address arithmetic.

    Refuses on: a missing/duplicated prologue, a table that is not at prologue+0xA5, a copy whose
    window record ($90AF, 11 bytes) is not the expected one, and a mix of old/new copies.

Usage
    python build/r1_fix.py IMAGE                      # == --check: writes nothing
    python build/r1_fix.py IMAGE --check              # report + anchor audit, exit 1 on refusal
    python build/r1_fix.py IMAGE --write              # patch in place, then re-verify (idempotent)
"""
import argparse
import hashlib
import pathlib
import sys

SECTOR = 2352
DATA = 2048
HEADER = 16

# $9000: stz $385E / stz $358E / jsr $904D / lda #$AF / ldx #$90   (13 bytes)
# NOT the 16-byte run: the call that follows is bank-local and differs per copy ($668F in the bank
# that opened the QA window, $6866 in the scene banks), so a 16-byte key finds 1 copy instead of 77.
PROLOGUE = bytes.fromhex('9c5e389c8e35204d90a9afa290')
# $90AF, 11 of the 13 record bytes (pattern base .. flag); the trailing $90E2 stream differs per bank
RECORD = bytes.fromhex('406609151606081418080e')
TABLE_OFF = 0xA5          # $90A5 - $9000
RECORD_OFF = 0xAF         # $90AF - $9000
OLD = bytes.fromhex('08000101080101020802')   # (8,0) (1,1) (8,1) (1,2) (8,2) — cells, EN renderer
NEW = bytes.fromhex('60000801600108026002')   # (96,0) (8,1) (96,1) (8,2) (96,2) — pixels, JP cells


def deframe(raw):
    """MODEL1/2352 -> the 2048-byte user-data stream the CD-ROM BIOS actually hands the program."""
    if len(raw) % SECTOR:
        raise SystemExit(f'image is not a whole number of {SECTOR}-byte sectors ({len(raw)} bytes)')
    out = bytearray()
    for i in range(len(raw) // SECTOR):
        base = i * SECTOR + HEADER
        out += raw[base:base + DATA]
    return bytes(out)


def to_file(ud_off, n):
    """User-data offset -> file offset; refuse a site that straddles a user-data boundary."""
    if (ud_off % DATA) + n > DATA:
        raise SystemExit(f'{n} B at ud {ud_off:#x} crosses a 2048-byte user-data boundary')
    return (ud_off // DATA) * SECTOR + HEADER + (ud_off % DATA)


def find_all(stream, pat):
    hits, i = [], stream.find(pat)
    while i >= 0:
        hits.append(i)
        i = stream.find(pat, i + 1)
    return hits


def audit(ud):
    """Return (sites, verdict). Every site is (ud_off, state) with state in {'old', 'new'}."""
    pro = find_all(ud, PROLOGUE)
    if not pro:
        return [], 'refuse: no $9000 prologue in the user-data stream'
    sites, problems = [], []
    for i in pro:
        if ud[i:i + len(PROLOGUE)] != PROLOGUE:                       # cannot differ, kept for clarity
            problems.append(f'{i:#x}: prologue re-read mismatch')
            continue
        rec = ud[i + RECORD_OFF:i + RECORD_OFF + len(RECORD)]
        if rec != RECORD:
            problems.append(f'{i:#x}: window record $90AF is {rec.hex()}, expected {RECORD.hex()}')
            continue
        tbl = ud[i + TABLE_OFF:i + TABLE_OFF + len(OLD)]
        if tbl == OLD:
            sites.append((i + TABLE_OFF, 'old'))
        elif tbl == NEW:
            sites.append((i + TABLE_OFF, 'new'))
        else:
            problems.append(f'{i:#x}: table $90A5 is {tbl.hex()}, neither old nor new')
    # every occurrence of either table anywhere must be one of the anchored sites
    anchored = {s for s, _ in sites}
    for pat in (OLD, NEW):
        for h in find_all(ud, pat):
            if h not in anchored:
                problems.append(f'unanchored table {pat.hex()} at ud {h:#x}')
    if len(sites) != len(pro):
        problems.append(f'{len(pro) - len(sites)} of {len(pro)} prologues did not yield a site')
    if problems:
        return sites, 'refuse: ' + '; '.join(problems[:6]) + ('' if len(problems) <= 6 else
                                                              f' (+{len(problems) - 6} more)')
    states = {st for _, st in sites}
    if len(states) > 1:
        n_old = sum(1 for _, st in sites if st == 'old')
        return sites, f'refuse: mixed image — {n_old} old / {len(sites) - n_old} new copies'
    return sites, ('already patched' if states == {'new'} else 'all old (unpatched)')


def main():
    ap = argparse.ArgumentParser(description='R1: item-menu position table $90A5 (Track-02 image)')
    ap.add_argument('image', help='2352-framed Track-02 image (e.g. build/t2_en_disc.bin)')
    ap.add_argument('--check', action='store_true', help='report only, write nothing (default)')
    ap.add_argument('--write', action='store_true', help='patch every anchored copy, then re-verify')
    a = ap.parse_args()
    path = pathlib.Path(a.image)
    raw = path.read_bytes()
    before = hashlib.sha256(raw).hexdigest()
    ud = deframe(raw)
    sites, verdict = audit(ud)

    print(f'{path}  {len(raw)} B  ud {len(ud)} B  sha256 {before}')
    print(f'anchor  $9000 prologue {PROLOGUE.hex()}  -> {len(find_all(ud, PROLOGUE))} copies')
    print(f'sites   table $90A5 at prologue+{TABLE_OFF:#x}: {len(sites)}')
    print(f'verdict {verdict}')

    if verdict.startswith('refuse'):
        return 1
    if verdict == 'all old (unpatched)':
        print(f'        new table {NEW.hex()}  (96,0) (8,1) (96,1) (8,2) (96,2)')
        for i, (off, _) in enumerate(sites[:3]):
            print(f'        ud {off:#07x} = file {to_file(off, len(OLD)):#09x}')
        if len(sites) > 3:
            print(f'        ... {len(sites) - 3} more')
    if not a.write:
        print('\ncheck only: nothing written')
        after = hashlib.sha256(path.read_bytes()).hexdigest()
        print(f'sha256 after  {after}   {"unchanged" if after == before else "CHANGED"}')
        return 0 if after == before else 1

    blob = bytearray(raw)
    for off, state in sites:
        if state == 'old':
            fo = to_file(off, len(NEW))
            blob[fo:fo + len(NEW)] = NEW
    path.write_bytes(bytes(blob))
    # re-verify from disk: same anchors, all new, same count
    ud2 = deframe(path.read_bytes())
    sites2, verdict2 = audit(ud2)
    ok = (verdict2 == 'already patched' and len(sites2) == len(sites))
    print(f'\nwrote {len(sites)} site(s): {verdict2}, {len(sites2)} anchored copies')
    print(f'sha256 after  {hashlib.sha256(path.read_bytes()).hexdigest()}')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
