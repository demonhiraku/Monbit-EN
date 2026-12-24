"""Direct-API translation lane: one HTTP call per batch, no agent loop.

Why this replaces subagents for Task 4: across nine lane attempts the failures were never the model's
English — they were the agent harness (no file written, 30 calls of re-verification, 312 s provider
stalls, a final summary that was the steering text). A direct call has none of those failure modes, is
~1 s instead of ~450 s, costs nothing on a free tier, and the parse/validate/retry loop is mine and
deterministic.

The model is asked for `offset <TAB> english`; whatever it returns is parsed tolerantly, checked against
the same six rules the pipeline enforces, and the rows that miss are re-sent with the exact shortfall
("you are 6 characters over; cut 6"). Budget arithmetic stays here — the model only ever has to cut a
word, never count.

Usage:
  python build/tr_api.py --work build/tr/halves/c1.tsv --out build/tr/draft_c1.tsv \
      [--provider groq] [--model qwen/qwen3.8-27b] [--batch 8] [--retries 2]
"""
import argparse
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).parent.parent
ENV = pathlib.Path("~/AppData/Local/hermes/.env")
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) hermes-tr/1.0'
BS = chr(92)

PROVIDERS = {
    'groq': ('https://api.groq.com/openai/v1/chat/completions', 'GROQ_API_KEY'),
    'nvidia': ('https://integrate.api.nvidia.com/v1/chat/completions', 'NVIDIA_API_KEY'),
    'nous': ('https://inference-api.nousresearch.com/v1/chat/completions', 'NOUS_AGENT_KEY'),
    # the project's paid lane (AGENTS.md "Delegation & routing"): cents per batch, and it obeying a
    # character budget matters more than the price difference at 36 batches
    'deepseek': ('https://api.deepseek.com/chat/completions', 'DEEPSEEK_API_KEY'),
    # Google's OpenAI-compatible endpoint: same payload shape, so the free Gemini lane needs no
    # separate client. It 400s on reasoning_effort/chat_template_kwargs (see `call`).
    'gemini': ('https://generativelanguage.googleapis.com/v1beta/openai/chat/completions',
               'GEMINI_API_KEY'),
    # OpenRouter: one key, many models, `:free` variants cost nothing (and are rate-limited: ~20 req/min
    # and 50/day under $10 of credit). Batch generously - a 40-row request is one request.
    'openrouter': ('https://openrouter.ai/api/v1/chat/completions', 'OPENROUTER_API_KEY'),
    # the user's own llama.cpp box, reached through the Hermes local router. The URL and key are NOT
    # constants: the router binds an ephemeral port and writes both to server.json, so they are read
    # per call (`local_endpoint`) - a hardcoded port dies on the next restart.
    'local': (None, 'LOCAL_ROUTER'),
}

LOCAL_SERVER = pathlib.Path('~/AppData/Local/hermes/runtimes/llamacpp/server.json')


def local_endpoint():
    """(chat-completions URL, bearer) for the managed llama.cpp router, from its server.json."""
    s = json.loads(LOCAL_SERVER.read_text(encoding='utf-8'))
    return s['base_url'].rstrip('/') + '/chat/completions', s['api_key']

GLOSSARY = ['Amerirand', 'Gheel', 'Tokos', 'Noor', 'Tonte tribe', 'Bimaal', 'Baab', 'Monbit tribe',
            'Great Priest', 'dragon egg', 'shrine', 'the elder', 'quicksand']

# Per-run overrides, set by main() from the CLI. A candidate model that documents its OWN tuned regime
# (many fine-tunes do: temp/top_p/top_k and a required system prompt) cannot be judged at the default
# 0.2/temp translation sampling - the harness, not the model, would decide the score.
SAMPLING = {'temp': 0.2, 'top_p': None, 'top_k': None}
SYSTEM_OVERRIDE = ''
# Polish mode: the work file carries a ROUGH MACHINE DRAFT in its 5th column (local MT output). The lane
# is told to rewrite it, not to copy it - MT here is fluent but register-blind and invents names, so the
# draft is context, never an answer.
POLISH = False
# Fitfix mode: the work file is the fitter's damage queue (offset, target bytes, ja, current English,
# character guide). The lane's job is to REWRITE that English shorter, not to translate from scratch:
# the current line is already validated against the Japanese, it simply does not fit the slot.
FITFIX = False


