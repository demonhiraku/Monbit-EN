"""DTE decoder for the patched System Card: expand codes 0xA0-0xF7 into two ASCII chars.

The pump (`$73FB`) draws one byte per call and advances a 24-bit script pointer through `$7598`,
which adds **A = $352E** to the pointer. So a code byte can be turned into two characters without
touching the message format:

  call 1  code 0xAx -> emit table[2k], set flag, `stz $352E`   (pointer does NOT advance)
  call 2  still 0xAx -> emit table[2k+1] because flag is set, `$352E = 1` (pointer advances)

Three pieces, each verified against the current card before writing:

  card bank 1  $D94F  decoder (58 B)    — bank 1 is mapped in MPR6 while the card runs
  card bank 1  $DA00  table (88x2 B)    — bank 1 free run $D94F-$DC76 (808 B)
  card bank 0  $FFB0  trampoline (42 B) — free run $FFB0-$FFDB (44 B)
  game code    $7411  8-byte hook        — replaces cmp#80/bcc/cmp#A0/bcs with
                                          jsr trampoline / bcc $746B / jmp $7419

Why 0xA0-0xF7 and not 0x80: `$7411` sends 0x80-0x9F down the **two-byte SJIS kanji** path, and
0xA0+ bytes used to fall through to the unpatched katakana bias (blank). Taking 0xA0-0xF7 gives 88
codes that cost nothing else.

RAM: `$35B5` flag (moved off `$353E` — that byte is name slot 0 in the marker table at `$7658`, so
every DTE decode corrupted the enemy name), `$35B6` saved byte, `$35B7` saved MPR6 — all zero in
every savestate and unused in the disassembly.

Usage:
  python build/dte_patch.py --table build/dte_table_rec.bin [--card build/card_vwf.pce] [--card-out ...]
  python build/dte_patch.py --table ... --disc build/t2_vwf.bin --out build/t2_dte.bin
"""
import argparse
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import vwf_patch as V   # noqa: E402  (patch_code / the code-window anchor)

CARD_IN = HERE / 'card_vwf.pce'
CARD_OUT = HERE / 'card_dte_rec.pce'
EDCRE = HERE / 'vendor/edcre/edcre-v1.1.0-windows-x86_64-static/edcre.exe'

DEC = 0xD94F            # card bank 1, right after the fetch stub
TBL = 0xDA00            # card bank 1, inside the $D94F-$DC76 free run
TRAMP = 0xFFB0          # card bank 0 free run ($FFB0-$FFDB)
HOOK = 0x7411           # pump byte dispatch
NORMAL = 0x7464         # <0x80 and >=0xA0 land here (control/ASCII handling)
DISPATCH = 0x746B       # entry into $7464's body PAST `sta $352e` — the pump's advance write at
                        # $7467 would clobber the decoder's hold ($352E=0) on the first half of a pair
KANJI = 0x7419          # 0x80-0x9F two-byte SJIS path

FLAG = 0x35B5           # card build only: that byte is NOT name slot 0, but $35B5-$35BA IS a stock
                        # string buffer (a copy from $38BC of up to five characters + terminator),
                        # so this is the legacy path's compromise; nothing of the shipping build
                        # uses it.
FLAG_B68 = 0xC670       # the shipping decoder's flag: bank $68 (mapped at $C000) at a byte the
                        # bank-$68 layout never uses. Stock never maps bank $68 — unreachable by
                        # construction, not by measurement. disc_only.py passes this to decoder().
