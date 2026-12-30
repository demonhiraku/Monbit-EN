"""Check lines in two steps: one model translates the Japanese without seeing our English, a second compares the two.

  python build/recheck_two.py translate --dir build/tr/rewrite/recheck2 --out plamo_gemma --port 18500 p10 p11
  python build/recheck_two.py compare   --dir build/tr/rewrite/recheck2 --out plamo_gemma --port 18500 p10 p11 [--think]

  python build/recheck_two.py confirm   --dir build/tr/rewrite/recheck2 --out both --trans plamo_gemma --trans2 gemma_gemma --port 18500 p10 p11

`confirm` re-asks only the rows that `compare` flagged in --trans or --trans2, with both translations: would a player really be misled?

Run one llama-server at a time (127.0.0.1 only): PLaMo 3 Translate for `translate`, then an instruct model (Gemma) for `compare`.
One row per request, so rows cannot influence each other. Finished rows are kept, so a stopped run resumes. Never opens the answer key.
Writes <out>/pNN.trans.jsonl, <out>/pNN.jsonl and <out>/pNN.tsv (same columns as recheck_local.py). Score with recheck_score.py.
"""
import argparse, csv, json, re, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from recheck_local import ROOT, V, clean
PROMPT = """You check the English script of a 1990s Japanese fantasy RPG. You get one line at a time: the Japanese, a literal reference \
translation made by a translator who did not see our English, and our English.

Our English was shortened on purpose to fit the screen. Shorter wording, other style, dropped filler and greetings are fine. What matters is whether \
the player learns the same thing.

1. "difference": compare our English with the reference, sentence by sentence to the very end. Name anything our English leaves out or says \
differently: opposite meaning, can / can't, will / won't, directions, numbers, who does what to whom, places, reasons, a question turned into a \
statement, a sentence that is gone. When they disagree, read the Japanese to see which is right; the reference can be wrong too, and then \
our English is fine. If nothing, write "none".
2. "verdict":
   OK = the player learns the same thing.
   MISSING = a fact, instruction, reason, request or whole sentence is gone.
   WRONG = our English says something else than the Japanese.
   NAME = a name differs from the name list.
   UNCLEAR = our English is too broken to follow.
3. "sure": high = a player would be misled or lose real information; low = small or unsure. Use high for OK.
4. "suggestion": corrected English, about as short as ours. Empty for OK.

The Japanese is mostly kana without kanji. [10]..[19] and @[10], @M, @D, @Q, @S are filled-in names or numbers. Some lines are fragments of a \
longer sentence; judge only what is there. Most lines are fine, but some have real errors."""

BLIND = """Translate this text from a 1990s Japanese fantasy RPG into plain, literal English. Translate every sentence to the very end; leave nothing \
out and add nothing. It is mostly kana without kanji, so read it carefully; sound words are common. Keep [10]..[19], @[10], @M, @D, @Q and @S as they \
are: they are filled-in names or numbers. If it is a fragment, translate the fragment. Answer with the translation only.

"""


def post(port, path, req):
    q = urllib.request.Request(f'http://127.0.0.1:{port}{path}', json.dumps(req).encode(), {'Content-Type': 'application/json'})
    with urllib.request.urlopen(q, timeout=600) as f:
        return json.load(f)['choices'][0]


def used(j, names):
    return dict.fromkeys((x, e) for js, e in names for x in re.split(r'[|,;/、 ]+', js) if len(x) > 1 and x in j)


def translate(a, r, names, _):
    j = clean(r[1])
    if a.general:      # an instruct model as the translator
        nl = ''.join(f'{x} = {e}\n' for x, e in used(j, names))
        c = post(a.port, '/v1/chat/completions', {'messages': [{'role': 'user', 'content': BLIND + (f'Names:\n{nl}\n' if nl else '') + f'Japanese: {j}'}],
                 'temperature': 0, 'max_tokens': 600, 'chat_template_kwargs': {'enable_thinking': False}})
        return {'n': int(r[0]), 'gloss': c['message']['content'].strip()}
    c = post(a.port, '/v1/chat/completions', {'messages': [
        {'role': 'system', 'content': '[plamo-translate]\ntarget_lang=en\nsource_lang=ja' + ''.join(f'\nglossary={x} => {e}' for x, e in used(j, names))},
        {'role': 'user', 'content': j}], 'temperature': 0, 'max_tokens': 512, 'stop': ['<|plamo:tag|>', '<|plamo:bos|>']})
    return {'n': int(r[0]), 'gloss': c['message']['content'].strip()}


def compare(a, r, names, trans):
    j, g, s = clean(r[1]), trans[int(r[0])]['gloss'], {'type': 'string'}
    nl = ''.join(f'{x} = {e}\n' for x, e in used(j, names))
    props = {'difference': s, 'verdict': {'enum': V}, 'sure': {'enum': ['high', 'low']}, 'suggestion': s}
    c = post(a.port, '/v1/chat/completions', {'temperature': 0, 'max_tokens': 6000 if a.think else 700, 'messages': [
        {'role': 'system', 'content': PROMPT},
        {'role': 'user', 'content': (f'Names:\n{nl}\n' if nl else '') + f'Japanese: {j}\nReference: {g}\nOur English: {clean(r[2])}'}],
        'chat_template_kwargs': {'enable_thinking': a.think},
        'response_format': {'type': 'json_schema', 'json_schema': {'name': 'row', 'schema':
                            {'type': 'object', 'properties': props, 'required': list(props)}}}})
    return {'n': int(r[0]), 'gloss': g, **json.loads(c['message']['content'])}


