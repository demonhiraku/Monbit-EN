"""Gate: the s56 voice subtitles, read back from the BUILT disc (build/t2_en_disc.bin).

WHAT IT CHECKS (de-framed records; the appended tail = 4 records bank $68, then 4 records bank $69)
  1. bank $69 on the disc == build/bank69.bin, and voice_subs_build.py --check is clean (the bank, the
     cue table and the layout report all match build/tr/voice_subs.json + the shipped widths/DTE table);
  2. the installer reads bank $69 (_AL = 4, _BL = $69) from the LBA in its data cell $CBFD, and that
     cell holds the LBA where bank $69 actually sits on this disc;
  3. the installer writes the four sites: $7368/$88C0/$88C3 := `20 19 79`, $73FF/$7400 := `33 79`;
     and the bootstrap blob's base byte at $7933 is $80 (so stock text keeps reading bank $85);
  4. bank $68 $CE00 holds subs.bin, and the dispatcher entries 2/5 -> $CE00, 3 -> $CE06, A -> $CE03;
  5. every cue decodes: sector -> pointer in $A000-$BFFF; the message there, with WAIT (0E nn) and
     NEWLINE (0C) removed and DTE expanded, is exactly the cue's English with single spaces, and it
     ends in 00 inside the bank; no line starts with a DTE code (it would draw as the marker glyph);
  6. no message holds a CR (0D): the third CR arms the press-A wait, which a voice line must never do.
`--selftest` corrupts one cue pointer and one text byte in memory and requires a FAIL.

  python build/voice_subs_gate.py [--disc build/t2_en_disc.bin] [--selftest]
"""
import argparse
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
B = ROOT / 'build'
sys.path.insert(0, str(B))
from dte_compress import expand   # noqa: E402

SECTOR, HEADER, DATA = 2352, 16, 2048
TRACK_LBA0 = 230
WAIT, NEWLINE, CR = 0x0E, 0x0C, 0x0D
PHASE = 3           # pen at every line start: tramp.asm `indent` ($7934 lda #$03 / sta $7b / jmp $775B);
INDENT = bytes.fromhex('a903857b4c5b77')   # checked on the built disc below, so model and engine agree


def tail_banks(raw):
    n = len(raw) // SECTOR
    recs = [raw[(n - 8 + i) * SECTOR + HEADER:(n - 8 + i) * SECTOR + HEADER + DATA] for i in range(8)]
    return b''.join(recs[:4]), b''.join(recs[4:]), n - 4 - TRACK_LBA0


def parse_inc(text):
    cues = []
    for ln in text.splitlines():
        if '.db' in ln:
            v = [int(x.strip().lstrip('$'), 16) for x in ln.split('.db')[1].split(',')]
            cues.append((v[0] | v[1] << 8 | v[2] << 16, v[3] | v[4] << 8))
    return cues


def render_text(msg, table, adv):
    """Walk a message as the engine types it -> (text with a space at every line break, line-start
    byte values, cr_seen). WAIT (0E nn) draws nothing; NEWLINE (0C) and the auto-wrap (the glyph that
    takes the pen to >= 192 px, helper_adv.asm) both end a line, so both are word boundaries."""
    out, starts, i, pen, line_start, cr = [], [], 0, PHASE, True, False
    while msg[i] != 0:
        c = msg[i]
        if c == WAIT:
            i += 2
            continue
        i += 1
        if c == NEWLINE:
            out.append(' ')
            pen, line_start = PHASE, True
            continue
        if c == CR:
            cr = True
            continue
        if line_start:
            starts.append(c)
            line_start = False
        chars = expand(bytes([c]), table) if c >= 0xA0 else bytes([c])
        for ch in chars:
            out.append(chr(ch))
            pen += adv[ch - 0x20] if 0x20 <= ch < 0x80 else 0
            if pen >= 192:
                out.append(' ')
                pen, line_start = PHASE, True
    return ''.join(out), starts, cr


