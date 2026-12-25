"""English spell names for the string pump (s59 SPELL-NAMES-1).

The game keeps its 68 spell records in ADPCM RAM $FC98-$FF08 (4-byte header + kana-grid name + $FF), copied
from every scene block on the disc (user data 0x95C98 + n*0x10000). $CEF4 copies record $3860 to $38B8 and
$CF25 pumps the name ($38BC) through service $3E -> bank $84 $CFE4 -> our hook. No extraction covers that
table, so every spell drew as `^` ("^learned magic", the maintainer's level-3 save). namecopy.asm now substitutes the
English name for id $3860 from bank $68 SPELLS ($D000): 0-terminated strings in id order (id 0 = the
table's own MAGIC header).

  python build/spell_names.py                 build build/helpers/spells.bin from build/tr/spell_names.tsv
  python build/spell_names.py --gate [--bin build/t2_en_disc.bin]
        read the BUILT artifacts: bank68.bin at SPELLS, bank68_install.bin, the disc user data (exactly once),
        namecopy's spell branch, and that the TSV's JP column still decodes from the JP disc table.
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TSV = ROOT / 'build/tr/spell_names.tsv'
OUT = ROOT / 'build/helpers/spells.bin'
SPELLS = 0xD000
LIMIT = 0xD200          # TABLES (name-entry tables) - the next occupant in bank $68
MAXLEN = 6              # the menus draw $38BC as 6 cells (the maintainer: cap at 6, s59); battle $35B5 has room for 9
NSPELLS = 68
JP = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
JP_TABLE = 0x95C98      # first copy of the ADPCM spell table in JP user data

KANA = {}
for i, c in enumerate('アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホ'):
    KANA[0x71 + i] = c
for base, run in ((0x8F, 'マミムメモ'), (0x94, 'ヤユヨ'), (0x97, 'ラリルレロ'), (0x9C, 'ワン'),
                  (0x00, 'ガギグゲゴザジズゼゾダヂヅデド'), (0x0F, 'バビブベボパピプペポ'), (0x19, 'ー'),
                  (0x67, 'ァィゥェォャュョッ')):
    for i, c in enumerate(run):
        KANA[base + i] = c


def load():
    rows = []
    for ln in TSV.read_text(encoding='utf-8').splitlines():
        if not ln or ln.startswith('#') or ln.startswith('id\t'):
            continue
        i, jp, en = ln.split('\t')
        rows.append((int(i), jp, en))
    ids = [r[0] for r in rows]
    if ids != list(range(1, NSPELLS)):
        sys.exit(f'FATAL: {TSV.name} ids must be 1..{NSPELLS - 1} in order')
    for i, jp, en in rows:
        if not en or len(en) > MAXLEN or not all(0x20 <= ord(c) < 0x7F for c in en):
            sys.exit(f'FATAL: spell {i} {en!r}: 1-{MAXLEN} printable ASCII characters')
    return rows


def blob(rows):
    b = b'Magic\x00' + b''.join(en.encode('ascii') + b'\x00' for _, _, en in rows)
    if SPELLS + len(b) > LIMIT:
        sys.exit(f'FATAL: spells.bin is {len(b)} B; ${SPELLS:04X}-${LIMIT - 1:04X} holds {LIMIT - SPELLS}')
    return b


def deframe(p):
    raw = p.read_bytes()
    return b''.join(raw[i + 16:i + 16 + 2048] for i in range(0, len(raw) - 2351, 2352))


def jp_names():
    ud = deframe(JP)
    out, o = [], JP_TABLE
    for _ in range(NSPELLS):
        e = ud.index(b'\xff', o + 4)
        out.append(''.join(KANA.get(x, '?') for x in ud[o + 4:e]))
        o = e + 1
    return out


def gate(binp):
    rows = load()
    want = blob(rows)
    fail = []
    jn = jp_names()
    if jn[0] != '?????':        # MAGIC is ASCII, not kana
        fail.append(f'JP table record 0 is {jn[0]!r}, not the MAGIC header: table moved?')
    for i, jp, en in rows:
        if jn[i] != jp:
            fail.append(f'spell {i}: TSV says {jp}, JP disc table says {jn[i]}')
    b68 = (ROOT / 'build/bank68.bin').read_bytes()
    if b68[SPELLS - 0xC000:SPELLS - 0xC000 + len(want)] != want:
        fail.append(f'bank68.bin ${SPELLS:04X} != spells from {TSV.name}')
    inst = (ROOT / 'build/bank68_install.bin').read_bytes()
    if inst.count(want) != 1:
        fail.append(f'bank68_install.bin holds the spell table {inst.count(want)} times (want 1)')
    nc = (ROOT / 'build/helpers/namecopy.bin').read_bytes()
    if bytes.fromhex('c938f0') not in nc or bytes.fromhex('ae6038') not in nc:
        fail.append('namecopy.bin has no spell branch (cmp #$38 / ldx $3860)')
    if b68[0xDF40 - 0xC000:0xDF40 - 0xC000 + len(nc)] != nc:
        fail.append('bank68.bin $DF40 != namecopy.bin')
    ud = deframe(ROOT / binp)
    n = ud.count(want)
    if n != 1:
        fail.append(f'{binp}: the spell table occurs {n} times in user data (want 1)')
    for f in fail:
        print('FAIL', f)
    if not fail:
        print(f'PASS spell_names: {NSPELLS - 1} English names + header, {len(want)} B at bank $68 ${SPELLS:04X}, '
              f'on the built disc once; JP column matches the disc table')
    return 1 if fail else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--gate', action='store_true')
    ap.add_argument('--bin', default='build/t2_en_disc.bin')
    a = ap.parse_args()
    if a.gate:
        return gate(a.bin)
    b = blob(load())
    if OUT.exists() and OUT.read_bytes() == b:
        print(f'{OUT.name} {len(b)} B (unchanged)')
    else:
        OUT.write_bytes(b)
        print(f'{OUT.name} {len(b)} B')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
