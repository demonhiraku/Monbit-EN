"""Core extraction library for Geargrafx `.ggs` savestate dumps (Monbit PC Engine CD, Rev 4).

Reads every memory region from the flat, uncompressed 503,479 B container, with sizes taken
from the file's own fields:
    mpr[8]            0x0D-0x14
    wram[0x8000]      0x15-0x8014   (CPU $0000-$7FFF)
    u32 cdrom_ram_size + 64 KB      (CPU $A000-$BFFF, MPR $80-$87)
    u32 card_ram_size + 192 KB      (bank $68-$7F)
    tail              card_ram_start/end, backup_ram[0x800], flags, io, mapper
    VRAM slice        0x48C67-0x58C67 (empirically anchored for this build)
    device sections   0x5882B-0x7B6B7 (huc6202/huc6260/huc6270/audio/input/cdrom/...)
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / 'build'))
import ggs_state                     # noqa: E402
import strict_scan as S              # noqa: E402
from rec_work import tolerant_decode  # noqa: E402

TABLE = json.loads((ROOT / 'build/table.json').read_text(encoding='utf-8'))
CODE = {}
for _grp in ('hiragana', 'katakana'):
    for _k, _v in TABLE[_grp].items():
        _c = int(_k, 16)
        if _v.get('char') and _c not in CODE:
            CODE[_c] = _v['char']
MARKUP = {0x0D: '\\n', 0x1A: '{1A}', 0x1B: '{1B}', 0x1E: '{1E}',
          0x1C: '？', 0x1D: 'ー', 0x20: 'ぁ', 0x00: '{00}'}
VARIABLES = set(range(0x10, 0x1A)) | {0x1F}


def cdram_abs(bank, off):
    """Absolute CPU address of CDROM RAM bank $80-$87, bank-relative offset."""
    return 0xA000 + (bank - 0x80) * 0x2000 + off


def parse_ggs(blob):
    """Parse a .ggs; return (info, blob) with every offset/size read from the file."""
    f = ggs_state.fields(blob)
    mem_end = f['memory_tail'] + (2 + 2 + 0x800 + 1 + 1 + 8 + 1)
    info = {
        'file_size': len(blob),
        'mpr': (0x0D, 8),
        'wram': f['wram'],                       # (file_off, 0x8000) -> CPU $0000-$7FFF
        'cdrom_ram': f['cdrom_ram'],             # (file_off, 65536) -> CPU $A000-$BFFF
        'card_ram': f['card_ram'],               # (file_off, 196608) -> bank $68-$7F
        'memory_tail': f['memory_tail'],
        'tail_size': 2 + 2 + 0x800 + 1 + 1 + 8 + 1,
        'mem_end': mem_end,
        'vram_anchor': 0x48C67,                  # empirical anchor, this build (ggs_state.py self-check)
        'vram_end': 0x48C67 + 0x10000,
        'device_size': len(blob) - (0x48C67 + 0x10000),
        'cdrom_hardware_enabled': f['cdrom_hardware_enabled'],
        'content_crc': f['content_crc'],
        'master_clock': f['master_clock_cycles'],
        'mpr_hex': ' '.join(f'{b:02X}' for b in f['mpr']),
    }
    return info, blob


def region(info, blob, name):
    """CPU-address bytes for 'wram' | 'cdrom_ram' | 'card_ram' (sizes from the file)."""
    off, size = info[name]
    return blob[off:off + size]


def side_by_side(data, base, width=16):
    """Hex + decoded text side by side. Returns list of 'addr  hex... | text...'.

    Text column: printable chars as-is, 0x00 as '.', markup as codes ({1A},{1B},{1E}),
    control as <XX>, non-decodable SJIS pair as <HHLL>, variables as ·NN·.
    """
    lines = []
    n = len(data)
    for i in range(0, n, width):
        chunk = data[i:i + width]
        hexpart = ' '.join(f'{b:02X}' for b in chunk).ljust(width * 3)
        txt = []
        j = 0
        while j < len(chunk):
            b = chunk[j]
            if b == 0x00:
                txt.append('.')
                j += 1
            elif b in MARKUP:
                txt.append(MARKUP[b])
                j += 1
            elif b in VARIABLES:
                txt.append('·%02X·' % b)
                j += 1
            elif 0x81 <= b <= 0x9F and j + 1 < len(chunk) and 0x40 <= chunk[j + 1] <= 0xFC \
                    and chunk[j + 1] != 0x7F:
                try:
                    chunk[j:j + 2].decode('shift_jis')
                    txt.append(chunk[j:j + 2].decode('shift_jis'))
                    j += 2
                    continue
                except Exception:
                    pass
            if b in CODE:
                txt.append(CODE[b])
            elif 0x20 <= b < 0x7F:
                txt.append(chr(b))
            elif 0x7F <= b <= 0xFC:
                txt.append(chr(b))
            else:
                txt.append('<%02X>' % b)
            j += 1
        lines.append('%05X  %s  |  %s' % (base + i, hexpart, ''.join(txt)))
    return lines


def text_runs(data, min_chars=3):
    """Maximal hybrid-encoded text runs in a buffer (stops at 0x00)."""
    out = []
    i, n = 0, len(data)
    while i < n:
        if data[i] == 0x00:
            i += 1
            continue
        j = i
        while j < n and data[j] != 0x00:
            step = 2 if (0x81 <= data[j] <= 0x9F and j + 1 < n
                         and 0x40 <= data[j + 1] <= 0xFC and data[j + 1] != 0x7F) else 1
            j += step
        if j - i >= min_chars:
            out.append((i, j))
        i = max(j, i + 1)
    return out


def classify_noise(txt, raw, kana):
    """(label, reasons) - word | noise | uncertain."""
    reasons = []
    if len(txt) <= 4:
        return 'uncertain', ['too short']
    if kana >= len(txt) - 2 and kana >= 10:
        reasons.append('pure kana, no kanji')
    if re.findall(r'(.{1,6})\1{2,}', txt):
        reasons.append('repetitive pattern ' + re.findall(r'(.{1,6})\1{2,}', txt)[0])
    if re.fullmatch(r'[づゾソ][藤そブっき]*', txt) or \
       re.fullmatch(r'[ゾヂユヌぢぅちキ]+', txt) or \
       re.fullmatch(r'[ソヤボめぱヨ？]+', txt):
        reasons.append('measured scanner-noise shape')
    if '{1E}' in txt and '{1B}' not in txt:
        reasons.append('page marker without end-of-message')
    if not reasons:
        return 'word', []
    return 'noise', reasons


def e0_operands(info, blob):
    """All (block_base, operand, wram_file_off) E0 hi-lo operands in WRAM."""
    w = region(info, blob, 'wram')
    ops = []
    i = 0
    n = len(w)
    while i < n - 2:
        if w[i] == 0xE0 and 0x00 <= w[i + 1] <= 0xFF and 0x00 <= w[i + 2] <= 0xFF:
            op = (w[i + 1] << 8) | w[i + 2]
            j = i
            while j > 0 and w[j - 1] not in (0x00, 0x1E, 0x1B, 0x1A, 0x0D):
                j -= 1
            base = j - 1 if w[j - 1] == 0x1E else j
            ops.append((base, op, i))
            i += 3
        else:
            i += 1
    return ops


def pointer_refs(info, blob, cdrom_runs):
    """2-byte BE values in WRAM pointing at CDRAM text runs (WRAM pointer tables)."""
    w = region(info, blob, 'wram')
    targets = set(cr['abs'] for cr in cdrom_runs)
    entries = []
    i = 0
    n = len(w)
    while i < n - 1:
        v = (w[i] << 8) | w[i + 1]
        if 0xA000 <= v <= 0xBFFF and v in targets:
            entries.append((i, v))
        i += 1
    ded = []
    for e in entries:
        if ded and ded[-1][0] == e[0] - 1:
            continue
        ded.append(e)
    return ded


def disc_map(cdram_abs_addr, disc):
    """Arithmetic-only: addresses -> disc offsets under the loaded-slab model (no byte check)."""
    if disc is None:
        return None, False, 'no pristine image'
    if cdram_abs_addr < 0xA953 or cdram_abs_addr >= 0xC000:
        return None, False, 'outside slab window'
    k = (cdram_abs_addr - 0xA953) // 0x2000
    disc_off = 0x12A1B3 + (cdram_abs_addr - 0xA953) + 304 * k
    if disc_off + 16 > len(disc):
        return None, False, 'past disc end'
    return disc_off, True, 'sector %d rule' % k


def state_runs(info, blob, pristine=None):
    """All text runs in WRAM + CDRAM with absolute addresses, banks, disc mapping."""
    w = region(info, blob, 'wram')
    c = region(info, blob, 'cdrom_ram')
    runs = []
    for key, data in (('wram', w), ('cdrom_ram', c)):
        for off, end in text_runs(data):
            nbytes = end - off
            raw = data[off:end]
            txt = tolerant_decode(raw)
            kana = sum(1 for ch in txt if ('\u3040' <= ch <= '\u30ff') or ('\u4e00' <= ch <= '\u9fff'))
            if key == 'wram':
                abs_addr = off + 0x15
                bank = None
            else:
                abs_addr = 0xA000 + (off - info['cdrom_ram'][0])
                bank = 0x80 + (abs_addr - 0xA000) // 0x2000
            dlabel, dreasons = classify_noise(txt, raw, kana)
            runs.append(dict(region=key, file_off=off, abs=abs_addr, bank=bank,
                             nbytes=nbytes, hexraw=''.join(f'{b:02X}' for b in raw),
                             dec=txt or '', kana=kana, label=dlabel, reasons=dreasons,
                             start=off))
    return runs
