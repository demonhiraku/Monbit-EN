"""Choose the dialogue lines whose shortening cut the wording, and relocate their full text.

Decision (the maintainer, 2026-12-18): when shortening a line to fit its slot loses meaning, relocate the full line
instead; keep the good rewordings in place. Meaning cannot be measured by code, so the rule is a stated proxy:
a unit is picked when its reworded text keeps less than KEEP of the full version's words, or when it never fitted
(`reword/unfit.tsv`), or when the shortening coined an abbreviation the full version lacks (`PriestSW`), or when a
reader named it (ALWAYS). Relocating a line that was fine costs only bank space.

Whole messages move, with every page. A unit is eligible only if EVERY copy of it sits in a message that:
  * opens with 1E, is not an inner page (0D 1E), and ends at a 00 in the pristine image, with no 00 inside, so the scene's message count
    ($84A1 counts 00 to reach message N) is unchanged by a 1E 02 stub;
  * at least 5 bytes, all inside one sector's user data.
Scene dialogue is read only by that scanner and by the pump ($7368, one resident caller, $844F), through bank $85.
Menu, battle and item text has other readers and is NOT selected here.

The disc's English is still the old text chain, so `--write` adds rows that SHIP at the next build.

  python build/reloc_select.py            # report only
  python build/reloc_select.py --write    # reloc.tsv rows, and the full wording back into final_en.tsv
"""
from __future__ import annotations
import argparse
import bisect
import csv
import pathlib
import re
import sys
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import dte_compress as D      # noqa: E402
import reloc_text as T        # noqa: E402
import rewrap_corpus as W     # noqa: E402
import rewrite_fit as F       # noqa: E402

RW = ROOT / 'build/tr/rewrite'
PRISTINE = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
KEEP = 0.80
CLASSES = ('dialogue', 'dialogue-strict', 'record')
ALWAYS = {'u_539e6d9361e2', 'u_1e2f5bdb70fe', 'u_61d45c6769eb', 'u_0a950d7809ae'}   # audit_s76_s79.md


def rd(p):
    with open(p, encoding='utf-8', newline='') as fh:
        return list(csv.DictReader(fh, delimiter='\t', quoting=csv.QUOTE_NONE))


def nwords(s):
    return len(s.replace('{1E}', ' ').replace('\\n', ' ').split())


def coined(short, long):
    """Run-together abbreviations (`PriestSW`, `EvoMoss`) that only the shortened text has."""
    return set(re.findall(r'\w*[a-z][A-Z]\w*', short.replace('\\n', ' '))) - set(re.findall(r'\w+', long.replace('\\n', ' ')))


def slot_of(pri, off):
    """(slot_bytes, reason). slot_bytes counts the 1E and stops before the terminator."""
    if pri[off] != 0x1E:
        return 0, 'no 1E opener'
    end = pri.index(0, off)
    room = T.HEADER + T.DATA - off % T.SECTOR
    if end - off >= room:
        return 0, 'crosses a sector'
    if end - off < T.STUB_LEN:
        return 0, 'slot under 5 B'
    return end - off, ''


def payload(text, off, table):
    """1E + encoded text. Written line breaks stay when every line fits; otherwise the page is re-wrapped."""
    W.set_row(off)
    pages = []
    for page in text.split(W.PAGE):
        lines = [' '.join(x.split()) for x in page.split(W.SEP) if x.strip()]
        if any(W.width(x) > W.WRAP for x in lines):
            lines = F.layout(' '.join(lines)).split(W.SEP)
        if any(W.width(x) > W.WRAP for x in lines):
            raise SystemExit(f'FATAL: {off:#x}: a single word is wider than the box')
        pages.append(W.SEP.join(lines))
    return b'\x1e' + D.encode_body_min(D.enc_body(W.PAGE.join(pages)), table)


