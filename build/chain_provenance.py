"""Provenance of the layered Track-2 artifacts — the chain that ends in build/t2_en_disc.bin.

WHY THIS EXISTS (2026-12-04): the build is a chain of artifacts, not one pass from the pristine track:

    Games/…(Track 2).bin                  pristine, read-only
      -> build/t2_en_code.bin             discpatch.py            (menu/code patches)
      -> build/t2_vwf.bin                 vwf_patch.py --disc     (font + VWF engine)
      -> build/t2_en_dte_rec.bin          rec_assemble.sh         (reinsert.py: corpus text)
      -> build/t2_en_disc.bin             disc_only_install.py    (blob + IPL + edcre)
      -> (37 in-place patchers, then edcre again)

A build only re-derives the LAST TWO layers. The first two are committed artifacts that nothing
regenerates — so a missing or drifted layer is invisible until something ships wrong (that is exactly
why `t1_gate.py` exists: bank68.bin and bank68_install.bin had drifted apart).

Audit finding this tool records, 2026-12-04:
  * `build/t2_en_code.bin` was ABSENT from the tree — the layer was not reproducible at all;
  * re-deriving it from pristine (`discpatch.py`) yields a file, and feeding that to `vwf_patch.py`
    produces a `t2_vwf.bin` that differs from the on-disk one in **30 bytes** (0x99B0A-0x99B26,
    0x9A56F) — i.e. the shipping VWF layer is NOT reproducible from the pristine track plus the
    scripts in this tree. It is now backed up in build/_pre_s26/ and its hash is recorded here.
  * Therefore: `t2_vwf.bin` is a SOURCE artifact. Treat it like `Games/` — back it up, never
    regenerate it casually; a regeneration silently changes shipped code.

Usage
  python build/chain_provenance.py record    # pin the hashes that exist now (refuses on a gap)
  python build/chain_provenance.py check     # every layer present and matching its hash (selftest)
  python build/chain_provenance.py check --allow-missing-optional
"""
import argparse
import hashlib
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
MANIFEST = ROOT / 'build' / 'CHAIN.json'

# layer -> (path, producer, input layer, required?)
LAYERS = [
    ('pristine', 'Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin',
     'none (read-only original)', None, True),
    ('code', 'build/t2_en_code.bin', 'discpatch.py --in <pristine>', 'pristine', False),
    ('vwf', 'build/t2_vwf.bin', 'vwf_patch.py --disc --stage vwf (reads build/t2_en_code.bin)',
     'code', True),
    ('text', 'build/t2_en_dte_rec.bin', 'rec_assemble.sh (reinsert.py --src build/t2_vwf.bin)',
     'vwf', True),
    ('disc', 'build/t2_en_disc.bin', 'disc_only_install.py + 37 in-place patchers',
     'text', True),
]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def describe():
    out = []
    for name, rel, producer, parent, req in LAYERS:
        p = ROOT / rel
        out.append({
            'layer': name, 'path': rel, 'producer': producer, 'input': parent,
            'required': req, 'exists': p.exists(),
            'sha256': sha(p) if p.exists() else None,
            'bytes': p.stat().st_size if p.exists() else None,
        })
    return out


def cmd_record():
    rows = describe()
    gaps = [r['layer'] for r in rows if r['required'] and not r['exists']]
    if gaps:
        print(f'REFUSE: required layer(s) missing: {", ".join(gaps)}')
        return 1
    note = {
        'recorded': time.strftime('%Y-%m-%d'),
        'note': ('Layer "vwf" is a SOURCE artifact: re-deriving it from pristine + this tree gives a '
                 'file that differs in 30 bytes, so it is pinned here and backed up in build/_pre_s26/. '
                 'Layer "code" is optional: it is only needed to re-derive vwf, and the on-disk vwf was '
                 'NOT produced by the current discpatch.py output.'),
        'layers': rows,
    }
    MANIFEST.write_text(json.dumps(note, indent=1) + '\n', encoding='utf-8', newline='\n')
    for r in rows:
        flag = 'ok  ' if r['exists'] else ('MISS' if r['required'] else 'opt ')
        print(f'  {flag} {r["layer"]:9s} {r["path"]:60s} {(r["sha256"] or "-")[:16]}')
    print(f'-> build/CHAIN.json')
    return 0


def cmd_check(strict_optional=False):
    if not MANIFEST.exists():
        return record_missing()
    man = json.loads(MANIFEST.read_text(encoding='utf-8'))
    bad = []
    for want in man['layers']:
        p = ROOT / want['path']
        req = want['required'] or strict_optional
        if not p.exists():
            if req:
                bad.append(f'{want["layer"]}: missing ({want["path"]}) — producer: {want["producer"]}')
            continue
        got = sha(p)
        if want['sha256'] and got != want['sha256']:
            bad.append(f'{want["layer"]}: {want["path"]} drifted {got[:16]} != pinned '
                       f'{want["sha256"][:16]} — a regenerated lower layer changes shipped code')
    if bad:
        for b in bad:
            print('  FAIL ' + b)
        return 1
    n = sum(1 for w in man['layers'] if (ROOT / w['path']).exists())
    print(f'  PASS {n}/{len(man["layers"])} chain layer(s) present and hash-pinned '
          f'(disc {next((w["sha256"][:16] for w in man["layers"] if w["layer"] == "disc"), "-")})')
    return 0


def record_missing():
    print('  FAIL no build/CHAIN.json — run `python build/chain_provenance.py record`')
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['record', 'check'])
    ap.add_argument('--require-all', action='store_true',
                    help='also fail when an optional layer (build/t2_en_code.bin) is absent')
    a = ap.parse_args()
    if a.cmd == 'record':
        return cmd_record()
    return cmd_check(strict_optional=a.require_all)


if __name__ == '__main__':
    sys.exit(main())
