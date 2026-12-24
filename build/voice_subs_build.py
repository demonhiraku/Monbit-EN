"""Build the voice-subtitle data: bank $69 (one timed message per voiced line) + the cue table.

Input : build/tr/voice_subs.json  (sector -> segments [{t, e, en}], seconds from the clip start)
        build/bank68.bin          (VWF advance table at $C600, DTE table at $DE00 - the shipped ones)
        build/tr/voice_clips.tsv  (clip lengths)
Output: build/bank69.bin                  8192 B, loaded by install.asm into bank $69 ($A000 for the pump)
        build/helpers/subs_cues.inc       cue table for helpers/subs.asm: sector lo/mid/hi, pointer lo/hi
        build/helpers/subs_ncues.inc      .define N_CUES n
        build/tr/voice_subs_layout.txt    every line as it will wrap, with its start frame

Engine model (measured s56, `voice_subtitles_design_s56.md` §3b-3c):
  * the pump types one byte per tick; a tick = F_CHAR frames at subs SPEED 1 (calibrated, --f-char);
  * a DTE code still costs one tick per character (call 1 holds the pointer, call 2 advances);
  * `0E nn` (subs_pre) makes that tick's sleep nn frames: a wait costs nn + W_OVER frames;
  * wrapping: every line starts at pen PHASE = 3 (tramp.asm `indent`, the phase of message line 1,
    of every CR line and - since WRAP-PHASE-1 - of the auto-wrap and NEWLINE too); each glyph adds its
    advance, and the glyph that takes the pen to >= 192 px wraps the line (helper_adv.asm). No CR is ever used: the third CR in a message arms the
    press-A wait ($74F0 -> $7518). Lines scroll by themselves once the box's 3 rows are full.
  * so a word never breaks: when the next word would cross 192 px, a NEWLINE (0C) wraps first.

Timing: each segment starts typing at its start stamp; its words are spread over the segment by
character count (so the text appears while it is spoken); a segment that cannot keep up types at full
speed and is reported as late. Each message ends with its terminator before the clip ends.

  python build/voice_subs_build.py [--check]      (--check: build in memory, compare to the files)
"""
import argparse
import csv
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from dte_compress import encode_body_min, expand   # noqa: E402

FPS = 60
WRAP = 192
PHASE = 3           # pen at the start of every line (tramp.asm indent: lda #$03 / sta $7b)
WAIT = 0x0E
NEWLINE = 0x0C      # subs_pre: jsr $7934 (indent: pen := PHASE, then $775B), one tick
BANK_ORG = 0xA000
BANK_SIZE = 0x2000
LEAD = 6            # frames: start a word this much before its stamp (typing takes time to read)
# Measured s56 (build/scratch/s56_sub/hp_calib-*.json, hot-patched, cue 21223, from the $888B hit to
# the terminator at $7459): 120 chars 472 f, 30 chars 176 f -> 3.29 f/char + START 77 f (box wipe+map);
# 20 x WAIT 60 = 1405 f, 10 x WAIT 120 = 1385 f -> a WAIT nn costs W_SCALE*nn + 2 f.
START = 77
W_SCALE = 1.073


def load_tables():
    b68 = (HERE / 'bank68.bin').read_bytes()
    adv = b68[0x600:0x660]            # $C600: advance for 0x20..0x7F
    dte = b68[0x1E00:0x1EC0]          # $DE00: 96 codes x 2 bytes
    return adv, dte


def clip_seconds():
    with (HERE / 'tr/voice_clips.tsv').open(encoding='utf-8') as f:
        return {r['sector']: float(r['seconds']) for r in csv.DictReader(f, delimiter='\t')}


def width(s, adv):
    return sum(adv[ord(c) - 0x20] for c in s)


def layout(segments, adv):
    """-> list of (seg_index, kind, text) tokens: kind 'pad' (wrap spaces) or 'word' (' '+word or word),
    plus the rendered lines for the report. Pen model = helper_adv.asm."""
    toks, lines, cur, pen = [], [], '', PHASE

    def emit(si, kind, text):
        nonlocal pen, cur
        toks.append((si, kind, text))
        if kind == 'nl':
            lines.append(cur)
            cur, pen = '', PHASE
            return
        for c in text:
            cur += c
            pen += adv[ord(c) - 0x20]
            if pen >= WRAP:
                lines.append(cur)
                cur, pen = '', PHASE

    sp = adv[0]
    for si, seg in enumerate(segments):
        if cur:                                       # every segment starts on a fresh line
            emit(si, 'nl', '')
        for wi, w in enumerate(seg['en'].split()):
            if any(not (0x20 <= ord(c) < 0x7F) for c in w):
                raise SystemExit(f'non-ASCII in {w!r}')
            if PHASE + width(w[:-1], adv) >= WRAP:
                raise SystemExit(f'word too wide for a line: {w!r}')
            if not cur:
                emit(si, 'word', w)
            elif pen + sp + width(w[:-1], adv) < WRAP:
                emit(si, 'word', ' ' + w)
            else:
                emit(si, 'nl', '')
                emit(si, 'word', w)
    if cur:
        lines.append(cur)
    return toks, lines


