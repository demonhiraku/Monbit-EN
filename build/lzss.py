"""The game's own LZSS codec (bank $80 `$5D09-$5DA0`), for data the engine decompresses at run time.

Format, read from the routine (s58):
  ring   256 B at RAM $309E, zero-filled (TAI from a 00 00 pair), first write at position $EF
  bits   MSB-first, one stream byte at a time ($5D7D)
  flag 1 -> 8-bit literal; it is written to the ring and emitted
  flag 0 -> 8-bit ABSOLUTE ring position, then 4-bit n; copies n+2 bytes (2..17) from that position,
            each byte written back to the ring as it is emitted
The engine pulls a fixed count of output bytes; there is no end code. `decompress(data, n)` mirrors that.

  python build/lzss.py --selftest
"""
RING, START = 256, 0xEF


class BitReader:
    def __init__(self, data, pos=0):
        self.d, self.p, self.cur, self.left = data, pos, 0, 0

    def bits(self, n):
        v = 0
        for _ in range(n):
            if not self.left:
                self.cur, self.p, self.left = self.d[self.p], self.p + 1, 8
            v = (v << 1) | ((self.cur >> 7) & 1)
            self.cur = (self.cur << 1) & 0xFF
            self.left -= 1
        return v


def decompress(data, n, pos=0):
    """-> (output bytes, number of stream bytes consumed)."""
    ring, r, out, br = bytearray(RING), START, bytearray(), BitReader(data, pos)
    while len(out) < n:
        if br.bits(1):
            b = br.bits(8)
            ring[r] = b; r = (r + 1) & 0xFF; out.append(b)
        else:
            src, cnt = br.bits(8), br.bits(4) + 2
            for _ in range(cnt):
                b = ring[src]; src = (src + 1) & 0xFF
                ring[r] = b; r = (r + 1) & 0xFF; out.append(b)
                if len(out) >= n:
                    break
    return bytes(out), br.p - pos


def compress(src):
    """Greedy longest match against the live ring, simulated byte for byte (overlapping copies are legal:
    the engine writes each copied byte back before it reads the next)."""
    ring, r, bits = bytearray(RING), START, []
    i = 0
    while i < len(src):
        best_len, best_pos = 0, 0
        for p in range(RING):
            if (p - r) & 0xFF == 0:            # would read the slot it is about to write
                pass
            sim, k = bytearray(ring), 0
            sp, wp = p, r
            while k < 17 and i + k < len(src) and sim[sp] == src[i + k]:
                sim[wp] = sim[sp]; sp = (sp + 1) & 0xFF; wp = (wp + 1) & 0xFF; k += 1
            if k > best_len:
                best_len, best_pos = k, p
                if k == 17:
                    break
        if best_len >= 2:
            bits += [0] + [(best_pos >> s) & 1 for s in range(7, -1, -1)] + \
                    [((best_len - 2) >> s) & 1 for s in range(3, -1, -1)]
            for _ in range(best_len):
                ring[r] = ring[best_pos]; best_pos = (best_pos + 1) & 0xFF; r = (r + 1) & 0xFF
            i += best_len
        else:
            b = src[i]
            bits += [1] + [(b >> s) & 1 for s in range(7, -1, -1)]
            ring[r] = b; r = (r + 1) & 0xFF; i += 1
    bits += [0] * (-len(bits) % 8)
    return bytes(int(''.join(map(str, bits[j:j + 8])), 2) for j in range(0, len(bits), 8))


def _selftest():
    import os
    import random
    rnd = random.Random(58)
    cases = [b'', b'A', b'\x00' * 40, b'abcabcabcabcabcab', os.urandom(300),
             bytes(rnd.choice(b'SPY \x83\x58\x00') for _ in range(500))]
    for c in cases:
        z = compress(c)
        out, used = decompress(z, len(c))
        assert out == c and used <= len(z), (c[:20], out[:20])
    print(f'lzss selftest: {len(cases)} round-trips OK')


if __name__ == '__main__':
    _selftest()
