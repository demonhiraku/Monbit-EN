"""PROPOSED gate (s59 NAME-ENTRY-1): what each name-grid cell does, read from the BUILT disc.

Checks, all on build/t2_en_disc.bin (or the image given):
  1. bank $85 $A35C (cell-id table) == romaji_name_patch.ID_PATCHED
  2. no selectable cell types the blank code $1A except the Sp cell (idx 70): a cell whose code is $1A
     must have id $FF (the cursor skips it, as the JP gap cells 71-73/86-88)
  3. the OK cell (idx 74) carries the END id $55 (an "OK" label must confirm)
  4. every code a selectable cell can type draws a tile the page does not lend to anyone else:
     page slot $1A (tile $09A) is blank (== the JP page), and no menu_labels art pin uses a code the
     grid can type
Exit 0 = pass, 1 = fail. Read-only.

  python build/tr/s59_nameentry/name_entry_cells_gate.py [IMAGE]
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'build'))
import romaji_name_patch as R  # noqa: E402

ID_TABLE = 0xA35C
SP_CELL, OK_CELL = 70, 74
END_ID, SUSUMU_ID, BACK_ID = 0x55, 0x4A, 0x59
BLANK = 0x1A


def main():
    img = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'build/t2_en_disc.bin'
    ud = R.deframe(img.read_bytes())
    pro = R.find(ud, R.PROLOGUE, 'name-entry module prologue', expect=2)
    base85 = pro[0] - R.CLEAR
    ids = ud[base85 + ID_TABLE: base85 + ID_TABLE + 90]
    codes = ud[base85 + R.TABLE: base85 + R.TABLE + 90]
    fails = []
    want = getattr(R, 'ID_PATCHED', None)
    if want is None:
        fails.append('romaji_name_patch has no ID_PATCHED (step A2 not applied to the source)')
    elif ids != want:
        d = [i for i in range(90) if ids[i] != want[i]]
        fails.append(f'$A35C id table != ID_PATCHED at cells {d}')
    for i in range(90):
        if codes[i] == BLANK and i != SP_CELL and ids[i] not in (0xFF, END_ID, SUSUMU_ID, BACK_ID):
            fails.append(f'cell {i} (row {i // 15}, col {i % 15}) types the blank code $1A but is '
                         f'selectable (id ${ids[i]:02X})')
    if ids[OK_CELL] != END_ID:
        fails.append(f'OK cell {OK_CELL}: id ${ids[OK_CELL]:02X}, expected ${END_ID:02X} (END)')
    # codes a selectable, typing cell can put in the field
    typed = {codes[i] for i in range(90) if ids[i] not in (0xFF, END_ID, SUSUMU_ID, BACK_ID)}
    t_a = min(R.find_hits(ud, R.GLYPH_A))          # tile $C1 of the resident page (first copy)
    slot = ud[t_a + (BLANK - 0x41) * 32: t_a + (BLANK - 0x41) * 32 + 32]
    if slot != bytes(32):
        fails.append(f'page slot $1A (tile $09A) is not blank: {slot[:16].hex(" ")} ... - the field '
                     f'draws Sp/$1A cells with it')
    tsv = ROOT / 'build/tr/menu_labels.tsv'
    for ln in tsv.read_text(encoding='utf-8').splitlines():
        f = ln.split('\t')
        if ln.startswith('#') or len(f) < 7 or f[5] != 'art':
            continue
        clash = sorted(typed & {int(x, 16) for x in f[6].split(',')})
        if clash:
            fails.append(f'menu_labels {f[0]} pins page code(s) {[f"${c:02X}" for c in clash]} that the '
                         f'name grid types')
    print(f'{img.name}: ids {ids.hex()}')
    print(f'  typed codes: {" ".join(f"{c:02X}" for c in sorted(typed))}')
    for m in fails:
        print('  FAIL', m)
    print('PASS' if not fails else f'FAIL ({len(fails)})')
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