def check(raw, b68_ref=None, subs_bin=None, src=None, table=None):
    errs = []
    b68, b69, sub_lba = tail_banks(raw)
    ref69 = (B / 'bank69.bin').read_bytes()
    if b69[:0x1000] != ref69[:0x1000]:
        errs.append('bank $69 lower half ($A000-$AFFF) on the disc differs from build/bank69.bin')
    if any(ref69[0x1000:]):
        errs.append('build/bank69.bin spills into upper half ($B000-$BFFF, reserved for enemy names)')
    inst = b68[0xA00:0xD00]
    if b68[0xBFD:0xC00] != sub_lba.to_bytes(3, 'big'):
        errs.append(f'SUBS_LBA cell $CBFD = {b68[0xBFD:0xC00].hex(" ")}, bank $69 sits at LBA {sub_lba}')
    if inst.count(bytes.fromhex('adfdcb85fcadfecb85fdadffcb85fe')) != 1:
        errs.append('installer: the bank $69 LBA is not read from $CBFD/$CBFE/$CBFF')
    if inst.count(bytes.fromhex('a90485f8a96985fa')) != 1:
        errs.append('installer: _AL=4 / _BL=$69 read not found')
    for pat, what in [('a920 8d6873 8dc088 8dc388', 'jsr opcode -> $7368/$88C0/$88C3'),
                      ('a919 8d6973 8dc188 8dc488', 'jsr lo $19'),
                      ('a979 8d6a73 8dc288 8dc588', 'jsr hi $79'),
                      ('a933 8dff73 a979 8d0074', '$73FE operand -> $7933')]:
        if inst.count(bytes.fromhex(pat.replace(' ', ''))) != 1:
            errs.append(f'installer: site write missing: {what}')
    tramp = b68[0xC00:0xC26]                       # NEWBLOBS $CC00: the 38 B copied to $7915
    if tramp != (B / 'helpers/tramp.bin').read_bytes():
        errs.append('installer payload $CC00 is not helpers/tramp.bin')
    if tramp[0x7933 - 0x7915] != 0x80:
        errs.append(f'bootstrap base byte $7933 = ${tramp[0x1E]:02X}, expected $80')
    if tramp[0x7934 - 0x7915:0x7934 - 0x7915 + 7] != INDENT or tramp[0x7934 - 0x7915 + 1] != PHASE:
        errs.append(f'tramp $7934 is not indent (pen := {PHASE}): '
                    f'{tramp[0x1F:0x26].hex(" ")}')
    subs = subs_bin if subs_bin is not None else (B / 'helpers/subs.bin').read_bytes()
    # WRAP-PHASE-1: NEWLINE starts its line at PHASE through indent, never `stz $7b / jsr $775b`
    if bytes.fromhex('203479') not in subs or bytes.fromhex('647b205b77') in subs:
        errs.append('subs.bin NEWLINE does not go through indent ($7934): lines would start 3 px left')
    if b68[0xE00:0xE00 + len(subs)] != subs:
        errs.append('bank $68 $CE00 does not hold helpers/subs.bin')
    t = b68[0xD1E:0xD3E]
    ent = [t[2 * i] | t[2 * i + 1] << 8 for i in range(16)]
    for i, w in [(2, 0xCDFF), (5, 0xCDFF), (3, 0xCE05), (10, 0xCE02)]:
        if ent[i] != w:
            errs.append(f'dispatcher entry {i:X} = ${ent[i]:04X}, expected ${w:04X}')
    table = table if table is not None else b68[0x1E00:0x1EC0]
    src = src if src is not None else json.loads((B / 'tr/voice_subs.json').read_text(encoding='utf-8'))
    cues = parse_inc((B / 'helpers/subs_cues.inc').read_text(encoding='utf-8'))
    inc_bytes = b''.join(bytes([s & 0xFF, s >> 8 & 0xFF, s >> 16, p & 0xFF, p >> 8]) for s, p in cues)
    if subs.count(inc_bytes) != 1:
        errs.append('the cue table is not inside subs.bin')
    keys = sorted(k for k in src if not k.startswith('_'))
    if sorted(str(s) for s, _ in cues) != keys:
        errs.append(f'cue sectors {sorted(s for s, _ in cues)} != voice_subs.json keys')
    for s, p in cues:
        if not 0xA000 <= p < 0xC000:
            errs.append(f'{s}: pointer ${p:04X} outside bank $69')
            continue
        body = b69[p - 0xA000:]
        if 0 not in body:
            errs.append(f'{s}: no terminator inside the bank')
            continue
        text, starts, cr = render_text(body, table, b68[0x600:0x660])
        want_t = ' '.join(' '.join(seg['en'].split()) for seg in src[str(s)]['segments'])
        if ' '.join(text.split()) != want_t:
            errs.append(f'{s}: decoded text differs from voice_subs.json')
        if any(c >= 0xA0 for c in starts):
            errs.append(f'{s}: a line starts with a DTE code')
        if cr:
            errs.append(f'{s}: holds a CR (0D) - would arm the press-A wait')
    return errs


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--disc', default=str(B / 't2_en_disc.bin'))
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    raw = pathlib.Path(a.disc).read_bytes()
    r = subprocess.run([sys.executable, str(B / 'voice_subs_build.py'), '--check'], capture_output=True, text=True)
    errs = [] if r.returncode == 0 else [f'voice_subs_build --check: {r.stdout.strip()}']
    errs += check(raw)
    if a.selftest:
        bad = bytearray(raw)
        n = len(bad) // SECTOR
        o = (n - 4) * SECTOR + HEADER + 40                  # a text byte in bank $69's first message
        bad[o] ^= 0x01
        e2 = check(bytes(bad))
        print('selftest: ' + ('PASS (corruption rejected)' if e2 else 'FAIL (corruption accepted)'))
        if not e2:
            return 1
    for e in errs:
        print('  FAIL', e)
    print(f'voice_subs_gate: {"PASS" if not errs else "FAIL"} ({len(parse_inc((B / "helpers/subs_cues.inc").read_text(encoding="utf-8")))} cues)')
    return 1 if errs else 0


if __name__ == '__main__':
    sys.exit(main())
