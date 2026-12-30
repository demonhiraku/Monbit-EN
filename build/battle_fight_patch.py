"""Battle command slot 1 (`戦う` / Fight): the one label in the grid that was still Japanese.

Measured 2026-11-29 (sixteenth session) live on disc `259b45b2`, execute BP at `$6DCE` (the
`jsr $76FE` inside the `$FB` handler), battle screen, three records in a row:

    hit  $3522  X (=TABLE[$3522>>1])  ptr
      0    3     12 px               $A1FC   <- 戦う  (raw SJIS -> blanks under our ASCII font)
      1   15     60 px               $A201   <- Mag
      2   27    108 px               $A21B   <- Def

That confirms the column model in pitch_measure.py exactly: `$3522 += 3` per `$21` marker
(12 px gap) and `$3522 += 3*arg` after each drawn string, so a record's span is `12*arg` px and the
next column starts `12*(arg+1)` px along. With arg = 3 the columns are 48 px apart; `Fight` is 36 px
and `Mag`/`Def` are 24/23 px, so all three fit. The cooked source stream for that row is
`21 FB FC A1 03 / 21 FB 01 A2 03 / 21 FB 1B A2 03` at file 0x0A4594 (and in the cooked page at
`$32D7` at draw time - read back live, byte-identical).

Why this needs a repack, not an in-place write: the slot is `90 ED 82 A4 00` - 4 bytes plus the
terminator - and `Fight` needs 6. There is no 6-byte free run anywhere in sector 286's user area
(the label bank is packed code), so the two adjacent slots are packed together instead:

    0x0A45AC  90 ED 82 A4 00 | 4D 61 67 20 00     戦う | "Mag "      (10 bytes)
    0x0A45AC  46 69 67 68 74 00 | 4D 61 67 00      "Fight\0" | "Mag\0" (10 bytes, exact fit)

`Mag` therefore moves $A201 -> $A202, and every `$FB` record that pointed at $A201 is repointed
(there are exactly 6 copies of the battle-row stream, all byte-identical, at
0x0A4515/0x0A455C/0x0A4599 and 0x63E245/0x63E28C/0x63E2C9). Nothing else in the image references
`$A201`: the MODE panel's "Mag" is a separate copy at 0x0B6C98 with its own records.

Length-neutral, and it must run BEFORE edcre like every disc-stage writer.

    python build/battle_fight_patch.py build/t2_en_disc.bin [--check]
"""
import argparse
import pathlib
import sys

SPAN = 0x0A45AC
OLD = bytes.fromhex('90ed82a400') + b'Mag \x00'      # 戦う + "Mag "
NEW = b'Fight\x00' + b'Mag\x00'                       # 10 bytes, same span
REC_OLD = bytes.fromhex('21fb01a2')                   # 21 FB 01 A2 -> ptr $A201
REC_NEW = bytes.fromhex('21fb02a2')                   # -> ptr $A202
REC_COPIES = 6                                        # printed streams: 3 in the label bank + 3 in
                                                      # its duplicate page


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()

    path = pathlib.Path(a.image)
    data = bytearray(path.read_bytes())
    src = bytes(data)
    assert len(OLD) == len(NEW) == 10

    at = src[SPAN:SPAN + 10]
    done = at == NEW
    if not done and at != OLD:
        print(f'STOP: 0x{SPAN:06X} is neither the JP/ASCII label span nor the patched one:\n'
              f'      {at.hex(" ")}')
        return 1

    old_hits = src.count(REC_OLD)
    new_hits = src.count(REC_NEW)
    print(f'label span @0x{SPAN:06X}: {"already patched" if done else "old (戦う + Mag)"}')
    print(f'records 21 FB 01 A2 -> $A201: {old_hits}; already $A202: {new_hits}')

    if not done:
        if old_hits != REC_COPIES:
            print(f'STOP: expected {REC_COPIES} copies of the record, found {old_hits} '
                  f'(the image changed - re-measure before patching)')
            return 1
    else:
        if new_hits != REC_COPIES:
            print(f'STOP: patched span but {new_hits} repointed records (expected {REC_COPIES})')
            return 1

    if a.check:
        if not done:
            print(f'  would write {NEW!r} at 0x{SPAN:06X} and repoint {old_hits} record(s) '
                  f'{REC_OLD.hex(" ")} -> {REC_NEW.hex(" ")}')
        return 0

    if not done:
        data[SPAN:SPAN + 10] = NEW
        i, n = src.find(REC_OLD), 0
        while i != -1:
            data[i:i + 4] = REC_NEW
            n += 1
            i = src.find(REC_OLD, i + 1)
        print(f'  wrote {NEW!r} at 0x{SPAN:06X}; repointed {n} record(s) to $A202')

    if len(data) != len(src):
        sys.exit(f'ABORT: length changed {len(src)} -> {len(data)}')
    path.write_bytes(bytes(data))
    print(f'wrote {path} ({len(data)} B, length unchanged)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
