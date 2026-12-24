"""Ranges of Track 02 that must NEVER be written: the System Card verifies them at BOOT.

MEASURED 2026-11-28 (fourteenth session), on the stock System Card, cold boot:

* Track-2 **LBA 0** (file `0x084120`, data `0x084130..0x08492F`) holds the Hudson copyright
  notice (「このプログラムの著作権は株式会社…」), i.e. an ordinary-looking `00`-terminated text
  table — which is exactly why the UI-string class picked it up and translated it.
* Flipping **any** byte of its first **1311** data bytes makes the card print `LOAD ERROR!`
  instead of booting; byte 1311 onward is unchecked. A whole-sector ASCII rewrite and a
  spaces-only fill fail the same way. Byte-level bisect, so this is a fact, not a theory.
* The published IPL contract agrees these sectors are the card's: the IPL information block is
  data-track relative **sector 1** (signature at +32) and `IPLBLK < 2` is refused outright
  (`build/vendor/oss-pce-cd-bios/docs/670-ipl-information-data-block-acceptance.md` §2).

So the translator may SEE this text but must never WRITE it. Import this module rather than
re-deriving the offsets — a sector constant that drifts silently ships a non-booting disc.
"""
SECTOR = 2352
TRACK_LBA0 = 230          # Track 2 INDEX 01 starts at file sector 230 for this disc
HEADER = 16
DATA = 2048
VERIFIED_PREFIX = 1311    # measured: byte 1310 breaks the boot, 1311 does not


def ranges():
    base = TRACK_LBA0 * SECTOR + HEADER
    return [
        (base, base + DATA, 'track LBA 0 (copyright notice, boot-verified)'),
        (base + SECTOR, base + SECTOR + DATA, 'track LBA 1 (IPL information block)'),
    ]


PROTECTED = ranges()


def parse(text):
    """Offset from a TSV cell: '0x084130', '0X084130' or '84130' (hex, as these TSVs write it)."""
    t = str(text).strip()
    return int(t[2:], 16) if t[:2].lower() == '0x' else int(t, 16)


def blocked(off, span=1):
    """Reason string if [off, off+span) touches a protected range, else None."""
    end = off + max(1, span)
    for lo, hi, why in PROTECTED:
        if off < hi and end > lo:
            return why
    return None


def summarise(offsets):
    """[(off, why)] for every offset in a protected range — for build logs."""
    out = []
    for o in offsets:
        why = blocked(o)
        if why:
            out.append((o, why))
    return out
