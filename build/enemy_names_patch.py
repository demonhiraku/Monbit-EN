"""BUG-5 part 2: English enemy names inside the LZSS-compressed battle records.

A story battle loads one 79-byte enemy record from a compressed stream (`build/lzss.py`, the game's
own codec at bank $80 `$5D09`). The record's 14-byte name field (+$41) is Shift-JIS; `$A635` copies it
to the cell array, `$92E3` to name slot `$354E`, and our 1-byte engine drew `スパイの男` as `X p C f j`
(tr/bug5_found_s58.md). This rewrites the name field as plain ASCII (NUL-padded) and re-encodes the
record to EXACTLY the original compressed length: the loader's `$5D25` returns the end pointer and the
next item (tile data) is read from there, so one byte more or less would shift it.

Records come from `tr/enemy_records.tsv` (enemy_records.py, a full-track scan of the pristine image).

  python build/enemy_names_patch.py --check | --write | --gate      [image, default build/t2_en_disc.bin]
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'build'))
sys.path.insert(0, str(ROOT / 'build/tr'))
import lzss                                          # noqa: E402

DISC = ROOT / 'build/t2_en_disc.bin'
JP = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
TABLE = ROOT / 'build/tr/enemy_records.tsv'
REC, NAME, FIELD = 0x4F, 0x41, 14
SECTOR, HEADER, DATA = 2352, 16, 2048

NAMES_TSV = ROOT / 'build/tr/enemy_names.tsv'


TABLE_BIN = ROOT / 'build/enemy_names_table.bin'
TABLE_ORG = 0xB000          # upper half of card-RAM bank $69 ($B000-$BFFF)
TABLE_SIZE = 0x1000         # 4,096 B
MAX_NAME_PX = 91            # current battle_box ceiling ("Mega Demunga")

HOOK_PATTERNS = (
    bytes.fromhex('82a041b10592f8e6f8d002e6f9c8e8e00ed0f06292f860'),
    bytes.fromhex('82a041b10592f8a5f818690185f8a5f9690085f9c8e8e00ed0e96292f860'),
)
EXPECT_HOOKS = 77


def names():
    """JP name (as the record holds it) -> English. ASCII only: the slot is drawn by our 1-byte engine."""
    rows = [l.split('\t') for l in NAMES_TSV.read_text(encoding='utf-8').splitlines()[1:] if l.strip()]
    return {r[0]: r[1] for r in rows}


def _adv_table():
    for cand in (ROOT / 'build/bank68.bin', ROOT / 'build/bank68_install.bin'):
        if cand.exists():
            return cand.read_bytes()[0x600:0x660]
    raise SystemExit('missing bank68.bin / bank68_install.bin for width check')


def build_table(names_dict=None):
    """Pack deduplicated NUL-terminated ASCII enemy names into bank $69 $B000-$BFFF (4,096 B)."""
    nd = names_dict if names_dict is not None else names()
    adv = _adv_table()
    buf = bytearray(TABLE_SIZE)
    ptrs = {}
    off = 0
    for en in sorted(set(nd.values())):
        raw = en.encode('ascii')
        assert 1 <= len(raw) < FIELD, f'enemy name {en!r} length {len(raw)} outside 1..{FIELD - 1}'
        assert all(0x20 <= b < 0x7F for b in raw), f'non-printable ASCII in {en!r}'
        w = sum(adv[b - 0x20] for b in raw)
        assert w <= MAX_NAME_PX, f'enemy name {en!r} is {w} px > {MAX_NAME_PX} px'
        assert off + len(raw) + 1 <= TABLE_SIZE, f'enemy_names_table overflows {TABLE_SIZE} B at {en!r}'
        ptrs[en] = TABLE_ORG + off
        buf[off:off + len(raw)] = raw
        buf[off + len(raw)] = 0
        off += len(raw) + 1
    return bytes(buf), ptrs


def hooks(jp):
    """Locate all 77 $A635-family copy loops in pristine ud and build dispatcher-index-0 hooks."""
    out = []
    for pat in HOOK_PATTERNS:
        i = 0
        while True:
            j = jp.find(pat, i)
            if j < 0:
                break
            i = j + 1
            pre = jp[j - 10:j]
            assert (pre[0] == 0xBD and pre[3] == 0x85 and pre[4] == 0xF8 and
                    pre[5] == 0xBD and pre[8] == 0x85 and pre[9] == 0xF9), (hex(j), pre.hex(' '))
            tbl = pre[1] | (pre[2] << 8)
            cpu_start = tbl - len(pat)
            # JSR pushes PC-1 = site+2; (site+2) & $0F == 0 -> site & $0F == $0E (dispatcher index 0).
            site = next((a for a in range(cpu_start, cpu_start + len(pat) - 3) if (a & 0x0F) == 0x0E), None)
            assert site is not None, f'no index-0 JSR alignment inside ${cpu_start:04X}..${cpu_start + len(pat) - 1:04X}'
            lead = site - cpu_start
            tail = len(pat) - lead - 4
            patch = b'\xEA' * lead + b'\x20\x19\x79\x60' + b'\xEA' * tail
            assert len(patch) == len(pat)
            out.append((j, pat, patch, cpu_start, site))
    out.sort()
    assert len(out) == EXPECT_HOOKS, f'expected {EXPECT_HOOKS} $A635 copy loops, found {len(out)}'
    return out


def disc_bank69_upper(img):
    """Last 4 user-data sectors of the disc are bank $69; return its upper half ($B000-$BFFF, 4096 B)."""
    n_sec = len(img) // DATA
    b69 = img[(n_sec - 4) * DATA:n_sec * DATA]
    return bytes(b69[0x1000:0x2000])


# ---- exact-length encoder ------------------------------------------------------------------------
def tokens(src):
    """Greedy token list [('L', b) | ('M', pos, n)] with the same ring simulation as lzss.compress."""
    ring, r, out, i = bytearray(lzss.RING), lzss.START, [], 0
    while i < len(src):
        best, bp = 0, 0
        for p in range(lzss.RING):
            sim, k, sp, wp = bytearray(ring), 0, p, r
            while k < 17 and i + k < len(src) and sim[sp] == src[i + k]:
                sim[wp] = sim[sp]; sp = (sp + 1) & 0xFF; wp = (wp + 1) & 0xFF; k += 1
            if k > best:
                best, bp = k, p
        if best >= 2:
            out.append(('M', bp, best))
            for _ in range(best):
                ring[r] = ring[bp]; bp = (bp + 1) & 0xFF; r = (r + 1) & 0xFF
            i += best
        else:
            out.append(('L', src[i])); ring[r] = src[i]; r = (r + 1) & 0xFF; i += 1
    return out


def expand_match(src, pos_out, t, k):
    """Match t emitting src[pos_out:pos_out+n] -> k leading literals + the rest of the match."""
    _, p, n = t
    lits = [('L', b) for b in src[pos_out:pos_out + k]]
    rest = n - k
    return lits + ([('M', (p + k) & 0xFF, rest)] if rest >= 2 else
                   [('L', b) for b in src[pos_out + k:pos_out + n]])


def bits_of(toks):
    return sum(9 if t[0] == 'L' else 13 for t in toks)


def encode(toks):
    bits = []
    for t in toks:
        if t[0] == 'L':
            bits += [1] + [(t[1] >> s) & 1 for s in range(7, -1, -1)]
        else:
            bits += [0] + [(t[1] >> s) & 1 for s in range(7, -1, -1)] + \
                    [((t[2] - 2) >> s) & 1 for s in range(3, -1, -1)]
    bits += [0] * (-len(bits) % 8)
    return bytes(int(''.join(map(str, bits[j:j + 8])), 2) for j in range(0, len(bits), 8))


def _ring_byte(out, t, slot):
    """What ring `slot` holds just before output byte t is written: the latest earlier output that
    landed there, or 0 (the ring starts zero-filled)."""
    j = (t - 1) - (((t - 1) - (slot - lzss.START)) % lzss.RING)
    return out[j] if j >= 0 else 0


def compress_exact(src, size):
    """Encode src in EXACTLY `size` bytes (total bits in (8*(size-1), 8*size]).

    Ring contents are a function of the output alone (a literal and a match write the same bytes), so
    every (position, ring slot, length) match is decidable up front, and a backward DP over output
    positions gives every reachable bit total; a total inside the target byte is then unrolled."""
    n = len(src)
    lo, hi = 8 * (size - 1) + 1, 8 * size
    moves = [[('L', src[i])] for i in range(n)]
    for i in range(n):
        for p in range(lzss.RING):
            k = 0
            while k < 17 and i + k < n and _ring_byte(src, i + k, (p + k) & 0xFF) == src[i + k]:
                k += 1
            for m in range(2, k + 1):
                moves[i].append(('M', p, m))
    # reach[i]: bit total for src[i:] -> first token; keep one token per (i, total)
    reach = [dict() for _ in range(n + 1)]
    reach[n][0] = None
    for i in range(n - 1, -1, -1):
        seen_len = set()
        for t in moves[i]:
            ln, cost = (1, 9) if t[0] == 'L' else (t[2], 13)
            if t[0] == 'M' and ln in seen_len:
                continue                       # one slot per length is enough: same cost, same output
            seen_len.add(ln) if t[0] == 'M' else None
            for tot in reach[i + ln]:
                v = tot + cost
                if v <= hi and v not in reach[i]:
                    reach[i][v] = t
    want = next((v for v in sorted(reach[0]) if lo <= v <= hi), None)
    if want is None:
        best = min(reach[0]) if reach[0] else None
        raise SystemExit(f'no encoding of this record is exactly {size} B (shortest {best} bits)')
    toks, i, v = [], 0, want
    while i < n:
        t = reach[i][v]; toks.append(t)
        ln, cost = (1, 9) if t[0] == 'L' else (t[2], 13)
        i += ln; v -= cost
    z = encode(toks)
    back, used = lzss.decompress(z, n)
    assert back == src and used == size == len(z), (used, size, len(z))
    return z


# ---- image ---------------------------------------------------------------------------------------
def deframe(path):
    raw = pathlib.Path(path).read_bytes()
    return bytearray(b''.join(raw[o + HEADER:o + HEADER + DATA] for o in range(0, len(raw) - SECTOR + 1, SECTOR)))


def save(path, img):
    buf = bytearray(pathlib.Path(path).read_bytes())
    for i, o in enumerate(range(0, len(buf) - SECTOR + 1, SECTOR)):
        buf[o + HEADER:o + HEADER + DATA] = img[i * DATA:(i + 1) * DATA]
    pathlib.Path(path).write_bytes(buf)


def records():
    """The scan lists every offset that decodes to a SJIS name, including false starts a few bytes
    inside a real stream (they decode the same tail). Overlapping hits are one stream: keep the
    earliest start, and only names that enemy_names.tsv knows (kanji junk and `ャャャ` runs drop out)."""
    known = names()
    hits = []
    for line in TABLE.read_text(encoding='utf-8').splitlines()[1:]:
        ud, used, name, _ = line.split('\t')
        hits.append((int(ud, 16), int(used), name))
    hits.sort()
    keep, end = [], -1
    for o, u, n in hits:
        if o < end:
            end = max(end, o + u); continue
        end = o + u
        if n in known:
            keep.append((o, u, n))
    return keep


_KANA = __import__('re').compile(r'[\u30a1-\u30fa\u3041-\u3093\u30fc\u2212]')
_TAIL = set('人神男女王竜鬼魚虫蛇師獣鳥')


def unknown_names():
    """Stream names that look like a real enemy but have no English (s59 ENEMY-NAMES-2).

    records() keeps only names the table knows, so a real enemy missing from enemy_names.tsv used to ship
    in Shift-JIS with the gate printing `0 problem(s)` (一つ目ゼリン, the maintainer's state4; あやつり師, the s59 gate
    audit). A name counts as real when at least half of it is kana, it has no doubled character (the
    scan's false starts read `ャャャ`, `珥珥`), and it ends in kana or a creature kanji."""
    import re
    known, hits, end = names(), [], -1
    rows = []
    for line in TABLE.read_text(encoding='utf-8').splitlines()[1:]:
        ud, used, name, _ = line.split('\t')
        rows.append((int(ud, 16), int(used), name))
    rows.sort()
    for o, u, n in rows:
        if o < end:
            end = max(end, o + u); continue
        end = o + u
        if n in known or len(n) < 2 or re.search(r'(.)\1', n):
            continue
        if len(_KANA.findall(n)) * 2 < len(n):
            continue
        if len(n) == 2 and len(_KANA.findall(n)) < 2:
            continue                       # 2-char false starts: `舟ア`, `γぬ`, `уレ`
        if not (_KANA.match(n[-1]) or n[-1] in _TAIL):
            continue
        hits.append((o, n))
    return hits


def plan(jp, ptrs=None):
    NAMES, out = names(), []
    if ptrs is None:
        _, ptrs = build_table(NAMES)
    for ud, used, name in records():
        rec, u = lzss.decompress(jp, REC, ud)
        assert u == used, (hex(ud), u, used)
        en = NAMES.get(name)
        if en is None:
            out.append((ud, used, name, None, None)); continue
        ptr = ptrs[en]
        tag = bytes([0x01, ptr & 0xFF, ptr >> 8]) + bytes(FIELD - 3)
        new = rec[:NAME] + tag + rec[REC:]
        out.append((ud, used, name, en, compress_exact(new, used)))
    return out


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--build-table', action='store_true')
    g.add_argument('--check', action='store_true'); g.add_argument('--write', action='store_true')
    g.add_argument('--gate', action='store_true')
    ap.add_argument('image', nargs='?', default=str(DISC))
    a = ap.parse_args()
    if a.build_table:
        nd = names()
        tbl, ptrs = build_table(nd)
        TABLE_BIN.write_bytes(tbl)
        used = max((p - TABLE_ORG) + len(e.encode('ascii')) + 1 for e, p in ptrs.items())
        print(f'wrote {TABLE_BIN.relative_to(ROOT)} ({len(ptrs)} unique names, {used}/{TABLE_SIZE} B used at ${TABLE_ORG:04X})')
        return
    jp, img = bytes(deframe(JP)), deframe(a.image)
    tbl_want, ptrs = build_table(names())
    bad = 0
    for ud, name in unknown_names():
        print(f'  {ud:#x}  {name}: real-looking enemy name with no English in {NAMES_TSV.name} (ships Japanese)')
        bad += 1
    # Bank $69 upper half check (in --gate and --check)
    if a.gate or a.check:
        got_tbl = disc_bank69_upper(img)
        if got_tbl != tbl_want:
            print(f'  bank $69 ${TABLE_ORG:04X}-${TABLE_ORG + TABLE_SIZE - 1:04X}: differs from {TABLE_BIN.name}')
            bad += 1
    # 77 battle-overlay $A635 hooks
    h_ok = 0
    for off, stock, patch, cpu_start, site in hooks(jp):
        cur = bytes(img[off:off + len(stock)])
        state = 'current' if cur == patch else ('pristine' if cur == stock else 'FOREIGN')
        if a.write and state == 'pristine':
            img[off:off + len(stock)] = patch
            state = 'written'
        if state in ('current', 'written'):
            h_ok += 1
        elif state == 'FOREIGN' or a.gate:
            print(f'  hook {off:#x} (${cpu_start:04X}->jsr ${site:04X}): {state}')
            bad += 1
    print(f'  hooks: {h_ok}/{EXPECT_HOOKS} {"written/current" if a.write else "current"}')
    for ud, used, name, en, z in plan(jp, ptrs):
        if en is None:
            print(f'  {ud:#x}  {name}: no English in NAMES (left Japanese)'); bad += 1; continue
        cur = bytes(img[ud:ud + used])
        state = 'current' if cur == z else ('pristine' if cur == jp[ud:ud + used] else 'FOREIGN')
        if a.write and state == 'pristine':
            img[ud:ud + used] = z; state = 'written'
        rec, _ = lzss.decompress(img, REC, ud) if a.write else lzss.decompress(z, REC, 0)
        fld = rec[NAME:REC]
        if a.gate:
            if fld[0] != 0x01 or any(fld[3:]):
                print(f'  {ud:#x}  {name}: bad tag {fld.hex(" ")}'); bad += 1
            else:
                p = fld[1] | (fld[2] << 8)
                t_off = p - TABLE_ORG
                if not (0 <= t_off < TABLE_SIZE):
                    print(f'  {ud:#x}  {name}: pointer ${p:04X} out of bank $69 table'); bad += 1
                else:
                    end = tbl_want.index(0, t_off)
                    resolved = disc_bank69_upper(img)[t_off:end].decode('ascii', 'replace')
                    if resolved != en:
                        print(f'  {ud:#x}  {name}: resolves {resolved!r}, expected {en!r}'); bad += 1
        if state == 'FOREIGN' or (a.gate and state != 'current'):
            print(f'  {ud:#x}  {used:3} B  {name} -> {en}  [{state}]')
            bad += 1
    if a.write:
        save(a.image, img)
    print(f'enemy_names: {bad} problem(s)')
    sys.exit(1 if bad and not a.check else 0)


if __name__ == '__main__':
    main()
