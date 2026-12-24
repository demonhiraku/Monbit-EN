"""Unwrap a RetroArch RZIP savestate into the raw libretro serialize blob.

Layout observed in RetroArch's states for this core:
    "#RZIPv"  (6 bytes)
    ... 14 bytes of header/padding ...
    then a sequence of blocks:  u32 compressed_size (LE), zlib data
The first block's size sits at offset 20, so the block stream starts there.

Usage: python build/rzip.py STATE -o OUT
       python build/rzip.py STATE1 STATE2 ...   (writes OUT = <state>.raw)
"""
import argparse
import pathlib
import struct
import zlib


def unwrap(data: bytes) -> bytes:
    if not data.startswith(b'#RZIP'):
        return data                      # already a raw blob
    pos, out = 20, bytearray()
    while pos + 4 <= len(data):
        (csize,) = struct.unpack('<I', data[pos:pos + 4])
        if csize == 0 or pos + 4 + csize > len(data):
            break
        out += zlib.decompress(data[pos + 4:pos + 4 + csize])
        pos += 4 + csize
    return bytes(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('states', nargs='+')
    ap.add_argument('-o', '--out', default=None)
    a = ap.parse_args()
    for s in a.states:
        raw = unwrap(pathlib.Path(s).read_bytes())
        dst = a.out or (s + '.raw')
        pathlib.Path(dst).write_bytes(raw)
        print(f'{s} -> {dst}  ({len(raw)} bytes)')


if __name__ == '__main__':
    main()