def schedule(segments, toks, f_char, w_over, clip_s):
    """Interleave waits so each word starts at its time. -> (list of runs: str or ('wait', n)), report)"""
    seg_chars = {}
    for si, kind, text in toks:
        if kind == 'word':
            seg_chars[si] = seg_chars.get(si, 0) + len(text)
    out, T, done, late = [], float(START), {}, 0.0
    for si, kind, text in toks:
        seg = segments[si]
        if kind == 'word':
            frac = done.get(si, 0) / max(1, seg_chars[si])
            target = (seg['t'] + (seg['e'] - seg['t']) * frac) * FPS - LEAD
            done[si] = done.get(si, 0) + len(text)
        else:
            out.append(('nl',))                       # a newline goes out with the next word
            T += f_char
            continue
        gap = target - T
        while gap >= w_over + W_SCALE * 2:
            n = int(min(255, (gap - w_over) / W_SCALE))
            out.append(('wait', n))
            T += W_SCALE * n + w_over
            gap = target - T
        if target > START + 30:                       # the box's own setup delays only the first words
            late = max(late, -gap / FPS)
        out.append(text)
        T += len(text) * f_char
    end_s = T / FPS
    return out, {'end_s': round(end_s, 2), 'clip_s': clip_s, 'max_late_s': round(late, 2)}


def encode(runs, dte):
    """runs -> message bytes. Text runs are DTE-encoded on their own (a WAIT operand must never pair),
    and only the message's first byte is kept literal (encode_body_min's rule, run by run)."""
    body = bytearray()
    for r in runs:
        if isinstance(r, tuple) and r[0] == 'nl':
            body.append(NEWLINE)
        elif isinstance(r, tuple):
            body += bytes([WAIT, r[1] or 1])
        else:
            raw = r.encode('ascii')
            enc = encode_body_min(raw, dte)
            assert expand(enc, dte) == raw
            body += enc
    body.append(0x00)
    return bytes(body)


def build(f_char, w_over):
    adv, dte = load_tables()
    clips = clip_seconds()
    src = json.loads((HERE / 'tr/voice_subs.json').read_text(encoding='utf-8'))
    bank = bytearray(BANK_SIZE)
    cues, report, at = [], [], 0
    for key in sorted(k for k in src if not k.startswith('_')):
        segs = src[key]['segments']
        toks, lines = layout(segs, adv)
        runs, rep = schedule(segs, toks, f_char, w_over, clips[key])
        msg = encode(runs, dte)
        if rep['end_s'] > rep['clip_s'] - 0.2:
            raise SystemExit(f'{key}: typing ends at {rep["end_s"]} s, clip is {rep["clip_s"]} s - shorten the text')
        if at + len(msg) > BANK_SIZE:
            raise SystemExit(f'bank $69 full at cue {key}')
        bank[at:at + len(msg)] = msg
        ptr = BANK_ORG + at
        s = int(key)
        cues.append((s & 0xFF, (s >> 8) & 0xFF, s >> 16, ptr & 0xFF, ptr >> 8))
        report.append((key, ptr, len(msg), rep, lines))
        at += len(msg)
    return bytes(bank), cues, report, at


def emit_files(bank, cues, report, used, f_char, w_over):
    inc = ['; generated by build/voice_subs_build.py - do not edit']
    for c in cues:
        inc.append('    .db ' + ', '.join(f'${b:02X}' for b in c))
    files = {
        HERE / 'bank69.bin': bank,
        HERE / 'helpers/subs_cues.inc': ('\n'.join(inc) + '\n').encode(),
        HERE / 'helpers/subs_ncues.inc': f'.define N_CUES {len(cues)}\n'.encode(),
    }
    rep = [f'voice subtitles: {len(cues)} cues, {used} of {BANK_SIZE} B in bank $69 '
           f'(f_char {f_char}, wait overhead {w_over})', '']
    for key, ptr, n, r, lines in report:
        rep.append(f'{key}  ${ptr:04X}  {n:4d} B  types until {r["end_s"]:6.2f} s of {r["clip_s"]:6.2f} s'
                   f'  (max late {r["max_late_s"]} s)')
        rep += [f'    | {ln}' for ln in lines]
    files[HERE / 'tr/voice_subs_layout.txt'] = ('\n'.join(rep) + '\n').encode()
    return files


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--f-char', type=float, default=3.29, help='frames per typed character (calibrated)')
    ap.add_argument('--w-over', type=float, default=2.0, help='frames a WAIT costs on top of W_SCALE*nn')
    ap.add_argument('--check', action='store_true', help='compare to the files on disk, write nothing')
    a = ap.parse_args()
    bank, cues, report, used = build(a.f_char, a.w_over)
    files = emit_files(bank, cues, report, used, a.f_char, a.w_over)
    if a.check:
        stale = [str(p) for p, b in files.items() if not p.exists() or p.read_bytes() != b]
        print('voice_subs_build: ' + ('OK' if not stale else 'STALE ' + ', '.join(stale)))
        return 1 if stale else 0
    for p, b in files.items():
        p.write_bytes(b)
    print(files[HERE / 'tr/voice_subs_layout.txt'].decode().split('\n')[0])
    for key, ptr, n, r, _ in report:
        print(f'  {key} ${ptr:04X} {n:4d} B  end {r["end_s"]:6.2f}/{r["clip_s"]:6.2f} s  late {r["max_late_s"]} s')
    return 0


if __name__ == '__main__':
    sys.exit(main())
