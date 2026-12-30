#!/usr/bin/env python3
"""voice_pristine_gate.py - every voice clip ships byte-identical to the JP track, and no text claim sits in one.

WHY (s56, 2026-12-12) - the "audio crackle, high dB" after the elder cutscene (open since s42 as AUDIO-1).
    Corpus row 0X17D3914 (15 B, draft_manual_rec.tsv, "Bound by [18] and [10]...") was not text: the 0x1E
    scan found `1E .. 1B 00` inside ADPCM sample data of voice clip sector 10618 (LBA 14214, group 2, 11.78 s)
    and the pipeline "translated" it. Measured: the EN and JP ADPCM RAM at the same scene differ in exactly
    those 15 bytes ($9B65-$9B73), and of all 380 clips in tr/voice_clips.tsv that is the only sector that
    differs from JP. Timing, PSG, the MPR6 window and the stream protocol were all measured equal first.
    `audio_span` (entropy >= 7.0) could not see it: n bytes hold at most log2(n) bits/byte, so a 15-B span
    tops out at 3.9 (measured 3.77) - and 16,989 of 17,200 claims are under 128 B, below 7.0 by
    construction. This gate uses the clip table instead of a shape guess.

WHAT IT CHECKS
    disc    every user-data byte of every sector of every clip in tr/voice_clips.tsv (sector .. sector+length)
            is identical in build/t2_en_disc.bin and the pristine JP Track 2
    disc    every span in build/tr/nontext_records.tsv (code, tables, graphics the text scan mistook for
            text) is identical to JP too (2026-12-18: 21 of them had been written over)
    corpus  no row of build/tr/corpus.tsv (raw offset .. +src_bytes) touches a clip sector, and no offset in
            build/tr/nontext_records.tsv is a corpus claim

Usage:  python build/voice_pristine_gate.py [--selftest]
Exit 0 = pass, 1 = finding.
"""
import pathlib
import sys

B = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(B / 'tr'))
import page_font as PF   # noqa: E402  (PF.JP_TRACK = the pristine Track 2)

S, H, D = 2352, 16, 2048
DISC = B / 't2_en_disc.bin'
CLIPS = B / 'tr' / 'voice_clips.tsv'
CORPUS = B / 'tr' / 'corpus.tsv'
NONTEXT = B / 'tr' / 'nontext_records.tsv'


def clips():
    out = []
    for ln in CLIPS.read_text(encoding='utf-8').splitlines()[1:]:
        f = ln.split('\t')
        out.append((int(f[2]), int(f[4]), f[3]))           # sector (file index), length, LBA
    return out


def corpus_rows(text):
    rows = []
    for ln in text.splitlines()[1:]:
        f = ln.split('\t')
        if len(f) >= 2:
            try:
                rows.append((int(f[0], 16), int(f[1])))
            except ValueError:
                pass
    return rows


def check(en, jp, corpus_text, nontext_offs):
    errs = []
    cl = clips()
    secs = {}
    for sec, n, lba in cl:
        for s in range(sec, sec + n):
            secs[s] = (sec, lba)
            a = s * S + H
            if en[a:a + D] != jp[a:a + D]:
                d = [k for k in range(D) if en[a + k] != jp[a + k]]
                errs.append(f'disc: clip {sec} (LBA {lba}) sector {s}: {len(d)} byte(s) differ from JP '
                            f'at raw 0x{a + d[0]:X}')
    rows = corpus_rows(corpus_text)
    for off, n in rows:
        for s in range(off // S, (off + n) // S + 1):
            if s in secs:
                errs.append(f'corpus: row 0x{off:X} ({n} B) sits in voice clip {secs[s][0]} (LBA {secs[s][1]})')
                break
    offs = {o for o, _ in rows}
    for o, n in nontext_offs:
        # n counts user-data bytes: a span that reaches a sector wall continues in the next sector
        u = [(o // S * D + (o % S - H) + k) for k in range(n)]
        bad = [k for k, x in enumerate(u) if en[x // D * S + H + x % D] != jp[x // D * S + H + x % D]]
        if bad:
            errs.append(f'disc: non-text span 0x{o:X}: {len(bad)} of {n} byte(s) differ from JP')
        if o in offs:
            errs.append(f'corpus: 0x{o:X} is listed in nontext_records.tsv but is a corpus claim')
    return errs, len(cl), sum(n for _, n, _ in cl)


def nontext():
    out = []
    for ln in NONTEXT.read_text(encoding='utf-8').splitlines():
        if ln.strip() and not ln.startswith('#'):
            f = ln.split('\t')
            out.append((int(f[0], 16), int(f[1])))
    return out


def main():
    en, jp = DISC.read_bytes(), PF.JP_TRACK.read_bytes()
    corpus = CORPUS.read_text(encoding='utf-8')
    nt = nontext()
    errs, nclips, nsec = check(en, jp, corpus, nt)
    if '--selftest' in sys.argv[1:]:
        sec, n, _ = clips()[0]
        bad = bytearray(en)
        bad[sec * S + H + 100] ^= 0xFF
        poisoned = corpus + f'0X{sec * S + H + 200:X}\t10\tpoison\n'
        if nt:
            poisoned += f'0X{nt[0][0]:X}\t15\tpoison\n'
            bad[nt[-1][0]] ^= 0xFF
        e2, _, _ = check(bytes(bad), jp, poisoned, nt)
        want = 4 if nt else 2
        if len(e2) < want + len(errs):
            errs.append(f'selftest: poisoned disc/corpus raised {len(e2) - len(errs)} of {want} errors')
    for e in errs[:40]:
        print('FAIL', e)
    if errs:
        return 1
    print(f'PASS voice_pristine: {nclips} clips / {nsec} sectors identical to JP; no corpus row in a clip; '
          f'{len(nt)} non-text span(s) identical to JP and unclaimed')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
