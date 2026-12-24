"""NAME-PRESENCE (s57): every row whose Japanese names a NAMES entry must carry that entry's canon spelling.

`name_consistency --canon` only flags spellings already on a list; a row that writes a name nobody
listed, or drops it, passes. This checks the other direction: JP has the name -> EN has the canon.
Rows that carry the name in another way (pronoun, "here", "this land") are legitimate, so this is a
REVIEW list, not a gate; `--json` prints counts per name.

JP source (s57b): the stored JP columns (dialogue_msg_rec col 3, markerless_ledger col 7) PLUS a fresh decode of
the row's own bytes from the pristine track (`offset`..`offset+src_bytes`, raw-file offsets) with the current
table. The fresh decode is what caught 0x4DBF8E (トムスの村 shipped as "Tokos"): that row is in neither stored
file, and stored text decoded before KANA-DECODE-2 stops at the first ム/ヲ/ァ.

Usage: python build/tr/name_presence_audit.py [--work build/tr/en_all_rec.cfit.tsv] [--out build/tr/name_presence.tsv]
"""
import argparse, pathlib, re, sys
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'build/tr'))
sys.path.insert(0, str(ROOT / 'build'))
import name_normalize as NN
import decode as D, menu_labels_patch as ML

def ja_map():
    ja = {}
    for p, n in (('build/dialogue_msg_rec.tsv', 3), ('build/tr/markerless_ledger.tsv', 7)):
        q = ROOT / p
        if q.exists():
            for ln in q.read_text(encoding='utf-8').replace('\r', '').splitlines()[1:]:
                f = ln.split('\t')
                if len(f) > n:
                    ja.setdefault(f[0].upper(), f[n])
    return ja

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', default='build/tr/en_all_rec.cfit.tsv')
    ap.add_argument('--out', default='build/tr/name_presence.tsv')
    a = ap.parse_args()
    ja = ja_map(); miss = []
    data = pathlib.Path(ML.JP_TRACK).read_bytes(); dec = D.Decoder(data)
    for ln in (ROOT / a.work).read_text(encoding='utf-8').splitlines()[1:]:
        f = ln.split('\t')
        if len(f) < 3: continue
        off = f[0].upper()
        try:
            o, n = int(f[0], 16), int(f[1])
            fresh = ''.join(ch for _, ch, _ in dec.decode_range(o, o + n))
        except ValueError:
            fresh = ''
        j = ' | '.join(x for x in (ja.get(off), fresh) if x)
        if not j: continue
        text = re.sub(r'\\n|\{[0-9A-Fa-f]{2}\}', ' ', f[2])
        for kana, (plaus, wrong) in NN.NAMES.items():
            # a key found only inside a longer key (マール in ビマール) is not that name
            jj = j
            for longer in NN.NAMES:
                if kana in longer and kana != longer:
                    jj = jj.replace(longer, '')
            if kana in jj and not re.search(rf'\b{re.escape(plaus[0])}\b', text):
                miss.append((kana, plaus[0], off, j.replace('\t', ' '), f[2]))
    with open(ROOT / a.out, 'w', encoding='utf-8', newline='\n') as o:
        o.write('ja_name\tcanon\toffset\tja\ten\n')
        for m in miss: o.write('\t'.join(m) + '\n')
    print(f'{len(miss)} row(s) name a listed place/person in the JP without its canon spelling -> {a.out}')

if __name__ == '__main__':
    main()
