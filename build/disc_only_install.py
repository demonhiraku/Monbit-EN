"""Assemble the disc-only install: append the blob, patch the IPL block, fix EDC/ECC.

What it does (see build/disc_only_install.md A2-A4):

  1. appends 4 MODE1/2352 sectors carrying build/bank68_install.bin past the end of Track 2, then 4 more
     with build/bank69.bin (voice subtitles, s56; read by the installer's own CD_READ)
     (appending shifts no LBA, so every constant in the game stays valid),
  2. rewrites the IPL block at Track-2 LBA 1 so the BIOS loads those records into SysCardRAM and
     jumps to the installer:  IPLBLK = first appended record, IPLBLN = 4 (the whole 8 KB bank =
     the $C000-$DFFF MPR6 window), IPLSTA = $C000,
     IPLJMP = $CA00, IPLMPR6 = raw $E8 (the BIOS writes raw + $80 = $68),
  3. regenerates EDC/ECC over the whole track with build/vendor/edcre,
  4. writes build/t2_en_disc.bin + build/monbit_disc.cue.

    python build/disc_only_install.py [--src build/t2_en_dte_rec.bin] [--out build/t2_en_disc.bin]
"""
import argparse
import pathlib
import shutil
import struct
import subprocess
import sys

import reloc_text

SECTOR = 2352
HEADER = 16
DATA = 2048
TRACK_LBA0 = 230           # Track 2 INDEX 01 starts at file sector 230 for this disc
EDCRE = pathlib.Path('build/vendor/edcre/edcre-v1.1.0-windows-x86_64-static/edcre.exe')