SAVE = 0x35B6           # NOT $353F: the number-string buffer walks over $353F and $3540 too
MPR = 0x35B7             # saved MPR6 — was $3540, inside the number string
NAME_SLOTS = (0x353E, 0x354E, 0x355E, 0x356E, 0x357E, 0x3695, 0x369E, 0x36A7)
# The text system formats numbers into name slot 0 and past it: a 3-digit "100" is
# 82 50 82 4F 82 4F and sits at $353E-$3543 in every state that holds it ($353A itself is
# never the start). Anything of ours parked in that run is rewritten by the next number the
# game formats; session 56 caught it live with a write watchpoint on $353B-$3541. The window
# below is the whole slot-0 run, not just the 3-digit case.
NUMBER_BUFFER = range(0x353E, 0x3544)
for _name, _addr in (('FLAG', FLAG), ('SAVE', SAVE), ('MPR', MPR)):
    if _addr in NAME_SLOTS:
        raise SystemExit(f'{_name} {_addr:#06x} is a name slot — every DTE decode would corrupt it')
    if _addr in NUMBER_BUFFER:
        raise SystemExit(f'{_name} {_addr:#06x} is inside the number-string buffer $353A-$3543 — '
                         f'the game formats numbers straight over it')


def bank_file(card, cpu_addr):
    """Card CPU address -> file offset (bank 0 = CPU $E000, bank 1 = CPU $C000)."""
    return card.cpu_to_file(cpu_addr)


def cpu_to_file(addr):
    """Card CPU address -> card file offset.

    bank 0 = CPU $E000-$FFFF = file 0x0000-0x1FFF; bank 1 = CPU $C000-$DFFF = file 0x2000-0x3FFF.
    (cardfont.py has this; vwf_patch.py does not, and falling back to `0x2000 + (addr-0xC000)` for a
    bank-0 address silently wrote the trampoline to file 0x5FB0 instead of 0x1FB0.)
    """
    if addr >= 0xE000:
        return addr - 0xE000
    if addr >= 0xC000:
        return 0x2000 + (addr - 0xC000)
    raise SystemExit(f'{addr:#06x} is neither a card bank 0 nor bank 1 address')


def decoder():
    """A = script byte, returns A = char to draw; sets $352E (0 hold / 1 advance / 2 kanji). 58 bytes."""
    # 96 codes ($A0-$FF): the `cmp #$F8 / bcs literal` guard is GONE, so both blocks that followed it
    # move up by its 4 bytes (45-4 / 54-4). The two branch displacements are computed from these, so
    # the bcc targets stay correct without touching the branch bytes.
    lit = 41
    kan = 50
    b = bytearray()
    b += bytes([0xC9, 0x80, 0x90, lit - 4])                   # cmp #$80 / bcc literal
    b += bytes([0xC9, 0xA0, 0x90, kan - 8])                   # cmp #$a0 / bcc kanji
    b += bytes([0x38, 0xE9, 0xA0])                            # sec / sbc #$a0
    b += bytes([0x0A, 0xAA])                                  # asl a / tax   (idx = 2k)
    b += bytes([0xAD, FLAG & 0xFF, FLAG >> 8])                # lda flag
    b += bytes([0xD0, 0x0A])                                  # bne second
    b += bytes([0xBD, TBL & 0xFF, TBL >> 8])                  # lda table,x   (first char)
    b += bytes([0xEE, FLAG & 0xFF, FLAG >> 8])                # inc flag
    b += bytes([0x9C, 0x2E, 0x35])                            # stz $352e     (hold the pointer, abs)
    b += bytes([0x60])                                        # rts
    # second half (offset 32)
    b += bytes([0xE8])                                        # inx
    b += bytes([0xBD, TBL & 0xFF, TBL >> 8])                  # lda table,x
    b += bytes([0x9C, FLAG & 0xFF, FLAG >> 8])                # stz flag      (abs)
    b += bytes([0xA2, 0x01])                                  # ldx #$01
    b += bytes([0x8E, 0x2E, 0x35])                            # stx $352e     (advance one byte)
    b += bytes([0x60])                                        # rts
    # literal / control / >=0xf8 (offset 45): one byte, advance one. The hook now enters the
    # dispatch at $746B (past the pump's own `sta $352e`), so the decoder owns $352E here too.
    b += bytes([0x9C, FLAG & 0xFF, FLAG >> 8])                # stz flag      (abs)
    b += bytes([0xA2, 0x01])                                  # ldx #$01
    b += bytes([0x8E, 0x2E, 0x35])                            # stx $352e     (advance one byte)
    b += bytes([0x60])                                        # rts
    # kanji lead 0x80-0x9f (offset 54): the pump set $352e=2 at $7408, leave it; just clear the phase
    # so a stray kanji lead self-corrects the alternation like any non-pair byte.
    # CARRY MUST BE SET: the pump tests it to choose the pair path ($7419 -> jsr $75DF). Returning
    # carry clear here sent every $80-$9F byte to $746B instead, which made $75DF - the marker test,
    # the M/Q/D/S table at $7668 and the name fetch through $3695 - unreachable dead code, and drew
    # `81 97` as the full-width-lower fallback glyph 'b'. Measured 2026-11-29: hot-patching `sec`
    # into the running bank turned `bb used telepathy.` into the substituted name cell.
    b += bytes([0x9C, FLAG & 0xFF, FLAG >> 8])                # stz flag      (abs)
    b += bytes([0x38])                                        # sec           (C=1 -> pair path)
    b += bytes([0xA0, 0x01])                                  # ldy #$01      the pump reads the
                                                              # pair's trail byte with `lda ($79),y`
                                                              # at $741B and the dispatcher's index
                                                              # `tay` left Y=6 there; restore the
                                                              # Y=1 that $740B set
    b += bytes([0x60])                                        # rts
    assert len(b) == kan + 7, len(b)
    return bytes(b)


