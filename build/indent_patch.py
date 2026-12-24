"""Make continuation lines start at the same x as the first line of the box.

Measured on screen: line 1 of a box starts 3 px further right than lines 2+, because line 1 keeps the
box's pixel phase while the newline path zeroes the fine x (`$7506: stz $7b`). The two routes are

  explicit newline (`0x0D`)     game code `$7506: stz $7b / jsr $775b`
  automatic wrap (192 px)       card advance routine, same `stz $7b / jsr $775b`

so both are patched to call one helper that sets the phase instead of clearing it:

  `$FF5A  lda #$03 / sta $7b / jmp $775b        (7 B in the card's bank 0 free run $FF5A-$FF69)`

Cost: none in characters — the widest continuation line is 192 px and the box keeps ~40 px of empty
margin on the right, so a 3 px shift stays inside it. First lines are untouched.

Usage:
  python build/indent_patch.py --card build/card_vwf.pce --card-out build/card_align.pce
  python build/indent_patch.py --disc build/t2_en_final.bin --disc-out build/t2_aligned.bin
  python build/indent_patch.py --state build/scene2.raw --state-out build/scene_al.raw
"""
import argparse
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).parent
HELPER = 0xFF5A
EDCRE = HERE / 'vendor/edcre/edcre-v1.1.0-windows-x86_64-static/edcre.exe'

PHASE = 0x03                       # what line 1 does: fine x 3 at the box origin
OLD = bytes([0x64, 0x7B, 0x20, 0x5B, 0x77])          # stz $7b / jsr $775b
NEW = bytes([0x20, HELPER & 0xFF, HELPER >> 8, 0xEA, 0xEA])   # jsr helper / nop / nop

# Two line breaks matter and they look alike, so each is matched by the bytes in front of it:
#   $7506 box text newline  <- `cmp $fe / beq +1 / rts`
#   $75xx auto-wrap         <- `jsr $7770 / cmp $7b / bne +5`
# A third copy (after `lda $3534 / sta $7c`) belongs to a menu path and is left alone.
ANCHORS = [
    (bytes([0xC5, 0xFE, 0xF0, 0x01, 0x60]), 'box newline'),
    (bytes([0x70, 0x77, 0xC5, 0x7B, 0xD0, 0x05]), 'auto-wrap'),
]
# A third copy sits after `lda $3534 / sta $7c` (`ad 34 35 85 7c`). It was assumed to be a menu path
# and left alone; a 0x1E page break draws its new box through it, which is where continuation lines
# after a page break start 3 px left. Opt-in until a pixel measurement proves it (`--page-site`).
PAGE_SITE = (bytes([0xAD, 0x34, 0x35, 0x85, 0x7C]), 'page break')


def new_bytes(helper_addr=HELPER):
    """jsr <helper> + 2 NOPs — the 5 bytes that replace `stz $7b / jsr $775b`"""
    return bytes([0x20, helper_addr & 0xFF, helper_addr >> 8, 0xEA, 0xEA])


def helper():
    """lda #phase / sta $7b / jmp $775b"""
    return bytes([0xA9, PHASE, 0x85, 0x7B, 0x4C, 0x5B, 0x77])


def patch_plain(blob, where):
    """Card-side wrap: the advance routine's own `stz $7b / jsr $775b` (exactly one in the card)."""
    if blob.find(NEW) >= 0 and blob.find(OLD) < 0:
        print(f'{where}: already carries the phase fix')
        return blob
    hits, i = [], blob.find(OLD)
    while i >= 0:
        hits.append(i)
        i = blob.find(OLD, i + 1)
    if len(hits) != 1:
        raise SystemExit(f'{where}: expected 1 wrap site, found {len(hits)} '
                         f'at {[hex(h) for h in hits][:6]}')
    blob[hits[0]:hits[0] + len(OLD)] = NEW
    print(f'{where}: wrap phase patched at {hits[0]:#08x}')
    return blob


def patch_one(blob, where, page_site=False, helper_addr=HELPER):
    """Patch each line-break site, located by the bytes in front of it.

    The rule being applied is the standard VWF one: a line break resets the pen to the **line origin**,
    never to zero. Resetting to zero is the classic alignment bug — continuation lines then sit a few
    pixels left of line 1 whenever the origin has a sub-cell phase (ours: 3 px).
    """
    new = new_bytes(helper_addr)
    patched = 0
    sites = list(ANCHORS) + ([PAGE_SITE] if page_site else [])
    for anchor, label in sites:
        if blob.find(anchor + new) >= 0:
            print(f'{where}: {label} already carries the phase fix')
            continue
        full = anchor + OLD
        hits, i = [], blob.find(full)
        while i >= 0:
            hits.append(i)
            i = blob.find(full, i + 1)
        if len(hits) != 1:
            raise SystemExit(f'{where}/{label}: expected 1 site, found {len(hits)} '
                             f'at {[hex(h) for h in hits][:6]}')
        start = hits[0] + len(anchor)
        assert bytes(blob[start:start + len(OLD)]) == OLD
        blob[start:start + len(OLD)] = new
        print(f'{where}: {label} phase patched at {start:#08x}')
        patched += 1
    return blob


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--card', default=None)
    ap.add_argument('--card-out', default='build/card_align.pce')
    ap.add_argument('--disc', default=None)
    ap.add_argument('--disc-out', default=None)
    ap.add_argument('--state', default=None)
    ap.add_argument('--state-out', default=None)
    ap.add_argument('--page-site', action='store_true',
                    help='also patch the `lda $3534 / sta $7c` copy (0x1E page-break new box)')
    a = ap.parse_args()

    if a.card:
        card = bytearray(pathlib.Path(a.card).read_bytes())
        off = HELPER - 0xE000                      # bank 0: file = cpu - $E000
        seg = card[off:off + len(helper())]
        if bytes(seg) == helper():
            print(f'card {HELPER:#06x}: phase helper already present')
        elif any(x not in (0x00, 0xFF) for x in seg):
            raise SystemExit(f'helper target {HELPER:#06x} is not free ({seg.hex()})')
        else:
            card[off:off + len(helper())] = helper()
            print(f'card {HELPER:#06x}: phase helper {len(helper())} B')
        card = patch_plain(bytearray(card), 'card advance routine')
        pathlib.Path(a.card_out).write_bytes(bytes(card))
        print(f'wrote {a.card_out}')

    for kind, src, dst in (('disc', a.disc, a.disc_out), ('state', a.state, a.state_out)):
        if not src:
            continue
        blob = patch_one(bytearray(pathlib.Path(src).read_bytes()), f'{kind} code', a.page_site)
        out = dst or src
        pathlib.Path(out).write_bytes(bytes(blob))
        if kind == 'disc':
            r = subprocess.run([str(EDCRE), '-k', '-s', '230', out], capture_output=True, text=True)
            print('  edcre:', ((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-1:])
        print(f'wrote {out}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