SYSTEM = ("You translate Japanese RPG dialogue into English for a PC Engine CD game. "
          "You output only the requested lines, in the exact format, with no commentary.")

BRIEF = """Translate these {n} Japanese lines into English. Each has a length target, but the length is
handled by a tool afterwards, so TRANSLATE THE WHOLE LINE — never stop mid-sentence and never drop the
ending to save space.

Rules for the English:
- ASCII only (0x20-0x7E). Three dots, never an ellipsis character. Straight quotes only.
- Write a display break as exactly two characters: backslash then n. Never a real newline.
- Every display line at most 26 characters, at most 6 display lines.
- Say everything the Japanese says, in as few words as possible. Terse game-text style: drop
  honorifics (-sama), articles where they grate, doubled words. Never drop a name, an item, a number,
  or a clause's meaning.
- `@[10]` and `@M`/`@Q`/`@D` are the game's marker placeholders and `{{V15}}` is a bare variable byte
  (the source already spells them this way): keep EVERY one exactly as written and in the same place in
  the sentence. `{{V15}}` is NOT a number — never write `15`, `[NN]`, `[XX]` or a bare `@`/number in its
  place, never merge two of them, and keep the same COUNT of them the source has.
- `{{1E}}` is a box break: the message continues in a new text box. Keep it exactly where it is,
  spelled `\\n{{1E}}\\n` (backslash-n, the token, backslash-n) so it stays on its own line. `{{1A}}` and
  `{{1B}}` are the game's inline control bytes — keep them, spelled exactly as written, in the same
  place. (Doubled braces here are how this prompt escapes them; answer with a single pair.)
- `<XX?>` marks one Japanese glyph our character table cannot read. Translate the sentence around it;
  never copy `?` or the angle brackets into the English.
- A complete sentence slightly over the target is CORRECT; a truncated sentence is WRONG.
- Battle-defeat lines end with `Beat NAME`; keep that NAME in Latin letters exactly as it appears in
  the reference line if one is given.
- If a row carries `[missing: ...]`, the current English omits that fact: your rewrite MUST include it.
- Keep these names as written: {glossary}.

Answer with exactly {n} lines, nothing else, like:
<offset> <TAB> <english>

{rows}
"""

POLISH_NOTE = """

Each line carries a ROUGH MACHINE DRAFT in parentheses. It was produced by a small machine-translation
model: expect it to be fluent but to get the register wrong (polite speech as insults), to invent katakana
name readings, and to drop or merge clauses. Use it only to see the sense faster - then write the line
yourself as game dialogue, keeping every rule above."""

CUT_NOTE = """
These rows came back over their length target, or with a placeholder the game cannot draw. Rewrite
ONLY these, tighter. The number in `[over N]` or `[cut N]` is how many bytes each one is over — cut
at least that much.

- REWRITE the sentence — do not truncate it, do not drop its ending, do not answer with a fragment.
- Use shorter equivalents, drop optional words and padding, merge short sentences.
- Keep every fact, name, number and item.
- Every runtime placeholder must come back as `@` + `[NN]` or `@M`/`@Q`/`@D`. NEVER write `[NN]`,
  `[XX]`, a bare `@`, or a bare number — the game substitutes those markers and a fake one draws
  literally. Keep the same NUMBER of placeholders the Japanese line has.
- Do not add new rows, do not explain, do not use a real newline (write backslash-n instead).

{rows}
"""

