#!/usr/bin/env python3
"""WHAT: Crawl the HuCard6270 background attribute table (BAT) in Geargrafx .ggs savestates and report every cell's tile, palette and flips, with tile-content classification, diffs between two states, tile lookups, and a raw BAT dump.
WHY: A fan translation needs to know which background cells a screen is made of and which tile page a grid uses, without running the emulator or trusting a screenshot: the BAT is the authoritative list of what the VDC will fetch, and it is readable directly out of the savestate's VRAM.
USAGE:
  python build/bat_crawl.py --state A.ggs [--state B.ggs ...] [--cls] [--no-table]
  python build/bat_crawl.py --diff A.ggs B.ggs
  python build/bat_crawl.py --state A.ggs --find 0x74E --find 0x123
  python build/bat_crawl.py --state A.ggs --dump-bat bat.bin [--json]
  python build/bat_crawl.py --selftest
  Paths may be .ggs files or directories (directories are scanned for *.ggs, sorted).
  --state is repeatable; a bare positional path is also accepted. --diff takes exactly two states.
  --cls adds per-tile content classification and a class summary. --json prints machine-readable
  JSON instead of the human table. --dump-bat writes the raw little-endian uint16 BAT words
  (cols*32 words) for the state selected by --which (default 0).
CANNOT SEE: This reads the BAT words and the tile content they point at. It cannot tell you whether
  a cell is drawn on top of by a sprite, what the BXR/BYR scroll does to visibility (it reports the
  full virtual screen, not the visible window), which CODE wrote a word or when, whether a tile is
  currently uploaded/valid in VRAM, or what the palette actually displays (it reports palette index,
  not colour). It also cannot decide kana-vs-ASCII semantics: it only compares tile pixels against
  pages you name with --kana-page / --ascii-page. The BG BAT word has no flip/priority fields
  (bits 12-15 are the 4-bit palette; that layout is the sprite SAT word), so flipH/flipV/priority
  are reported as 0 by construction.
"""
import argparse
import json
import os
import pathlib
import struct
import sys
import tempfile
from collections import Counter, defaultdict

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import ggs_state          # noqa: E402
import ggs_render         # noqa: E402
from vram_tiles import decode_tile, tile_has_ink  # noqa: E402

VRAM_BASE_DEFAULT = 0x048C67
BAT_ROWS = 32
BAT_WORDS = 32768
# MWR bits 4-6 -> virtual screen in characters (ggs_render.SCREENS is the reference table).
SCREEN_CHARS = {0: (32, 32), 1: (64, 32), 2: (128, 32), 3: (128, 32),
                4: (32, 64), 5: (64, 64), 6: (128, 64), 7: (128, 64)}
# Default resident-font pages. These are *comparison* pages, not claims about semantics.
DEFAULT_ASCII_PAGE = (0x700, 0x7FF)
DEFAULT_KANA_PAGE = None  # no default: the tool cannot prove which page is kana
FONT_MIN_RUN = 4
FONT_MIN_RUNS = 2
FONT_MIN_TILES = 12


# --------------------------------------------------------------------------- state / BAT


def _screen_chars(mwr):
    return SCREEN_CHARS.get((mwr >> 4) & 7, (32, 32))


def load_ggs(path, vram_base=VRAM_BASE_DEFAULT):
    """Read a .ggs and return blob/fields/vram/words/regs/screen info. Read-only."""
    p = pathlib.Path(path)
    blob = p.read_bytes()
    f = ggs_state.fields(blob)
    if f['mpr'][0] == 0 and f['cdrom_ram_size'] > 0x1000000:
        raise ValueError(f'{p}: nonsense container size fields - not a Geargrafx .ggs?')
    if vram_base + 0x10000 > len(blob):
        raise ValueError(f'{p}: VRAM base 0x{vram_base:06X} + 64K past EOF ({len(blob)} B)')
    vram = blob[vram_base:vram_base + 0x10000]
    words = struct.unpack_from('<32768H', vram, 0)
    regs_off, regs = ggs_render.find_regs(blob, vram_base)
    if regs is None:
        raise ValueError(f'{p}: VDC register block not found near VRAM (pass a different state)')
    cr, mwr, bxr, byr, sat = regs[5], regs[9], regs[7], regs[8], regs[19]
    sw, sh = _screen_chars(mwr)
    return {
        'path': str(p), 'blob': blob, 'fields': f, 'vram': vram, 'words': words,
        'regs_off': regs_off, 'regs': regs, 'cr': cr, 'mwr': mwr, 'bxr': bxr,
        'byr': byr, 'sat': sat, 'cols': sw, 'rows': sh, 'screen': (sw, sh),
    }


def bat_cells(state, base=0, cols=None, rows=BAT_ROWS):
    """Every BAT cell as a dict. cols defaults to the state's MWR screen width."""
    cols = state['cols'] if cols is None else cols
    out = []
    for r in range(rows):
        for c in range(cols):
            idx = (base + r * cols + c) & 0x7FFF
            w = state['words'][idx]
            out.append({
                'row': r, 'col': c, 'bat_word': w,
                'tile': w & 0xFFF, 'palette': (w >> 12) & 0xF,
                # The BG tile-map word has no flip/priority bits (PceTileId.cpp: palette 12-15,
                # pattern 0-11). 0 is the truthful value, not an unset field.
                'flipH': 0, 'flipV': 0, 'priority': 0,
            })
    return out