CONFIRM = """A reviewer flagged one line of our English version of a 1990s Japanese fantasy RPG. Most flags are nitpicks. Decide whether this one is a \
real error. You get the Japanese, two independent translations (either can be wrong) and our English, which was shortened on purpose.

1. "player_jp": in one sentence, what the Japanese tells the player.
2. "player_en": in one sentence, what our English tells the player.
3. "verdict":
   ERROR = the player is told something false, gets the opposite meaning, the wrong person, place or thing, loses a whole fact, reason, request or \
instruction, or cannot make sense of the line.
   FINE = everything else: other wording, tone, I / we, singular / plural, a softer or stronger word, dropped filler, or our English agrees with at \
least one of the translations or with the Japanese.
Fragments of a longer sentence are FINE if they carry what the Japanese fragment carries. When in doubt, FINE."""


def confirm(a, r, names, trans):
    j, t, s = clean(r[1]), trans[int(r[0])], {'type': 'string'}
    nl = ''.join(f'{x} = {e}\n' for x, e in used(j, names)); props = {'player_jp': s, 'player_en': s, 'verdict': {'enum': ['ERROR', 'FINE']}}
    c = post(a.port, '/v1/chat/completions', {'temperature': 0, 'max_tokens': 600, 'messages': [
        {'role': 'system', 'content': CONFIRM},
        {'role': 'user', 'content': (f'Names:\n{nl}\n' if nl else '') + f'Japanese: {j}\nTranslation A: {t["a"]}\nTranslation B: {t["b"]}\n'
         f'Our English: {clean(r[2])}'}], 'chat_template_kwargs': {'enable_thinking': False},
        'response_format': {'type': 'json_schema', 'json_schema': {'name': 'row', 'schema':
                            {'type': 'object', 'properties': props, 'required': list(props)}}}})
    x = json.loads(c['message']['content'])
    return {'n': int(r[0]), 'gloss': t['a'], 'verdict': 'WRONG' if x['verdict'] == 'ERROR' else 'OK', 'sure': 'high',
            'difference': f'JP: {x["player_jp"]} EN: {x["player_en"]}', 'suggestion': t['suggestion']}


def load(f):
    return {x['n']: x for l in (f.read_text(encoding='utf-8').splitlines() if f.exists() else []) for x in [json.loads(l)]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('step', choices=['translate', 'compare', 'confirm']); ap.add_argument('packs', nargs='+'); ap.add_argument('--dir', required=True)
    ap.add_argument('--out', required=True); ap.add_argument('--trans', help='folder holding the translations (default: --out)')
    ap.add_argument('--trans2', help='second translation folder, for confirm')
    ap.add_argument('--general', action='store_true', help='translate with an instruct model instead of PLaMo')
    ap.add_argument('--port', type=int, default=18500); ap.add_argument('--workers', type=int, default=4); ap.add_argument('--think', action='store_true')
    a = ap.parse_args(); D = ROOT / a.dir; O = D / a.out; O.mkdir(parents=True, exist_ok=True); T = D / (a.trans or a.out)
    names = [(r['japanese'], r['english']) for r in csv.DictReader(
        open(ROOT / 'build/tr/rewrite/recheck/names.tsv', encoding='utf-8'), delimiter='\t')]
    fn = {'translate': translate, 'compare': compare, 'confirm': confirm}[a.step]
    for p in a.packs:
        rows = [l.split('\t') for l in (D / f'packs/{p}.tsv').read_text(encoding='utf-8').splitlines()[1:]]
        trans = load(T / f'{p}.trans.jsonl'); log = O / (f'{p}.trans.jsonl' if a.step == 'translate' else f'{p}.jsonl')
        got, t0 = load(log), time.time()
        if a.step == 'confirm':
            A, B = load(T / f'{p}.jsonl'), load(D / a.trans2 / f'{p}.jsonl'); trans = {}
            for r in rows:
                n = int(r[0]); f = next((x[n] for x in (A, B) if x[n]['verdict'] != 'OK'), None)
                if f:
                    trans[n] = {'a': A[n]['gloss'], 'b': B[n]['gloss'], 'suggestion': f['suggestion']}
                elif n not in got:
                    got[n] = {'n': n, 'gloss': A[n]['gloss'], 'verdict': 'OK'}

        def one(r):
            try:
                return fn(a, r, names, trans)
            except (ValueError, KeyError, OSError) as e:
                print(p, r[0], 'failed:', str(e)[:120], flush=True)
        for _ in range(2):
            with ThreadPoolExecutor(a.workers) as ex, open(log, 'a', encoding='utf-8', newline='\n') as f:
                for x in ex.map(one, [r for r in rows if int(r[0]) not in got]):
                    if x:
                        got[x['n']] = x; f.write(json.dumps(x, ensure_ascii=False) + '\n'); f.flush()
        if a.step != 'translate':
            tab = lambda s: re.sub(r'\s+', ' ', str(s))
            with open(O / f'{p}.tsv', 'w', encoding='utf-8', newline='\n') as f:
                for r in rows:
                    x = got.get(int(r[0]))
                    if x:
                        f.write('\t'.join([r[0], tab(x['gloss']) or '-', x['verdict']] + ([] if x['verdict'] == 'OK' else
                                [x['sure'], tab(x['difference']), tab(x['suggestion'])])) + '\n')
        print(f'{p}: {len(got)}/{len(rows)} rows, {time.time() - t0:.0f}s', flush=True)


if __name__ == '__main__':
    main()