# Fitfix: the work file is the fitter's damage queue. The current English is already a validated
# translation; it simply does not fit the slot, so the lane rewrites it shorter - never re-translates.
FITFIX_BRIEF = """Rewrite these {n} English lines SHORTER. Each line is:

<offset> <TAB> <byte target> <TAB> <max characters> <TAB> <Japanese> <TAB> <the current English>

The current English is a correct translation, but it is too long for the space the game gives it. A
fixed two-character dictionary compresses the text before it is written, so fewer characters = fewer
bytes. `max characters` is the most characters that will fit; staying under it is the goal.

Rules:
- Keep EVERY fact, name, number, item and clause meaning. Do not summarise, do not drop a sentence.
- Complete sentences only. Never end mid-sentence, never answer with a fragment.
- ASCII only (0x20-0x7E). Three dots, never an ellipsis. Straight quotes.
- Write a display break as exactly two characters: backslash then n. Never a real newline.
- At most 26 characters per display line, at most 4 display lines per page, and keep every {{1E}}
  box break the current English has, in the same place.
- `@[10]`, `@M`/`@Q`/`@D` and {{V15}} are the game's placeholders: keep every one, spelled exactly
  as shown, in the same place in the sentence. Never write `[NN]`, `[XX]` or a bare `@`.
- Terse game-text style: contractions (it's, don't, can't), short words (big, not enormous), drop
  "I think", "you know", "of course", "really", and articles where they grate.
- If a row carries `[missing: ...]`, the current English omits that fact: your rewrite MUST include it.
- Keep these names as written: {glossary}.

Answer with exactly {n} lines, nothing else, like:
<offset> <TAB> <english>

{rows}
"""


def fitfix_block(rows):
    out = []
    for r in rows:
        line = f"{r['offset']}	{r['target']}	{r.get('chars', '')}	{show_ja(r['ja'] or '')}	{r['ref']}"
        if r.get('short'):
            line += f"	[over {r['short']} B]"
        if r.get('note'):
            line += f"	[missing: {r['note']}]"
        out.append(line)
    return chr(10).join(out)


def load_env():
    d = {}
    try:
        import json as _j
        _a = _j.loads(pathlib.Path('~/AppData/Local/hermes/auth.json').read_text(encoding='utf-8'))
        d['NOUS_AGENT_KEY'] = _a['providers']['nous']['agent_key']   # nous is OAuth, not a .env key
    except Exception:
        pass
    for ln in ENV.read_text(encoding='utf-8').splitlines():
        ln = ln.strip()
        if ln and not ln.startswith('#') and '=' in ln:
            k, v = ln.split('=', 1)
            d[k.strip()] = v.strip().strip('"').strip("'")
    return d


def call(provider, model, prompt, key, timeout=120, max_tokens=3000):
    url, _ = PROVIDERS[provider]
    if provider == 'local':                      # URL/key live in the router's server.json
        url, key = local_endpoint()
        timeout = max(timeout, 600)              # a 9B on one GPU is slower than a hosted flash model
    body = {'model': model, 'messages': [{'role': 'system',
                                          'content': SYSTEM_OVERRIDE or SYSTEM},
                                         {'role': 'user', 'content': prompt}],
            'temperature': SAMPLING.get('temp', 0.2), 'max_tokens': max_tokens,
            # reasoning models burn the whole budget thinking and then emit nothing; ask for none
            'reasoning_effort': 'none',
            'chat_template_kwargs': {'thinking': False}}
    if SAMPLING.get('top_p') is not None:
        body['top_p'] = SAMPLING['top_p']
    if SAMPLING.get('top_k') is not None:
        body['top_k'] = SAMPLING['top_k']
    if provider == 'local':
        # llama.cpp ignores `reasoning_effort`; the Qwen3.5 chat template wants this exact knob or the
        # whole answer lands in reasoning_content and `content` comes back empty
        body.pop('reasoning_effort', None)
        body['chat_template_kwargs'] = {'enable_thinking': False, 'thinking': False}
    elif provider == 'gemini':
        # Google's OpenAI shim rejects both fields with a 400 (the 400 fallback below would recover,
        # but only after a wasted round-trip on every request)
        body.pop('reasoning_effort', None)
        body.pop('chat_template_kwargs', None)
        timeout = max(timeout, 300)           # measured: 17 s even for a one-token answer
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={'Authorization': f'Bearer {key}',
                                          'Content-Type': 'application/json', 'User-Agent': UA})
    t0 = time.time()

    def send():
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 400:
                # providers differ: Groq rejects chat_template_kwargs, others reject reasoning_effort
                body.pop('reasoning_effort', None)
                body.pop('chat_template_kwargs', None)
                req2 = urllib.request.Request(url, data=json.dumps(body).encode(),
                                              headers={'Authorization': f'Bearer {key}',
                                                       'Content-Type': 'application/json',
                                                       'User-Agent': UA})
                with urllib.request.urlopen(req2, timeout=timeout) as r:
                    return json.load(r)
            raise

    # a free tier answers 429 for tokens-per-minute and 503 for "high demand"; wait it out rather
    # than lose the batch
    for wait in (0, 15, 30, 45):
        if wait:
            time.sleep(wait)
        try:
            d = send()
            break
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503) or wait == 45:
                raise
            ra = e.headers.get('retry-after')
            print(f'    {e.code} {"rate-limited" if e.code == 429 else "unavailable"}; retrying'
                  f'{" " if not ra else f" (retry-after {ra}s)"}')
    txt = d['choices'][0]['message'].get('content') or ''
    return txt, time.time() - t0


