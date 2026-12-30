#!/usr/bin/env python3
"""layout_guard — the bank-$68 slots are bounded by their NEXT OCCUPANT, and nothing crosses it.

Why this exists (s33 audit item "the blob's placement guard is 3.8x too loose", fixed s46c):

`disc_only.place()` only asked "is this region empty in the image so far", and the glyph deposit was
additionally range-checked against DISPATCH ($CD00) — a 1,280 B window — while its real neighbour is
the dialogue name stride at **$C950** (336 B). A 343 B glyph blob therefore overwrote the stride and
*every gate stayed green*; only the assembler noticed, and only because it recomputes the stride
start. `patches_gate`, `t2_fix` and `state_gate` all located the glyph-map record with the same loose
window (`blob+0x800 .. blob+0x1500`), so each of them would have accepted a hit inside the stride as
"the glyph blob" too.

Three checks, all product-side except the last:

  1. SLOTS — every slot in `disc_only.py` is bounded by the next occupant's address, and the bound is
     big enough for the blob that ships (and no bigger than the documented slot).
  2. TAILS — in the built image and on the disc, the bytes between each blob's end and its neighbour
     are ZERO. This is the actual invariant: nothing crossed.
  3. INVARIANT — every `place(...)` call in `disc_only.py` passes a limit (ast), and `slot_fits`
     rejects an over-run (negative control), so the guard cannot be quietly dropped again.
"""
import ast
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import disc_only as DO  # noqa: E402

WLA = ROOT / 'helpers'
DISC = ROOT / 't2_en_disc.bin'
BANK68_UD = 0x31E1800          # bank $68 as installed from the disc (card RAM window C000)
SECTOR, PAYLOAD = 2352, 2048

fails = []


def check(cond, msg):
    print(('  ok   ' if cond else '  FAIL ') + msg)
    if not cond:
        fails.append(msg)


def ud_read(path, u, n):
    d = path.read_bytes()
    out = b''
    while len(out) < n:
        s, o = divmod(u, PAYLOAD)
        t = min(n - len(out), PAYLOAD - o)
        out += d[s * SECTOR + 16 + o:s * SECTOR + 16 + o + t]
        u += t
    return out


# The layout, exactly as bank_layouts.md and disc_only.py state it: (name, base, limit, blob file).
# limit = the address of the NEXT occupant, never a nominal window end.
SLOTS = [
    ('font',    DO.FONT,     DO.WIDTH,    None),
    ('width',   DO.WIDTH,    DO.BDIR,     None),
    ('bdir',    DO.BDIR,     DO.DECODER,  'bdir.bin'),            # s86g $354E battle direction trampoline (index 1)
    ('decoder', DO.DECODER,  DO.SHIFT,    None),
    ('shift',   DO.SHIFT,    DO.ADV,      'helper_shift.bin'),
    ('adv',     DO.ADV,      DO.GLYPH,    'helper_adv.bin'),
    ('glyph',   DO.GLYPH,    DO.STRIDE,   'disc_glyph.bin'),      # <-- the fix: was DO.DISPATCH
    ('stride',  DO.STRIDE,   DO.ITEMDRAW,  'romaji_stride.bin'),
    ('itemdraw', DO.ITEMDRAW, DO.INSTALL,  'itemdraw.bin'),       # s86d narrow item-name stub (index 4/C)
    ('enemyname', DO.ENEMYNAME, DO.DISPATCH, 'enemyname.bin'),    # s86 enemy-name trampoline (index 0)
    ('dispatch', DO.DISPATCH, DO.SUBS,    'dispatch.bin'),        # <-- also new; s56: SUBS follows it
    ('subs',    DO.SUBS,     DO.SPELLS,   'subs.bin'),            # s56 voice subtitles; s59: SPELLS follows
    ('spells',  DO.SPELLS,   DO.TABLES,   'spells.bin'),          # s59 SPELL-NAMES-1 English spell names
    ('namecopy', DO.NAMECOPY, DO.BANK_BASE + DO.BANK_SIZE, 'namecopy.bin'),  # s59 pump name copier
    ('name4x7', DO.NAME4X7,  DO.TABLE,    'name4x7.bin'),   # neighbour is the DTE table
]

print('1. slots are bounded by the next occupant')
for name, base, limit, blob in SLOTS:
    check(limit > base, f'{name}: slot ${base:04X}-${limit - 1:04X} ({limit - base} B)')
check(DO.STRIDE - DO.GLYPH == 336, f'glyph slot is 336 B (${DO.GLYPH:04X}-${DO.STRIDE - 1:04X})')
check(DO.SCRATCH == DO.TABLE + 192,
      f'the name4x7 payload buffer ${DO.SCRATCH:04X} is the first byte after the DTE table')
check(DO.SCRATCH + 128 <= DO.BANK_BASE + DO.BANK_SIZE,
      f'the 128 B payload buffer ${DO.SCRATCH:04X}-${DO.SCRATCH + 127:04X} fits the bank')
