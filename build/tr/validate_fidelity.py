"""Validate a fidelity lane's proposed replacements before a single byte is written.

A proposal is a REPAIR (it adds back content the English lost), so the rules are different from a
shortening pass: it may grow relative to the current English, but it must still fit the SAME slot, keep
the engine's tokens, and stay inside the layout. Everything here is measured with the project's own
encoder, not estimated.

  python build/tr/validate_fidelity.py fid_01_verdict.tsv [fid_02_verdict.tsv ...]
      -> <name>_apply.tsv   rows that pass (offset, orig_en, new_en)
      -> <name>_reject.tsv  rows that fail, with the reason
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / 'build'))
sys.path.insert(0, str(ROOT / 'build/tr'))
import dte_compress as D          # noqa: E402  enc_body: text -> modelled bytes
import dte_fit as F               # noqa: E402  encoder(table): the real DTE pass
import reinsert as R              # noqa: E402
import apply_lane as AL           # noqa: E402  words_lost: the no-deleted-words rule, one copy

TR = ROOT / 'build/tr'
TOK = re.compile(r'\{(?:1A|1B|1E)\}')
VAR_EN = re.compile(r'@\[[0-9A-Fa-f]{2}\]')
NAME_EN = re.compile(r'@[MQDS]')
BARE = re.compile(r'(?<!@)\[[0-9]{2}\]')
GLUED = re.compile(r'[A-Za-z0-9]\{1A\}[A-Za-z0-9]')
JP_VAR = re.compile(r'·(\d+)·')
JP_NAME = re.compile(r'＠([ＭＱＤＳ])')


def load_tsv(p):
    out = {}
    for i, ln in enumerate(pathlib.Path(p).read_text(encoding='utf-8', errors='replace').splitlines()):
        if i == 0 or not ln.strip():
            continue
        f = ln.split('\t')
        if len(f) >= 3:
            out[f[0].strip().upper()] = f
    return out


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    corpus = load_tsv(TR / 'corpus.tsv')
    ja = {}
    for p, col in ((ROOT / 'build/dialogue_msg.tsv', 3), (TR / 'recheck_ja.tsv', 2)):
        if p.exists():
            for k, v in load_tsv(p).items():
                if len(v) > col:
                    ja.setdefault(k, v[col])
    table = (TR / 'dte_dict_rec96.bin').read_bytes()
    enc = F.encoder(table)   # the same encoder the fitter and the build use

    for path in sys.argv[1:]:
        src = pathlib.Path(path)
        verdicts = load_tsv(src)
        apply_rows, rejects = [], []
        for off, f in sorted(verdicts.items()):
            verdict = f[1].strip().upper()
            proposed = f[3].strip() if len(f) > 3 else ''
            if verdict in ('OK', 'UNSURE'):
                continue
            if not proposed or proposed.startswith('PROPOSED: (cannot fit'):
                rejects.append((off, 'no proposal'))
                continue
            c = corpus.get(off)
            if not c:
                rejects.append((off, 'offset not in corpus'))
                continue
            cur = c[2]
            slot = int(c[1])
            bad = []
            if proposed == cur:
                bad.append('proposal identical to current')
            try:
                proposed.encode('ascii')
            except UnicodeEncodeError:
                bad.append('non-ASCII')
            # `[NN]` is the RAW-BYTE passthrough, not a lost marker (dte_compress.enc_body: "[hex] raw").
            # The Japanesee writes a digit as one byte 0x10..0x19 and the ledger keeps it as `[10]`..`[19]`,
            # so a bare token in that range is legal; a bare token elsewhere still deserves a look.
            for tok in BARE.findall(proposed):
                if not (0x10 <= int(tok[1:-1], 16) <= 0x1F):
                    bad.append(f'bare byte [{tok}] outside the 0x10..0x1F passthrough range')
            # the real prohibition, measured: `81 97 NN` with NN > 0x17 indexes past the 8-entry slot
            # table and reads the next table as a pointer ($826C/$8270 - outside work RAM)
            for idx in re.findall(r'@\[([0-9A-Fa-f]{2})\]', proposed):
                if int(idx, 16) > 0x17:
                    bad.append(f'marker @[{idx}] is past the 8-slot table (0x10..0x17)')
            if GLUED.search(proposed):
                bad.append('glued tag (a tag butted against a word)')
            # tokens: compare with the JAPANESE, since the current English may be the thing that lost them
            # The JP lookup only covers whole messages (dialogue_msg.tsv + recheck_ja.tsv). For a row with
            # no JP on file every comparison below would compare against '', which rejected 96 of 110
            # correct proposals on the first run. Compare only when there IS a Japanese to compare to.
            # `{1A}` is a LINE INDENT in the Japanese; the English re-wraps with `\n` by design, so
            # requiring the JP's `{1A}` count rejected 55 correct proposals on this run (measured: JP 13,
            # EN 0, and the EN was right). `{1B}` (string end) and `{1E}` (page) are structural - keep them.
            j = ja.get(off, '')
            j_tok = [t for t in TOK.findall(j) if t == '{1E}']
            if not j:
                pass          # structural-only validation: ASCII, markers, slot
            elif j_tok != [t for t in TOK.findall(proposed) if t == '{1E}']:
                got = [t for t in TOK.findall(proposed) if t == '{1E}']
                bad.append(f'page breaks vs JP {len(j_tok)} -> {len(got)}')
            # The JP agreement is decided by the ONE byte-class implementation: a bare `[NN]` is the
            # faithful form for a JP `·NN·` (digit byte) and `@[NN]` only for `＠·NN·`. This used to count
            # `·NN·` against `@[NN]` here, which rejected 23 valid proposals in session 29 and would now
            # reject every repair that spells a number the way the Japanese does.
            if j:
                import byte_class_audit as BCA
                bcls, cls_why, _fix, _lost = BCA.analyse(j, proposed)
                if bcls not in ('CLEAN', 'TRUNCATED_LEAD'):
                    bad.append(f'byte class vs JP: {bcls} ({cls_why})')
            # A repair ADDS content; it may never pay for the bytes by deleting a word that is already
            # translated. This is the rule that threw out a whole 191-row lane batch (measured: "turned
            # into a cat" -> "turned into cat"); it belongs in every gate that accepts a proposal.
            gone = AL.words_lost(cur, proposed)
            if gone:
                bad.append(f'words deleted vs the current English: {gone[:6]}')
            if j and len(JP_NAME.findall(j)) != len(NAME_EN.findall(proposed)):
                bad.append(f'names vs JP {len(JP_NAME.findall(j))} -> {len(NAME_EN.findall(proposed))}')
            try:
                used = len(enc(D.enc_body(proposed)))
            except Exception as e:
                used, bad = -1, bad + [f'encode failed: {type(e).__name__}']
            if used > slot:
                bad.append(f'over slot {used} > {slot}')
            if bad:
                rejects.append((off, '; '.join(bad)))
            else:
                apply_rows.append((off, cur, proposed))

        ap = src.with_name(src.stem + '_apply.tsv')
        rj = src.with_name(src.stem + '_reject.tsv')
        with ap.open('w', encoding='utf-8', newline='\n') as fh:
            fh.write('offset\torig_en\tnew_en\tnote\n')
            for off, cur, new in apply_rows:
                fh.write(f'{off}\t{cur}\t{new}\tproposal\n')
        with rj.open('w', encoding='utf-8', newline='\n') as fh:
            fh.write('offset\treason\n')
            for off, why in rejects:
                fh.write(f'{off}\t{why}\n')
        print(f'{src.name}: {len(verdicts)} verdicts -> {len(apply_rows)} apply, {len(rejects)} reject')
        for off, why in rejects[:6]:
            print(f'   REJECT {off}: {why[:150]}')
        print(f'   -> {ap.name}, {rj.name}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