def parse(text, wanted):
    """Parse `offset <TAB> english`, tolerant of wrappers, echoed columns and REAL newlines.

    A model that breaks lines with a real newline instead of the two-character escape used to lose
    everything after the first line here, and the truncated remainder still passed the size checks —
    silent damage. So continuation lines are now collected and rejoined with the escape.
    """
    out, cur = {}, None

    def flush():
        if not cur:
            return
        off, parts = cur
        val = BS + 'n'.join([]) if False else (BS + 'n').join(parts)
        val = re.sub(BS + '+n', BS + 'n', val)
        val = val.replace('<br>', BS + 'n')
        val = re.sub(r'^\s*\d{1,4}\s*[\t|]\s*', '', val)   # echoed target column
        val = val.replace('\t', ' ')
        val = re.sub(r'([A-Za-z])-' + re.escape(BS) + r'n([a-z])', r'\1\2', val)
        # the game's runtime-variable rows come back as ·11· / ＠Ｍ: normalise BEFORE the ASCII gate
        # below, otherwise every such row is rejected as non-ASCII and silently dropped
        try:
            import dte_compress as _D
            val = _D._normalize(val)
        except Exception:
            pass
        if val.startswith('@ ') or ' @' in val:
            val = val.replace('@ ', '@')
        # `{V15}` (how a bare variable byte is shown to the lane) -> the encoder's `[15]`
        val = re.sub(r'\{V([0-9A-Fa-f]{2})\}', lambda m: '[' + m.group(1) + ']', val)
        out[off] = val.strip()

    for raw in text.splitlines():
        m = re.match(r'^\s*[-*`|]*\s*(0[xX][0-9a-fA-F]{5,8})\s*[\t|:]?\s*(.*)$', raw)
        if m and m.group(1).upper() in wanted:
            flush()
            cur = [m.group(1).upper(), [m.group(2).strip().strip('`').strip('"')]] if m.group(2).strip() else [m.group(1).upper(), []]
        elif cur is not None and raw.strip():
            cur[1].append(raw.strip())
    flush()
    return {k: v for k, v in out.items() if v}


_DTE = None


def _dte_table():
    """The release DTE table, if built. The budget that matters is the COMPRESSED body: a slot sized
    for 1 byte per kana needs ~1.5x that in ASCII, and the fitter buys the difference back with
    digraphs (measured 33 % on natural drafts). Measuring the raw body made almost every row of a
    kana-sized slot look impossible and sent the lane chasing a target it could never reach."""
    global _DTE
    if _DTE is None:
        p = ROOT / 'build/dte_table_rec.bin'
        _DTE = p.read_bytes() if p.exists() else b''
    return _DTE


