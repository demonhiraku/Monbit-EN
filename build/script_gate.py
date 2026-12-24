"""Does the BUILT disc carry the whole rewritten script? (feature gate of SCRIPT-CONNECT-1, s83)

Every spot of tr/rewrite/instances.tsv is read back from the disc and must show its final_en.tsv text:

  in place     the slot expands to the words of the text (or of its tr/rewrite/split_lines.tsv half)
  moved        the spot sits in a message of tr/rewrite/reloc.tsv; reloc_text's own gate proves those bytes,
               here the manifest payload must be that message's words
  tables       item, spell and enemy names: the text tables that feed their writers must equal final_en.tsv;
               the item tables are also read on the disc
  voice cues   tr/voice_subs.json must hold the approved wording

  python build/script_gate.py [--disc build/t2_en_disc.bin]        exit 1 on any spot that differs
"""
from __future__ import annotations
import argparse
import bisect
import json
import pathlib
import re
import sys
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'build'), str(ROOT / 'build/tr')]
import dte_compress as D      # noqa: E402
import final_en_draft as C    # noqa: E402
import linear_view as L       # noqa: E402
import reinsert as R          # noqa: E402
import reloc_text as T        # noqa: E402

NAMES = {'spell-name': 'spell_names.tsv', 'enemy-name': 'enemy_names.tsv'}


def plain(b, table):
    """Printed characters of a body, break and blank bytes aside (they are layout)."""
    b = D.expand(b, table)
    return bytes(x for x in b if x not in (0x0D, 0x1E, 0x20, 0x1A, 0x1B, 0x1C, 0x1D, 0x1F))


def want(en, table):
    return plain(R.enc_body(en), table)


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--disc', default='build/t2_en_disc.bin')
    ap.add_argument('--table', default='build/dte_table_rec.bin')
    ap.add_argument('--show', type=int, default=25)
    a = ap.parse_args()
    disc, pris = pathlib.Path(a.disc).read_bytes(), C.SRC.read_bytes()
    table = pathlib.Path(a.table).read_bytes()
    units = {u['unit_id']: u for u in C.rd(C.RW / 'units.tsv')}
    final = {r['unit_id']: r['en'] for r in C.rd(C.RW / 'final_en.tsv')}
    split = {int(r['offset'], 16): r['en'] for r in C.rd(C.SPLIT)}
    moved = []                                                 # (first raw byte, past the last, message offset, words)
    for m in T.load_manifest(T.DEFAULT_MANIFEST):
        o, size, data = m['src_offset'], m['slot_bytes'], m['data']
        moved.append((o, L.raw_end(R.body_start(pris, o), size), o, plain(data, table)))
    starts = [m[0] for m in moved]
    bad, n = [], Counter()
    order = sorted({int(x['offset'], 16) for x in C.rd(C.TR / 'corpus.tsv')})
    for x in C.rd(C.RW / 'instances.tsv'):
        cls, uid, en = x['class'], x['unit_id'], final.get(x['unit_id'], '')
        if not en.strip():
            bad.append((x['instance_id'], 'no final text'))
            continue
        if cls == 'voice-subtitle' or x['role'] == 'battle-record' or cls in NAMES:
            continue
        o = int(x['pristine_offset'], 16)
        if x['role'] == 'table-copy':
            n['item table'] += 1
            e = en.encode('ascii')
            got = L.linear(disc, o, len(e))
            if got != e:
                bad.append((hex(o), f'item table reads {got!r}, want {en!r}'))
            continue
        if o in C.HOSTED and C.HOSTED[o] is None:
            n['inside another line'] += 1
            continue
        pre = ''
        o = C.HOSTED.get(o, o)
        if o in C.START_FIX:
            o, pre = C.START_FIX[o]
        k = bisect.bisect_right(starts, o) - 1
        if k >= 0 and o < moved[k][1]:
            n['moved'] += 1
            if want(en, table) not in moved[k][3]:
                bad.append((hex(o), f'moved message lacks {en[:50]!r}'))
            continue
        if x['role'] == 'page':
            n['page of a line'] += 1                           # the record's own row carries every page
            continue
        j = bisect.bisect_right(order, o)
        size, _ = R.slot_spec(pris, o, order[j] if j < len(order) else None)
        if not size:
            bad.append((hex(o), 'no slot'))
            continue
        n['in place'] += 1
        got = plain(L.linear(disc, R.body_start(pris, o), size), table)
        exp = want(split.get(o, pre + en), table)
        if got != exp:
            bad.append((hex(o), f'{uid} reads {got[:60]!r}, want {exp[:60]!r}'))
    for cls, name in NAMES.items():
        have = {}
        for line in (C.TR / name).read_text(encoding='utf-8').splitlines():
            f = line.split('\t')
            if not line.startswith('#'):
                for i in range(len(f) - 1):
                    have.setdefault(f[i], f[i + 1])
        for uid, u in units.items():
            if u['class'] == cls and uid in final:
                n[cls] += 1
                if have.get(u['jp_text']) != final[uid]:
                    bad.append((uid, f'{name}: {u["jp_text"]} is {have.get(u["jp_text"])!r}, want {final[uid]!r}'))
    subs = (C.TR / 'voice_subs.json').read_text(encoding='utf-8')
    words = lambda s: ' '.join(re.sub(r'\\n|\n|\{1E\}', ' ', s).split())      # noqa: E731

    def strings(v):
        if isinstance(v, str):
            yield v
        elif isinstance(v, dict):
            for y in v.values():
                yield from strings(y)
        elif isinstance(v, list):
            for y in v:
                yield from strings(y)
            yield ' '.join(words(y) for y in v if isinstance(y, str))
            yield ' '.join(words(y.get('text', '') or y.get('en', '')) for y in v if isinstance(y, dict))
    have = [words(s) for s in strings(json.loads(subs))]
    for uid, u in units.items():
        if u['class'] == 'voice-subtitle':
            n['voice cue'] += 1
            if not any(words(final[uid]) in h for h in have):
                bad.append((uid, f'voice_subs.json lacks {final[uid][:60]!r}'))
    for o, why in bad[:a.show]:
        print('  BAD', o, why)
    print('script_gate: ' + ', '.join(f'{v:,} {k}' for k, v in n.most_common()))
    print(f'script_gate: {"FAIL" if bad else "PASS"} - {len(bad)} spot(s) do not carry the approved text')
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main())