def message_map(pri, units, final, copies):
    """({opener: (slot, [unit offsets])}, {offset: opener or None}, {offset: why not}, {offset: unit})"""
    # A message runs from its opener to its 00 and may hold several units (one per page group). Only whole
    # messages move: a stub on an inner page is never a message start, and moving page 1 alone loses the rest.
    recs = sorted({o for u, offs in copies.items() if units[u]['class'] in CLASSES for o in offs})
    unit_at = {o: u for u, offs in copies.items() for o in offs}
    starts = sorted(unit_at)
    msgs, home, reasons = {}, {}, {}
    for o in recs:
        if o in home:
            continue
        if pri[o] == 0x1E and pri[o - 1] == 0x0D:
            home[o] = None
            reasons[o] = 'inner page with no known opener'
            continue
        n, why = slot_of(pri, o)
        parts = [k for k in starts[bisect.bisect_left(starts, o):bisect.bisect_left(starts, o + max(n, 1))]]
        if not why and any(units[unit_at[k]]['class'] not in CLASSES for k in parts):
            why = 'mixed classes'
        if not why:
            pages = sum(final[unit_at[k]].count(W.PAGE) + 1 for k in parts)
            if pages != pri[o:o + n].count(b'\r\x1e') + 1:
                why = 'page count differs from the JP'
        for k in parts or [o]:
            home[k] = None if why else o
            reasons[k] = why
        if not why:
            msgs[o] = (n, parts)
    return msgs, home, reasons, unit_at


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--write', action='store_true')
    a = ap.parse_args()
    pri = PRISTINE.read_bytes()
    table = F.TABLE.read_bytes()
    units = {u['unit_id']: u for u in rd(RW / 'units.tsv')}
    final_rows = rd(RW / 'final_en.tsv')
    final = {r['unit_id']: r['en'] for r in final_rows}
    full = {}
    for r in rd(RW / 'reword/applied.tsv'):
        full.setdefault(r['unit_id'], r['old_en'])
    unfit = {r['unit_id'] for r in rd(RW / 'reword/unfit.tsv')}
    for u in unfit:
        if u in final:                      # a unit dropped as non-text has no line any more
            full.setdefault(u, final[u])
    full = {u: t for u, t in full.items() if u in units and u in final}   # units since dropped as non-text
    copies = {}
    for x in rd(RW / 'instances.tsv'):
        if x['pristine_offset'].strip() and x['role'] in ('record', 'legacy-corpus'):
            copies.setdefault(x['unit_id'], set()).add(int(x['pristine_offset'], 16))

    old = T.load_manifest(T.DEFAULT_MANIFEST)
    taken = {r['src_offset'] for r in old}
    # self-check: the two rows already shipped must come out of this encoder byte for byte
    for r in old:
        uid = r['note'].split()[0]
        if uid in final and payload(final[uid], r['src_offset'], table) != r['data']:
            sys.exit(f'FATAL: {uid}: encoder does not reproduce its manifest row')

    msgs, home, reasons, unit_at = message_map(pri, units, final, copies)
    skipped, want = [], {}
    for uid, text in sorted(full.items()):
        if units[uid]['class'] not in CLASSES:
            continue
        kept = nwords(final[uid]) / max(1, nwords(text))
        if not (kept < KEEP or uid in unfit or uid in ALWAYS or coined(final[uid], text)):
            continue
        offs = copies.get(uid, ())
        bad = next((reasons[o] or 'overlap' for o in offs if home.get(o) is None), None) if offs else 'no record offset'
        if bad is None and text.count(W.PAGE) != final[uid].count(W.PAGE):
            bad = 'page count differs from the JP'
        if bad:
            skipped.append((uid, bad))
        elif not all(home[o] in taken for o in offs):
            want[uid] = text
    picked = {}                                  # payload -> [(offset, slot)]
    for o, (n, parts) in sorted(msgs.items()):
        uids = [unit_at[k] for k in parts]
        if o in taken or not any(u in want for u in uids):
            continue
        data = payload(W.PAGE.join(want.get(u, final[u]) for u in uids), o, table)
        if 0 in data:
            sys.exit(f'FATAL: {o:#x}: 00 in payload')
        picked.setdefault(data, ('+'.join(uids), []))[1].append((o, n))

    # pack: one payload per unit, shared by its copies; low byte never 00; one 00 kept after each
    bank, at = T.BANK0, max([r['target_offset'] + len(r['data']) + 1 for r in old if r['target_bank'] == T.BANK0] or [0])
    rows = []
    for data, (uids, offs) in picked.items():
        if at & 0xFF == 0:
            at += 1
        if at + len(data) + 1 > T.BANK_SIZE:
            bank, at = bank + 1, 1
        if bank > T.BANK_MAX:
            sys.exit('FATAL: out of card-RAM banks')
        for o, n in offs:
            rows.append((o, n, bank, at, data, f'{uids} full wording'))
        at += len(data) + 1

    print(f'picked {len(want)} unit(s) in {len(rows)} message(s), {sum(len(d) + 1 for d in picked):,} B, '
          f'banks ${T.BANK0:X}-${bank:X}')
    print(f'not eligible: {len(skipped)} {dict(Counter(w for _u, w in skipped))}')
    if not a.write:
        return 0
    with open(T.DEFAULT_MANIFEST, 'a', encoding='utf-8', newline='\n') as fh:
        for o, n, b, t, data, note in rows:
            fh.write(f'0x{o:X}\t{n}\t0x{b:X}\t0x{t:04X}\t{data.hex()}\t{note}\n')
    restored = want
    with open(RW / 'final_en.tsv', encoding='utf-8', newline='') as fh:
        lines = fh.read().split('\n')
    head = lines[0].rstrip('\r').split('\t')
    i_id, i_en = head.index('unit_id'), head.index('en')
    for k, ln in enumerate(lines[1:], 1):
        c = ln.split('\t')
        if len(c) == len(head) and c[i_id] in restored:
            c[i_en] = restored[c[i_id]]
            lines[k] = '\t'.join(c)
    (RW / 'final_en.tsv').write_text('\n'.join(lines), encoding='utf-8', newline='')
    print(f'wrote {len(rows)} manifest row(s); restored {len(restored)} unit(s) in final_en.tsv')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