def trampoline():
    """Map card bank 1 into MPR6, call the decoder, restore. Carry = kanji path. 39 bytes.

    MPR6 is the MPR that puts card bank 1 at $C000-$DFFF. Measured: `tam #$40` is the operand that
    does it - the listing of dshadoff's source shows `TMA6`/`TAM6` assembling to `43 40`/`53 40`, and
    a probe that maps with `#$40` reads the width table at $D8E0 correctly. `#$60` sets two MPRs at
    once and unmaps CDRAM (blank screen).
    """
    b = bytearray()
    b += bytes([0x8D, SAVE & 0xFF, SAVE >> 8])                # sta save
    b += bytes([0x43, 0x40])                                  # tma #$40   A = MPR6
    b += bytes([0x8D, MPR & 0xFF, MPR >> 8])                  # sta mpr
    b += bytes([0xA9, 0x01, 0x53, 0x40])                      # lda #$01 / tam #$40
    b += bytes([0xAD, SAVE & 0xFF, SAVE >> 8])                # lda save
    b += bytes([0x20, DEC & 0xFF, DEC >> 8])                  # jsr decoder
    b += bytes([0x8D, SAVE & 0xFF, SAVE >> 8])                # sta save
    b += bytes([0xAD, MPR & 0xFF, MPR >> 8])                  # lda mpr
    b += bytes([0x53, 0x40])                                  # tam #$40  (restore)
    b += bytes([0xAD, SAVE & 0xFF, SAVE >> 8])                # lda save
    b += bytes([0xC9, 0x80, 0x90, 0x08])                      # cmp #$80 / bcc done      (<0x80: C=0)
    b += bytes([0xC9, 0xA0, 0xB0, 0x02])                      # cmp #$a0 / bcs big
    b += bytes([0x38, 0x60])                                  # sec / rts               (kanji: C=1)
    b += bytes([0x18, 0x60])                                  # big: clc / rts          (>=0xA0: C=0)
    b += bytes([0x60])                                        # done: rts
    return bytes(b)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--table', default='build/dte_table_rec.bin')
    ap.add_argument('--card', default=str(CARD_IN))
    ap.add_argument('--card-out', default=str(CARD_OUT))
    ap.add_argument('--disc', default=None, help='also patch this Track 2 image')
    ap.add_argument('--disc-out', default='build/t2_dte.bin')
    ap.add_argument('--state', default=None, help='patch the hook into a converted savestate (.raw)')
    ap.add_argument('--state-out', default='build/dte_state.raw')
    a = ap.parse_args()

    table = pathlib.Path(a.table).read_bytes()
    n_codes = len(table) // 2
    if n_codes > 96:
        raise SystemExit(f'table has {n_codes} codes, the decoder handles 96 (0xA0-$FF)')

    card = bytearray(pathlib.Path(a.card).read_bytes())
    dec, tr = decoder(), trampoline()
    # every region must be $FF or zero before we write it
    for name, addr, blob in (('decoder', DEC, dec), ('table', TBL, table), ('trampoline', TRAMP, tr)):
        off = cpu_to_file(addr)
        seg = card[off:off + len(blob)]
        if any(x not in (0x00, 0xFF) for x in seg):
            raise SystemExit(f'{name} target {addr:#06x} is not free ({seg[:8].hex()})')
        card[off:off + len(blob)] = blob
        print(f'card {addr:#06x}: {name} {len(blob)} B')
    if n_codes < 96:
        print(f'  (table has {n_codes} codes; codes {0xA0 + n_codes:#04x}-$FF are not in the table '
              f'and must not appear in text)')
    pathlib.Path(a.card_out).write_bytes(bytes(card))
    print(f'wrote {a.card_out}')

    hook = bytes([0x20, TRAMP & 0xFF, TRAMP >> 8,      # jsr trampoline
                  0x90, DISPATCH - (HOOK + 5),         # bcc $746B (past $7464's sta $352e)
                  0x4C, KANJI & 0xFF, KANJI >> 8])     # jmp $7419

    if a.disc:
        data = bytearray(pathlib.Path(a.disc).read_bytes())
        base = 0x09A308 - 0x74B9                          # same anchor as vwf_patch.patch_disc
        hook = bytes([0x20, TRAMP & 0xFF, TRAMP >> 8,      # jsr trampoline
                      0x90, DISPATCH - (HOOK + 5),         # bcc $746B (past $7464's sta $352e)
                      0x4C, KANJI & 0xFF, KANJI >> 8])     # jmp $7419
        # locate the dispatch by its own bytes rather than trusting the anchor to the byte:
        # `cmp #$80 / bcc / cmp #$a0 / bcs` is unique in this window
        pat = bytes([0xC9, 0x80, 0x90, 0x4F, 0xC9, 0xA0, 0xB0, 0x4B])
        guess = base + HOOK
        lo, hi = guess - 0x40, guess + 0x40
        found = data.find(pat, lo, hi)
        if found < 0:
            raise SystemExit(f'pump dispatch pattern not found near t2 {guess:#08x}; '
                             f'context {bytes(data[guess - 8:guess + 12]).hex()}')
        off = found
        print(f'pump dispatch found at t2 {off:#08x} (anchor guess {guess:#08x}, delta {off - guess:+d})')
        old = bytes(data[off:off + 8])
        print(f'disc {HOOK:#06x} (t2 {off:#08x}): {old.hex()} -> {hook.hex()}')
        data[off:off + 8] = hook
        pathlib.Path(a.disc_out).write_bytes(bytes(data))
        r = subprocess.run([str(EDCRE), '-k', '-s', '230', a.disc_out], capture_output=True, text=True)
        print('  edcre:', ((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-1:])
        print(f'wrote {a.disc_out}')

    if a.state:
        blob = bytearray(pathlib.Path(a.state).read_bytes())
        pat = bytes([0xC9, 0x80, 0x90, 0x4F, 0xC9, 0xA0, 0xB0, 0x4B])
        hits, i = [], blob.find(pat)
        while i >= 0:
            hits.append(i)
            i = blob.find(pat, i + 1)
        if len(hits) != 1:
            raise SystemExit(f'expected 1 dispatch pattern in the state, found {len(hits)} at '
                             f'{[hex(h) for h in hits][:5]}')
        blob[hits[0]:hits[0] + 8] = hook
        pathlib.Path(a.state_out).write_bytes(bytes(blob))
        print(f'state {hits[0]:#08x}: hook applied -> {a.state_out}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