_MARK_SRC_NAMED = re.compile(r'＠·[0-9A-Fa-f]{2}·|＠[ＭＱＤ]')
_MARK_SRC_BARE = re.compile(r'(?<!＠)·[0-9A-Fa-f]{2}·')
_MARK_EN_NAMED = re.compile(r'@\[[0-9A-Fa-f]{2}\]|@[MQD]')
_MARK_EN_BARE = re.compile(r'(?<!@)\[[0-9A-Fa-f]{2}\]')
_BAD_BRACKET = re.compile(r'\[(?![0-9A-Fa-f]{2}\])[^\]]{0,3}\]')


def markers(ja):
    """Runtime placeholders, counted by KIND, because the two are different bytes.

    `＠·10·` (the pump's marker, `81 97 10`) and `·15·` (a bare variable byte) both look like a
    number to a lane, but the answer must spell them `@[10]` and `[15]` respectively - and a lane
    that answers `[NN]` or a bare `@` produces literal characters on screen (measured: 229 of 305
    rejects on the tencent free lane, session 9).
    """
    src = (len(_MARK_SRC_NAMED.findall(ja)), len(_MARK_SRC_BARE.findall(ja)))
    return src


def markers_en(text):
    return (len(_MARK_EN_NAMED.findall(text)), len(_MARK_EN_BARE.findall(text)))


# Structural bytes that look like a variable marker in the bracket spelling the drafts use: `[1B]` is
# a terminator on a marker-less body and `[1A]` an inline tag, NOT `[NN]` variables. Counting them
# made a perfectly good lane answer fail with "markers 0+1/0+0" (measured session 11).
_STRUCT_TOK = re.compile(r'\{0D\}|\{1[ABE]\}|\[0D\]|\[1[ABE]\]', re.I)


def strip_struct(text):
    """Drop the structural token spellings (`{1A}`, `[1B]`, `{0D}`, `[1E]`) before counting markers."""
    return _STRUCT_TOK.sub('', text)


