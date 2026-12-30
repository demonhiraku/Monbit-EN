"""Terminology coherence report: one JP phrase should read one way in English.

  python build/tr/term_coherence.py            -> build/tr/term_coherence.tsv + summary

Three checks, all read from the pristine track (JP, decoded) and `tr/en_all_rec.cfit.tsv` (what ships):

  A  item descriptions  `＠·10·（reading）…`: the game prints the item name through @[10], then its kana
     reading in brackets. The English must not invent a second name in that bracket; the report lists
     every row whose English keeps a bracketed name after @[10], with the menu name (item_names_patch.NAMES)
     it should agree with when the reading maps to one.
  B  template families  (battle, magic): rows whose JP is the same once monster/spell names and @-slots are
     masked. One family should have one English template; the report lists families with >1 shape.
  C  term table: JP terms whose English varies across rows (まじない, 経験, ダメージ, 現れた, かまえ ...).

Read-only: writes the report, never a draft.
"""
import collections
import csv
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'build'))
import decode as D                      # noqa: E402
import linear_view as L                 # noqa: E402
import item_names_patch as I            # noqa: E402

JP_TRACK = ROOT / 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
OUT = ROOT / 'build/tr/term_coherence.tsv'

KATA = re.compile(r'[゠-ヿー・]{2,}')
SLOT = re.compile(r'＠·1[0-9]·|＠[Ａ-Ｚ]')
TERMS = {'まじない': ['spell', 'charm', 'magic'], '経験': ['exp', 'xp', 'experience'],
         'ダメージ': ['damage', 'dmg'], '現れた': ['appear'], 'かまえ': ['stance', 'readied', 'readies'],
         '先制攻撃': ['strikes first', 'first strike', 'preemptive'], '魔法を\\n使った': ['used'],
         '念波': ['psi', 'psychic', 'esp']}


def kana_to_hira(s):
    return ''.join(chr(ord(c) - 0x60) if 'ァ' <= c <= 'ヶ' else c for c in s)


def _decode_reloc(raw, tab):
    """Decode shipped DTE-compressed relocated payload bytes back into readable text."""
    out, i, n = [], 0, len(raw)
    name_map = {0x4D: '@M', 0x51: '@Q', 0x44: '@D', 0x53: '@S'}
    while i < n:
        b = raw[i]
        if b == 0x00:
            break
        if b == 0x0D:
            out.append('\\n')
            i += 1
        elif b == 0x1A:
            out.append('{1A}')
            i += 1
        elif b == 0x1E:
            out.append('{1E}')
            i += 1
        elif b == 0x81 and i + 2 < n and raw[i + 1] == 0x97:
            c = raw[i + 2]
            if c == 0x82 and i + 3 < n and raw[i + 3] in name_map:
                out.append(name_map[raw[i + 3]])
                i += 4
            else:
                out.append(f'@[{c:02X}]')
                i += 3
        elif b >= 0xA0 and tab:
            idx = (b - 0xA0) * 2
            pair = tab[idx:idx + 2]
            out.append(pair.decode('ascii', errors='replace'))
            i += 1
        elif 0x20 <= b < 0x7F:
            out.append(chr(b))
            i += 1
        else:
            out.append(f'[{b:02X}]')
            i += 1
    return ''.join(out)


def _load_reloc():
    rp = ROOT / 'build/tr/rewrite/reloc.tsv'
    tp = ROOT / 'build/dte_table_rec.bin'
    if not rp.exists() or not tp.exists():
        return {}
    tab = tp.read_bytes()
    out = {}
    with rp.open(encoding='utf-8', newline='') as fh:
        for r in csv.DictReader(fh, delimiter='\t', quoting=csv.QUOTE_NONE):
            if r.get('src_offset') and r.get('data_hex'):
                out[int(r['src_offset'], 16)] = _decode_reloc(bytes.fromhex(r['data_hex']), tab)
    return out


def rows():
    P = JP_TRACK.read_bytes()
    reloc = _load_reloc()
    for line in (ROOT / 'build/tr/en_all_rec.cfit.tsv').read_text(encoding='utf-8').split('\n')[1:]:
        p = line.split('\t')
        if len(p) < 3 or not p[0][:2].lower() == '0x':
            continue
        o, n = int(p[0], 16), int(p[1])
        try:
            jp = ''.join(c for _, c, _ in D.Decoder(L.linear(P, o, n)).decode_range(0, n))
        except Exception:
            continue
        en = reloc.get(o, p[2])
        yield o, jp, en


def en_shape(en):
    """English template: names/slots masked, markup and spacing normalised."""
    s = re.sub(r'\{1[AE]\}|\[1B\]|\\n', ' ', en)
    s = re.sub(r'@\[\d+\]|@[A-Z]', '@', s)
    s = re.sub(r'\b[A-Z][a-z]+(?: [A-Z][a-z]+)*\b', 'N', s)     # proper names
    return re.sub(r'\s+', ' ', s).strip(' .').lower()


def main():
    reading_to_en = {kana_to_hira(k): v for k, v in I.NAMES.items()}
    out, A, fam, term = [], [], collections.defaultdict(list), collections.defaultdict(collections.Counter)
    for o, jp, en in rows():
        m = re.match(r'＠·10·（([^）]+)）', jp)
        if m:
            br = re.match(r'@\[10\]\s*\(([^)]*)\)', en)
            A.append((o, m.group(1), br.group(1) if br else '', en[:70]))
        key = SLOT.sub('@', KATA.sub('N', jp))
        # a template family must keep some kana/kanji after masking; a key that is nothing but N / @ /
        # control tags is a cry or a lone katakana word (moo, oink, monster name) and only collides by accident
        if len(key) < 60 and re.search(r'[\u3040-\u30ff\u4e00-\u9fff]', key):
            fam[key].append((o, en))
        low = re.sub(r'\s+', ' ', en.replace('\\n', ' ').replace('\n', ' ')).lower()
        for t, words in TERMS.items():
            if t in jp:
                term[t][next((w for w in words if w in low), '(none)')] += 1
    out.append('section\toffset\tjp\ten_or_variant\tnote')
    for o, reading, br, en in A:
        note = 'bracket kept: drop it (the name is @[10])' if br else 'ok'
        out.append(f'A\t{o:#x}\t（{reading}）\t{en}\t{note}')
    nA = sum(1 for a in A if a[2])
    multi = {k: v for k, v in fam.items() if len(v) > 1 and len({en_shape(e) for _, e in v}) > 1}
    for k, v in sorted(multi.items(), key=lambda kv: -len(kv[1])):
        shapes = collections.Counter(en_shape(e) for _, e in v)
        for s, c in shapes.most_common():
            ex = next(o for o, e in v if en_shape(e) == s)
            out.append(f'B\t{ex:#x}\t{k[:50]}\t{s[:70]}\t{c} row(s) of {len(v)}')
    for t, c in term.items():
        out.append(f'C\t-\t{t}\t' + ', '.join(f'{w}:{n}' for w, n in c.most_common()) + '\t')
    OUT.write_text('\n'.join(out) + '\n', encoding='utf-8')
    print(f'A item descriptions: {len(A)} rows, {nA} keep a bracketed name after @[10]')
    print(f'B template families with >1 English shape: {len(multi)} '
          f'({sum(len(v) for v in multi.values())} rows)')
    for t, c in term.items():
        print(f'C {t}: ' + ', '.join(f'{w} {n}' for w, n in c.most_common()))
    print(f'-> {OUT.relative_to(ROOT)}')


if __name__ == '__main__':
    main()
