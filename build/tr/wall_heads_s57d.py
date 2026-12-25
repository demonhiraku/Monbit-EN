#!/usr/bin/env python3
"""s57d WALL-HEADS: one row per string that crosses a sector wall, from its TRUE start.

Found by the JP-baseline census (build/jp_string_census.py): the marker-less walk booked strings "inside
one sector's user area", so a string that crosses a wall got a row only at the next sector's first user
byte (the TAIL). Its HEAD - often just `＠·10·は\\n` - shipped in Japanese, and the player saw a few JP
glyphs and then an English fragment (`＠Ｍ達は\\n戦いに勝った` + "Got {1A}"). Same class as the s44 phantom
tails of marked records (build/tr/s44_merged_tails.tsv), here for marker-less strings.

For every such string (37 measured; the ひ-table at 0xCA30CB is a glyph table and is left alone):
  * the row moves to the string's start; reinsert.slot_spec measures the slot in the LINEAR view, so
    one row now owns head + tail across the wall;
  * the English is the shipped TWIN's when another row carries the identical JP body (27), else HAND;
  * the tail row is removed from every draft that defines it, and logged in s57d_wall_heads.tsv.

Three strings start AFTER script opcodes inside the 00-piece, so their row starts at the text:
0x820530 (after `e0 b0 f8 b2`) and 0xAE58F5 / 0xC65233, whose old tail rows (0xAE58F0, 0xC65230) also
wrote English over 5 bytes of the `xx bc xx bd xx be xx bf` table in front of the text.

    python build/tr/wall_heads_s57d.py           # report
    python build/tr/wall_heads_s57d.py --write   # override rows + drop tails + ledger
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'build'))
import corpus_guard as G      # noqa: E402
import decode as D            # noqa: E402
import linear_view as L       # noqa: E402
import reinsert as R          # noqa: E402

JP = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
OVR = ROOT / 'build/tr/draft_manual_zzzzzzzzzzzzz_canon_s57.tsv'
LEDGER = ROOT / 'build/tr/s57d_wall_heads.tsv'
DIGITS = {f'·{b:02X}·' for b in range(0x10, 0x1A)}
SKIP_HEADS = {0xCA30CB,                    # ひ/{1A}/{1B} glyph table, not a message
              0x82051B}                    # `e0 b0 f8 b2` fills the user area: no text head (s57d: the
                                           # fold put a row at 0x820530 = EDC; the 0x820660 row was right)

# head offset -> (row offset, English). Row offset differs from the head only where the text follows
# opcodes inside the same 00-piece.
HAND = {
    # 傷つき息たえた = fell wounded and died; the shipped twin read "wounded panted"
    0x1DB619: (0x1DB619, "@[11] fell,\\nwounded.[1B]"),
    0x67A45E: (0x67A45E, "The king goes on\\n{1A}about purple pearls,\\n{1A}but who could bring one?"),
    0x13322B: (0x13322B, "@[10] (Dragon Fang)\\nIn battle: raises\\nattack x[12]."),
    0x1506A1: (0x1506A1, "@[10] used\\npsychic power.[1B]\\n{1A}\\nGentle waves came from\\nthe desert tree of life.\\n"
                         "Strength welled up.[1B]"),
    0x59D2EA: (0x59D2EA, "@[10] used\\npsychic power.[1B]\\n{1A}\\nStrangely, letters rose\\non the stone tablet.[1B]\\n{1A}\\n"
                         "You who come: this is\\nholy ground of the\\nMonbit royal house.\\nNo evil heart may enter.\\n"
                         "Intruders we will\\ndrive out by force."),
    0x6C3306: (0x6C3306, "@[10] used\\npsychic power.[1B]\\n{1A}\\nStrangely, letters rose\\non the stone tablet.[1B]\\n{1A}\\n"
                         "The god of peace gave\\nus Monbit a holy ore\\nof sacred power.\\nWeapons made from it\\n"
                         "show their power\\nwhen they strike evil."),
    0x6C85AA: (0x6C85AA, "@[10] used\\npsychic power.[1B]\\n{1A}\\nStrangely, letters rose\\non the stone tablet.[1B]\\n{1A}\\n"
                         "From the holy ore of the\\ngod of peace come weapons:\\nholy arms that break evil.\\n"
                         "Only one chosen by us\\nmay make them, and\\npass the art down."),
    0x8095A7: (0x8095A7, "@[10] took @[11]\\nand put it in\\n@[12]'s bag."),
    0xAE578F: (0xAE58F5, "Can't use\\nthat here.[1B]"),
    0xC650CD: (0xC65233, "Can't use\\nthat here.[1B]"),
}


def rows():
    out = {}
    for line in (ROOT / 'build/tr/en_all_rec.tsv').read_text(encoding='utf-8').split('\n')[1:]:
        f = line.split('\t')
        if len(f) >= 3 and f[1].isdigit():
            out[int(f[0], 16)] = (int(f[1]), f[2])
    return out


def find(jp: bytes, en: dict):
    """[(head, tail_row)] for every marker-less row at a sector's first user byte that continues a
    text string from the previous sector, with the head still Japanese on the shipped disc."""
    ship = (ROOT / 'build/t2_en_disc.bin').read_bytes()
    found = []
    for o in sorted(en):
        if o % L.SECTOR != L.HEADER or jp[o] == 0x1E:
            continue
        last = o - L.TO_NEXT_USER - 1                 # the previous sector's last user byte
        if jp[last] == 0:
            continue
        p = last
        while jp[p] not in (0x00, 0x1E) and p % L.SECTOR >= L.HEADER:
            p -= 1
        if p % L.SECTOR < L.HEADER:
            continue
        head = p + 1 if jp[p] == 0 else p
        if head in SKIP_HEADS or jp[head:last + 1] != ship[head:last + 1]:
            continue
        toks = [c for _, c, _ in D.Decoder(jp[head:last + 1]).decode_range(0, last + 1 - head)]
        ctrl = sum(1 for c in toks if c.startswith('·') and c not in DIGITS)
        if toks == ['{1E}'] or (ctrl * 3 > len(toks) and head not in HAND):
            continue                                  # a marker alone, or opcode bytes, is not text
        found.append((head, o))
    return found


# tails the wall search cannot see: the row starts a byte AFTER the wall (the wall fell on a \\n)
EXTRA = [(0x692F62, 0x6930A1),
         # 1E + one SJIS lead byte (0x89) before the wall: the English began after it, so the 0x89 paired
         # with the first English byte and drew a garbage glyph. The marked record now owns all 56 bytes.
         (0x67A45E, 0x67A590)]


def main() -> int:
    write = '--write' in sys.argv
    jp = JP.read_bytes()
    en = rows()
    body2en = {}
    for o, (n, t) in en.items():
        b = L.linear(jp, R.body_start(jp, o), n).rstrip(b'\x00')
        if len(b) >= 4:
            body2en.setdefault(b, t)
    want, ledger, bad = {}, [], []
    for head, tail in find(jp, en) + [e for e in EXTRA if e[1] in en]:
        at, text = HAND.get(head, (head, None))
        if not 16 <= at % 2352 < 2064:      # a row must start in user data (s57d: 0x820530 was the EDC)
            bad.append(f'0x{head:06X}: row 0x{at:06X} is outside user data'); continue
        spec = R.slot_spec(jp, at)
        if not spec or not spec[0]:
            bad.append(f'0x{head:06X}: no slot at 0x{at:06X}'); continue
        if text is None:
            text = body2en.get(L.linear(jp, R.body_start(jp, at), spec[0]).rstrip(b'\x00'))
        if text is None:
            bad.append(f'0x{head:06X}: no twin and no HAND English'); continue
        want[f'0X{at:06X}'] = (spec[0], text)
        ledger.append((tail, at, spec[0]))
    for b in bad:
        print('  !', b)

    # the tail rows leave every draft/extra file that defines them
    files = sorted(set((ROOT / 'build/tr').glob('draft*.tsv')) | {ROOT / f for f in G.extra_files()})
    tails = {f'0X{t:06X}' for t, _a, _n in ledger}
    removed = {}
    for f in files:
        if not f.exists() or f == OVR:
            continue
        lines = f.read_text(encoding='utf-8').split('\n')
        keep = [l for l in lines if l.split('\t')[0].upper() not in tails]
        if len(keep) != len(lines):
            removed[f.name] = len(lines) - len(keep)
            if write:
                f.write_text('\n'.join(keep), encoding='utf-8')
    ovr = OVR.read_text(encoding='utf-8').rstrip('\n').split('\n')
    ovr = [l for l in ovr if l.split('\t')[0].upper() not in tails]
    idx = {l.split('\t')[0].upper(): i for i, l in enumerate(ovr) if l[:2].upper() == '0X'}
    tail_rows = []
    for k, (n, t) in sorted(want.items()):
        row = f'{k}\t{n}\t{t}'
        if k in idx:
            ovr[idx[k]] = row
        else:
            tail_rows.append(row)
    if tail_rows:
        ovr.append('# s57d WALL-HEADS (tr/wall_heads_s57d.py): one row per wall-crossing string, from its true start')
        ovr += tail_rows
    print(f'{len(ledger)} wall-crossing strings; tail rows removed from: {removed}')
    for tail, at, n in ledger:
        print(f'  0x{at:06X} ({n:3d} B) replaces tail 0x{tail:06X}: {want[f"0X{at:06X}"][1][:56]!r}')
    if write:
        OVR.write_text('\n'.join(ovr) + '\n', encoding='utf-8')
        old = LEDGER.read_text(encoding='utf-8').split('\n')[1:] if LEDGER.exists() else []
        have = {l.split('\t')[0].upper() for l in old if l.strip()}
        with LEDGER.open('w', encoding='utf-8', newline='\n') as fh:   # merge: a re-run keeps earlier folds
            fh.write('tail_off\thead_off\thead_slot\treason\n')
            fh.writelines(l + '\n' for l in old if l.strip())
            for tail, at, n in ledger:
                if f'0X{tail:06X}' in have:
                    continue
                fh.write(f'0x{tail:06X}\t0x{at:06X}\t{n}\twall-crossing marker-less string: the head shipped in Japanese\n')
        print(f'  -> {LEDGER.relative_to(ROOT)}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