def problems(text, target, src=None):
    """Return (ok, why, shortfall) for one candidate line.

    The budget is the BODY the writer will build, compressed the way the fitter will compress it,
    not the character count of the answer: `{1A}`, `{1B}` and `{0D}` are dropped by `enc_body` and
    draw nothing, so counting their four characters each made every lane answer read as over budget
    (the model echoes the source's markers back) and the retry loop then shredded rows that were
    already fine.
    """
    if not text:
        return False, 'missing', 0
    if any(ord(c) < 0x20 or ord(c) > 0x7E for c in text):
        return False, 'non-ascii', 0
    # a placeholder the encoder cannot turn into the game's marker: `[NN]`, `[XX]`, `[...]`
    bad = _BAD_BRACKET.search(text)
    if bad:
        return False, 'fake placeholder ' + bad.group(0), 0
    if src is not None:
        want, got = markers(strip_struct(src)), markers_en(strip_struct(text))
        if want != got:
            return False, f'markers {got[0]}+{got[1]}/{want[0]}+{want[1]}', 0
    # an '@' that is not part of a placeholder draws LITERALLY. The local Nemotron answers
    # `@@[10]` (a doubled at-sign), which the count check above passes because `@[10]` matches
    # inside it — measured session 9, and it would have shipped a literal '@' into 40 rows.
    if '@' in _MARK_EN_NAMED.sub('', text):
        return False, 'stray @', 0
    # An answer that is ONLY markup costs nothing (`enc_body` drops the tags), so it passed the budget
    # test while saying nothing: the local lane echoed `{1A}{1A}` for two texts and 31 records were
    # built with an EMPTY body (2026-11-28). Require real words, not just the markers.
    import re as _re
    visible = _re.sub(r'\{1[ABE]\}', '', text).replace(chr(92) + 'n', '').strip()
    if sum(ch.isalnum() for ch in visible) < 3:
        return False, 'empty-after-tags', 0
    import reinsert as _R
    import dte_compress as _D
    body = _R.enc_body(text)
    # A page break starts a NEW box, so the 6-line / 26-column limits are PER PAGE. Splitting on
    # 0x0D and 0x1E together counted a 3-page message as one 9-line block and rejected every
    # correct answer for the long records (measured: 40/40 bad on a whole chunk, session 9).
    pages = [x.decode('ascii', 'replace') for x in body.split(b'\x1e')]
    # A marker-less body has no page tokens of its own, so its line budget is whatever the engine
    # already draws for that slot: the JP body's own line count. Enforcing a flat 6 lines rejected
    # correct answers for 240-byte ending/credits slots that hold 20+ JP lines (measured session 9).
    limits = []
    if src is not None:
        # count the JP's own display breaks in the raw text: it cannot go through enc_body (the JP
        # carries full-width markers and kana, which that encoder refuses)
        limits = [max(6, p.count(BS + 'n') + 1) for p in src.split('{1E}')]
    table = _dte_table()
    if table and FITFIX:
        # The fitter writes `encode_body_min` (a DTE code may never start a line) and charges a page
        # break 3 bytes (0x0D 0x1E 0x0D), so a lane answer validated with plain `encode_body` can come
        # back 1-2 bytes over in the real fit. Measure what the fitter will measure.
        raw_pages = text.split('{1E}')
        n = (sum(len(_D.encode_body_min(_R.enc_body(p), table)) for p in raw_pages)
             + 2 * (len(raw_pages) - 1))          # 0x0D 0x1E = 2 B (measured, see dte_fit.PAGE_COST)
    else:
        n = len(_D.encode_body(body, table)) if table else len(body)
    if n > target:
        return False, f'over {n - target}', n - target
    for k, page in enumerate(pages):
        lines = page.split(chr(13))
        while lines and not lines[-1]:
            lines.pop()
        lim = limits[k] if k < len(limits) else 6
        if lines and max(len(x) for x in lines) > 26:
            return False, f'wide {max(len(x) for x in lines)}', max(len(x) for x in lines) - 26
        if len(lines) > lim:
            return False, f'{len(lines)} lines', len(lines) - lim
    return True, 'ok', 0


_NAMED = {'Ｍ': 'M', 'Ｑ': 'Q', 'Ｄ': 'D'}


def show_ja(ja):
    """The Japanese as the LANE should see it: the game's runtime placeholders spelled the way the
    answer must spell them back (`＠·10·` -> `@[10]`, `＠Ｍ` -> `@M`).

    Measured (session 9, tencent free lane): shown the raw `＠·10·` the model answers a bare `@` and
    drops the code - 229 of 305 rejects were exactly that. `dte_compress._normalize` cannot be reused
    here: it strips non-ASCII, which eats the full-width letter of `＠Ｍ` and leaves a bare `@`.
    """
    out = []
    i = 0
    while i < len(ja):
        if ja.startswith('＠·', i):
            j = ja.find('·', i + 2)
            if j > 0:
                out.append('@[' + ja[i + 2:j] + ']')
                i = j + 1
                continue
        if ja[i] == '·':                       # a bare variable byte: answer `{V15}`, one byte
            j = ja.find('·', i + 1)
            if j > 0 and len(ja[i + 1:j]) == 2:
                # NOT `[15]`: every lane reads a bracketed number as a numeric citation and either
                # writes the digits or drops it (measured 4 rounds, session 9). `{V15}` survives.
                out.append('{V' + ja[i + 1:j].upper() + '}')
                i = j + 1
                continue
        if ja[i] == '＠' and i + 1 < len(ja) and ja[i + 1] in _NAMED:
            out.append('@' + _NAMED[ja[i + 1]])
            i += 2
            continue
        if ja[i] == '＠':
            out.append('@')
            i += 1
            continue
        out.append(ja[i])
        i += 1
    return ''.join(out)


