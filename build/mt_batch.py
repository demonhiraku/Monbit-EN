"""Machine-translate the corpus with a free web endpoint, as a *reference draft*.

Why: a free subagent lane costs ~11k tokens of fixed overhead per batch and 15-20 s per row, and it
still overshoots the byte budget (37 of 40 rows in the first batch). The public translate endpoint is
free, needs no key, and with a sentinel-joined batch runs at ~0.06 s per row — the whole 1,416-row
corpus in about two minutes. It is NOT the shippable translation:

  * its output is ~1.5x the byte budget on average, so every row still needs compression,
  * it gets Japanese idiom and classical negation wrong (measured: 「されば扉は開かれん」 = "then the
    door WILL open" came back as "the door won't open"), and
  * proper nouns need a pre-pass or it writes "Monvit" / "Mr. Gil".

So the pipeline is: this tool → one post-edit pass by a free lane (JA + MT + byte target per row) →
mechanical gate. That replaces draft + fix + audit with a single editing pass.

Pre-editing done here: markup tokens removed, `\\n` kept as a real newline, and the glossary is
substituted into the Japanese *before* translation so the endpoint preserves the names.

Usage:
  python build/mt_batch.py [--tsv build/dialogue_msg.tsv] [--out build/mt.tsv] [--rows-per-req 12]
"""
import argparse
import json
import pathlib
import re
import time
import urllib.parse
import urllib.request

GLOSSARY = [
    ('アメリランド', 'Amerirand'), ('モンビット', 'Monbit'), ('ギール', 'Gheel'),
    ('トコス', 'Tokos'), ('ノール', 'Noor'), ('トンテ', 'Tonte'), ('ビマール', 'Bimaal'),
    ('バーブ', 'Baab'), ('大神官', 'Great Priest'), ('ドラゴンのタマゴ', 'dragon egg'),
    ('ほこら', 'shrine'), ('長老様', 'the elder'), ('流砂', 'quicksand'),
    ('レッダ', 'Redda'), ('オオツノシシ', 'Ootsunoshishi'), ('ブラガール', 'Buragirl'),
]
API = ('https://translate.googleapis.com/translate_a/single'
       '?client=gtx&sl=ja&tl=en&dt=t&q=')


def pre_edit(ja):
    t = ja
    for tag in ('{1A}', '{1E}', '{1B}', '{0D}'):
        t = t.replace(tag, '')
    t = t.replace('\\n', '\n').replace('…', '...')
    for jp, en in GLOSSARY:
        t = t.replace(jp, en)
    return t.strip()


def translate(chunk, retries=4):
    """Translate a list of strings in one request, separated by [[[Rn]]] sentinels."""
    joined = ''.join(f' [[[R{i}]]] {s}' for i, s in enumerate(chunk))
    for attempt in range(retries):
        try:
            url = API + urllib.parse.quote(joined)
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=45) as r:
                data = json.load(r)
            out = ''.join(seg[0] for seg in data[0])
            parts = re.split(r'\s*\[\[\[R(\d+)\]\]\]\s*', out)
            got = {}
            for i in range(1, len(parts) - 1, 2):
                got[int(parts[i])] = parts[i + 1].strip()
            if len(got) == len(chunk):
                return [got[i] for i in range(len(chunk))]
        except Exception as e:                                    # noqa: BLE001
            if attempt == retries - 1:
                raise
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError('sentinel count mismatch')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tsv', default='build/dialogue_msg.tsv')
    ap.add_argument('--out', default='build/mt.tsv')
    ap.add_argument('--rows-per-req', type=int, default=12)
    ap.add_argument('--ja-col', type=int, default=3)
    a = ap.parse_args()

    rows = [ln.split('\t') for ln in
            pathlib.Path(a.tsv).read_text(encoding='utf-8').splitlines()[1:] if ln.strip()]
    out = pathlib.Path(a.out)
    done = {}
    if out.exists():                                              # resumable
        for ln in out.read_text(encoding='utf-8').splitlines()[1:]:
            f = ln.split('\t')
            if len(f) >= 3:
                done[f[0]] = (f[1], f[2])

    todo = [r for r in rows if r[0] not in done]
    print(f'{len(rows)} rows, {len(done)} already translated, {len(todo)} to go')
    t0 = time.time()
    with out.open('w', encoding='utf-8', newline='\n') as f:
        f.write('offset\tsrc_bytes\tmt_en\n')
        for k in sorted(done, key=lambda s: int(s, 16)):
            f.write(f'{k}\t{done[k][0]}\t{done[k][1]}\n')
        for i in range(0, len(todo), a.rows_per_req):
            chunk = todo[i:i + a.rows_per_req]
            srcs = [pre_edit(r[a.ja_col]) for r in chunk]
            try:
                outs = translate(srcs)
            except Exception as e:                                # noqa: BLE001
                print(f'  chunk at {chunk[0][0]} failed: {e}')
                outs = [''] * len(chunk)
            for r, mt in zip(chunk, outs):
                mt = mt.replace('\n', '\\n').replace('"', "'")
                f.write(f'{r[0]}\t{r[1]}\t{mt}\n')
            f.flush()
            if (i // a.rows_per_req) % 10 == 0:
                print(f'  {i + len(chunk)}/{len(todo)}  {time.time() - t0:.0f}s')
    dt = time.time() - t0
    print(f'-> {out}  ({dt:.0f}s for {len(todo)} rows, {dt / max(1, len(todo)):.3f} s/row)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
