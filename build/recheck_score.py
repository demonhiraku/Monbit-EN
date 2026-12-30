"""Score a line-check pass against its planted errors and list the real flags by unit (build/tr/recheck_for_hermes.md).

  python build/recheck_score.py                                     # pass 1 (Claude Sonnet)
  python build/recheck_score.py --dir build/tr/rewrite/recheck2 --key build/tr/recheck_key_pass2.json --out qwen9b [--show]

Reads <dir>/<out>/pNN.tsv, writes <dir>/<out>_findings.tsv. Packs with no output are listed and left out.

Verdict lines are `n<TAB>OK` or `n<TAB>FLAG<TAB>high|low<TAB>problem<TAB>suggestion`; a gloss column after n is accepted.
"""
import argparse, collections, json, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
V = {'OK', 'MISSING', 'WRONG', 'NAME', 'UNCLEAR'}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--out', default='out'); ap.add_argument('--dir', default='build/tr/rewrite/recheck')
    ap.add_argument('--key', default='build/tr/recheck_key_pass1.json'); ap.add_argument('--show', action='store_true', help='list planted rows')
    a = ap.parse_args(); D = ROOT / a.dir
    key = json.loads((ROOT / a.key).read_text(encoding='utf-8'))
    seeds, rows, bad, flags = collections.Counter(), [], [], collections.Counter()
    for p in sorted((D / 'packs').glob('p*.tsv')):
        f = D / a.out / p.name
        if not f.exists():
            bad.append(f'{p.stem}: no output'); continue
        got = {}
        for l in f.read_text(encoding='utf-8').splitlines():
            c = l.split('\t')
            if len(c) > 2 and c[1] not in V and c[2] in V:
                del c[1]
            got[c[0]] = c[1:]
        for l in p.read_text(encoding='utf-8').splitlines()[1:]:
            n, jp, en = l.split('\t'); k = key[f'{p.stem}:{n}']; v = got.get(n)
            if not v or v[0] not in V:
                bad.append(f'{p.stem}:{n} no verdict'); continue
            if k['seed']:
                seeds[k['seed'], v[0] != 'OK'] += 1
                if a.show:
                    print('CAUGHT' if v[0] != 'OK' else 'MISSED', k['seed'], f'{p.stem}:{n}', v[1:3], '|', jp[:150], '|', en[:170])
            elif v[0] != 'OK':
                v += [''] * 4; flags[k['group'], v[0], v[1]] += 1
                rows.append([k['unit'], k['group'], *v[:4], jp, en, f'{p.stem}:{n}'])
    (D / f'{a.out}_findings.tsv').write_text('\n'.join('\t'.join(r) for r in [
        ['unit_id', 'group', 'flag', 'sure', 'problem', 'suggestion', 'japanese', 'english', 'row'], *rows]) + '\n', encoding='utf-8')
    for s in ('flip', 'cut'):
        print(f'planted {s}: caught {seeds[s, True]} of {seeds[s, True] + seeds[s, False]}')
    print(f'real lines flagged: {len(rows)}', dict(collections.Counter((r[1], r[3]) for r in rows)))
    print('problems:', bad[:8] or 'none')


if __name__ == '__main__':
    main()
