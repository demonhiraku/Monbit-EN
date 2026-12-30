"""The loader's view of a MODE1/2352 track: user areas concatenated, sector overhead skipped.

WHY THIS EXISTS (measured 2026-12-06, s43)
    A raw sector is 16 B header + 2048 B user data + 288 B EDC/ECC. The CD controller hands the game
    the USER data only, and it does so CONTIGUOUSLY: a message, a table or a tile map can run past a
    sector's last user byte and continue at the next sector's first user byte. Proof on this disc: the
    elder scene's 30x64 B BG map at ud `0xB57220` crosses the wall at `0xB57800` and every row matches
    the live JP BAT.

    Before this module two things treated the wall as the end of the world: `strict_scan.body_end`
    and `reinsert.slot_spec` clipped at `.../sector*2352+2064`, so 56 records were booked as
    `END`, 55 of them really continue, and 25 tails (no corpus row) shipped Japanese unseen. The
    class is documented in `build/tr/jp_scanner_audit_s42.md` S1 and `build/tr/outside_class_slots.tsv`
    (the sector-wall item descriptions, which had their own local copy of this arithmetic).

    Every offset in this project is RAW (2352-framed). These functions translate between raw and the
    loader's linear view; `linear_write` is the only way a writer may cross a wall.

Units: `linear()`/`linear_write()` count USER bytes; offsets are raw. `raw_end()` converts a linear
length back to the raw offset just past it.
"""
SECTOR = 2352
HEADER = 16
DATA = 2048
WALL = HEADER + DATA                 # 2064: the first EDC byte, i.e. the end of the user area
TO_NEXT_USER = SECTOR - WALL + HEADER  # 304: from the wall to the next sector's first user byte


def wall(off: int) -> int:
    """First byte of the sector's EDC field — the end of its user data."""
    return (off // SECTOR) * SECTOR + WALL


def user_start(off: int) -> int:
    """First user byte of the sector holding `off`."""
    return (off // SECTOR) * SECTOR + HEADER


def in_user(off: int) -> bool:
    """True when `off` is inside a sector's user area (not the header or EDC/ECC)."""
    return HEADER <= off % SECTOR < WALL



def user_off(off: int) -> int:
    """The first USER byte at or after `off` (skips a sector header / the EDC+ECC gap).

    A record's `0x1E` can be the LAST user byte of a sector; its body then starts at the NEXT
    sector's first user byte. `linear()` alone starts reading wherever it is given, so a body start
    that landed on the wall read EDC noise (measured s44: 0x50AC5F, 0x5D452F, 0x8B9A3F).
    """
    sec = off // SECTOR
    u0 = sec * SECTOR + HEADER
    u1 = u0 + DATA
    if off < u0:
        return u0
    if off < u1:
        return off
    return (sec + 1) * SECTOR + HEADER

def linear(data: bytes, off: int, n: int) -> bytes:
    """The loader's view: up to `n` user bytes from raw `off`, skipping each sector's overhead.

    Returns fewer than `n` bytes only at the end of the image.
    """
    out = bytearray()
    p = off
    while len(out) < n and p < len(data):
        sec = p // SECTOR
        u0 = sec * SECTOR + HEADER
        u1 = u0 + DATA
        if p < u0:
            p = u0
        elif p >= u1:                 # EDC/ECC or the next header: jump to the next user area
            p = (sec + 1) * SECTOR + HEADER
            continue
        take = min(u1 - p, n - len(out), len(data) - p)
        out += data[p:p + take]
        p += take
    return bytes(out)


def linear_write(buf: bytearray, off: int, blob: bytes) -> int:
    """Write `blob` in the loader's view from raw `off`, skipping gaps. Returns the raw offset just
    past the last byte written (0 when `blob` is empty). The caller recomputes EDC/ECC afterwards."""
    p, i, n = off, 0, len(blob)
    while i < n:
        sec = p // SECTOR
        u0 = sec * SECTOR + HEADER
        u1 = u0 + DATA
        if p < u0:
            p = u0
        elif p >= u1:
            p = (sec + 1) * SECTOR + HEADER
            continue
        take = min(u1 - p, n - i)
        buf[p:p + take] = blob[i:i + take]
        p += take
        i += take
    return p


def raw_end(off: int, n: int) -> int:
    """Raw offset just past `n` linear bytes from `off` (gaps skipped)."""
    p, i = off, 0
    while i < n:
        sec = p // SECTOR
        u0 = sec * SECTOR + HEADER
        u1 = u0 + DATA
        if p < u0:
            p = u0
        elif p >= u1:
            p = (sec + 1) * SECTOR + HEADER
            continue
        take = min(u1 - p, n - i)
        p += take
        i += take
    return p


def linear_pos(off: int, target: int) -> int | None:
    """Index of raw `target` in the linear stream that starts at raw `off`.

    `None` when either end is outside a user area or `target` precedes `off` — callers treat that as
    "not in this span", never as 0.
    """
    if target < off or not in_user(off) or not in_user(target):
        return None
    s0, m0 = divmod(off, SECTOR)
    s1, m1 = divmod(target, SECTOR)
    return (s1 - s0) * DATA + (m1 - m0)


def linear_end(data: bytes, off: int, limit: int) -> int | None:
    """Index of the first `0x00` in the linear stream from `off`, within `limit` user bytes."""
    z = linear(data, off, limit).find(b'\x00')
    return None if z < 0 else z


def linear_before(data: bytes, off: int, n: int) -> bytes:
    """The `n` user bytes immediately BEFORE raw `off` in the loader's view.

    The byte before a sector's first user byte is the PREVIOUS sector's last user byte, not the 288 B
    of EDC/ECC that sits between them. With `linear()`, this closes the "record starts at a user
    start" case in the packed-record test (`data[off-1] == 0x00`).
    """
    out = bytearray()
    p = off
    while len(out) < n and p > HEADER:
        sec = p // SECTOR
        u0 = sec * SECTOR + HEADER
        if p <= u0:                      # at the first user byte: continue in the previous sector
            if sec == 0:
                break
            p = (sec - 1) * SECTOR + WALL
            continue
        take = min(p - u0, n - len(out))
        out = bytearray(data[p - take:p]) + out
        p -= take
    return bytes(out)
