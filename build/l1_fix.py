"""L1 — keep the message writer's glyph destination inside the box's 162-tile pool.

Read `build/tr/l1_fix_plan.md` first: it carries the disassembly this file is derived from, and the
two corrections the bytes force on the "0x1E does not reset $7C" model:

  1. `$7C` is the line index, but it is NOT stale across a page break. The box open (`$72C4`) zeroes
     `$3534` (`$731D`) and every line start reloads `$7C` from it (`$73CB: lda $3534 / sta $7c`).
     `$7506` is the *newline* entry (reached only from `$74F2`/`$7503`, i.e. on every `0x0D`), so a
     reset written there would fire on every line and collapse the box onto row 0. See plan §1/§2.
  2. The one writer of `$7C` that is not clamped is `$76FE: stx $7b / sty $7c`, a whole-string draw
     whose Y comes from its caller (`$340C` at `$6DC2`, or a fixed 2 at `$767D`). Everything that
     draws a glyph then funnels through one choke point, `$7790` (`stx $1c / sty $1d`), where `$78D9`
     builds
         pattern_word = base + (W*2*$1d + (x>>3)) << 4, base = descriptor+0/+1 = $74E0, W = 27, H = 6
     and pushes 32 bytes of it into VRAM. Any `$1d > H/2-1 = 2` computes a destination outside
     `$74E0..$7EFF` — the L1 strip class (a 32-word write landing where the BAT lives).

So this patch guards the choke point instead of the (already correct) page-break path:

    $7790   stx $1c / sty $1d          ->  jsr $8FF5 / nop
    $8FF5   stx $1c / cpy #$03 / bcc +2 / ldy #$02 / sty $1d / rts         (11 B)

`limit = (descriptor H >> 1) - 1` is read from the image's own descriptor at patch time (H = 6), and
the patcher refuses if that byte is not 6 — the constant is derived, not assumed. In-range drawing is
byte-identical; the only drawings that change are the ones that would have left the pool.

The thunk lives at bank $82 `$8FF5`: the one 11-byte run that is `$FF` in the image AND in all 56
captured non-boot states (`$9000` upward is live at run time — measured, which is why the thunk is
exactly 11 bytes and why the literal 6-byte page-break thunk has no provable home; see plan §3).
Bank $82 is mapped at `$8000-$9FFF` (MPR4 = `$82`) at every `$7790` call — all four call sites are in
the same text engine, reached from the bank-$82 message interpreter.

Sites are found by unique byte patterns over the de-framed user data stream (`deframe`), never by
file offset. `--check` prints every write and touches nothing. `--state/--ref` runs the offline
assertions from plan §4 so a result can be judged without an emulator.

Usage:
  python build/l1_fix.py build/t2_en_disc.bin --check
  python build/l1_fix.py build/t2_en_disc.bin
  python build/l1_fix.py --state build/scratch/qa_strip_frame.ggs \
                         --ref build/states_captured/s22_jp_cutscene_band.ggs
"""
import argparse
import hashlib
import pathlib
import struct
import sys

# --- the user-data stream (identical convention to build/romaji_name_patch.py) ---------------------
SECTOR = 2352
DATA = 2048
HEADER = 16

# --- logical addresses ----------------------------------------------------------------------------
BOXOPEN_JSR = 0x7317        # `jsr $7347` in the box open ($72C4) — located, NOT patched (see §3)
DRAW_ENTRY = 0x7790         # `stx $1c / sty $1d` — the only path that turns a line index into MAWR
THUNK = 0x8FF5              # bank $82, MPR4 window $8000-$9FFF; 11 stable free bytes ($8FF5-$8FFF)
DESC = 0x72A4               # message-box descriptor: +0/+1 base word, +4 W, +5 H

# --- anchors: none of these bytes is written by this patch ----------------------------------------
# A1 = the box-open tail: jsr $7347 / stz $3533 / stz $3534 / stz $3537 / rts    (12 B, unique)
ANCHOR_BOXOPEN = bytes.fromhex('2047739c33359c34359c373560')
# A2 = the $7790 body AFTER the 4 bytes this patch owns: jsr $78d9 / jsr $7915     (6 B, unique)
ANCHOR_DRAW_TAIL = bytes.fromhex('20d978201579')
# A3 = the 5 code bytes before the thunk area ($8FF0-$8FF4): pins the free run's start (unique)
ANCHOR_FREE_TAIL = bytes.fromhex('a36f91d5b1')
# A4 = descriptor block A, $72A4..$72AE — the source of `limit` (unique)
ANCHOR_DESC = bytes.fromhex('e07404151b0602141e0811')

