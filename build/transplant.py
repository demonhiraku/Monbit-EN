"""Transplant a savestate from a different core build into our known-good layout.

RetroArch states saved today are 418,976 B; our harness core expects 418,951 B, so
retro_unserialize rejects them. Both are mednafen var streams:
    u8 namelen, name[namelen], u32 size (LE), data[size]
so we keep the template's exact byte layout and copy over every var that exists in both
with an identical size. Vars that only the newer build has are dropped.

Usage: python build/transplant.py SRC.state -o OUT.raw [--template build/state_auto.raw]
"""
import argparse
import pathlib
import struct


def parse(blob):
    """Return ({name: (offset, size)}, order_list)."""
    out, pos = {}, 0
    while pos < len(blob) - 6:
        ln = blob[pos]
        name = blob[pos + 1:pos + 1 + ln]
        if 1 <= ln <= 64 and all(32 <= c < 127 for c in name):
            (sz,) = struct.unpack('<I', blob[pos + 1 + ln:pos + 5 + ln])
            if sz and pos + 5 + ln + sz <= len(blob):
                out.setdefault(name.decode(), (pos + 5 + ln, sz))
                pos += 5 + ln + sz
                continue
        pos += 1
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src')
    ap.add_argument('-o', '--out', required=True)
    ap.add_argument('--template', default='build/state_auto.raw')
    a = ap.parse_args()
    tpl = bytearray(pathlib.Path(a.template).read_bytes())
    src = pathlib.Path(a.src).read_bytes()
    t, s = parse(bytes(tpl)), parse(src)
    copied = skipped = 0
    for name, (toff, tsz) in t.items():
        if name in s:
            soff, ssz = s[name]
            if ssz == tsz:
                tpl[toff:toff + tsz] = src[soff:soff + ssz]
                copied += 1
            else:
                print(f'  size mismatch {name}: template {tsz} vs state {ssz} - keeping template')
                skipped += 1
        else:
            print(f'  missing in state: {name} - keeping template')
            skipped += 1
    extra = [n for n in s if n not in t]
    if extra:
        print(f'  state-only vars dropped: {extra}')
    pathlib.Path(a.out).write_bytes(bytes(tpl))
    print(f'{a.out}: {len(tpl)} bytes, copied {copied} vars, skipped {skipped}')


if __name__ == '__main__':
    main()
