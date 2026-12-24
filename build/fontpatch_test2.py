"""Plan A prototype v2: let EX_GETFNT fill the buffer, then overwrite it with our glyph.

A tiny two-pass assembler (labels + relative branches) keeps the injected routine
readable. Injection points:
  $78AA  jsr $e060   -> jsr OURFETCH   (inside $7877, the per-glyph fetcher)
  $5EE8  jsr $7e3f   -> jsr STUB       (per-frame driver for the test)
Cave: $A4D9..$B000 (0xFF filler in this savestate).

Usage: python build/fontpatch_test2.py --code 82A0[,82A1]
"""
import argparse
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import png_measure as P
import vram_dump as V

STATE = 'build/state_auto.raw'
FONT8x12 = 'tools/font/font8x12.bin'
STUB, FETCH, TABLE = 0xA4D9, 0xA500, 0xA600
BIOS_CALL, HOOK_SITE, HOOK_ORIG = 0x78AA, 0x5EE8, 0x7E3F
NSLOTS = 40


class Asm:
    """Tiny 2-pass assembler: items are bytes, ('label', name) or (op, name)."""

    def __init__(self, org):
        self.org = org
        self.items = []
        self.labels = {}

    def db(self, *bs):
        self.items.append(bytes(bs))
        return self

    def label(self, name):
        self.items.append(('label', name))
        return self

    def branch(self, opcode, name):
        self.items.append((opcode, name))
        return self

    def assemble(self):
        addr = self.org
        for it in self.items:
            if isinstance(it, tuple) and it[0] == 'label':
                self.labels[it[1]] = addr
            elif isinstance(it, tuple):
                addr += 2
            else:
                addr += len(it)
        out = bytearray()
        addr = self.org
        for it in self.items:
            if isinstance(it, tuple) and it[0] == 'label':
                continue
            if isinstance(it, tuple):
                opcode, name = it
                target = self.labels[name]
                rel = target - (addr + 2)
                assert -128 <= rel <= 127, f'branch to {name} out of range: {rel}'
                out += bytes([opcode, rel & 0xFF])
                addr += 2
            else:
                out += it
                addr += len(it)
        return bytes(out)


def build_fetch():
    a = Asm(FETCH)
    a.db(0xA5, 0xF8, 0x48)              # lda $f8 ; pha
    a.db(0xA5, 0xF9, 0x48)              # lda $f9 ; pha
    a.db(0x20, 0x60, 0xE0)              # jsr $e060   (real EX_GETFNT fills $2624)
    a.db(0x68, 0x85, 0x27)              # pla ; sta $27   (sjis hi)
    a.db(0x68, 0x85, 0x26)              # pla ; sta $26   (sjis lo)
    a.db(0xA5, 0x27, 0xC9, 0x82)        # lda $27 ; cmp #$82
    a.branch(0xD0, 'done')              # bne done
    a.db(0xA5, 0x26, 0x38, 0xE9, 0xA0)  # lda $26 ; sec ; sbc #$a0
    a.db(0xC9, NSLOTS)
    a.branch(0xB0, 'done')              # bcs done
    a.db(0x85, 0x24, 0xA9, 0x00, 0x85, 0x25)  # sta $24 ; lda #0 ; sta $25
    for _ in range(5):
        a.db(0x06, 0x24, 0x26, 0x25)    # asl $24 ; rol $25   (*32)
    a.db(0xA5, 0x24, 0x18, 0x69, TABLE & 0xFF, 0x85, 0x24)
    a.db(0xA5, 0x25, 0x69, TABLE >> 8, 0x85, 0x25)
    a.db(0xA0, 0x00)                    # ldy #0
    a.label('copy')
    a.db(0xB1, 0x24)                    # lda ($24),y
    a.db(0x99, 0x24, 0x26)              # sta $2624,y
    a.db(0xC8, 0xC0, 0x18)              # iny ; cpy #24
    a.branch(0xD0, 'copy')              # bne copy
    a.label('done')
    a.db(0x60)                          # rts
    return a.assemble()


def build_stub(sjis):
    lo, hi = sjis & 0xFF, sjis >> 8
    return bytes([0xA9, lo, 0x85, 0xF8, 0xA9, hi, 0x85, 0xF9,
                  0x20, 0x77, 0x78,          # jsr $7877   (fetch)
                  0xA2, 0x00, 0xA0, 0x00,
                  0x20, 0x90, 0x77,          # jsr $7790   (blit)
                  0x4C, HOOK_ORIG & 0xFF, HOOK_ORIG >> 8])


def glyph_record(ch):
    font = pathlib.Path(FONT8x12).read_bytes()
    rec = bytearray(32)
    if ch != ' ':
        i = ord(ch) - 0x20
        for r in range(12):
            rec[r * 2] = font[i * 12 + r]
    return bytes(rec)


def build_table():
    out = bytearray()
    for i in range(NSLOTS):
        out += glyph_record(chr(ord('A') + i) if i < 26 else ' ')
    return bytes(out)


def build_state(sjis, hook=True):
    blob = bytearray(pathlib.Path(STATE).read_bytes())
    cd = V.parse_vars(blob)['CDRAM'][0]

    def put(addr, data):
        o = cd + addr - 0x4000
        blob[o:o + len(data)] = data

    put(STUB, build_stub(sjis))
    put(FETCH, build_fetch())
    put(TABLE, build_table())
    put(BIOS_CALL + 1, bytes([FETCH & 0xFF, FETCH >> 8]))
    if hook:
        put(HOOK_SITE + 1, bytes([STUB & 0xFF, STUB >> 8]))
    out = f'build/fp2_{sjis:04X}.raw'
    pathlib.Path(out).write_bytes(blob)
    return out


def run(state, tag, frames=90):
    out = f'build/fp2_{tag}.png'
    subprocess.run([sys.executable, 'build/pceharness.py', '--state', state,
                    '--frames', str(frames), '--shot', out],
                   cwd='C:/AIProject', capture_output=True, timeout=900)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--code', default='82A0')
    ap.add_argument('--frames', type=int, default=90)
    a = ap.parse_args()
    w, h, ref = P.read_png('build/hook_base.png')
    for code in [int(c, 16) for c in a.code.split(',')]:
        png = run(build_state(code), f'{code:04X}', a.frames)
        if not pathlib.Path(png).exists():
            print(f'{code:04X}: no screenshot')
            continue
        w2, h2, img = P.read_png(png)
        d = [(x, y) for y in range(min(h, h2)) for x in range(min(w, w2))
             if ref[y][x * 3:x * 3 + 3] != img[y][x * 3:x * 3 + 3]]
        label = chr(ord('A') + code - 0x82A0) if 0 <= code - 0x82A0 < 26 else '?'
        print(f'=== ${code:04X} (expect {label!r}) : {len(d)} px')
        ys = [y for _, y in d] or [170]
        for y in range(max(0, min(ys) - 1), min(224, max(ys) + 2)):
            print(f'{y:3d} '+''.join('#' if P.lum(img, x, y) > 110 else '.' for x in range(26, 60)))


if __name__ == '__main__':
    main()