def cell_at(cells, cols, row, col):
    if 0 <= row < len(cells) // cols and 0 <= col < cols:
        return cells[row * cols + col]
    return None


def page_summary(cells, cols):
    pages = defaultdict(lambda: {'cells': 0, 'tiles': set()})
    for c in cells:
        pg = c['tile'] >> 8
        pages[pg]['cells'] += 1
        pages[pg]['tiles'].add(c['tile'])
    rows = []
    for pg in sorted(pages):
        d = pages[pg]
        rows.append({'page': pg, 'cells': d['cells'], 'tiles': len(d['tiles']),
                    'min_tile': min(d['tiles']), 'max_tile': max(d['tiles'])})
    return rows


def top_tiles(cells, n=20):
    cnt = Counter(c['tile'] for c in cells)
    return [{'tile': t, 'page': t >> 8, 'cells': n} for t, n in cnt.most_common(n)]


# --------------------------------------------------------------------------- tile content


def _pix_set(pix):
    return {v for row in pix for v in row}


def _ink(pix):
    return sum(1 for row in pix for v in row if v != 0)


def _is_blank(pix):
    """All 64 pixels equal (all-zero or one solid colour)."""
    return len(_pix_set(pix)) <= 1


def _is_border_shape(pix):
    """Border-like: ink on the outer ring, little or none in the 6x6 interior."""
    # The outer two-pixel ring is the border; the central 4x4 is the interior.  A
    # 1px or 2px box border therefore has almost no central ink, while a glyph with
    # interior strokes does.  (Use/run tests in classify_tiles still guard the call.)
    edge = 0
    inner = 0
    for y in range(8):
        for x in range(8):
            if pix[y][x] == 0:
                continue
            if y < 2 or y > 5 or x < 2 or x > 5:
                edge += 1
            else:
                inner += 1
    total = edge + inner
    if total < 8 or edge == 0:
        return False
    return inner / total < 0.35


def _on_perimeter(positions, min_frac=0.8):
    """True if most uses lie on the border of one bounding rectangle.

    A box border is used along a rectangle's perimeter; a repeating field pattern is
    spread through the interior, so its bbox is the whole screen and only a few uses
    touch the edge.  This is what separates a real frame from a border-like texture.
    """
    if len(positions) < 2:
        return False
    rs = [r for r, _ in positions]
    cs = [c for _, c in positions]
    r0, r1, c0, c1 = min(rs), max(rs), min(cs), max(cs)
    if r0 == r1 and c0 == c1:
        return False
    per = sum(1 for r, c in positions if r in (r0, r1) or c in (c0, c1))
    return per / len(positions) >= min_frac


def _has_run(positions, need=3):
    """True if positions contain `need` cells in a straight row/column run."""
    by_row = defaultdict(list)
    by_col = defaultdict(list)
    for r, c in positions:
        by_row[r].append(c)
        by_col[c].append(r)
    for ds in (by_row, by_col):
        for vals in ds.values():
            vals = sorted(vals)
            run = 1
            for a, b in zip(vals, vals[1:]):
                if b == a + 1:
                    run += 1
                    if run >= need:
                        return True
                else:
                    run = 1
    return False


class FontPage:
    """A 256-tile page used as a comparison reference for text glyphs."""

    def __init__(self, vram, start, end, label):
        self.start, self.end, self.label = start, end, label
        self.tiles = {}
        for t in range(max(0, start), min(2048, end + 1) + 1):
            pix = decode_tile(vram, t)
            # Only genuine glyph candidates go into a font-page reference set; a fill or
            # a solid block is not a font glyph even if it sits on the page.  Border-shaped
            # tiles are kept (letters like N and vertical bars look border-shaped too);
            # the frame test in classify_tiles still requires repeated use plus a run.
            if not _is_blank(pix) and _looks_textlike(pix):
                self.tiles[t] = tuple(tuple(row) for row in pix)
        runs = []
        cur = 0
        for t in range(max(0, start), min(2048, end + 1) + 1):
            if t in self.tiles:
                cur += 1
            else:
                if cur:
                    runs.append(cur)
                cur = 0
        if cur:
            runs.append(cur)
        self.runs = runs
        self.ok = (len(self.tiles) >= FONT_MIN_TILES and
                   sum(1 for r in runs if r >= FONT_MIN_RUN) >= FONT_MIN_RUNS)

    def describe(self):
        return (f'{self.label} 0x{self.start:03X}-0x{self.end:03X}: '
                f'{len(self.tiles)} non-blank/non-frame tiles, runs={sorted(runs_desc(self.runs), reverse=True)[:6]}, '
                f'font-like={self.ok}')


def runs_desc(runs):
    return list(runs)


def _build_font_pages(vram, ascii_page, kana_page):
    pages = []
    if ascii_page:
        pages.append(FontPage(vram, ascii_page[0], ascii_page[1], 'ascii'))
    if kana_page:
        pages.append(FontPage(vram, kana_page[0], kana_page[1], 'kana'))
    return pages