for name, base, limit, blob in SLOTS:
    if blob is None:
        continue
    f = WLA / blob
    if not f.exists():
        check(False, f'{name}: {blob} missing (run build/helpers/build.sh)')
        continue
    size = len(f.read_bytes())
    check(size <= limit - base,
          f'{name}: {blob} is {size} B in a {limit - base} B slot ({limit - base - size} B spare)')

print('2. nothing crosses its neighbour (built image + disc)')
bank = (ROOT / 'bank68.bin')
if not bank.exists():
    print('  skip  build/bank68.bin not built yet')
else:
    img = bank.read_bytes()
    for name, base, limit, blob in SLOTS:
        if blob is None or name in ('stride', 'dispatch'):   # written after bank68.bin by other stages
            continue
        size = len((WLA / blob).read_bytes())
        tail = img[base - DO.BANK_BASE + size:limit - DO.BANK_BASE]
        check(not any(tail), f'{name}: ${base + size:04X}-${limit - 1:04X} is zero in bank68.bin')

if not DISC.exists():
    print('  skip  build/t2_en_disc.bin not built yet')
else:
    # The disc carries the final bank: the stride and the dispatcher are in it too.
    for name, base, limit, blob in SLOTS:
        if blob is None:
            continue
        data = (WLA / blob).read_bytes()
        got = ud_read(DISC, BANK68_UD + (base - DO.BANK_BASE), len(data))
        check(got == data, f'{name}: {blob} ({len(data)} B) is at ${base:04X} on the disc')
        tail = ud_read(DISC, BANK68_UD + (base - DO.BANK_BASE) + len(data), limit - base - len(data))
        check(not any(tail), f'{name}: ${base + len(data):04X}-${limit - 1:04X} is zero on the disc')

print('3. the guard itself cannot be dropped')
src = (ROOT / 'disc_only.py').read_text(encoding='utf-8')
tree = ast.parse(src)
bare = []
for node in ast.walk(tree):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'place':
        if len(node.args) < 4:
            bare.append(node.lineno)
check(not bare, f'every place() call passes a limit (bare calls at lines: {bare or "none"})')

try:
    DO.slot_fits(DO.GLYPH, DO.STRIDE - DO.GLYPH, DO.STRIDE, 'glyph')       # 336 B exactly
    check(True, 'slot_fits accepts a blob that exactly fills its slot')
except SystemExit as e:
    check(False, f'slot_fits rejected an exact fit: {e}')
try:
    DO.slot_fits(DO.GLYPH, DO.STRIDE - DO.GLYPH + 1, DO.STRIDE, 'glyph')
    check(False, 'slot_fits ACCEPTED a 337 B glyph blob (the over-run is unguarded again)')
except SystemExit:
    check(True, 'slot_fits rejects 337 B at $C800 (the s33 over-run)')

print('4. BaseRAM stubs start at their slot (a shifted stub is called at the wrong address)')
bram_p = ROOT / 'baseram.bin'
STUBS = [('shift', DO.STUB_SHIFT), ('advance', DO.STUB_ADV), ('advance2', DO.STUB_ADV2),
         ('glyph', DO.STUB_GLYPH), ('decoder', DO.STUB_DECODER)]
if not bram_p.exists():
    print('  skip  build/baseram.bin not built yet')
else:
    br = bram_p.read_bytes()
    for i, (name, at) in enumerate(STUBS):
        off = at - DO.BRAM
        first = br[off] if off < len(br) else None
        # pha ($48), or sei ($78) for the glyph stub - and it must sit exactly at the slot, because
        # every call site jumps to `at`
        check(first in (0x48, 0x78), f'{name} stub at ${at:04X} starts with '
                                     f'{("$%02X" % first) if first is not None else "past EOF"}')
        nxt = STUBS[i + 1][1] - DO.BRAM if i + 1 < len(STUBS) else len(br)
        body = br[off:nxt]
        check(body.count(0x60) >= 1, f'{name} stub has an rts before the next slot (${nxt + DO.BRAM:04X})')
    check(len(br) <= STUBS[-1][1] - DO.BRAM + 0x20,
          f'baseram.bin is {len(br)} B, i.e. inside the last stub slot')
try:
    DO.stub_slot(0xA1, DO.BRAM + 0xA0, 'probe')
    check(False, 'stub_slot ACCEPTED a stub that overruns its slot (0xA1 B before $+0xA0)')
except SystemExit:
    check(True, 'stub_slot rejects a stub that overruns its slot')
try:
    DO.stub_slot(0xA0, DO.BRAM + 0xA0, 'probe')
    check(True, 'stub_slot accepts a stub that exactly fills the gap')
except SystemExit as e:
    check(False, f'stub_slot rejected an exact fit: {e}')

print()
if fails:
    print(f'FAIL: {len(fails)} layout problem(s)')
    raise SystemExit(1)
print('PASS: every bank-$68 slot is bounded by its next occupant and nothing crosses it')
