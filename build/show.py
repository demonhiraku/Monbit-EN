"""Print address windows from build/cdram_disasm.txt.

Usage: python build/show.py 0x8F40-0x8FC0 0x9C80-0x9CF0 ...
"""
import re
import pathlib
import sys

LINES = None


def load():
    global LINES
    if LINES is None:
        LINES = pathlib.Path('build/cdram_disasm.txt').read_text(encoding='utf-8').splitlines()
    return LINES


def win(lo, hi, marks=()):
    out = []
    for l in load():
        m = re.match(r'\$([0-9A-F]{4})', l)
        if not m:
            continue
        a = int(m.group(1), 16)
        if lo <= a <= hi:
            pre = '>>' if a in marks else '  '
            out.append(pre + l)
    return out


def main():
    for spec in sys.argv[1:]:
        lo, _, hi = spec.partition('-')
        lo = int(lo, 0)
        hi = int(hi, 0) if hi else lo + 0x40
        print(f'----- ${lo:04X}-${hi:04X}')
        print('\n'.join(win(lo, hi)))


if __name__ == '__main__':
    main()