def row_block(rows, extra=None):
    out = []
    for r in rows:
        line = f"{r['offset']}\t{r['target']}\t{show_ja(r['ja'])}"
        if r.get('ref'):
            note = r.get('why') or ''
            if r.get('short'):
                note = f'{note} - cut {r["short"]}'.lstrip(' -')
            line += f"\t(previous attempt: {r['ref']}  [{note}])"
        out.append(line)
    return '\n'.join(out)


def _ask_once(provider, model, rows, key, attempt, label=''):
    """One request over `rows`: ask, parse, validate. Returns (accepted, leftovers)."""
    if attempt == 0:
        if FITFIX:
            prompt = FITFIX_BRIEF.format(n=len(rows), glossary=', '.join(GLOSSARY),
                                         rows=fitfix_block(rows))
        else:
            prompt = BRIEF.format(n=len(rows), glossary=', '.join(GLOSSARY), rows=row_block(rows))
            if POLISH:
                prompt += POLISH_NOTE.format(n=len(rows))
    elif FITFIX:
        prompt = (FITFIX_BRIEF.format(n=len(rows), glossary=', '.join(GLOSSARY),
                                      rows=fitfix_block(rows))
                  + CUT_NOTE.format(rows=fitfix_block(rows)))
    else:
        prompt = (BRIEF.format(n=len(rows), glossary=', '.join(GLOSSARY), rows=row_block(rows))
                  + CUT_NOTE.format(rows=row_block(rows)))
    txt, secs = call(provider, model, prompt, key)
    cand = parse(txt, {r['offset'] for r in rows})
    got, still = {}, []
    for r in rows:
        text = cand.get(r['offset'], '')
        ok, why, short = problems(text, r['target'], r.get('ja'))
        if text:
            got[r['offset']] = text                     # best effort, replaced below if it passes
        if ok:
            continue
        if text:
            got[r['offset']] = text
        still.append(dict(r, ref=text[:90], why=why, short=short))
    print(f'  {label}pass {attempt}: sent {len(rows)}, parsed {len(cand)}, still bad {len(still)} '
          f'({secs:.1f}s)', flush=True)
    return got, still


