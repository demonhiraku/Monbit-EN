"""sim_decoder — run the SHIPPED DTE decoder and compare it with the model the fitter trusts.

WHY (2026-12-06, `build/notes/ops.md` §Prior-art rules 3): every text check here compares our Python
model against another of our Python models. `t2_fix` modelled the pump as reading `$F9/$F8` when the
routine reads `($79)`; it shipped a body that never fired and the whole suite stayed green. This check
takes the decoder BYTES OUT OF THE BUILT DISC, executes them on `build/cpu_sim.py`, and compares the
character stream it produces with `dte_compress.expand()` — the function the fitter and every gate use.
If the engine routine and the model ever disagree, one of them is wrong and this fails.

What is asserted, on the shipping image (never on a source table):

  1. the installer bank is located by `patches_gate`'s decoder anchor, and the two independent bank
     anchors agree on one base;
  2. the decoder at `$C710` is reachable in that bank and the 96-code table at `$DE00` is byte-identical
     to `build/dte_table_rec.bin` (a different table would silently change every decode);
  3. EXHAUSTIVE per-byte equivalence, for both phase states: A, carry and the pump stride `$352E`
     match the model for all 256 byte values (512 cases) — pairs emit `table[2k]`/`table[2k+1]` with
     stride 0 then 1, `$80-$9F` returns C=1 with A untouched, everything else passes through with
     stride 1;
  4. CORPUS equivalence: every record body in `build/tr/dte_out_rec.tsv`, fed to the shipped routine
     the way the pump feeds it (kanji lead consumes its trail byte), produces exactly
     `dte_compress.expand(body, table)`.

Usage
  python build/sim_decoder_check.py                 # build/t2_en_disc.bin
  python build/sim_decoder_check.py --disc path     # any built disc

Importable: `check_image(path=None) -> (ok, detail)` — the convention `selftest_build_tools` uses.
Exit 0 = agree. Exit 1 = the shipped routine and the model disagree (the detail names the byte).
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'build'))

import patches_gate as PG                      # noqa: E402  deframe + the bank anchors
import dte_compress as DC                      # noqa: E402  the model (one implementation)
from cpu_sim import CPU, SimError              # noqa: E402

DISC = ROOT / 'build' / 't2_en_disc.bin'
BODY_TSV = ROOT / 'build' / 'tr' / 'dte_out_rec.tsv'
TABLE_BIN = ROOT / 'build' / 'dte_table_rec.bin'

CODE_LO = 0xA0          # dte_compress.CODE_LO: 0xA0-$FF are the 96 two-byte codes
FLAG = 0xC670           # decoder phase byte (dte_patch.FLAG_B68, bank $68)
STRIDE = 0x352E         # the pump's per-cell advance, written by the decoder


def _load(disc=DISC):
    """-> (ud, base, code, table). Raises SystemExit with the reason when the bank is not found."""
    raw = pathlib.Path(disc).read_bytes()
    ud = PG.deframe(raw)
    hits = PG.find_all(ud, PG.ANCHOR_DEC)
    if not hits:
        raise SystemExit(f'{disc}: decoder anchor {PG.ANCHOR_DEC.hex()} not found in the maintainer data')
    base = hits[0] - PG.DEC
    hits_ns = PG.find_all(ud, PG.ANCHOR_NAMESTRIDE)
    if hits_ns and hits_ns[0] - PG.NAMESTRIDE != base:
        raise SystemExit(f'the two bank anchors disagree: {base:#x} vs {hits_ns[0] - PG.NAMESTRIDE:#x}')
    # The decoder is a fixed 57-byte routine (dte_patch.decoder()): four exits, the last is its RTS.
    # A fixed length is deliberate — a stray `rts / stz` pair inside the pair path truncates a
    # prefix-search, which is exactly how this check first read 42 of 57 bytes.
    code = bytes(ud[base + PG.DEC:base + PG.DEC + 57])
    if not code.startswith(PG.ANCHOR_DEC):
        raise SystemExit(f'the bytes at $C710 do not start with the decoder anchor: {code[:16].hex()}')
    if code[-1] != 0x60:
        raise SystemExit(f'the 57th byte at $C710 is ${code[-1]:02X}, not an RTS - the routine moved')
    table = bytes(ud[base + PG.DTE:base + PG.DTE + 192])
    return ud, base, code, table


def _model(v, flag, table):
    """What the engine MUST do for one byte, per the documented ABI (dte_patch.decoder docstring)."""
    if v < 0x80:
        return dict(a=v, c=0, stride=1, flag=0, kanji=False)
    if v < CODE_LO:
        return dict(a=v, c=1, stride=None, flag=0, kanji=True)     # pump set stride=2; leave it
    k = (v - CODE_LO) * 2
    if flag == 0:
        return dict(a=table[k], c=0, stride=0, flag=1, kanji=False)
    return dict(a=table[k + 1], c=0, stride=1, flag=0, kanji=False)


def _run_byte(cpu, code_at, v, flag, stride_init):
    m = cpu.m
    m[FLAG] = flag
    m[STRIDE] = stride_init
    cpu.a, cpu.x, cpu.y, cpu.c = v, 0, 1, 0
    cpu.pc, cpu.steps, cpu.depth = code_at, 0, 0
    cpu.sp = 0xFF
    cpu.run()
    return dict(a=cpu.a, c=cpu.c, stride=m[STRIDE], flag=m[FLAG])


def check_image(path=None, verbose=False):
    disc = pathlib.Path(path) if path else DISC
    problems = []
    try:
        ud, base, code, table = _load(disc)
    except SystemExit as e:
        return False, str(e)
    if not code:
        return False, 'the decoder bytes at $C710 are empty'
    if TABLE_BIN.exists() and table != TABLE_BIN.read_bytes():
        return False, (f'the table inside the image at $DE00 is not build/dte_table_rec.bin '
                       f'({table[:8].hex()} vs {TABLE_BIN.read_bytes()[:8].hex()})')

    m = bytearray(0x10000)
    m[0xC710:0xC710 + len(code)] = code
    m[0xDE00:0xDE00 + len(table)] = table
    cpu = CPU(m)

    # ---- 3. exhaustive per-byte equivalence -------------------------------------------------
    cases = 0
    for flag0 in (0, 1):
        for v in range(0x100):
            want = _model(v, flag0, table)
            got = _run_byte(cpu, 0xC710, v, flag0, 0xEE)
            cases += 1
            if got['a'] != want['a']:
                problems.append(f'byte ${v:02X} (phase {flag0}): shipped A=${got["a"]:02X}, '
                                f'model ${want["a"]:02X}')
            if got['c'] != want['c']:
                problems.append(f'byte ${v:02X} (phase {flag0}): shipped C={got["c"]}, model {want["c"]}')
            if want['stride'] is not None and got['stride'] != want['stride']:
                problems.append(f'byte ${v:02X} (phase {flag0}): shipped $352E={got["stride"]}, '
                                f'model {want["stride"]}')
            if got['flag'] != want['flag']:
                problems.append(f'byte ${v:02X} (phase {flag0}): shipped flag={got["flag"]}, '
                                f'model {want["flag"]}')
            if len(problems) > 12:
                return False, '; '.join(problems[:12]) + ' ... (stopped after 12)'

    # ---- 4. corpus equivalence --------------------------------------------------------------
    records = 0
    if BODY_TSV.exists():
        for ln in BODY_TSV.read_text(encoding='utf-8', errors='replace').splitlines()[1:]:
            parts = ln.split('\t')
            if len(parts) < 3 or not parts[2].strip('[]'):
                continue
            try:
                body = bytes.fromhex(parts[2].strip('[]'))
            except ValueError:
                continue
            want = DC.expand(body, table)
            got = bytearray()
            flag = 0
            i = 0
            while i < len(body):
                # The pump draws ONE cell per call and advances by $352E, which the decoder sets.
                # A pair's first half holds the pointer (stride 0), so the SAME byte is read again.
                r = _run_byte(cpu, 0xC710, body[i], flag, 2)
                got.append(r['a'])
                flag = r['flag']
                if r['c']:                       # kanji lead: one cell, pointer +2, trail is data
                    if i + 1 < len(body):
                        got.append(body[i + 1])
                    i += 2
                elif r['stride'] == 0:           # pair, first half: re-read this byte
                    continue
                else:
                    i += 1
            records += 1
            if bytes(got) != want:
                at = next((k for k in range(min(len(got), len(want))) if got[k] != want[k]),
                          min(len(got), len(want)))
                problems.append(f'{parts[0]}: shipped decoded {len(got)} B, model {len(want)} B, '
                                f'first difference at {at} (shipped {bytes(got[at:at + 8]).hex(" ")} '
                                f'vs model {want[at:at + 8].hex(" ")})')
                if len(problems) > 12:
                    return False, '; '.join(problems[:12]) + ' ... (stopped after 12)'

    if verbose:
        print(f'  bank base {base:#x}  decoder {len(code)} B at $C710  table 192 B at $DE00')
        print(f'  per-byte cases {cases}  records {records}')

    if problems:
        return False, f'{len(problems)} disagreement(s): ' + '; '.join(problems[:6])
    return True, (f'shipped decoder == dte_compress.expand: {cases} per-byte cases '
                  f'(2 phases x 256 bytes), {records} record bodies, 0 disagreements')


def poison(path=None):
    """PROOF THE CHECK CAN FAIL: change one byte of the SHIPPED ROUTINE and require a disagreement.

    A gate that cannot fail is not a gate. This mutates the extracted code in MEMORY only (the disc is
    never written) and re-runs the per-byte comparison; it must name the affected byte values.

    NOTE what is deliberately NOT poisonable: the TABLE. The model and the routine are given the same
    table, so corrupting both keeps them in agreement — correctly, because this check answers "does the
    engine routine do what the model says", not "is the table the right one". The table is pinned
    elsewhere (PASS pins byte-equality with `dte_table_rec.bin`; `patches_gate` anchors the 96-code
    block at $DE00).
    """
    ud, base, code, table = _load(pathlib.Path(path) if path else DISC)
    bad_code = bytearray(code)
    bad_code[10] = 0xA1                                    # `sbc #$a0` -> `sbc #$a1`: every code shifts
    m = bytearray(0x10000)
    m[0xC710:0xC710 + len(bad_code)] = bad_code
    m[0xDE00:0xDE00 + len(table)] = table
    cpu = CPU(m)
    seen = []
    for flag0 in (0, 1):
        for v in range(0x100):
            want = _model(v, flag0, table)
            try:
                got = _run_byte(cpu, 0xC710, v, flag0, 0xEE)
            except SimError:
                seen.append(f'${v:02X}')          # a mutated routine that crashes is a detected difference
                continue
            if (got['a'], got['c'], got['flag']) != (want['a'], want['c'], want['flag']):
                seen.append(f'${v:02X}')
    if not seen:
        return False, 'poison NOT detected - the per-byte comparison cannot see a corrupted routine'
    return True, f'poison detected on {len(seen)} byte value(s): {", ".join(seen[:6])}'


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--disc', default=str(DISC))
    ap.add_argument('--verbose', action='store_true')
    ap.add_argument('--poison', action='store_true', help='prove the check can fail')
    a = ap.parse_args()
    if a.poison:
        ok, detail = poison(a.disc)
        print(('PASS ' if ok else 'FAIL ') + detail)
        return 0 if ok else 1
    ok, detail = check_image(a.disc, verbose=True)
    print(('PASS ' if ok else 'FAIL ') + detail)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
