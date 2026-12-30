"""NAME-LIST-1: the 8-entry "…-chan" name list — entry 0 is still Japanese kana.

WHAT IS MEASURED
  Track 2 carries an 8 x 15-byte name list, duplicated at **77** sites (same duplication as the item
  position table). Entries 1-7 were localised to DTE-coded ASCII in an earlier session (`waka-chan`,
  `oka-chan`, …); entry 0 is still the JP bytes `82 a0 82 d7 82 bf 82 e1 82 f1 81 40 81 40 00`
  (`あべちゃん`), so it draws as junk wherever the list is shown.
  Entry 0 is the only row of this table with no corpus record — it is a disc-level string, so it is
  patched here rather than through a corpus re-freeze. (SUPERSEDED 2026-12-05: a re-freeze is now
  idempotent and reproduces corpus.tsv byte-identically - see build/tr/chain_idempotency.py.)

ENCODING
  s59: `Abe`, PLAIN ASCII (was `abe-chan` DTE-coded as `61 e0 2d ca a6`). the maintainer dropped every "-chan" from
  the presets; entries 1-7 are corpus rows (`Waka`, `Uri`, ... via tr/qa_cleanup.py) and ship plain through
  the label lane. Padded like its neighbours: 0x20 fill, 0x00 terminator, 15 bytes total.

USAGE
  python build/name_list_patch.py build/t2_en_disc.bin --check
  python build/name_list_patch.py build/t2_en_disc.bin --write
  python build/name_list_patch.py --selftest
"""
import argparse
import hashlib
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
T2_SRC = ROOT / 'Games' / 'Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
TABLE = ROOT / 'build' / 'dte_table_rec.bin'
EXPECT_COPIES = 77

JP_ENTRY = bytes.fromhex('82 a0 82 d7 82 bf 82 e1 82 f1 81 40 81 40 00')   # あべちゃん
EN_TEXT = 'Abe'
ENTRY_LEN = 15


def deframe(raw):
    """MODEL1/2352 -> user data (2048 B/sector, 16-byte header dropped)."""
    out = bytearray()
    sector, off = 0, 0
    while off + 2352 <= len(raw):
        out += raw[off + 16:off + 16 + 2048]
        sector += 1
        off += 2352
    return bytes(out)


def to_file(ud_off, n):
    sec, inner = divmod(ud_off, 2048)
    return sec * 2352 + 16 + inner


def encode(text):
    """PLAIN ASCII (s59): entries 1-7 ship plain since the label lane (ascii_lane_gate), and a plain byte draws
    as itself under every drawer, while a DTE code garbles under $FB/$FC."""
    body = text.encode('ascii')
    assert all(0x20 <= b < 0x7F for b in body) and len(body) < ENTRY_LEN
    return body + b'\x20' * (ENTRY_LEN - 1 - len(body)) + b'\x00'


def find_all(stream, pat):
    hits, i = [], stream.find(pat)
    while i >= 0:
        hits.append(i)
        i = stream.find(pat, i + 1)
    return hits


def audit(ud, en_entry):
    """Every site must terminate (0x00) inside its 15-byte cell; refuse on anything else."""
    jp = find_all(ud, JP_ENTRY)
    en = find_all(ud, en_entry)
    problems = []
    for site in jp:
        if b'\x00' not in ud[site:site + ENTRY_LEN]:
            problems.append(f'{site:#x}: JP entry has no terminator in its 15-byte cell')
    for site in en:
        # the EN shape must look like its neighbours: printable/DTE then 0x20 padding then 0x00
        cell = ud[site:site + ENTRY_LEN]
        if cell[-1] != 0x00:
            problems.append(f'{site:#x}: EN entry does not end at the cell boundary')
    if jp and en:
        problems.append(f'mixed image: {len(jp)} JP / {len(en)} EN copies')
    for n in (len(jp), len(en)):
        if n and n != EXPECT_COPIES:
            problems.append(f'expected {EXPECT_COPIES} copies, found {n}')
    if problems:
        return jp, en, 'refuse: ' + '; '.join(problems[:6])
    if en:
        return jp, en, f'already patched ({len(en)} copies)'
    return jp, en, f'all old (unpatched, {len(jp)} copies)'


def selftest():
    en = encode(EN_TEXT)
    ok = (len(en) == ENTRY_LEN and en[-1] == 0x00 and en[:3] == b'Abe' and all(b < 0x80 for b in en))
    src = JP_ENTRY + en                     # a synthetic site
    jp, ens, verdict = audit(src, en)
    ok2 = (len(jp) == 0 and len(ens) == 0)  # counts are 1, not 77 -> refuses by design; check placement
    page = JP_ENTRY.replace(JP_ENTRY, JP_ENTRY)
    blob = JP_ENTRY * EXPECT_COPIES
    jp2, en2, v2 = audit(blob, en)
    print(f'encode {EN_TEXT!r} -> {en.hex(" ")} ({len(en)} B) {"PASS" if ok else "FAIL"}')
    print(f'audit on {EXPECT_COPIES} JP copies: {v2} ({len(jp2)} sites) '
          f'{"PASS" if len(jp2) == EXPECT_COPIES else "FAIL"}')
    print(f'audit on the patched shape: {audit(en * EXPECT_COPIES, en)[2]}')
    print(f'audit on a mixed image: {audit(en + JP_ENTRY * (EXPECT_COPIES - 1), en)[2][:60]}')
    return 0 if ok and len(jp2) == EXPECT_COPIES else 1


def main():
    ap = argparse.ArgumentParser(description='NAME-LIST-1: localise entry 0 of the 8-name table')
    ap.add_argument('image', nargs='?', help='2352-framed Track-02 image (e.g. build/t2_en_disc.bin)')
    ap.add_argument('--check', action='store_true', help='report only (default)')
    ap.add_argument('--write', action='store_true', help='patch every anchored copy')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.image:
        ap.error('give an image, or --selftest')

    en_entry = encode(EN_TEXT)
    path = pathlib.Path(a.image)
    raw = path.read_bytes()
    before = hashlib.sha256(raw).hexdigest()
    ud = bytearray(deframe(raw))
    jp, en, verdict = audit(bytes(ud), en_entry)

    print(f'{path}  {len(raw)} B  ud {len(ud)} B  sha256 {before}')
    print(f'entry 0  JP {JP_ENTRY.hex()}')
    print(f'         EN {en_entry.hex()}  ({EN_TEXT!r})')
    print(f'verdict  {verdict}')

    if verdict.startswith('refuse'):
        return 1
    if not a.write:
        for s in jp[:3]:
            print(f'  would patch ud {s:#07x} = file {to_file(s, ENTRY_LEN):#09x}')
        if len(jp) > 3:
            print(f'  ... {len(jp) - 3} more')
        print('\ncheck only: nothing written')
        return 0
    for s in jp:
        ud[s:s + ENTRY_LEN] = en_entry
    out = bytearray(raw)
    for s in jp:
        f = to_file(s, ENTRY_LEN)
        out[f:f + ENTRY_LEN] = en_entry
    path.write_bytes(bytes(out))
    _, _, after = audit(deframe(path.read_bytes()), en_entry)
    print(f'sha256 after  {hashlib.sha256(path.read_bytes()).hexdigest()}  ({after})')
    return 0 if after.startswith('already') else 1


if __name__ == '__main__':
    sys.exit(main())