def _looks_textlike(pix):
    """Glyph-like: sparse ink, some whitespace, not a solid rectangle or an 8x8 checker."""
    n = _ink(pix)
    if n < 4 or n > 60:
        return False
    rows_with = [y for y in range(8) if any(pix[y][x] != 0 for x in range(8))]
    cols_with = [x for x in range(8) if any(pix[y][x] != 0 for y in range(8))]
    if not (2 <= len(rows_with) <= 8 and 2 <= len(cols_with) <= 8):
        return False
    # A full 8x8 ink field (checker / dense noise) is not a glyph.
    if len(rows_with) == 8 and len(cols_with) == 8:
        return False
    # A completely filled axis-aligned rectangle (a 4x4 block, a bar) is not a glyph.
    x0, x1 = min(cols_with), max(cols_with)
    y0, y1 = min(rows_with), max(rows_with)
    bbox = (x1 - x0 + 1) * (y1 - y0 + 1)
    if n == bbox:
        return False
    return True


def classify_tiles(vram, cells, ascii_page=DEFAULT_ASCII_PAGE, kana_page=None):
    """Return {tile: (class, basis)} for every tile referenced by cells.

    blank: all 64 pixels equal. frame: >=4 uses, a straight run, and a border-like shape.
    text-ascii/text-kana: byte-identical to a non-blank tile on a *verified* font page.
    art: non-blank, non-frame, not glyph-like. unknown: glyph-like but no verified font page.
    """
    positions = defaultdict(list)
    for c in cells:
        positions[c['tile']].append((c['row'], c['col']))
    pages = _build_font_pages(vram, ascii_page, kana_page)
    verified = {p.label: p for p in pages if p.ok}
    out = {}
    for tile, pos in positions.items():
        pix = decode_tile(vram, tile)
        if _is_blank(pix):
            out[tile] = ('blank', 'all 64 pixels equal')
            continue
        if (len(pos) >= 4 and _has_run(pos) and _is_border_shape(pix)
                and _on_perimeter(pos)):
            out[tile] = ('frame', f'{len(pos)} uses incl. straight run; border-like shape')
            continue
        if _looks_textlike(pix):
            matched = []
            for label in ('ascii', 'kana'):
                p = verified.get(label)
                if p and tile in p.tiles:
                    matched.append(label)
            if matched:
                out[tile] = (f'text-{matched[0]}', f'identical to {matched[0]} font page tile')
            else:
                out[tile] = ('unknown', 'glyph-like, but no verified font page contains it')
        else:
            out[tile] = ('art', 'non-blank, non-frame, not glyph-like')
    return out, pages, verified


def class_summary(classes):
    d = Counter(v[0] for v in classes.values())
    return [{'class': k, 'tiles': n} for k, n in sorted(d.items(), key=lambda kv: (-kv[1], kv[0]))]


def class_cell_summary(cells, cls_map):
    d = Counter(cls_map.get(c['tile'], ('unknown', 'not classified'))[0] for c in cells)
    tiles = defaultdict(set)
    for c in cells:
        tiles[cls_map.get(c['tile'], ('unknown', 'not classified'))[0]].add(c['tile'])
    return [{'class': k, 'cells': d[k], 'tiles': len(tiles[k])}
            for k in sorted(d, key=lambda k: (-d[k], k))]


# --------------------------------------------------------------------------- diff / find