def bcd(n):
    return ((n // 10) << 4) | (n % 10)


def msf(lba):
    f = lba + 150
    return f // (60 * 75), (f // 75) % 60, f % 75


def set_addr(sector, lba):
    m, s, f = msf(lba)
    sector[12] = bcd(m)
    sector[13] = bcd(s)
    sector[14] = bcd(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', default='build/t2_en_dte_rec.bin')
    ap.add_argument('--blob', default='build/bank68_install.bin')
    ap.add_argument('--out', default='build/t2_en_disc.bin')
    ap.add_argument('--cue', default='build/monbit_disc.cue')
    ap.add_argument('--subs', default='build/bank69.bin',
                    help='voice-subtitle bank (build/voice_subs_build.py): 4 more records, loaded by the installer')
    ap.add_argument('--enemy-table', default='build/enemy_names_table.bin',
                    help='s86 enemy-name table (4096 B) spliced into bank $69 $B000-$BFFF')
    ap.add_argument('--item-bank', default='build/bank7f.bin',
                    help='s86d narrow item-name bank $7F (8192 B, written at LBA 25300..25303)')
    ap.add_argument('--reloc-manifest', default='build/tr/rewrite/reloc.tsv',
                    help='message relocation manifest (build/reloc_text.py); absent = none')
    a = ap.parse_args()

    img = bytearray(pathlib.Path(a.src).read_bytes())
    blob = bytearray(pathlib.Path(a.blob).read_bytes())
    subs = bytearray(pathlib.Path(a.subs).read_bytes())
    if len(subs) != 4 * DATA:
        raise SystemExit(f'{a.subs} is {len(subs)} B, expected 8192 (bank $69 = 4 records)')
    etbl_p = pathlib.Path(a.enemy_table)
    if etbl_p.exists():
        etbl = etbl_p.read_bytes()
        if len(etbl) != 0x1000:
            raise SystemExit(f'{a.enemy_table} is {len(etbl)} B, expected 4096 ($B000-$BFFF)')
        if any(subs[0x1000:]):
            raise SystemExit(f'{a.subs} upper half ($B000-$BFFF) is not zero — overlaps enemy-name table')
        subs[0x1000:0x2000] = etbl
        print(f'enemy table: spliced {len(etbl)} B from {a.enemy_table} into bank $69 $B000-$BFFF')
    subs = bytes(subs)
    if len(img) % SECTOR:
        raise SystemExit('source is not a whole number of 2352-byte sectors')
    if len(blob) != 4 * DATA:
        raise SystemExit(f'blob is {len(blob)} B, expected 8192 (4 records = the whole bank)')

    def data(lba):
        o = (TRACK_LBA0 + lba) * SECTOR
        return img[o:o + SECTOR]

    # sanity: LBA 32 must be the resident program (its head is known from the disassembly)
    if data(32)[HEADER:HEADER + 2] != bytes.fromhex('d4d8'):
        raise SystemExit('LBA 0 is not where this track starts — check TRACK_LBA0')

    # Relocated message text: source records become 5-byte redirect stubs and the expanded text
    # lives in free card-RAM banks $6A-$7F, loaded from the pristine all-zero block at
    # reloc_text.RELOC_LBA.  Fill the installer's RELOC_LBA/RELOC_BANKS data cells ($CBF8/CBFB)
    # before the blob is appended; code bytes stay identical to install.bin.
    reloc = reloc_text.build(pathlib.Path(a.reloc_manifest), bytes(img))
    reloc_lba_cell = 0xCBF8 - 0xC000
    reloc_banks_cell = 0xCBFB - 0xC000
    if any(blob[reloc_lba_cell:reloc_banks_cell + 1]):
        raise SystemExit('RELOC_LBA/RELOC_BANKS cells $CBF8-$CBFB are not zero in the install blob')
    if reloc['bank_count']:
        reloc_text.apply_to_image(img, reloc)
        blob[reloc_lba_cell:reloc_lba_cell + 3] = reloc['lba'].to_bytes(3, 'big')
        blob[reloc_banks_cell] = reloc['bank_count']
        print(f"reloc: {len(reloc['rows'])} record(s), {reloc['bank_count']} bank(s) "
              f"($6A..${0x6A + reloc['bank_count'] - 1:02X}) at LBA {reloc['lba']} "
              f"(cells $CBF8/$CBFB)")
    else:
        print('reloc: none')

    # s86d ITEM-NAMES-NARROW-1: write bank $7F (narrow item-name font + 177 full names) into
    # pristine zero-run Track-2 LBA 25300..25303 and stamp ITEM_LBA at bank-$68 $CBF4-$CBF6.
    item_lba_cell = 0xCBF4 - 0xC000
    if any(blob[item_lba_cell:item_lba_cell + 3]):
        raise SystemExit('ITEM_LBA cell $CBF4-$CBF6 is not zero in the install blob')
    ib_p = pathlib.Path(a.item_bank)
    if not ib_p.exists():
        raise SystemExit(f'FATAL: {ib_p} missing — run python build/item_narrow_patch.py --build')
    item_bank = ib_p.read_bytes()
    if len(item_bank) != 4 * DATA:
        raise SystemExit(f'{ib_p} is {len(item_bank)} B, expected 8192 (bank $7F = 4 records)')
    item_lba = 25300
    for si in range(4):
        so = (TRACK_LBA0 + item_lba + si) * SECTOR
        if any(img[so + HEADER:so + HEADER + DATA]):
            raise SystemExit(f'FATAL: target LBA {item_lba + si} for bank $7F is not zero in source image')
        img[so + HEADER:so + HEADER + DATA] = item_bank[si * DATA:(si + 1) * DATA]
    blob[item_lba_cell:item_lba_cell + 3] = item_lba.to_bytes(3, 'big')
    print(f'item bank: wrote 8192 B from {ib_p} at LBA {item_lba}-{item_lba + 3} (bank $7F, cell $CBF4)')

    # 1. append the four records
    first = len(img) // SECTOR - TRACK_LBA0        # first free (unused) LBA after the track
    # s56 voice subtitles: bank $69 follows bank $68's records. The installer reads its LBA from the
    # data cell SUBS_LBA ($CBFD, hi/mid/lo; helpers/install.asm), which must be zero in the built blob:
    # fill it here, BEFORE the blob is appended. The installer's code itself is never touched.
    sub_lba = first + 4
    cell = 0xCBFD - 0xC000
    if any(blob[cell:cell + 3]):
        raise SystemExit(f'SUBS_LBA cell $CBFD is not zero in {a.blob}: {blob[cell:cell + 3].hex(" ")}')
    blob[cell:cell + 3] = sub_lba.to_bytes(3, 'big')
    print(f'installer: bank $69 CD_READ at LBA {sub_lba} (data cell $CBFD)')
    payload = bytes(blob) + subs
    for i in range(8):
        sec = bytearray(SECTOR)
        sec[0:12] = bytes.fromhex('00ffffffffffffffffffff00')   # sync
        set_addr(sec, first + i)
        sec[15] = 0x01                                          # MODE1
        sec[HEADER:HEADER + DATA] = payload[i * DATA:(i + 1) * DATA]
        img += sec
    print(f'appended 4 records at LBA {first}-{first + 3} (bank $68) and 4 at {sub_lba}-{sub_lba + 3} (bank $69)')

    # 2. the IPL block (Track-2 LBA 1, data offset 0..13)
    ipl = (TRACK_LBA0 + 1) * SECTOR + HEADER
    old = bytes(img[ipl:ipl + 14])
    img[ipl + 0:ipl + 3] = first.to_bytes(3, 'big')   # IPLBLK, 24-bit big-endian
    img[ipl + 3] = 4                                  # IPLBLN (the whole 8 KB bank)
    img[ipl + 4:ipl + 6] = struct.pack('<H', 0xC000)  # IPLSTA
    img[ipl + 6:ipl + 8] = struct.pack('<H', 0xCA00)  # IPLJMP -> the installer
    img[ipl + 8:ipl + 13] = bytes([0, 1, 2, 3, 0xE8]) # MPR2..5 = CD RAM pages, MPR6 raw $E8 -> $68
    img[ipl + 13] = 0                                 # OPENMODE
    print(f'IPL block {old.hex(" ")}')
    print(f'        -> {bytes(img[ipl:ipl + 14]).hex(" ")}')

    pathlib.Path(a.out).write_bytes(bytes(img))

    # 3. EDC/ECC everywhere — FAIL CLOSED. A disc with stale checksums is not a build
    #    result, it is a trap: the game boots in some emulators and not others, and the
    #    failure looks like a data bug. Never continue without edcre.
    if not EDCRE.exists():
        raise SystemExit(f'FATAL: {EDCRE} missing - refusing to emit an image with unpatched '
                         f'EDC/ECC (the disc would boot only by luck)')
    r = subprocess.run([str(EDCRE), '-k', '-s', str(TRACK_LBA0), '-i', a.out],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f'FATAL: edcre exited {r.returncode}\n{r.stdout[-800:]}\n{r.stderr[-800:]}')
    tail = [l for l in r.stdout.splitlines() if 'EDC' in l or 'ECC' in l]
    if not tail:
        raise SystemExit('FATAL: edcre produced no EDC/ECC summary - checksums unverified')
    print('edcre:', tail[-1])

    # 4. cue pointing at the new track
    cue = pathlib.Path('build/monbit_rec.cue').read_text()
    cue = cue.replace('build/t2_en_dte_rec.bin', a.out)
    pathlib.Path(a.cue).write_text(cue)
    print(f'-> {a.out}  ({len(img) // SECTOR} sectors)')
    print(f'-> {a.cue}')
    print('\nboot it COLD (no --state) with the stock card:')
    print(f'  python build/pceharness.py --content {a.cue} --sysdir build/vendor/stocksys '
          f'--frames 900 --press START:120 --shot build/shots/install_boot.png')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