def run(provider, model, rows, key, retries, concurrency=1):
    """Translate every row; leftovers are re-sliced across ALL chains on each retry pass.

    llama.cpp serves several slots in parallel (the Hermes router spawns the child with 4) and one
    in-flight request leaves the GPU idle between tokens: measured 60 % utilisation on a 9B Q4, against
    93-100 % with four requests in flight. Retries are pooled rather than retried inside one chain -
    a chain that is re-asking a single row is a slot the GPU is not using.
    """
    got, pending = {}, list(rows)
    n = max(1, min(concurrency, len(rows) or 1))
    for attempt in range(retries + 1):
        if not pending:
            break
        size = (len(pending) + n - 1) // n
        slices = [pending[i:i + size] for i in range(0, len(pending), size)]
        results = [None] * len(slices)

        def work(i, sl):
            try:
                results[i] = _ask_once(provider, model, sl, key, attempt, label=f'[{i}] ')
            except Exception as e:                       # keep the other chains alive
                print(f'  [{i}] FAILED: {type(e).__name__}: {e}', flush=True)
                results[i] = ({}, [dict(r, ref='', why=f'lane error {type(e).__name__}', short=0)
                                   for r in sl])

        if len(slices) == 1:
            work(0, slices[0])
        else:
            import threading
            th = [threading.Thread(target=work, args=(i, sl)) for i, sl in enumerate(slices)]
            for t in th:
                t.start()
            for t in th:
                t.join()
        nxt = []
        for g, p in results:
            got.update(g)
            nxt += p
        pending = nxt
    return got, pending


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--provider', default='groq')
    ap.add_argument('--model', default='qwen/qwen3.8-27b')
    ap.add_argument('--retries', type=int, default=2)
    ap.add_argument('--batch', type=int, default=12,
                    help='rows per request (a 61-row request 413s on groq; the lane never needs more)')
    ap.add_argument('--temp', type=float, default=0.2, help='sampling temperature (default 0.2)')
    ap.add_argument('--top-p', type=float, default=None)
    ap.add_argument('--top-k', type=int, default=None)
    ap.add_argument('--polish', action='store_true',
                    help='the work file carries a rough machine draft in column 5; rewrite it, do not copy')
    ap.add_argument('--fitfix', action='store_true',
                    help='the work file is the fitter damage queue (offset, target bytes, ja, current '
                         'English, max chars): rewrite each line SHORTER to fit its slot')
    ap.add_argument('--system-file', default=None,
                    help='replace the built-in system prompt (a fine-tune that ships its own)')
    ap.add_argument('--concurrency', type=int, default=1,
                    help='parallel request chains: a local llama.cpp router serves 4 slots')
    a = ap.parse_args()

    global SYSTEM_OVERRIDE, POLISH, FITFIX
    POLISH = bool(a.polish)
    FITFIX = bool(a.fitfix)
    if POLISH and FITFIX:
        raise SystemExit('--polish and --fitfix are different jobs; pick one')
    SAMPLING.update(temp=a.temp, top_p=a.top_p, top_k=a.top_k)
    if a.system_file:
        SYSTEM_OVERRIDE = pathlib.Path(a.system_file).read_text(encoding='utf-8').strip()
        print(f'system prompt: {a.system_file} ({len(SYSTEM_OVERRIDE)} chars)')
    if (a.temp, a.top_p, a.top_k) != (0.2, None, None):
        print(f'sampling: temp={a.temp} top_p={a.top_p} top_k={a.top_k}')
    E = load_env()
    if a.provider == 'local':
        key = local_endpoint()[1]                # not a secret in .env; the router mints it per boot
    else:
        key = E.get(PROVIDERS[a.provider][1], '')
    if not key:
        raise SystemExit(f'no key for {a.provider}')

    rows = []
    if a.fitfix:
        # offset, target bytes, ja, current English, max characters
        for ln in (ROOT / a.work).read_text(encoding='utf-8').replace(chr(13), '').splitlines():
            if not ln.strip() or ln.lstrip().startswith('#') or ln.upper().startswith('OFFSET'):
                continue
            f = ln.split('\t')
            if len(f) >= 4:
                rows.append({'offset': f[0].upper(), 'target': int(f[1]), 'ja': f[2] or None,
                             'ref': f[3], 'chars': f[4].strip() if len(f) > 4 else '',
                             'note': f[5].strip() if len(f) > 5 else ''})
    else:
        for ln in (ROOT / a.work).read_text(encoding='utf-8').replace(chr(13), '').splitlines()[1:]:
            f = ln.split('\t')
            if len(f) >= 4:
                rows.append({'offset': f[0].upper(), 'target': int(f[1]), 'ja': f[3],
                             'ref': f[4] if len(f) > 4 else ''})
    print(f'{len(rows)} rows from {a.work} -> {a.provider}/{a.model}')

    got, pending = {}, []
    for i in range(0, len(rows), max(1, a.batch)):
        g, p = run(a.provider, a.model, rows[i:i + a.batch], key, a.retries, a.concurrency)
        got.update(g)
        pending += p

    ok_rows, bad = [], []
    for r in rows:
        text = got.get(r['offset'], '')
        ok, why, _short = problems(text, r['target'], r.get('ja'))
        (ok_rows if ok else bad).append((r, text, why))

    with open(ROOT / a.out, 'w', encoding='utf-8', newline='\n') as f:
        f.write('offset\tsrc_bytes\ten\n')
        for r, text, _why in ok_rows + bad:
            if text:
                f.write(f"{r['offset']}\t{r['target']}\t{text}\n")

    print(f'\nclean {len(ok_rows)}/{len(rows)}  -> {a.out}')
    for r, text, why in bad:
        print(f"  STILL BAD {r['offset']} target {r['target']} [{why}] {text[:70]!r}")
    return 0 if not bad else 1


if __name__ == '__main__':
    raise SystemExit(main())