def diff_runs(a_cells, b_cells, cols):
    """Cells whose bat_word differs, grouped into row-major contiguous runs."""
    if len(a_cells) != len(b_cells):
        raise ValueError('BATs differ in size')
    diffs = [i for i, (x, y) in enumerate(zip(a_cells, b_cells)) if x['bat_word'] != y['bat_word']]
    runs = []
    for i in diffs:
        contiguous = False
        if runs:
            prev = a_cells[runs[-1]['cells'][-1]]
            contiguous = ((prev['row'] == i // cols and prev['col'] == i % cols - 1) or
                         (prev['row'] + 1 == i // cols and prev['col'] == cols - 1 and i % cols == 0))
        if not runs or not contiguous:
            runs.append({'cells': [i]})
        else:
            runs[-1]['cells'].append(i)
    out = []
    for r in runs:
        idxs = r['cells']
        out.append({
            'row_start': a_cells[idxs[0]]['row'],
            'row_end': a_cells[idxs[-1]]['row'],
            'col_start': a_cells[idxs[0]]['col'],
            'col_end': a_cells[idxs[-1]]['col'],
            'count': len(idxs),
            'cells': [{
                'row': a_cells[i]['row'], 'col': a_cells[i]['col'],
                'word_a': a_cells[i]['bat_word'], 'word_b': b_cells[i]['bat_word'],
                'tile_a': a_cells[i]['tile'], 'tile_b': b_cells[i]['tile'],
            } for i in idxs],
        })
    return out


def find_cells(cells, cols, tiles):
    wanted = {int(t, 0) if isinstance(t, str) else int(t) for t in tiles}
    return [c for c in cells if c['tile'] in wanted]


# --------------------------------------------------------------------------- output


def _print_state(state, cells, cls=None, pages=None, tops=None, class_rows=None, cell_rows=None, basis=None):
    f = state['fields']
    print(f"STATE {state['path']}")
    print(f"  content_crc=0x{f['content_crc']:08X}  cycles={f['master_clock_cycles']}  "
          f"bytes={len(state['blob'])}")
    print(f"  VDC regs @0x{state['regs_off']:06X}: CR=0x{state['cr']:04X} "
          f"({'BG on' if state['cr'] & 0x80 else 'BG off'}, "
          f"{'SPR on' if state['cr'] & 0x40 else 'SPR bit6 clear (not a gate)'})  "
          f"MWR=0x{state['mwr']:04X} screen={state['screen'][0]}x{state['screen'][1]}  "
          f"BXR={state['bxr']} BYR={state['byr']} SAT=0x{state['sat']:04X}")
    print(f"  BAT: word 0, {state['cols']} cols x {BAT_ROWS} rows = {len(cells)} words "
          f"({len(cells) * 2} B); visible window 256x224 px at BXR/BYR")
    print()
    print('  PAGE SUMMARY (by tile >> 8; cells = BAT cells using a tile in that page)')
    print('    page  cells  tiles  tile range')
    for p in pages:
        print(f"    0x{p['page']:02X}  {p['cells']:5d}  {p['tiles']:5d}  "
              f"0x{p['min_tile']:03X}-0x{p['max_tile']:03X}")
    print(f"    total {len(cells)} cells, {len({c['tile'] for c in cells})} distinct tiles")
    print()
    print('  TOP 20 TILES BY CELL COUNT')
    print('    tile   page  cells')
    for t in (tops or [])[:20]:
        print(f"   0x{t['tile']:03X}  0x{t['page']:02X}  {t['cells']:5d}")
    if class_rows or cell_rows:
        print()
        print('  CLASS SUMMARY (cells, then tiles)')
        for r in (cell_rows or []):
            print(f"    {r['class']:10s} cells={r['cells']:5d}  tiles={r['tiles']:4d}")
        for r in (class_rows or []):
            print(f"    {r['class']:10s} tiles={r['tiles']:4d}  (tile count)")
        print('  CLASSIFICATION BASIS (what was compared against):')
        for line in (basis or []):
            print(f"    {line}")


def _json_state(state, cells, cls_map=None, pages=None, tops=None, class_rows=None, cell_rows=None, basis=None):
    d = {
        'path': state['path'],
        'content_crc': f"0x{state['fields']['content_crc']:08X}",
        'cycles': state['fields']['master_clock_cycles'],
        'bytes': len(state['blob']),
        'vdc': {'regs_offset': f"0x{state['regs_off']:06X}", 'cr': f"0x{state['cr']:04X}",
                'mwr': f"0x{state['mwr']:04X}", 'screen': list(state['screen']),
                'bxr': state['bxr'], 'byr': state['byr'], 'sat': f"0x{state['sat']:04X}"},
        'bat': {'base_word': 0, 'cols': state['cols'], 'rows': BAT_ROWS,
                'word_count': len(cells), 'byte_count': len(cells) * 2},
        'cells': cells,
        'page_summary': pages,
        'top_tiles': tops,
    }
    if cls_map is not None:
        d['tile_classes'] = {f'0x{t:03X}': {'class': v[0], 'basis': v[1]} for t, v in sorted(cls_map.items())}
        d['class_summary'] = class_rows
        d['class_cell_summary'] = cell_rows
        d['font_pages'] = basis
    return d


# --------------------------------------------------------------------------- selftest


def _tile_blank(v):
    return bytes(32)


def _tile_solid(v, value=0xFF):
    return bytes([value]) * 32


def _tile_border(v, mode):
    """8x8 4bpp tile: 2px border on one or two edges, interior zero."""
    b = bytearray(32)
    def put(y, x, _val=1):
        # Synthetic border tiles use plane 0 only; one plane is enough for the shape test.
        bit = 7 - x
        b[2 * y] |= 1 << bit
    if mode == 'top':
        for x in range(8):
            put(0, x, 1); put(1, x, 1)
    elif mode == 'bottom':
        for x in range(8):
            put(6, x, 1); put(7, x, 1)
    elif mode == 'left':
        for y in range(8):
            put(y, 0, 1); put(y, 1, 1)
    elif mode == 'right':
        for y in range(8):
            put(y, 6, 1); put(y, 7, 1)
    elif mode in ('tl', 'tr', 'bl', 'br'):
        y0, x0 = {'tl': (0, 0), 'tr': (0, 6), 'bl': (6, 0), 'br': (6, 6)}[mode]
        for y in range(2):
            for x in range(2):
                yy = y0 + y
                xx = x0 + x
                put(yy, xx, 1)
    else:
        raise ValueError(mode)
    return bytes(b)


def _tile_glyph(v, pattern):
    """pattern: list of 8 strings of 8 chars, '#'/'.'."""
    b = bytearray(32)
    for y, line in enumerate(pattern):
        for x, ch in enumerate(line):
            if ch == '#':
                bit = 7 - x
                b[2 * y] |= 1 << bit
    return bytes(b)


def _make_ggs(path, bat_words, cols=64, rows=BAT_ROWS, mwr=None, bxr=0, byr=0, cr=0x0080):
    """Write a minimal .ggs with the BAT at VRAM word 0 and a VDC reg block the finder accepts."""
    if mwr is None:
        mwr = 0x0010 if cols == 64 else (0x0000 if cols == 32 else 0x0020)
    blob = bytearray(0x048C67 + 0x10000 + 0x100)
    blob[0] = 1
    struct.pack_into('<I', blob, 1, 0x096C8676)
    struct.pack_into('<Q', blob, 5, 0x123456789ABCDEF0)
    struct.pack_into('<8B', blob, 0x0D, *[0x00] * 8)
    vram_off = 0x048C67
    for r in range(rows):
        for c in range(cols):
            w = bat_words[r * cols + c] & 0xFFFF
            struct.pack_into('<H', blob, vram_off + 2 * (r * cols + c), w)
    # VDC register block at VRAM_end+4 (same relative place as the real states).
    # ggs_render: CR=R05 -> regs[5], RCR=R06 -> regs[6], BXR=R07 -> 7, BYR=R08 -> 8,
    # MWR=R09 -> 9, HDR=R11 -> 11, VDR=R13 -> 13, DVSSR=R19 -> 19.
    ro = vram_off + 0x10000 + 4
    regs = [0] * 20
    regs[5] = 0x0080        # CR: background on
    regs[6] = 0x00          # RCR scanline
    regs[7] = bxr & 0xFFFF
    regs[8] = byr & 0xFFFF
    regs[9] = mwr & 0xFFFF
    regs[11] = 0x001F       # HDR: 32 chars
    regs[13] = 0x00E0       # VDR: 224 lines
    regs[19] = 0x7F00       # SAT base, 256-word aligned
    struct.pack_into('<20H', blob, ro, *regs)
    pathlib.Path(path).write_bytes(bytes(blob))
    return path


def _write_tiles(path, tiles):
    """Write 32-byte tile bitmaps into a synthetic .ggs's VRAM."""
    with open(path, 'r+b') as f:
        for t, data in tiles.items():
            f.seek(0x048C67 + 32 * t)
            f.write(data)


def _selftest():
    """Build a synthetic .ggs in a temp dir and check table/page/diff/find/classify."""
    failures = []
    passes = 0

    def check(name, cond, detail=''):
        nonlocal passes
        if cond:
            passes += 1
            print(f'  PASS  {name}')
        else:
            failures.append(name)
            print(f'  FAIL  {name}  {detail}')

    cols, rows = 64, 32
    bat = [0x0A0] * (cols * rows)  # blank fill
    # box border (4,4)-(19,12)
    bat[4 * cols + 4] = 0x114; bat[4 * cols + 19] = 0x115
    for x in range(5, 19):
        bat[4 * cols + x] = 0x110
        bat[12 * cols + x] = 0x111
    bat[12 * cols + 4] = 0x116; bat[12 * cols + 19] = 0x117
    for y in range(5, 12):
        bat[y * cols + 4] = 0x112
        bat[y * cols + 19] = 0x113
    # ASCII text row (row 20, cols 4-7) on the 0x700 page
    for i, t in enumerate((0x74E, 0x74F, 0x750, 0x751)):
        bat[20 * cols + 4 + i] = t
    # kana row (row 22, cols 4-6) on the 0x100 page
    for i, t in enumerate((0x1F7, 0x1F8, 0x1F9)):
        bat[22 * cols + 4 + i] = t
    # art tile(s)
    bat[28 * cols + 30] = 0x2A0
    bat[28 * cols + 31] = 0x2A1
    # blank/solid fill elsewhere (already 0x0A0); add a solid 0x0A1 block
    for i in range(8):
        bat[26 * cols + 8 + i] = 0x0A1

    tmp = tempfile.mkdtemp(prefix='bat_crawl_selftest_')
    try:
        a = pathlib.Path(tmp) / 'a.ggs'
        b = pathlib.Path(tmp) / 'b.ggs'
        # Tile bytes.  Extra tiles in the font pages are unreferenced, so the page
        # verification sees several runs while the BAT page counts stay small.
        tiles = {
            0x0A0: _tile_blank(None),
            0x0A1: _tile_solid(None, 0xFF),
            0x110: _tile_border(None, 'top'), 0x111: _tile_border(None, 'bottom'),
            0x112: _tile_border(None, 'left'), 0x113: _tile_border(None, 'right'),
            0x114: _tile_border(None, 'tl'), 0x115: _tile_border(None, 'tr'),
            0x116: _tile_border(None, 'bl'), 0x117: _tile_border(None, 'br'),
            0x74E: _tile_glyph(None, ['........', '........', '...#####', '...##...', '...##...',
                                      '...##...', '...#####', '...##...']),
            0x74F: _tile_glyph(None, ['........', '........', '#.......', '##......', '##......',
                                      '##..####', '#..##...', '##.##...']),
            0x750: _tile_glyph(None, ['........', '........', '.....###', '....##..', '....##..',
                                      '##..##..', '##.#####', '##..##..']),
            0x751: _tile_glyph(None, ['........', '........', '...#####', '..##...#', '..##...#',
                                      '..##...#', '..##...#', '..##...#']),
            0x1F7: _tile_glyph(None, ['........', '........', '..#..#..', '.#.#.#.#', '#..#..#.',
                                      '.#.#.#.#', '..#..#..', '........']),
            0x1F8: _tile_glyph(None, ['........', '........', '.#.....#', '#.#..#.#', '#..#..#.',
                                      '#.#..#.#', '.#.....#', '........']),
            0x1F9: _tile_glyph(None, ['........', '........', '...##...', '..#..#..', '.#....#.',
                                      '..#..#..', '...##...', '........']),
            0x2A0: _tile_glyph(None, ['........', '........', '..####..', '..####..',
                                      '..####..', '..####..', '........', '........']),
            0x2A1: _tile_glyph(None, ['........', '........', '........', '########',
                                      '########', '........', '........', '........']),
        }
        # Extra font-page tiles (not in the BAT) so each page has >= 2 runs.
        for i in range(8):
            tiles[0x752 + i] = _tile_glyph(None, ['........', '........', '...##...', '...##...',
                                                  '..####.', '..####.', '........', '........'])
            tiles[0x760 + i] = _tile_glyph(None, ['........', '........', '.#....#.', '.#....#.',
                                                  '.#....#.', '.#....#.', '........', '........'])
        for i in range(8):
            tiles[0x1FA + i] = _tile_glyph(None, ['........', '........', '..#..#..', '.#.#.#.#',
                                                  '#..#..#.', '.#.#.#.#', '..#..#..', '........'])
        for i in range(4):
            tiles[0x250 + i] = _tile_glyph(None, ['........', '........', '...##...', '...##...',
                                                  '..#..#..', '..#..#..', '........', '........'])
        _make_ggs(a, bat, cols=cols)
        _make_ggs(b, list(bat), cols=cols)
        # b differs: a contiguous run row 30 cols 8-15, plus a single cell row 10 col 30
        bat_b = list(bat)
        for x in range(8, 16):
            bat_b[30 * cols + x] = 0x0A2
        bat_b[10 * cols + 30] = 0x0A3
        _make_ggs(b, bat_b, cols=cols)
        tiles[0x0A2] = _tile_blank(None)
        tiles[0x0A3] = _tile_solid(None, 0x11)
        _write_tiles(a, tiles)
        _write_tiles(b, tiles)

        sa = load_ggs(a)
        sb = load_ggs(b)
        check('selftest: two states load with 64x32 screen', sa['screen'] == (64, 32) and sb['screen'] == (64, 32))
        ca = bat_cells(sa)
        check('selftest: table has 2048 cells', len(ca) == 2048, str(len(ca)))
        check('selftest: border corner tile at (4,4)',
              ca[4 * cols + 4]['tile'] == 0x114 and ca[4 * cols + 4]['palette'] == 0)
        check('selftest: ASCII tile at (20,4)', ca[20 * cols + 4]['tile'] == 0x74E)
        check('selftest: kana tile at (22,4)', ca[22 * cols + 4]['tile'] == 0x1F7)
        check('selftest: solid tile at (26,8) is blank',
              ca[26 * cols + 8]['tile'] == 0x0A1)
        pages = page_summary(ca, cols)
        p7 = [p for p in pages if p['page'] == 0x7][0]
        p1 = [p for p in pages if p['page'] == 0x1][0]
        p0 = [p for p in pages if p['page'] == 0x0][0]
        p2 = [p for p in pages if p['page'] == 0x2][0]
        check('selftest: page 0x7 has exactly 4 cells', p7['cells'] == 4, str(p7))
        check('selftest: page 0x1 has 46 border + 3 kana = 49 cells', p1['cells'] == 49, str(p1))
        check('selftest: page 0x0 is the rest (1993)', p0['cells'] == 1993, str(p0))
        check('selftest: page 0x2 has the 2 art tiles', p2['cells'] == 2, str(p2))
        check('selftest: top tile is blank fill 0x0A0',
              top_tiles(ca, 1)[0]['tile'] == 0x0A0 and top_tiles(ca, 1)[0]['cells'] == 1985)

        # classification
        cls_map, pages_obj, verified = classify_tiles(sa['vram'], ca, (0x700, 0x7FF), (0x100, 0x2FF))
        check('selftest: ASCII page verified', pages_obj[0].ok, pages_obj[0].describe())
        check('selftest: kana page verified', pages_obj[1].ok, pages_obj[1].describe())
        check('selftest: 0x74E -> text-ascii', cls_map[0x74E][0] == 'text-ascii', str(cls_map.get(0x74E)))
        check('selftest: 0x1F7 -> text-kana', cls_map[0x1F7][0] == 'text-kana', str(cls_map.get(0x1F7)))
        check('selftest: 0x110 -> frame', cls_map[0x110][0] == 'frame', str(cls_map.get(0x110)))
        check('selftest: 0x0A0 -> blank', cls_map[0x0A0][0] == 'blank', str(cls_map.get(0x0A0)))
        check('selftest: 0x2A0 -> art (checker, not glyph-like)', cls_map[0x2A0][0] == 'art', str(cls_map.get(0x2A0)))
        check('selftest: 0x2A1 -> art (solid block, not glyph-like)', cls_map[0x2A1][0] == 'art', str(cls_map.get(0x2A1)))

        # diff runs: row 30 cols 8-15 contiguous, plus row 10 col 30
        runs = diff_runs(ca, bat_cells(sb), cols)
        check('selftest: diff finds 2 runs', len(runs) == 2, str([(r['row_start'], r['row_end'], r['count']) for r in runs]))
        if len(runs) == 2:
            by_row = {r['row_start']: r for r in runs}
            r30 = by_row.get(30)
            r10 = by_row.get(10)
            check('selftest: run at row 30 is cols 8-15 (8 cells)',
                  r30 is not None and r30['row_start'] == r30['row_end'] == 30 and r30['col_start'] == 8
                  and r30['col_end'] == 15 and r30['count'] == 8,
                  str(None if r30 is None else (r30['row_start'], r30['row_end'], r30['col_start'], r30['col_end'], r30['count'])))
            check('selftest: run at row 10 is the single cell (10,30)',
                  r10 is not None and r10['row_start'] == r10['row_end'] == 10 and r10['col_start'] == r10['col_end'] == 30 and r10['count'] == 1,
                  str(None if r10 is None else (r10['row_start'], r10['row_end'], r10['col_start'], r10['col_end'], r10['count'])))
            check('selftest: diff carries both words',
                  r30 is not None and r30['cells'][0]['word_a'] == 0x0A0 and r30['cells'][0]['word_b'] == 0x0A2)

        # find
        hits = find_cells(ca, cols, [0x110])
        check('selftest: --find 0x110 returns 14 top-border cells',
              len(hits) == 14 and all(h['tile'] == 0x110 for h in hits), str(len(hits)))
        hits2 = find_cells(ca, cols, [0x74E, 0x1F7])
        check('selftest: --find two tiles returns 2 cells', len(hits2) == 2, str(len(hits2)))

        # json + dump round-trip
        js = _json_state(sa, ca, cls_map, pages, top_tiles(ca), class_summary(cls_map),
                         class_cell_summary(ca, cls_map), [p.describe() for p in pages_obj])
        check('selftest: json has 2048 cells and class map',
              len(js['cells']) == 2048 and len(js['tile_classes']) == len(cls_map))
        check('selftest: json cell class summary sums to 2048',
              sum(r['cells'] for r in js['class_cell_summary']) == 2048)
        dump = pathlib.Path(tmp) / 'bat.bin'
        dump.write_bytes(struct.pack(f'<{len(ca)}H', *[c['bat_word'] for c in ca]))
        check('selftest: dump-bat is 4096 bytes', dump.stat().st_size == len(ca) * 2)

    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    if failures:
        print(f'SELFTEST FAIL ({len(failures)} of {passes + len(failures)} checks): ' + ', '.join(failures))
        return 1
    print(f'SELFTEST PASS ({passes} checks)')
    return 0


# --------------------------------------------------------------------------- main


def _expand_paths(paths):
    out = []
    for p in paths:
        q = pathlib.Path(p)
        if q.is_dir():
            out.extend(sorted(str(x) for x in q.glob('*.ggs')))
        elif q.is_file():
            out.append(str(q))
        else:
            print(f'warning: no such file or directory: {p}', file=sys.stderr)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(
        description='Crawl the HuCard6270 BAT in Geargrafx .ggs savestates (read-only).')
    ap.add_argument('paths', nargs='*', help='.ggs file or directory')
    ap.add_argument('--state', action='append', default=[], metavar='GG_OR_DIR',
                    help='.ggs file or directory (repeatable)')
    ap.add_argument('--cls', action='store_true', help='classify referenced tiles by content')
    ap.add_argument('--no-table', action='store_true', help='summary only, skip the per-cell table')
    ap.add_argument('--diff', nargs=2, metavar=('A.ggs', 'B.ggs'), help='cells whose BAT word differs')
    ap.add_argument('--find', action='append', default=[], metavar='TILE',
                    help='every cell displaying TILE (repeatable or comma-separated)')
    ap.add_argument('--dump-bat', metavar='OUT.bin', help='write raw little-endian BAT uint16 words')
    ap.add_argument('--json', action='store_true', help='machine-readable JSON to stdout')
    ap.add_argument('--which', type=int, default=0, help='state index for --dump-bat (default 0)')
    ap.add_argument('--vram-base', default=hex(VRAM_BASE_DEFAULT), help='VRAM anchor (default 0x048C67)')
    ap.add_argument('--ascii-page', default='0x700-0x7FF', help='ASCII font page for --cls')
    ap.add_argument('--kana-page', default='none', help='kana font page for --cls (default: none; do not guess)')
    ap.add_argument('--selftest', action='store_true', help='run the synthetic self-test and exit')
    a = ap.parse_args(argv)

    if a.selftest:
        return _selftest()

    def parse_page(s):
        if not s or s.lower() in ('none', ''):
            return None
        if '-' in s:
            lo, hi = s.split('-', 1)
            return int(lo, 0), int(hi, 0)
        t = int(s, 0)
        return t, t + 255

    ascii_page = parse_page(a.ascii_page)
    kana_page = parse_page(a.kana_page)
    vram_base = int(a.vram_base, 0)

    if a.diff:
        paths = _expand_paths(list(a.diff))
        if len(paths) != 2:
            raise SystemExit('--diff needs exactly two .ggs files')
        sa = load_ggs(paths[0], vram_base)
        sb = load_ggs(paths[1], vram_base)
        ca = bat_cells(sa)
        cb = bat_cells(sb)
        if a.json:
            print(json.dumps({
                'a': _json_state(sa, ca), 'b': _json_state(sb, cb),
                'diff_runs': diff_runs(ca, cb, sa['cols']),
                'diff_count': sum(1 for x, y in zip(ca, cb) if x['bat_word'] != y['bat_word']),
            }, indent=1, default=str))
            return 0
        runs = diff_runs(ca, cb, sa['cols'])
        print(f'DIFF {paths[0]} -> {paths[1]}')
        print(f"  A crc=0x{sa['fields']['content_crc']:08X} cycles={sa['fields']['master_clock_cycles']}")
        print(f"  B crc=0x{sb['fields']['content_crc']:08X} cycles={sb['fields']['master_clock_cycles']}")
        print(f"  differing cells: {sum(1 for x, y in zip(ca, cb) if x['bat_word'] != y['bat_word'])} "
              f"in {len(runs)} run(s)")
        print()
        print('  RUNS (row-major contiguous cells; both words shown per cell)')
        for i, r in enumerate(runs, 1):
            print(f"  run {i}: rows {r['row_start']}..{r['row_end']}  "
                  f"cols {r['col_start']}..{r['col_end']}  count={r['count']}")
            for c in r['cells']:
                print(f"    ({c['row']:2d},{c['col']:2d})  A={c['word_a']:04X} (tile {c['tile_a']:03X})  "
                      f"B={c['word_b']:04X} (tile {c['tile_b']:03X})")
        return 0

    paths = _expand_paths(a.paths + a.state)
    if not paths:
        ap.error('no .ggs state given (or --selftest / --diff)')

    states = []
    for p in paths:
        try:
            states.append(load_ggs(p, vram_base))
        except Exception as e:
            print(f'error: {e}', file=sys.stderr)
            return 2

    results = []
    for st in states:
        cells = bat_cells(st)
        pages = page_summary(cells, st['cols'])
        tops = top_tiles(cells, 20)
        cls_map = basis = class_rows = cell_rows = None
        if a.cls:
            cls_map, pages_obj, verified = classify_tiles(
                st['vram'], cells, ascii_page, kana_page)
            basis = [p.describe() for p in pages_obj]
            class_rows = class_summary(cls_map)
            cell_rows = class_cell_summary(cells, cls_map)
        results.append((st, cells, pages, tops, cls_map, class_rows, basis, cell_rows))

    for i, (st, cells, pages, tops, cls_map, class_rows, basis, cell_rows) in enumerate(results if not a.json else []):
        if i:
            print()
        _print_state(st, cells, cls=None, pages=pages, tops=tops, class_rows=class_rows,
                    cell_rows=cell_rows, basis=basis)
        if a.cls:
            print()
            print('  PER-TILE CLASSIFICATION (referenced tiles only)')
            print('    tile   page  cells  class    basis')
            for tile in sorted(cls_map):
                n = sum(1 for c in cells if c['tile'] == tile)
                print(f"   0x{tile:03X}  0x{tile >> 8:02X}  {n:5d}  {cls_map[tile][0]:10s}  {cls_map[tile][1]}")
            print()
            print('  FONT PAGE VERIFICATION:')
            for line in basis:
                print(f'    {line}')
        if not a.no_table:
            print()
            print('  BAT TABLE (every cell; flipH/flipV/priority are 0 - the BG word has no such fields)')
            print('    row     col  bat_word   tile  palette  flipH  flipV  priority')
            for c in cells:
                print(f"   {c['row']:4d} {c['col']:5d}  {c['bat_word']:04X}   {c['tile']:03X}  "
                      f"{c['palette']:7d}  {c['flipH']:5d}  {c['flipV']:6d}  {c['priority']:8d}")

    if a.find:
        wanted = []
        for spec in a.find:
            wanted.extend(int(x, 0) for x in spec.split(','))
        for st, cells, pages, tops, cls_map, class_rows, basis, cell_rows in results:
            hits = find_cells(cells, st['cols'], wanted)
            print()
            print(f"--find on {st['path']}: " + ', '.join(f'0x{t:03X}' for t in sorted(set(wanted))))
            if not hits:
                print('  (no cells)')
                continue
            by = defaultdict(list)
            for h in hits:
                by[h['tile']].append(h)
            for t in sorted(by):
                hs = by[t]
                print(f"  tile 0x{t:03X}: {len(hs)} cells")
                for h in hs:
                    print(f"    ({h['row']:2d},{h['col']:2d})  word={h['bat_word']:04X}  pal={h['palette']}")
            if a.cls:
                print('  classification of those tiles: ' +
                      ', '.join(f'0x{t:03X}={cls_map.get(t, ("unknown", "not classified"))[0]}' for t in sorted(by)))

    if a.json:
        out = {'states': [_json_state(st, cells, cls_map, pages, tops, class_rows, cell_rows, basis)
                         for st, cells, pages, tops, cls_map, class_rows, basis, cell_rows in results]}
        print(json.dumps(out, indent=1, default=str))
        return 0

    if a.dump_bat:
        if not (0 <= a.which < len(results)):
            raise SystemExit(f'--which {a.which} out of range (0..{len(results) - 1})')
        st, cells, *_ = results[a.which]
        data = struct.pack(f'<{len(cells)}H', *[c['bat_word'] for c in cells])
        pathlib.Path(a.dump_bat).write_bytes(data)
        print(f'\nwrote {len(data)} B BAT ({len(cells)} words) for {st["path"]} -> {a.dump_bat}')
    return 0


if __name__ == '__main__':
    sys.exit(main())