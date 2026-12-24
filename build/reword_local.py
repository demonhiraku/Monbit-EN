"""Ask a local model to reword the lines that do not fit their slot, measuring every version with the shipped encoder.

  python build/reword_local.py --out gemma [--port 18501] [--rounds 5] [unit_id ...]

Takes the units marked `reword` in fit_policy.tsv. Each round the model gets the Japanese, the current English and its own rejected
versions with the reason (too long, a game code lost). Talks only to the llama.cpp server on this PC (127.0.0.1).
Writes build/tr/rewrite/reword_local/<out>.tsv: unit_id, bytes, slot, round, english. It changes no game text: a person picks.
"""
import argparse, bisect, collections, concurrent.futures as cf, csv, json, os, pathlib, re, sys, urllib.request
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'build'), str(ROOT / 'build/tr')]
import rewrite_fit as M, rewrite_markers_gate as G, recheck_local as L          # noqa: E402
R = M.R
PROMPT = """You shorten English lines for a Japanese 1990s fantasy RPG so they fit a fixed space. Write several different versions of the line.

Rules:
- Say everything the Japanese tells the player: who, what, numbers, conditions, results. Reword freely; cut only filler.
- Natural, correct English. No telegram style, no invented abbreviations, no added facts. "MP" is fine.
- Keep every code exactly as written and the same number of times: @[10], [11], <, >, {1E}. Codes are names or digits the game fills in, \
and neighbouring digits form one number: [11][19][10] is a single number. Keep them in the same order inside a number.
- {1E} starts a new page; keep it where the meaning breaks. Use \\n for a line break, or none.
- Use the names exactly as given.
- Plain ASCII only. Common letter pairs cost less space, so ordinary short words are best."""


def measurer():
    corp = {int(x['offset'], 16) for x in M.rd(M.CFIT)}; order = sorted(int(x['offset'], 16) for x in M.rd(M.CORPUS))
    data = M.SRC_IMAGE.read_bytes(); table = M.TABLE.read_bytes(); tab = R.advance_table(); offs = collections.defaultdict(set)
    for x in M.rd(M.INSTANCES):
        if x['pristine_offset'].strip() and x['role'] != 'page' and int(x['pristine_offset'], 16) in corp:
            offs[x['unit_id']].add(int(x['pristine_offset'], 16))
    slots = {}

    def spec(u):
        if u not in slots:
            slots[u] = []
            for o in offs[u]:
                k = bisect.bisect_right(order, o); real, _ = R.slot_spec(data, o, order[k] if k < len(order) else None)
                if real:
                    slots[u].append((o, real, M.F.tail_px(R.tail_glyphs(M.L.linear(data, R.body_start(data, o), real)), tab)))
        return slots[u]

    def size(u, en):
        return max((M.measure_slot(en, real, table, tail, o)['enc'] - real, real) for o, real, tail in spec(u))
    return size


def ask(a, msgs):
    req = {'model': 'local', 'temperature': a.temp, 'max_tokens': 2500, 'messages': msgs, 'chat_template_kwargs': {'enable_thinking': False},
           'response_format': {'type': 'json_schema', 'json_schema': {'name': 'v', 'schema': {
               'type': 'array', 'minItems': 6, 'maxItems': 6, 'items': {'type': 'string'}}}}}
    q = urllib.request.Request(f'http://127.0.0.1:{a.port}/v1/chat/completions', json.dumps(req).encode(), {'Content-Type': 'application/json'})
    with urllib.request.urlopen(q, timeout=600) as f:
        return json.loads(json.load(f)['choices'][0]['message']['content'])


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('units', nargs='*'); ap.add_argument('--out', required=True); ap.add_argument('--port', type=int, default=18501)
    ap.add_argument('--rounds', type=int, default=5); ap.add_argument('--temp', type=float, default=0.8)
    ap.add_argument('--enough', type=int, default=8, help='stop a line once this many versions fit')
    a = ap.parse_args(); W = ROOT / 'build/tr/rewrite'; O = W / 'reword_local'; O.mkdir(exist_ok=True)
    F = {r['unit_id']: r['en'] for r in M.rd(M.FINAL)}; U = {r['unit_id']: r for r in M.rd(M.UNITS)}
    ids = a.units or [r['unit_id'] for r in M.rd(W / 'fit_policy.tsv') if r['status'] == 'reword']
    names = [(j, r['en']) for r in M.rd(W / 'canon_names.tsv') for j in r['jp_forms'].split('|') if len(j) > 1]
    size = measurer(); size_of = {u: size(u, F[u]) for u in ids}         # fills the slot cache before the threads start

    def one(u):
        ja, en = U[u]['jp_text'], F[u]; over, slot = size_of[u]; good, seen, notes = {}, set(), []
        chars = int(len(en) * slot / (slot + over)); used = dict.fromkeys(f'{j} = {e}' for j, e in names if j in ja)
        base = (f'Japanese: {L.clean(ja)}\nCurrent English: {en}\nIt is {len(en)} characters and {over} bytes too long; '
                f'aim for about {chars} characters or fewer.' + ('\nNames: ' + '; '.join(used) if used else ''))
        for k in range(a.rounds):
            msg = base + ('\n\nRejected so far, do not repeat:\n' + '\n'.join(notes[-14:]) if notes else '')
            if good:
                msg += '\n\nThese fit; write different, more natural ones:\n' + '\n'.join(list(good)[-6:])
            try:
                ans = ask(a, [{'role': 'system', 'content': PROMPT}, {'role': 'user', 'content': msg}])
            except (ValueError, KeyError, OSError) as e:
                print(u, 'round', k + 1, 'failed:', str(e)[:100], flush=True); continue
            for t in ans:
                t = re.sub(r' *(?:\\n|\n) *', r'\\n', t.strip()).replace('\\n{1E}', '{1E}')
                if t in seen:
                    continue
                seen.add(t); bad = G.check(ja, t)
                if not t.isascii():
                    bad = ['not plain ASCII']
                if bad:
                    notes.append(f'- {t}  (codes changed: {bad[0]})'); continue
                d, _ = size(u, t)
                if d > 0:
                    notes.append(f'- {t}  ({d} bytes too long)')
                else:
                    good[t] = (slot + d, slot, k + 1)
            if len(good) >= a.enough:
                break
        print(u, f'{len(good)} fit of {len(seen)}', flush=True)
        return u, good
    with cf.ThreadPoolExecutor(4) as ex:
        res = list(ex.map(one, ids))
    with open(O / f'{a.out}.tsv', 'w', encoding='utf-8', newline='\n') as f:
        f.write('unit_id\tbytes\tslot\tround\tenglish\n')
        for u, good in res:
            for t, (b, s, k) in good.items():
                f.write(f'{u}\t{b}\t{s}\t{k}\t{t}\n')
    print(f'{a.out}: {sum(bool(g) for _, g in res)} of {len(ids)} lines have a version that fits')


if __name__ == '__main__':
    main()
