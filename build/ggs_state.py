"""Read regions out of a Geargrafx `.ggs` savestate.

The container is NOT a mednafen var-stream (which is what `state_from_disc.py` expects) — it is a flat,
**uncompressed** concatenation written by `GeargrafxCore::SaveState`, and the layout is documented in
the emulator's own source rather than guessable:

    bool cdrom_hardware_enabled          1 B
    u32  content_crc                     4 B
    u64  master_clock_cycles             8 B     -> body starts at 0x0D
    Memory::SaveState                   mpr[8], wram[0x8000],
                                        u32 cdrom_ram_size + data,
                                        u32 card_ram_size + data,
                                        card_ram_start, card_ram_end,
                                        backup_ram[0x800], backup_ram_enabled,
                                        io_buffer, mpr_buffer, mapper_type
    huc6202, huc6260, huc6270_1 (VRAM), huc6270_2, huc6280,
    audio, input, [cdrom, scsi, cdrom_audio, adpcm], random

(`src/memory.cpp::Memory::SaveState`, `src/geargrafx_core.cpp::GeargrafxCore::SaveState`.)

Self-check on Monbit's states: bytes `0x0D..0x14` equal `MPR[0..7]` from `get_huc6280_status`, and the
size fields decode to sensible values (`cdrom_ram_size=65536`, `card_ram_size=196608`).

## VRAM's offset is anchored, not computed

The offsets after `Memory` depend on huc6202/huc6260's own layouts, which this tool does not model.
Instead VRAM is **anchored empirically** and the anchor is verifiable:

  1. `save_state_file` to a scratch path;
  2. `read_memory(area=4 /*VRAM*/, offset="0800", size=256)` on the same live machine;
  3. find that exact byte sequence in the file — one unique hit;
  4. `vram_base = hit - 0x1000`  (the slice starts 0x1000 bytes into VRAM)

For the Monbit build/BIOS/emulator version in use that gives **0x048C67**, and the structure agrees: it
leaves 1,082 B between the end of `Memory` (0x04882B by the size fields) and VRAM for huc6202+huc6260,
which is what a 512-entry VCE palette (1,024 B) plus registers costs. Re-anchor if any of build/BIOS/
emulator version changes; do not trust a hard-coded number across those.

Usage:
  python build/ggs_state.py info  build/shots/narration_en.ggs
  python build/ggs_state.py vram  build/_jp_startcont.ggs out.bin [--base 0x48C67]
  python build/ggs_state.py mpr   build/_jp_startcont.ggs
"""
import argparse
import pathlib
import struct
import sys

BODY = 0x0D                 # after cdrom_hardware_enabled + content_crc + master_clock_cycles
VRAM_BASE_DEFAULT = 0x048C67
VRAM_SLICE_IN_VRAM = 0x1000  # the offset the anchor slice is read from


def fields(blob):
    """Decode the header + the Memory region's size fields."""
    out = {'cdrom_hardware_enabled': bool(blob[0]),
           'content_crc': struct.unpack_from('<I', blob, 1)[0],
           'master_clock_cycles': struct.unpack_from('<Q', blob, 5)[0],
           'mpr': list(blob[BODY:BODY + 8])}
    p = BODY + 8
    out['wram'] = (p, 0x8000)
    p += 0x8000
    out['cdrom_ram_size'] = struct.unpack_from('<I', blob, p)[0]
    p += 4
    out['cdrom_ram'] = (p, out['cdrom_ram_size'])
    p += out['cdrom_ram_size']
    out['card_ram_size'] = struct.unpack_from('<I', blob, p)[0]
    p += 4
    out['card_ram'] = (p, out['card_ram_size'])
    p += out['card_ram_size']
    out['memory_tail'] = p        # card_ram_start/end, backup_ram, flags, mapper
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['info', 'vram', 'mpr', 'card'])
    ap.add_argument('state')
    ap.add_argument('out', nargs='?')
    ap.add_argument('--base', default=hex(VRAM_BASE_DEFAULT))
    a = ap.parse_args()

    blob = pathlib.Path(a.state).read_bytes()
    f = fields(blob)

    if f['mpr'][0] == 0 and f['cdrom_ram_size'] > 0x1000000:
        raise SystemExit('these size fields are nonsense — wrong container or wrong build: '
                         'is this really a Geargrafx .ggs?')

    if a.cmd == 'mpr':
        print('MPR[0..7]:', ' '.join(f'{b:02X}' for b in f['mpr']))
        return 0

    if a.cmd == 'info':
        print(f'{a.state}  {len(blob)} B')
        print(f"  cdrom_hardware_enabled={f['cdrom_hardware_enabled']}  "
              f"content_crc=0x{f['content_crc']:08X}  cycles={f['master_clock_cycles']}")
        print(f"  MPR[0..7] = {' '.join(f'{b:02X}' for b in f['mpr'])}")
        for k in ('wram', 'cdrom_ram', 'card_ram'):
            o, n = f[k]
            print(f'  {k:10s} 0x{o:06X}  {n} B')
        print(f'  memory_tail starts at 0x{f["memory_tail"]:06X}')
        # the tail after the two size-prefixed blocks: card_ram_start, card_ram_end,
        # backup_ram[0x800], backup_ram_enabled, io_buffer, mpr_buffer, mapper_type
        tail = 2 + 2 + 0x800 + 1 + 1 + 8 + 1
        mem_end = f['memory_tail'] + tail
        print(f'  Memory region ends ~0x{mem_end:06X}')
        base = int(a.base, 0) if isinstance(a.base, str) else a.base
        print(f'  VRAM (anchored)   0x{base:06X}  65536 B  '
              f'[gap left for huc6202+huc6260 = {base - mem_end} B; '
              f'a 512-colour VCE palette alone is 1024 B]')
        return 0

    if a.cmd == 'card':
        # SysCardRAM canary check. Banks $68-$7F are the 192 KB Super System Card expansion RAM;
        # the game is proven (static) never to map them, so a uniform fill must survive a session.
        o, n = f['card_ram']
        data = blob[o:o + n]
        want = int(a.out, 0) if a.out else None          # optional expected fill byte
        print(f'card_ram 0x{o:06X}  {n} B  ({n // 0x2000} banks from $68)')
        bad_total = 0
        for b in range(0x68, 0x68 + n // 0x2000):
            seg = data[(b - 0x68) * 0x2000:(b - 0x67) * 0x2000]
            if want is None:
                nz = sum(1 for v in seg if v)
                print(f'  ${b:02X}: nonzero {nz:5d} / {len(seg)}  distinct {len(set(seg))}')
                continue
            off = [i for i, v in enumerate(seg) if v != want]
            bad_total += len(off)
            tag = 'INTACT' if not off else f'TOUCHED {len(off)}'
            first = '' if not off else (f'  first ${b:02X}:{off[0]:04X} = {seg[off[0]]:02X}' +
                                        (f'  last ${b:02X}:{off[-1]:04X} = {seg[off[-1]]:02X}'))
            print(f'  ${b:02X}: {tag}{first}')
        if want is not None:
            print(f'{bad_total} byte(s) differ from {want:02X} across {n // 0x2000} banks')
            return 0 if bad_total == 0 else 1
        return 0

    base = int(a.base, 0) if isinstance(a.base, str) else a.base
    if base + 0x10000 > len(blob):
        raise SystemExit(f'VRAM base 0x{base:X} + 64K runs past the file')
    data = blob[base:base + 0x10000]
    pathlib.Path(a.out).write_bytes(data)
    print(f'wrote {len(data)} B of VRAM -> {a.out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