OLD_DRAW = bytes.fromhex('861c841d')                      # stx $1c / sty $1d
NEW_DRAW = bytes([0x20, THUNK & 0xFF, THUNK >> 8, 0xEA])  # jsr $8FF5 / nop


def clamp_thunk(limit):
    """stx $1c / cpy #limit+1 / bcc +2 / ldy #limit / sty $1d / rts                (11 B)

    `cpy #limit+1` + `bcc` = "index <= limit -> keep it", else Y and `$1d` become the last legal row.
    A is untouched, so `$78D9`'s caller still sees the pen x it set; X is untouched.
    """
    assert 0 <= limit <= 0xFE
    return bytes([0x86, 0x1C, 0xC0, limit + 1, 0x90, 0x02, 0xA0, limit, 0x84, 0x1D, 0x60])


# pinned: any edit to the builder trips this before a byte is written
EXPECT_CLAMP = '861cc0039002a002841d60'
assert clamp_thunk(2).hex() == EXPECT_CLAMP, clamp_thunk(2).hex()
assert len(clamp_thunk(2)) == 11


# ---------------------------------------------------------------------------------------------------
# image plumbing (same shape as build/romaji_name_patch.py)
def deframe(raw):
    """MODEL1/2352 -> the 2048-byte user-data stream the CD BIOS actually reads."""
    if len(raw) % SECTOR:
        raise SystemExit(f'image is not a whole number of {SECTOR}-byte sectors')
    out = bytearray()
    for i in range(len(raw) // SECTOR):
        base = i * SECTOR + HEADER
        out += raw[base:base + DATA]
    return bytes(out)


def to_file(ud_off, n):
    if (ud_off % DATA) + n > DATA:
        raise SystemExit(f'{n} B at ud {ud_off:#x} crosses a 2048-byte user-data boundary')
    return (ud_off // DATA) * SECTOR + HEADER + (ud_off % DATA)


def read_ud(raw, ud_off, n):
    out = bytearray()
    while n:
        take = min(n, DATA - (ud_off % DATA))
        fo = to_file(ud_off, take)
        out += raw[fo:fo + take]
        ud_off += take
        n -= take
    return bytes(out)


def find_hits(ud, pat):
    hits, i = [], ud.find(pat)
    while i >= 0:
        hits.append(i)
        i = ud.find(pat, i + 1)
    return hits


def find(ud, pat, what, expect=1):
    hits = find_hits(ud, pat)
    if len(hits) != expect:
        raise SystemExit(f'{what}: pattern {pat.hex()} has {len(hits)} hits, expected {expect}'
                         f' — the image moved; re-derive before patching')
    return hits[0]


def cdram_offset(bank, cpu):
    """CDRAM offset of a CPU address, by the MPR bank that maps its window.

        CDRAM = (bank - $80) * $2000 + (cpu & $1FFF)

    which is `build/state_gate.py`'s documented formula. $7506 lives in the $6000-$7FFF window
    (MPR3 = $81 in the state's own MPR snapshot): ($81-$80)*$2000 + $1506 = $3506. It is NOT
    "cpu - $4000" in general: $BFD9 (MPR5 = $83, window $A000) is $3FD9, and $DE5C (MPR6 = $84,
    window $C000) is $1E5C.
    """
    return ((bank - 0x80) << 13) + (cpu & 0x1FFF)


class Writer:
    def __init__(self, raw, check):
        self.raw = bytearray(raw)
        self.check = check
        self.n_written = 0
        self.n_would = 0

    def put(self, ud_off, want, what, accept=()):
        have = read_ud(self.raw, ud_off, len(want))
        if have == want:
            print(f'  already  ${ud_off:04X}  {what}')
            return False
        if have not in accept:
            raise SystemExit(f'  REFUSE   ${ud_off:04X}  {what}: found {have.hex(" ")}, '
                             f'expected one of {[a.hex(" ") for a in accept]}')
        if self.check:
            self.n_would += 1
            print(f'  WOULD    ${ud_off:04X}  {len(want):3d} B  {what}')
            print(f'           {have.hex(" ")}  ->  {want.hex(" ")}')
            return True
        off, rest = ud_off, bytes(want)
        while rest:
            take = min(len(rest), DATA - (off % DATA))
            fo = to_file(off, take)
            self.raw[fo:fo + take] = rest[:take]
            off += take
            rest = rest[take:]
        self.n_written += 1
        print(f'  wrote    ${ud_off:04X}  {len(want):3d} B  {what}')
        print(f'           {have.hex(" ")}  ->  {want.hex(" ")}')
        return True


# ---------------------------------------------------------------------------------------------------
def patch_image(path, check):
    raw = path.read_bytes()
    ud = deframe(raw)
    print(f'{path.name}: {len(raw)} B, {len(ud) // DATA} sectors of user data')

    hit1 = find(ud, ANCHOR_BOXOPEN, 'box-open tail (jsr $7347 / stz $3533/$3534/$3537)')
    hit2 = find(ud, ANCHOR_DRAW_TAIL, 'glyph drawer body (jsr $78d9 / jsr $7915)') - 4
    base = hit1 - BOXOPEN_JSR
    if hit2 - DRAW_ENTRY != base:
        raise SystemExit(f'the two anchors disagree on the block base ({base:#x} vs '
                         f'{hit2 - DRAW_ENTRY:#x}) — refusing')
    if ud[hit2:hit2 + 4] not in (OLD_DRAW, NEW_DRAW):
        raise SystemExit(f'$7790 does not start with stx $1c / sty $1d (or our jsr): '
                         f'{ud[hit2:hit2 + 4].hex(" ")} — refusing')

    if len(find_hits(ud, ANCHOR_DESC)) != 1:
        if len(find_hits(ud, ANCHOR_DESC[:5] + b'\x05' + ANCHOR_DESC[6:])) == 1:
            raise SystemExit('the descriptor now reads H=5 — that is build/l1_gate.py\'s variant, '
                             'whose pool limit is (5>>1)-1 = 1. Do not run this patch on it: '
                             're-derive the immediate or drop it (plan §5)')
        find(ud, ANCHOR_DESC, 'message-box descriptor $72A4')     # raises with the hit count
    desc = find(ud, ANCHOR_DESC, 'message-box descriptor $72A4')
    if desc != base + DESC:
        raise SystemExit(f'the descriptor anchor is at ud ${desc:06X}, not base + ${DESC:04X} '
                         f'(${base + DESC:06X}) — refusing')
    hdr_w, hdr_h = ud[desc + 4], ud[desc + 5]
    if hdr_h != 0x06 or hdr_w != 0x1B:
        raise SystemExit(f'descriptor is W={hdr_w} H={hdr_h}, not W=27 H=6.  Either the descriptor '
                         f'moved (re-derive), or build/l1_gate.py\'s H 6->5 change has landed — in '
                         f'that case the pool limit is (5>>1)-1 = 1 and this clamp must be '
                         f're-derived (or dropped), NOT written with 2; refusing')
    limit = (hdr_h >> 1) - 1
    blob = clamp_thunk(limit)

    print(f'  block base ud ${base:06X} = CPU $0000 (CPU $x lives at ud base+$x)')
    print(f'  descriptor $72A4 = {ud[desc:desc + len(ANCHOR_DESC)].hex(" ")}  -> '
          f'base ${ud[desc] | (ud[desc + 1] << 8):04X}, W={hdr_w}, H={hdr_h}, limit={limit}')
    print(f'  $7317 -> ud ${hit1:06X}   CDRAM ${cdram_offset(0x81, BOXOPEN_JSR):04X}  '
          f'(bank $81 / MPR3 / window $6000)')
    print(f'  $7790 -> ud ${hit2:06X}   CDRAM ${cdram_offset(0x81, DRAW_ENTRY):04X}  (same page)')
    print(f'  thunk -> ud ${base + THUNK:06X}   CDRAM ${cdram_offset(0x82, THUNK):04X}  '
          f'(bank $82 / MPR4 / window $8000), {len(blob)} B')

    t_off = base + THUNK
    if ud[t_off - len(ANCHOR_FREE_TAIL):t_off] != ANCHOR_FREE_TAIL:
        raise SystemExit(f'the bytes at ud ${t_off:06X} are not what $8FF0..$8FF4 held when this '
                         f'address was derived — refusing')

    w = Writer(raw, check)
    print('\nP   glyph destination clamp ($7790 -> thunk -> $78D9)')
    w.put(hit2, NEW_DRAW, f'$7790: stx $1c/sty $1d -> jsr ${THUNK:04X} + nop',
          accept=(OLD_DRAW, NEW_DRAW))

    print('\nT   thunk')
    have = ud[t_off:t_off + len(blob)]
    if have == blob:
        print(f'  already  ud ${t_off:06X}  {len(blob)} B  clamp thunk')
    elif any(b != 0xFF for b in have):
        raise SystemExit(f'  REFUSE   thunk area ud ${t_off:06X} is not $FF: {have.hex(" ")}')
    elif check:
        w.n_would += 1
        print(f'  WOULD    ud ${t_off:06X}  {len(blob):3d} B  clamp thunk')
        print(f'           {"ff " * len(blob)}-> {blob.hex(" ")}')
    else:
        off, rest = t_off, blob
        while rest:
            take = min(len(rest), DATA - (off % DATA))
            fo = to_file(off, take)
            w.raw[fo:fo + take] = rest[:take]
            off += take
            rest = rest[take:]
        w.n_written += 1
        print(f'  wrote    ud ${t_off:06X}  {len(blob):3d} B  clamp thunk')
        print(f'           {"ff " * len(blob)}-> {blob.hex(" ")}')

    if check:
        print(f'\ncheck only: {w.n_would} write(s) would be made; nothing written')
        return 0
    if len(w.raw) != len(raw):
        raise SystemExit('length changed — refusing to write')
    # read back through the sector framing: prove the bytes landed where asked
    out_ud = deframe(bytes(w.raw))
    if out_ud[hit2:hit2 + 4] != NEW_DRAW:
        raise SystemExit('post-write verification failed at $7790')
    if out_ud[t_off:t_off + len(blob)] != blob:
        raise SystemExit('post-write verification failed at the thunk')
    path.write_bytes(bytes(w.raw))
    print(f'\n-> {path.name}  {w.n_written} write(s)  sha1 '
          f'{hashlib.sha1(bytes(w.raw)).hexdigest()[:8]}  ({len(w.raw)} B; edcre still has to run)')
    return 0


# ---------------------------------------------------------------------------------------------------
# offline assertions (plan §4) — pure reads on Geargrafx .ggs, same block map as build/state_gate.py
WRAM, CDRAM, VRAM = 0x15, 0x8019, 0x48C67


def check_state(state_path, ref_path):
    blob = pathlib.Path(state_path).read_bytes()
    wram = blob[WRAM:WRAM + 0x8000]
    cdram = blob[CDRAM:CDRAM + 0x10000]
    vram = struct.unpack_from('<32768H', blob, VRAM)

    def cd(cpu):
        return cdram[cdram_offset(0x81, cpu)]

    base_word = cd(DESC) | (cd(DESC + 1) << 8)
    w, h = cd(DESC + 4), cd(DESC + 5)
    line, x = wram[0x7C], wram[0x7B]
    limit = (h >> 1) - 1
    addr = base_word + (((w * (line * 2)) + (x >> 3)) << 4)   # $78D9, y = $7C
    reach = base_word + (w * h) * 16                          # 162 tiles
    print(f'state   {pathlib.Path(state_path).name}')
    print(f'  descriptor $72A4: base ${base_word:04X}  W={w}  H={h}   '
          f'pool ${base_word:04X}..${reach - 1:04X}')
    print(f'  $7C={line}  $7B=${x:02X}  limit=(H>>1)-1={limit}   '
          f'glyph word ${addr:04X} (second half +$1B0)')

    ok = True
    if line > limit:
        print(f'  FAIL  $7C={line} exceeds the pool limit {limit}')
        ok = False
    elif addr + 0x1B0 >= reach:
        print(f'  FAIL  destination ${addr + 0x1B0:04X} leaves the pool (${reach - 1:04X})')
        ok = False
    else:
        print(f'  PASS  $7C within {limit} and the destination is inside the pool')

    if ref_path:
        ref = pathlib.Path(ref_path).read_bytes()
        rv = struct.unpack_from('<32768H', ref, VRAM)
        diff = [i for i in range(0x20) if vram[0x60 + i] != rv[0x60 + i]]
        if diff:
            head = ', '.join(f'0x{0x60 + i:X}: {rv[0x60 + i]:04X}->{vram[0x60 + i]:04X}'
                             for i in diff[:3])
            print(f'  FAIL  strip-row-scene: {len(diff)}/32 BAT words at 0x60..0x7F differ ({head})')
            ok = False
        else:
            print('  PASS  strip-row-scene: 32 BAT words at 0x60..0x7F identical to the reference')
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('disc', nargs='?', help='MODEL1/2352 Track 02 image (e.g. build/t2_en_disc.bin)')
    ap.add_argument('--check', action='store_true', help='report only, write nothing')
    ap.add_argument('--state', help='assert on a .ggs (read-only)')
    ap.add_argument('--ref', help='JP reference .ggs for the strip-row-scene assertion')
    a = ap.parse_args()

    rc = 0
    if a.state:
        rc |= check_state(a.state, a.ref)
    if a.disc:
        rc |= patch_image(pathlib.Path(a.disc), a.check)
    elif not a.state:
        ap.error('nothing to do: give a disc image or --state')
    return rc


if __name__ == '__main__':
    sys.exit(main())
