"""Ask a local model, a few rows at a time, whether each English line still says what the Japanese says.

  python build/recheck_local.py --dir build/tr/rewrite/recheck2 --out qwen9b p10 p11 [--rows 8] [--think]

The model gets rows and names in the prompt and nothing else: no tools, no files, no answer key. This script never opens the key.
It talks to the llama.cpp server on this PC only (127.0.0.1). Finished batches are kept in <out>/pNN.jsonl, so a stopped run resumes.
Writes <out>/pNN.tsv: n, gloss, verdict, sure, problem, suggestion. Score with recheck_score.py.
"""
import argparse, csv, json, os, pathlib, re, time, urllib.request
ROOT = pathlib.Path(__file__).resolve().parent.parent
LLAMA = pathlib.Path(os.environ.get('LOCALAPPDATA', '')) / 'hermes/runtimes/llamacpp/.api_key'
V = ['OK', 'MISSING', 'WRONG', 'NAME', 'UNCLEAR']
PROMPT = """You compare a Japanese game script with its English version, row by row. The game is a 1990s fantasy RPG; most lines are villagers, \
enemies or item texts. Rows are in order, so neighbours may be from the same scene.

For each row, in this order:
1. "gloss": a short literal English gloss of the WHOLE Japanese text, every sentence up to the last one. Write it from the Japanese only; \
do not copy the English.
2. "difference": compare your gloss with the English, sentence by sentence. Name anything the Japanese tells the player that the English leaves out, \
or says differently: opposite meaning, can / can't, will / won't, do / don't, directions, numbers, who does what, places, reasons, a last sentence \
that is gone. If nothing, write "none".
3. "verdict":
   OK = the player learns the same thing. Shorter wording, different style, dropped filler or greetings are all OK.
   MISSING = a fact, instruction, reason, request or whole sentence is gone.
   WRONG = the English says something else than the Japanese.
   NAME = a name differs from the name list.
   UNCLEAR = the English is too broken to follow.
4. "sure": high = a player would be misled or lose real information; low = small or unsure. Use high for OK.
5. "suggestion": corrected English, about as short as the current one. Empty for OK.

The Japanese is mostly kana without kanji; sound words are common. [10]..[19] and @[10], @M, @D, @Q, @S are filled-in names or numbers. \
Most rows are fine, but some have real errors. Judge every row on its own."""


def clean(t):
    t = re.sub(r'·(1\d)·', r'[\1]', t)
    t = ''.join(chr(ord(c) - 0xFEE0) if '！' <= c <= '～' else c for c in t)
    t = re.sub(r'\{1B\}|\[1B\]', '! ', t) if re.search(r'[\u3040-\u30ff]', t) else re.sub(r'\{1B\}|\[1B\]', '', t)
    return re.sub(r'\s+', ' ', t.replace('\\n', ' ').replace('{1A}', ' ').replace('{1E}', ' ')).strip()


def ask(a, rows, names):
    text = ' '.join(r[1] for r in rows)
    used = [f'{j} = {e}' for js, e in names for j in re.split(r'[|,;/、 ]+', js) if len(j) > 1 and j in text]
    body = '\n\n'.join(f'Row {n}\nJapanese: {clean(j)}\nEnglish: {clean(e)}' for n, j, e in rows)
    s = {'type': 'string'}
    item = {'type': 'object', 'properties': {'n': {'type': 'integer'}, 'gloss': s, 'difference': s, 'verdict': {'enum': V},
            'sure': {'enum': ['high', 'low']}, 'suggestion': s}}
    item['required'] = list(item['properties'])
    req = {'model': a.model, 'temperature': 0, 'max_tokens': 12000 if a.think else 5000, 'messages': [
        {'role': 'system', 'content': PROMPT},
        {'role': 'user', 'content': ('Names:\n' + '\n'.join(dict.fromkeys(used)) + '\n\n' if used else '') + body}],
        'chat_template_kwargs': {'enable_thinking': a.think},
        'response_format': {'type': 'json_schema', 'json_schema': {'name': 'rows', 'schema':
                            {'type': 'array', 'minItems': len(rows), 'maxItems': len(rows), 'items': item}}}}
    h = {'Content-Type': 'application/json'}
    if LLAMA.exists():
        h['Authorization'] = 'Bearer ' + LLAMA.read_text().strip()
    q = urllib.request.Request(f'http://127.0.0.1:{a.port}/v1/chat/completions', json.dumps(req).encode(), h)
    with urllib.request.urlopen(q, timeout=900) as f:
        d = json.load(f)
    return json.loads(d['choices'][0]['message']['content']), d['usage']['completion_tokens']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('packs', nargs='+'); ap.add_argument('--dir', required=True); ap.add_argument('--out', required=True)
    ap.add_argument('--model', default='Qwen3.5-9B-Q4_K_M'); ap.add_argument('--port', type=int, default=18434)
    ap.add_argument('--rows', type=int, default=8); ap.add_argument('--think', action='store_true')
    ap.add_argument('--limit', type=int, default=0, help='only the first N rows (speed test)')
    a = ap.parse_args(); D = ROOT / a.dir; O = D / a.out; O.mkdir(parents=True, exist_ok=True)
    names = [(r['japanese'], r['english']) for r in csv.DictReader(
        open(ROOT / 'build/tr/rewrite/recheck/names.tsv', encoding='utf-8'), delimiter='\t')]
    for p in a.packs:
        rows = [l.split('\t') for l in (D / f'packs/{p}.tsv').read_text(encoding='utf-8').splitlines()[1:]]
        if a.limit:
            rows = rows[:a.limit]
        log = O / f'{p}.jsonl'
        got = {x['n']: x for l in (log.read_text(encoding='utf-8').splitlines() if log.exists() else []) for x in [json.loads(l)]}
        size, t0, tok = a.rows, time.time(), 0
        for _ in range(4):
            todo = [r for r in rows if int(r[0]) not in got]
            for i in range(0, len(todo), size):
                b = todo[i:i + size]
                try:
                    ans, k = ask(a, b, names)
                except (ValueError, KeyError, OSError) as e:
                    print(p, b[0][0], 'failed:', str(e)[:120], flush=True); continue
                tok += k; want = [int(r[0]) for r in b]
                if [x['n'] for x in ans] != want:      # misnumbered: the verdicts may belong to other rows, so ask again
                    print(p, want[0], 'misnumbered, will retry', flush=True); continue
                with open(log, 'a', encoding='utf-8', newline='\n') as f:
                    for x in ans:
                        got[x['n']] = x; f.write(json.dumps(x, ensure_ascii=False) + '\n')
            size = max(1, size // 3)
        tab = lambda s: re.sub(r'\s+', ' ', str(s))
        with open(O / f'{p}.tsv', 'w', encoding='utf-8', newline='\n') as f:
            for n, _, _ in rows:
                x = got.get(int(n))
                if x:
                    f.write('\t'.join([n, tab(x['gloss']) or '-', x['verdict']] + ([] if x['verdict'] == 'OK' else
                            [x['sure'], tab(x['difference']), tab(x['suggestion'])])) + '\n')
        print(f'{p}: {len(got)}/{len(rows)} rows, {tok} tokens, {time.time() - t0:.0f}s', flush=True)


if __name__ == '__main__':
    main()
