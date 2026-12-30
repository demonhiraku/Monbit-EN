"""Phase 1 of the rewrite program: canonical text + instance registry.

Read-only against existing artifacts; writes ONLY under build/tr/rewrite/:
  coverage.tsv            every source Japanese span -> unit / tile-label / excluded
  tile_labels_canon.tsv   frozen tile-art / title / status / place label canon
  units.tsv               content-deduplicated Japanese text units
  instances.tsv           every occurrence with scene/order/neighbors/confidence
  unresolved.tsv          explicit metadata gaps (speaker, script_pc, liveness, ASR)
  context/<scene>/dossier.md  human-readable scene dossiers for translators
  context/index.tsv       scene index
  instance_map_report.md  method, counts, reconciliation notes, caveats

Run:
  python build/rewrite_registry.py
  python build/instance_map_gate.py
"""
import csv
import hashlib
import json
import math
import pathlib
import re
import shutil
import sys
from collections import Counter, defaultdict

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'build' / 'tr' / 'rewrite'
CTX = OUT / 'context'
sys.path.insert(0, str(ROOT / 'build'))
sys.path.insert(0, str(ROOT / 'build' / 'tr'))

PRISTINE = ROOT / 'Games' / 'Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
EN_DISC = ROOT / 'build' / 't2_en_disc.bin'

SECTOR, HEADER, DATA = 2352, 16, 2048
SCENE_BANK_RAW = 32 * SECTOR          # 0x12600: 32 raw sectors = one scene block
SCENE_BANK_UD = 32 * DATA             # 0x10000 user bytes in the same block


def ud_to_raw(ud):
    return (ud // DATA) * SECTOR + HEADER + (ud % DATA)


def sha1_short(text, n=12):
    return hashlib.sha1(text.encode('utf-8')).hexdigest()[:n]


def load_tsv(path, skip_comments=False):
    lines = pathlib.Path(path).read_text(encoding='utf-8').replace('\r', '').splitlines()
    if skip_comments:
        lines = [l for l in lines if l.strip() and not l.startswith('#')]
    rows = list(csv.DictReader(lines, delimiter='\t'))
    return rows


def parse_int(v):
    if v is None:
        return None
    v = str(v).strip()
    if not v:
        return None
    return int(v, 16) if v.lower().startswith('0x') or v.lower().startswith('0X') else int(v)


def esc_md(s):
    return str(s).replace('|', '\\|').replace('\n', '<br>').replace('\r', '')


def norm_jp(text):
    """Content hash normalization only; displayed JP keeps its original form."""
    t = (text or '').replace('\r', '')
    t = re.sub(r'^(\{1E\})+', '', t)
    t = t.strip().strip('\u3000')
    return t


def main():
    pri = PRISTINE.read_bytes()
    built = EN_DISC.read_bytes()
    OUT.mkdir(parents=True, exist_ok=True)
    if CTX.exists():
        shutil.rmtree(CTX)
    CTX.mkdir(parents=True)

    # ---------- units / instances / coverage containers ----------
    units = {}
    instances = []
    coverage = []
    unresolved = []
    canon_rows = []
    coverage_seq = 0
    inst_seq = 0

    CLASS_PRIORITY = {
        'tile-label': 0, 'item-name': 1, 'spell-name': 2, 'enemy-name': 3,
        'voice-subtitle': 4, 'menu-label-art': 5, 'menu-label-ascii': 6,
        'dialogue': 7, 'dialogue-strict': 8, 'markerless-script': 9,
        'markerless-plain': 10, 'ui-string': 11, 'ui-fragment': 12,
        'record': 13, 'fullscan-candidate': 14,
    }

    def add_unit(jp_text, cls, offset=None, length=0, jp_hex='', status='',
                 notes='', max_slot=0, cells=0, lines=0, unit_id=None,
                 en_hint='', parent=None, max_cells=None):
        if max_cells:
            cells = max(cells, max_cells)
        body = jp_text or ''
        key = norm_jp(body)
        uid = unit_id or ('u_' + sha1_short(key))
        u = units.get(uid)
        if u is None:
            u = {
                'unit_id': uid, 'class': cls, 'classes': set([cls]),
                'jp_text': body, 'jp_norm': key, 'jp_hex': jp_hex,
                'length': length, 'source_offsets': [],
                'parent_unit': parent or '', 'variant_reason': '',
                'status': status, 'notes': notes, 'max_slot': max_slot,
                'max_cells': cells, 'lines_max': lines, 'en_hint': en_hint,
            }
            units[uid] = u
        else:
            u['classes'].add(cls)
            if CLASS_PRIORITY.get(cls, 99) < CLASS_PRIORITY.get(u['class'], 99):
                u['class'] = cls
                if body and not u['jp_text']:
                    u['jp_text'] = body
                    u['jp_norm'] = key
            if jp_hex and not u['jp_hex']:
                u['jp_hex'] = jp_hex
            if notes and notes not in u['notes']:
                u['notes'] = (u['notes'] + '; ' + notes).strip('; ')
            if en_hint and not u['en_hint']:
                u['en_hint'] = en_hint
            u['max_slot'] = max(u['max_slot'], max_slot)
            u['max_cells'] = max(u['max_cells'], cells)
            u['lines_max'] = max(u['lines_max'], lines)
            if parent and not u['parent_unit']:
                u['parent_unit'] = parent
        if offset is not None and offset not in u['source_offsets']:
            u['source_offsets'].append(offset)
        return uid

    def add_instance(uid, cls, role, scene_id, offset=None, length=0,
                     order_hint=None, vm_opcode='', pointer_chain='',
                     location='', confidence='static', evidence='',
                     status='', notes='', speaker='unknown', listener='',
                     branch_trigger='', script_pc=''):
        nonlocal inst_seq
        inst_seq += 1
        if offset is not None:
            iid = f'i_{inst_seq:05d}_{offset:x}'
        else:
            iid = f'i_{inst_seq:05d}_{sha1_short(scene_id + str(order_hint) + uid, 6)}'
        row = {
            'instance_id': iid, 'unit_id': uid, 'class': cls, 'role': role,
            'scene_id': scene_id, 'order_hint': order_hint,
            'offset': offset, 'length': length, 'bank': '', 'bank_offset': '',
            'vm_opcode': vm_opcode, 'pointer_chain': pointer_chain,
            'location': location, 'branch_trigger': branch_trigger,
            'script_pc': script_pc, 'speaker': speaker, 'listener': listener,
            'prev_instance': '', 'prev_unit': '', 'next_instance': '', 'next_unit': '',
            'confidence': confidence, 'evidence': evidence, 'status': status,
            'notes': notes,
        }
        if isinstance(offset, int) and offset >= 0:
            row['bank'] = offset // SCENE_BANK_RAW
            row['bank_offset'] = offset % SCENE_BANK_RAW
        instances.append(row)
        return row

    def add_cov(source, source_row, disposition, uid='', iid='', offset=None,
                length=None, cls='', reason='', evidence=''):
        nonlocal coverage_seq
        coverage_seq += 1
        coverage.append({
            'coverage_id': f'c_{coverage_seq:06d}', 'source': source,
            'source_row': str(source_row), 'disposition': disposition,
            'unit_id': uid, 'instance_id': iid, 'offset_hex': '' if offset is None else hex(offset),
            'length': '' if length is None else length, 'class': cls,
            'reason': reason, 'evidence': evidence,
        })

    def add_unresolved(kind, field, scope, detail, unit_id='', instance_id='',
                       offset=None, evidence='', status='open'):
        unresolved.append({
            'id': f'unres_{len(unresolved)+1:04d}', 'kind': kind, 'field': field,
            'scope': scope, 'unit_id': unit_id, 'instance_id': instance_id,
            'offset_hex': '' if offset is None else hex(offset),
            'detail': detail, 'evidence': evidence, 'status': status,
        })

    # ---------- load ledgers ----------
    dmr = load_tsv(ROOT / 'build' / 'dialogue_msg_rec.tsv')
    strict = load_tsv(ROOT / 'build' / 'messages_strict.tsv')
    ml = load_tsv(ROOT / 'build' / 'tr' / 'markerless_enum.tsv')
    ui = load_tsv(ROOT / 'build' / 'tr' / 'ui_strings.tsv')
    corpus = load_tsv(ROOT / 'build' / 'tr' / 'corpus.tsv')
    fullscan = load_tsv(ROOT / 'build' / 'tr' / 'jp_pristine_fullscan_distinct.tsv')

    # corpus offsets (normalize uppercase 0X)
    corpus_by_off = {}
    for i, r in enumerate(corpus):
        o = int(r['offset'], 16)
        corpus_by_off[o] = r

    dmr_by_off = {}
    for r in dmr:
        dmr_by_off[int(r['offset'], 16)] = r
    ml_by_off = {int(r['offset'], 16): r for r in ml}
    ui_by_off = {int(r['offset'], 16): r for r in ui}

    # ---------- 1. dialogue records (dmr) ----------
    dmr_unit_by_off = {}
    dmr_inst_by_off = {}
    for i, r in enumerate(dmr, 2):
        o = int(r['offset'], 16)
        n = int(r['src_bytes'])
        ja = r['ja']
        if o == 0x17D3914:
            add_cov('dialogue_msg_rec.tsv', i, 'excluded', offset=o, length=n,
                    cls='audio-false-positive',
                    reason='ADPCM voice-sample region (AUDIO-1 root cause); not text',
                    evidence='build/tr/jp_fullscan_audit.md')
            continue
        lines_val = str(r.get('lines') or '')
        if lines_val.isdigit():
            nlines = int(lines_val)
            malformed_en = ''
        else:
            nlines = 0
            malformed_en = lines_val
        uid = add_unit(ja, 'dialogue', offset=o, length=n, status='EN' if o in corpus_by_off else 'JP',
                       max_slot=n, lines=nlines,
                       en_hint=corpus_by_off.get(o, {}).get('en', malformed_en),
                       notes='0x1E message record; decoded body from build/dialogue_msg_rec.tsv')
        inst = add_instance(uid, 'dialogue', 'record', f'bank_{o // SCENE_BANK_RAW:03d}',
                            offset=o, length=n, vm_opcode='0x1E',
                            pointer_chain='direct-offset-static',
                            location='0x1E inline message record',
                            evidence='build/dialogue_msg_rec.tsv',
                            status='EN' if o in corpus_by_off else 'JP',
                            notes=f'lines={r.get("lines", "")}' if str(r.get('lines','')).isdigit() else 'dmr lines column held EN text (malformed old ledger row)')
        dmr_unit_by_off[o] = uid
        dmr_inst_by_off[o] = inst['instance_id']
        add_cov('dialogue_msg_rec.tsv', i, 'unit', uid=uid, iid=inst['instance_id'],
                offset=o, length=n, cls='dialogue', evidence='build/dialogue_msg_rec.tsv')

    # ---------- not-text spans (raw offsets) from the files that record why ----------
    not_text = []
    nontext_at = {}          # exact offsets: an unmarked/UI row that IS a listed span (section 3 and 4)
    for ln in (ROOT / 'build' / 'tr' / 'voice_clips.tsv').read_text(encoding='utf-8').splitlines()[1:]:
        f = ln.split('\t')
        sec, cnt = int(f[2]), int(f[4])
        not_text.append((sec * SECTOR, (sec + cnt) * SECTOR, f'ADPCM voice clip LBA {f[3]} (tr/voice_clips.tsv)'))
    for ln in (ROOT / 'build' / 'tr' / 'nontext_records.tsv').read_text(encoding='utf-8').splitlines():
        f = ln.split('\t')
        if ln.startswith('#') or len(f) < 2:
            continue
        a = int(f[0], 16)
        nontext_at[a] = 'tr/nontext_records.tsv: ' + (f[2][:60] if len(f) > 2 else '')
        not_text.append((a, a + max(1, int(f[1])), 'tr/nontext_records.tsv: ' + (f[2][:60] if len(f) > 2 else '')))
    for r in load_tsv(ROOT / 'build' / 'tr' / 'untranslated_skip.tsv'):
        a = int(r['offset'], 16)
        not_text.append((a, a + 1, 'tr/untranslated_skip.tsv: ' + r.get('reason', '')[:60]))

    def excluded_reason(o, n):
        for a, b, why in not_text:
            if a < o + max(1, n) and b > o:
                return why
        return ''

    # ---------- 2. strict pages: child sites + 5 records missing from dmr ----------
    dmr_spans = sorted((int(r['offset'], 16), int(r['offset'], 16) + int(r['src_bytes'])) for r in dmr)
    strict_extra_units = []
    for i, r in enumerate(strict, 2):
        o = int(r['offset'], 16)
        n = int(r['src_bytes'])
        if o in dmr_unit_by_off:
            add_cov('messages_strict.tsv', i, 'unit', uid=dmr_unit_by_off[o],
                    iid=dmr_inst_by_off[o], offset=o, length=n, cls='dialogue',
                    reason='child page of dialogue_msg_rec record',
                    evidence='build/messages_strict.tsv')
            continue
        # inside a dmr record span?
        parent = None
        for a, b in dmr_spans:
            if a < o < b:   # o == b is the NEXT record, not a page (audit s69: was `<=`)
                parent = a
                break
        if parent is not None:
            uid = dmr_unit_by_off[parent]
            inst = add_instance(uid, 'dialogue', 'page',
                                f'bank_{o // SCENE_BANK_RAW:03d}', offset=o, length=n,
                                vm_opcode='0x1E/page', pointer_chain='child-page-of-dmr-record',
                                location='0x1E page inside dialogue record',
                                evidence='build/messages_strict.tsv',
                                status='EN' if o in corpus_by_off else 'JP',
                                notes=f'parent record at {hex(parent)}')
            add_cov('messages_strict.tsv', i, 'unit', uid=uid, iid=inst['instance_id'],
                    offset=o, length=n, cls='dialogue',
                    reason='child page within parent record', evidence='build/messages_strict.tsv')
            continue
        # genuinely outside any dmr record: candidate record.
        # Audit s69-2: these rows held the ADPCM voice sample (0x17D3914), two untranslated_skip
        # artefacts (each listed twice), and garbled `ja` (`ほかに何かヌヌ将` where pristine reads
        # `売ってくれるかね？`).  Excluded spans are dispositioned `excluded`; the rest are decoded
        # from PRISTINE (to the 00 terminator) and matched exactly against existing units.
        why_x = excluded_reason(o, n)
        if why_x:
            add_cov('messages_strict.tsv', i, 'excluded', offset=o, length=n, cls='not-text',
                    reason=why_x, evidence='build/messages_strict.tsv')
            continue
        import linear_view as LV
        import rec_work as RW
        start = o + 1 if pri[o] == 0x1E else o
        body = LV.linear(pri, start, 900)
        body = body[:body.find(b'\x00')] if b'\x00' in body else body
        jp_pri = RW.tolerant_decode(body) or ''
        key = norm_jp(jp_pri)
        same = next((uid for uid, u in units.items() if key and u['jp_norm'] == key), None)
        if same:
            inst = add_instance(same, units[same]['class'], 'record', f'bank_{o // SCENE_BANK_RAW:03d}',
                                offset=o, length=len(body) + (start - o), vm_opcode=r.get('kind', ''),
                                pointer_chain='strict-scan-only', location='0x1E record (strict-only)',
                                evidence='build/messages_strict.tsv',
                                status='EN' if o in corpus_by_off else 'JP',
                                notes='strict-only row; pristine text equals an existing unit')
            add_cov('messages_strict.tsv', i, 'unit', uid=same, iid=inst['instance_id'],
                    offset=o, length=n, cls=units[same]['class'],
                    reason='strict-only row; pristine decode matches existing unit',
                    evidence='build/messages_strict.tsv')
            strict_extra_units.append((o, same, inst['instance_id']))
            continue
        n = len(body) + (start - o)
        uid = add_unit(jp_pri, 'dialogue-strict', offset=o, length=n,
                       status='EN' if o in corpus_by_off else 'JP', max_slot=n,
                       en_hint=corpus_by_off.get(o, {}).get('en', ''),
                       notes='messages_strict record absent from dialogue_msg_rec.tsv; text decoded from pristine')
        inst = add_instance(uid, 'dialogue-strict', 'record', f'bank_{o // SCENE_BANK_RAW:03d}',
                            offset=o, length=n, vm_opcode=r.get('kind', ''),
                            pointer_chain='strict-scan-only', location='0x1E record (strict-only)',
                            evidence='build/messages_strict.tsv',
                            status='EN' if o in corpus_by_off else 'JP')
        add_cov('messages_strict.tsv', i, 'unit', uid=uid, iid=inst['instance_id'],
                offset=o, length=n, cls='dialogue-strict',
                reason='record missing from dialogue_msg_rec.tsv', evidence='build/messages_strict.tsv')
        strict_extra_units.append((o, uid, inst['instance_id']))

    # ---------- 3. markerless ledger (excluded data/quarantine vs real units) ----------
    ml_head_corrections = 0   # now: script rows whose corpus row sits at offset+head (no text change)
    ml_alias_selfmark = 0
    corpus_handled = set()
    for i, r in enumerate(ml, 2):
        o = int(r['offset'], 16)
        slot = int(r['slot_bytes'] or r['string_bytes'] or 0)
        body_len = int(r.get('body_bytes') or slot or 0)
        kind = r['kind']
        status = r['status']
        why = r['why']
        ja = r['ja']
        if kind == 'quarantine' or status == 'quarantine' or why.startswith('data ('):
            add_cov('markerless_enum.tsv', i, 'excluded', offset=o, length=slot,
                    cls='markerless-' + kind, reason=why or 'quarantine',
                    evidence='build/tr/markerless_enum.tsv')
            continue
        if o in nontext_at:
            add_cov('markerless_enum.tsv', i, 'excluded', offset=o, length=slot, cls='not-text',
                    reason=nontext_at[o], evidence='build/tr/nontext_records.tsv')
            continue
        # self-marking row offset is one byte past the 0x1E marker in the record
        if why.startswith('self-marking') and (o - 1) in dmr_unit_by_off:
            uid = dmr_unit_by_off[o - 1]
            add_cov('markerless_enum.tsv', i, 'unit', uid=uid,
                    iid=dmr_inst_by_off[o - 1], offset=o, length=slot, cls='dialogue',
                    reason='alias of 0x1E record at offset-1 (self-marking)', evidence='build/tr/markerless_enum.tsv')
            ml_alias_selfmark += 1
            continue
        # Text start = ledger offset + measured head; the ledger `ja` is already decoded from there
        # (checked 2026-12-16: all 78 script rows with a corpus row have it exactly at offset+head;
        # plain rows have head 0).  s69 searched the whole block for ANY corpus row and took the first,
        # which for 98 self-marking head-0 rows was the NEXT string (e.g. 0x12A1EA `＠·10·は力つきた`
        # became `＠Ｍは念波を使った`) and kept the block offset on the instance.  Audit:
        # build/tr/audit_s68_s69.md finding s69-1.
        head = int(r.get('head') or 0)
        ts = o + head
        cls = 'markerless-script' if kind == 'script' else 'markerless-plain'
        cr = corpus_by_off.get(ts, {})
        uid = add_unit(ja, cls, offset=ts, length=slot,
                       status=status if status in ('EN', 'JP') else 'MIXED',
                       max_slot=slot, en_hint=cr.get('en', ''),
                       notes=f'kind={kind}; head={head}; why={why}')
        inst = add_instance(uid, cls, 'record', f'bank_{ts // SCENE_BANK_RAW:03d}',
                            offset=ts, length=slot,
                            vm_opcode='markerless-script-head' if kind == 'script' else 'markerless-string',
                            pointer_chain='direct-pointer-static',
                            location=f'markerless text body (block {hex(o)} + head {head})' if head else 'markerless text body',
                            evidence='build/tr/markerless_enum.tsv',
                            status=status if status in ('EN', 'JP') else 'MIXED',
                            notes=f'head={head}')
        add_cov('markerless_enum.tsv', i, 'unit', uid=uid, iid=inst['instance_id'],
                offset=o, length=slot, cls=cls, evidence='build/tr/markerless_enum.tsv')
        if head and ts in corpus_by_off:
            corpus_handled.add(ts)
            add_cov('corpus.tsv', ts, 'unit', uid=uid, iid=inst['instance_id'],
                    offset=ts, length=int(corpus_by_off[ts]['src_bytes']), cls=cls,
                    reason='corpus row = markerless text start (offset+head)',
                    evidence='build/tr/corpus.tsv')
            ml_head_corrections += 1

    # ---------- 4. UI strings ledger ----------
    ui_units = {}
    DEV_LO, DEV_HI = 0x90000, 0x94000
    for i, r in enumerate(ui, 2):
        o = int(r['offset'], 16)
        n = int(r['src_bytes'] or 0)
        region = r['region']
        status = r['status']
        ja = r['ja']
        if DEV_LO <= o < DEV_HI or region == 'devtool':
            add_cov('ui_strings.tsv', i, 'excluded', offset=o, length=n,
                    cls='devtool', reason='devtool/editor string (device span 0x90000-0x94000)',
                    evidence='build/tr/ui_strings.tsv')
            continue
        if o in nontext_at:
            add_cov('ui_strings.tsv', i, 'excluded', offset=o, length=n, cls='not-text',
                    reason=nontext_at[o], evidence='build/tr/nontext_records.tsv')
            continue
        if region == 'fragment':
            add_cov('ui_strings.tsv', i, 'excluded', offset=o, length=n,
                    cls='ui-fragment', reason='unproven fragment (<=4B or control byte; no writable slot)',
                    evidence='build/tr/ui_strings.tsv')
            continue
        if o not in corpus_by_off:
            if region == 'ascii':
                add_cov('ui_strings.tsv', i, 'excluded', offset=o, length=n,
                        cls='ui-ascii-data', reason='Latin ASCII data already English (not Japanese text)',
                        evidence='build/tr/ui_strings.tsv')
                continue
            # remaining region=text JP rows are real untranslated UI strings
        cls = 'ui-fragment' if region == 'fragment' else 'ui-string'
        uid = add_unit(ja, cls, offset=o, length=n, status='EN' if o in corpus_by_off else 'JP',
                       max_slot=n, cells=int(r.get('cells') or 0) if r.get('cells') else 0,
                       en_hint=corpus_by_off.get(o, {}).get('en', ''),
                       notes=f'ui region={region}; table={r.get("table","")}; copies={r.get("copies","")}')
        inst = add_instance(uid, cls, 'ui-string', f'bank_{o // SCENE_BANK_RAW:03d}',
                            offset=o, length=n, vm_opcode='ui-pump-string' if region != 'fragment' else 'ui-fragment',
                            pointer_chain='ui-table/copy', location=f'ui table {r.get("table","")}',
                            evidence='build/tr/ui_strings.tsv',
                            status='EN' if o in corpus_by_off else 'JP',
                            notes=f'region={region}; copies={r.get("copies","")}')
        ui_units[o] = uid
        add_cov('ui_strings.tsv', i, 'unit', uid=uid, iid=inst['instance_id'],
                offset=o, length=n, cls=cls, evidence='build/tr/ui_strings.tsv')

    # ---------- 5. corpus-only legacy rows: decode via linear view, map or create ----------
    mapped_legacy = 0
    new_legacy = 0
    import linear_view as LV
    import rec_work as RW
    for c, cr in sorted(corpus_by_off.items()):
        if c in dmr_by_off or c in ml_by_off or c in ui_by_off or c in corpus_handled:
            continue
        n = int(cr['src_bytes'])
        why_x = excluded_reason(c, n)
        if why_x:
            add_cov('corpus-only', hex(c), 'excluded', offset=c, length=n, cls='not-text',
                    reason=why_x, evidence='build/tr/corpus.tsv')
            continue
        if pri[c] == 0x1E:
            body = LV.linear(pri, c + 1, n)
        else:
            body = LV.linear(pri, c, n)
        jp = RW.tolerant_decode(body) or ''
        # exact content match first
        key = norm_jp(jp)
        match_uid = None
        for uid, u in units.items():
            if u['jp_norm'] == key and key:
                match_uid = uid
                break
        # exact content only (audit s69-1 class): the old substring match attached a short row to
        # any longer unit that contained it, so a translator would see the wrong line at this offset
        if match_uid is None:
            match_uid = add_unit(jp, 'record', offset=c, length=n, status='EN',
                                 max_slot=n, en_hint=cr.get('en', ''),
                                 notes='corpus-only row (no dmr/ml/ui master row); decoded from pristine linear view')
            new_legacy += 1
            # same opening as another unit: likely a longer/shorter variant; a human decides
            near = next((uid for uid, u in units.items()
                         if uid != match_uid and len(key) >= 10 and u['jp_norm'][:10] == key[:10]), None)
            if near:
                units[match_uid]['notes'] += f'; near-duplicate of {near} (same first 10 chars)'
                add_unresolved('dedupe', 'unit_variant', f'bank_{c // SCENE_BANK_RAW:03d}',
                               f'corpus-only unit shares its opening with {near}; merge as variant or keep',
                               unit_id=match_uid, offset=c, evidence='build/tr/corpus.tsv')
        else:
            mapped_legacy += 1
        cls = units[match_uid]['class']
        inst = add_instance(match_uid, cls, 'legacy-corpus', f'bank_{c // SCENE_BANK_RAW:03d}',
                            offset=c, length=n, vm_opcode='0x1E' if pri[c] == 0x1E else 'text-payload',
                            pointer_chain='corpus-legacy-offset', location='legacy corpus payload',
                            evidence='build/tr/corpus.tsv', status='EN',
                            notes='legacy corpus row outside dmr/ml/ui master ledgers')
        add_cov('corpus-only', hex(c), 'unit', uid=match_uid, iid=inst['instance_id'],
                offset=c, length=n, cls=cls,
                reason=f'legacy corpus row; {"matched existing unit" if mapped_legacy else "new unit"}',
                evidence='build/tr/corpus.tsv')

    # ---------- 6. item name tables (156 copies x 3 regions) ----------
    def deframe(img):
        return b''.join(img[i + 16:i + 16 + 2048] for i in range(0, len(img) - 2351, 2352))
    udimg = deframe(pri)
    import item_names_patch as INP
    item_parsed = 0
    item_bad = 0
    item_empty = 0
    item_variants = Counter()
    spans = INP.copy_spans(pri)
    idx = 0
    for region, jp_first, count in INP.REGIONS:
        for copy in range(INP.COPIES):
            lo, hi = spans[idx]
            idx += 1
            ud0 = (lo // SECTOR) * DATA + (lo % SECTOR - HEADER)
            pos = ud0
            names = []
            ok = True
            for _ in range(count):
                e = udimg.find(b'\x00', pos) if 'udimg' in locals() else -1
                if e < 0:
                    ok = False
                    break
                names.append((pos, udimg[pos:e]))
                pos = e + 1
            if not ok:
                item_bad += 1
                continue
            for j, (upos, nb) in enumerate(names):
                if not nb:
                    rawpos = ud_to_raw(upos)
                    item_empty += 1
                    add_cov('item_names_patch', f'{region}[{j}]@{rawpos:x}', 'excluded',
                            offset=rawpos, length=0, cls='item-name',
                            reason='empty item-table slot (zero-length entry)',
                            evidence='build/item_names_patch.py:copy_spans')
                    continue
                try:
                    jp = nb.decode('shift_jis')
                except UnicodeDecodeError:
                    item_bad += 1
                    continue
                en = INP.NAMES.get(jp, '')
                item_variants[jp] += 1
                rawpos = ud_to_raw(upos)
                uid = add_unit(jp, 'item-name', offset=rawpos, length=len(nb),
                               jp_hex=nb.hex(), status='name-table', max_cells=len(nb),
                               en_hint=en, notes=f'item table region={region} index={j}')
                inst = add_instance(uid, 'item-name', 'table-copy', 'table_items',
                                    offset=rawpos, length=len(nb),
                                    order_hint=(j, copy), vm_opcode='item-name-table',
                                    pointer_chain='item-table-copy',
                                    location=f'{region}[{j}] copy {copy}',
                                    evidence='build/item_names_patch.py:copy_spans',
                                    status='name-table')
                item_parsed += 1
                add_cov('item_names_patch', f'{region}[{j}]@{rawpos:x}', 'unit', uid=uid,
                        iid=inst['instance_id'], offset=rawpos, length=len(nb),
                        cls='item-name', reason='item-name table cell (156 copies per region)',
                        evidence='build/item_names_patch.py:copy_spans')
    if item_bad:
        add_unresolved('parse', 'item-table', 'item_names_patch', f'{item_bad} unparsed item-table blocks/entries', evidence='build/item_names_patch.py')

    # ---------- 7. spell name tables (156 copies, records 1..67) ----------
    import spell_names as SPN
    spell_rows = SPN.load()
    spell_jp = SPN.jp_names()
    spell_en = {r[0]: r[2] for r in spell_rows}
    spell_positions = [m.start() - 4 for m in re.finditer(b'MAGI', udimg)]
    spell_units = {}
    spell_parsed = 0
    bad_spell = 0
    if len(spell_positions) != 156:
        bad_spell += 1
    for copy, o0 in enumerate(spell_positions):
        o = o0
        for si in range(SPN.NSPELLS):
            name_start = o + 4
            end = udimg.find(b'\xff', name_start)
            if end < 0:
                bad_spell += 1
                break
            if si == 0:
                o = end + 1
                continue
            jp = spell_jp[si]
            nb = udimg[name_start:end]
            en = spell_en.get(si, '')
            uid = add_unit(jp, 'spell-name', offset=ud_to_raw(name_start), length=len(nb),
                           jp_hex=nb.hex(), status='name-table', max_cells=6,
                           en_hint=en, notes=f'spell table id={si}; 156 copies')
            inst = add_instance(uid, 'spell-name', 'table-copy', 'table_spells',
                                offset=ud_to_raw(name_start), length=len(nb),
                                order_hint=(si, copy), vm_opcode='spell-name-table',
                                pointer_chain='spell-table-copy',
                                location=f'spell[{si}] copy {copy} at ud {hex(o0)}',
                                evidence='build/spell_names.py', status='name-table')
            spell_units[si] = uid
            spell_parsed += 1
            add_cov('spell_names', f'spell[{si}]@{name_start:x}', 'unit', uid=uid,
                    iid=inst['instance_id'], offset=ud_to_raw(name_start), length=len(nb),
                    cls='spell-name', reason='spell-name table record (156 copies)',
                    evidence='build/spell_names.py')
            o = end + 1
    if bad_spell:
        add_unresolved('parse', 'spell-table', 'spell_names', f'{bad_spell} spell-table copy issue(s)', evidence='build/spell_names.py')

    # ---------- 8. enemy names + compressed battle records ----------
    enemy_names = load_tsv(ROOT / 'build' / 'tr' / 'enemy_names.tsv')
    enemy_records = load_tsv(ROOT / 'build' / 'tr' / 'enemy_records.tsv')
    recs_by_name = defaultdict(list)
    for rr in enemy_records:
        recs_by_name[rr['name']].append(rr)
    enemy_units = {}
    enemy_no_inst = []
    for r in enemy_names:
        jp = r['jp']
        en = r['en']
        uid = add_unit(jp, 'enemy-name', status='name-table', max_cells=13,
                       en_hint=en, notes=f'enemy name; src={r.get("src","")}')
        enemy_units[jp] = uid
        hits = recs_by_name.get(jp, [])
        if not hits:
            enemy_no_inst.append(jp)
            continue
        for rr in hits:
            ud = int(rr['ud'], 16)
            raw = ud_to_raw(ud)
            inst = add_instance(uid, 'enemy-name', 'battle-record', 'table_enemies',
                                offset=raw, length=int(rr['used']),
                                order_hint=(jp, ud), vm_opcode='lzss-battle-record',
                                pointer_chain='battle-record+0x41',
                                location=f'battle record ud {rr["ud"]}',
                                evidence='build/tr/enemy_records.tsv', status='name-table',
                                notes=f'name field at record+0x41; used={rr["used"]}B')
            add_cov('enemy_records.tsv', f'battle_record@{rr["ud"]}', 'unit', uid=uid,
                    iid=inst['instance_id'], offset=raw, length=int(rr['used']),
                    cls='enemy-name', reason='enemy name field at battle-record+0x41',
                    evidence='build/tr/enemy_records.tsv')
    if enemy_no_inst:
        add_unresolved('data', 'enemy-instance', 'table_enemies',
                       f'{len(enemy_no_inst)} enemy name(s) have no matching compressed record instance',
                       evidence='build/tr/enemy_records.tsv')

    # ---------- 9. tile-label canon + coverage ----------
    JP_READINGS = {
        'menu_talk': 'はなす', 'menu_esp': 'ねんぱ', 'menu_magic': 'まほう',
        'menu_fly': 'とぶ', 'menu_leave': 'おりる', 'menu_items': 'どうぐ',
        'menu_stats': 'つよさ', 'menu_equip': 'そうび', 'menu_mode': 'モード',
        'menu_seal': 'モンビットの印',
        'seal_look': 'みる', 'item_use': 'つかう', 'store_deposit': 'あずける',
        'money_gold': 'おかね', 'item_use2': 'つかう', 'shop_buy': 'ものをかう',
        'shop_sell': 'ものをうる', 'item_look': 'ものをみる', 'item_dispel': 'のろい',
        'item_grow': 'そだつ', 'item_take': 'とる', 'item_give': 'わたす',
        'item_drop': 'すてる',
    }
    menu_rows = load_tsv(ROOT / 'build' / 'tr' / 'menu_labels.tsv', skip_comments=True)
    for r in menu_rows:
        key = r['key']
        ud = int(r['ud'], 16)
        raw = ud_to_raw(ud)
        cells = int(r['cells'])
        jp_reading = JP_READINGS.get(key, '')
        canon_rows.append({
            'key': key, 'class': 'menu-label-' + r['mode'],
            'jp': jp_reading, 'jp_hex': r['ja'], 'en': r['en'],
            'cells': cells, 'art_cells': r.get('pin', ''),
            'patch_location': 'build/tr/menu_labels.tsv',
            'surface': 'field-menu/save/shop composer block',
            'note': 'tile-art frozen label' if r['mode'] == 'art' else 'bold-ASCII composer label',
        })
        add_cov('menu_labels.tsv', key, 'tile-label', offset=raw, length=cells,
                cls='menu-label-' + r['mode'], reason='frozen tile-label canon',
                evidence='build/tr/menu_labels.tsv')

    # title menu + YES/NO labels
    import labels_patch as LP
    label_specs = [
        ('title_start', LP.LABELS[0][0], 'START', 'title/menu'),
        ('title_continue', LP.LABELS[1][0], 'CONTINUE', 'title/menu'),
        ('prompt_yesno', LP.LABELS[2][0], 'YES        NO ', 'confirmation prompt'),
    ]
    for key, src, en, surface in label_specs:
        jp = src.decode('shift_jis', errors='replace').replace('\u3000', '　')
        canon_rows.append({
            'key': key, 'class': 'tile-label-title', 'jp': jp,
            'jp_hex': src.hex(), 'en': en, 'cells': len(jp),
            'art_cells': 'ascii-pair', 'patch_location': 'build/labels_patch.py',
            'surface': surface, 'note': 'drawn by $76FE string drawer; frozen',
        })
        add_cov('labels_patch.py', key, 'tile-label', cls='tile-label-title',
                reason='frozen title/prompt label', evidence='build/labels_patch.py')

    # six place-name fields
    import place_names_patch as PNP
    place_jp = ['ユーアランド', 'カリアランド', 'シーアランド',
                'アメリランド', 'オースランド', 'フユウ']
    for j, (jp, en) in enumerate(zip(place_jp, PNP.NAMES)):
        canon_rows.append({
            'key': f'place_field_{j+1}', 'class': 'tile-label-place',
            'jp': jp, 'jp_hex': PNP.PRISTINE[j].hex(), 'en': en,
            'cells': 6, 'art_cells': '', 'patch_location': 'build/place_names_patch.py',
            'surface': 'field menu / save slot / gold box fields (ud 0x89071)',
            'note': 'six-cell place-name field frozen name',
        })
        add_cov('place_names_patch.py', f'place_field_{j+1}', 'tile-label',
                offset=ud_to_raw(0x89071 + j * 6), length=6, cls='tile-label-place',
                reason='frozen place-name field', evidence='build/place_names_patch.py')

    # status panel labels
    import status_labels_patch as SLP
    status_jp = ['ちえ:', 'せいめいか:', 'ちから:', 'すばやさ:',
                 'こうげきか:', 'ぼうぎょか:', 'さいだいHP:', 'さいだいMP:']
    for j, ((jp_hex, en)) in enumerate(zip([s[0] for s in SLP.SITES], [s[1] for s in SLP.SITES])):
        jp_hex = jp_hex.replace(' ', '') if isinstance(jp_hex, str) else jp_hex.hex()
        canon_rows.append({
            'key': f'status_label_{j+1}', 'class': 'tile-label-status',
            'jp': status_jp[j], 'jp_hex': jp_hex, 'en': en, 'cells': 7,
            'art_cells': jp_hex, 'patch_location': 'build/status_labels_patch.py',
            'surface': 'status panel labels', 'note': 'frozen status label',
        })
        add_cov('status_labels_patch.py', f'status_label_{j+1}', 'tile-label',
                cls='tile-label-status', reason='frozen status label',
                evidence='build/status_labels_patch.py')
    canon_rows.append({
        'key': 'status_level', 'class': 'tile-label-status', 'jp': 'レベル',
        'jp_hex': SLP.ROW_ANCHOR_JP.hex(), 'en': SLP.ROW_ENGLISH.decode('ascii'),
        'cells': 3, 'art_cells': SLP.ROW_ANCHOR_JP.hex(),
        'patch_location': 'build/status_labels_patch.py',
        'surface': 'status panel level row', 'note': 'frozen status label',
    })
    add_cov('status_labels_patch.py', 'status_level', 'tile-label',
            offset=ud_to_raw(0x89361), length=3, cls='tile-label-status',
            reason='frozen status label', evidence='build/status_labels_patch.py')

    # 43 HUD place-name banners (38 six-cell + 5 seven-cell)
    import ui_banner_patch as UBP
    for off, en, kana in UBP.SITES:
        canon_rows.append({
            'key': f'banner_{off:x}', 'class': 'tile-label-banner',
            'jp': kana, 'jp_hex': kana.encode('shift_jis').hex(), 'en': en,
            'cells': 6, 'art_cells': '', 'patch_location': 'build/ui_banner_patch.py',
            'surface': 'HUD place-name banner (inline script field)',
            'note': 'frozen place name / tile glyph canon',
        })
        add_cov('ui_banner_patch.py', f'banner_{off:x}', 'tile-label',
                offset=off, length=12, cls='tile-label-banner',
                reason='frozen place-name banner', evidence='build/ui_banner_patch.py')
    for off, en, kana in UBP.LONG:
        canon_rows.append({
            'key': f'banner_{off:x}', 'class': 'tile-label-banner',
            'jp': kana, 'jp_hex': kana.encode('shift_jis').hex(), 'en': en,
            'cells': 7, 'art_cells': '', 'patch_location': 'build/ui_banner_patch.py',
            'surface': 'HUD place-name banner (inline script field)',
            'note': 'seven-cell long name; NAME-1 widened 0x50 descriptor',
        })
        add_cov('ui_banner_patch.py', f'banner_{off:x}', 'tile-label',
                offset=off, length=14, cls='tile-label-banner',
                reason='frozen place-name banner (7-cell)', evidence='build/ui_banner_patch.py')

    # ---------- 10. voice subtitles (16 cues) ----------
    voice = json.loads((ROOT / 'build' / 'tr' / 'voice_subs.json').read_text(encoding='utf-8'))
    voice_items = [(k, v) for k, v in voice.items() if k != '_doc']
    for k, v in sorted(voice_items, key=lambda kv: int(kv[0])):
        segs = v.get('segments', [])
        timing = '; '.join(f'{s.get("t", 0):.2f}-{s.get("e", 0):.2f}s: {s.get("en", "")}' for s in segs)
        uid = add_unit('', 'voice-subtitle', status='draft-EN', unit_id=f'vsub_{k}',
                       notes=f'voice group {v.get("group")}; cue timing: {timing}')
        inst = add_instance(uid, 'voice-subtitle', 'voice-cue',
                            f'voice_group_{v.get("group")}', offset=None, length=0,
                            order_hint=int(k), vm_opcode='cd-da voice clip',
                            pointer_chain='voice_clips.tsv script sector',
                            location=f'voice clip script sector {k}',
                            evidence='build/tr/voice_subs.json', status='draft-EN',
                            notes=timing)
        add_cov('voice_subs.json', k, 'unit', uid=uid, iid=inst['instance_id'],
                cls='voice-subtitle', reason='voiced line (audio cue, no text box)',
                evidence='build/tr/voice_subs.json')
    for key in ('22105', '21810', '22489'):
        if key in voice:
            add_unresolved('audio', 'ASR', 'voice_subs', f'low-confidence ASR cue {key}; verify against audio before shipping',
                           unit_id=f'vsub_{key}', evidence='build/tr/voice_subs.json')

    # copies and texts no ledger lists, all still Japanese on the shipped disc (2026-12-19)
    src = 'registry_extra_copies.tsv'
    for i, r in enumerate(load_tsv(ROOT / 'build' / 'tr' / src), 2):
        o, n = int(r['offset'], 16), int(r['bytes'])
        cls = {'pointer': 'markerless-plain', 'plain': 'markerless-plain', 'table': 'ui-string', 'record': 'dialogue'}.get(r['start_how'], 'fullscan-candidate')
        uid = add_unit(r['ja'], cls, offset=o, length=n, status='JP', max_slot=n,
                       notes='extra copies: build/tr/' + src)
        inst = add_instance(uid, cls, 'record' if r['start_how'] == 'record' else 'inline-candidate', f'bank_{o // SCENE_BANK_RAW:03d}', offset=o, length=n,
                            vm_opcode='0x1E' if r['start_how'] in ('1E', 'record') else 'scan-hit',
                            pointer_chain=f'{r["start_how"]}-evidence-only', location='unlisted copy',
                            evidence='build/tr/' + src, confidence='static-unverified',
                            status='liveness-unmeasured', notes=r['why'])
        add_cov(src, i, 'unit', uid=uid, iid=inst['instance_id'], offset=o, length=n, cls=cls,
                reason=r['why'], evidence='build/tr/' + src)

    # ---------- 11. JP-FULLSCAN-1 distinct triage ----------
    FULLSCAN_REAL = {
        0x0B5D34, 0x3575C0, 0x2759BF, 0x2759C7, 0x440C81, 0x131A45,
        0x131F9A, 0x1328B7, 0x132CE4, 0x1342DC, 0x175158, 0x262B4E,
        0x281151, 0x2AC236, 0x2F56FB, 0x4D3918, 0x59D2C6, 0x642D21,
        0x6D5708, 0x7F0D25, 0x80A0D1, 0x8D84EA,
    }
    # 0xB1259F starts 2 B early (a pointer); the text at 0xB125A1 is in registry_extra_copies.tsv. 0x160EE64 is code.
    FULLSCAN_ALIAS = {0x69E2C1, 0x6A25BC, 0x6A2A33, 0xA25D6B, 0x1375F5, 0x45B24E}
    fullscan_candidates = 0
    for i, r in enumerate(fullscan, 2):
        o = int(r['text_off'], 16)
        ja = r['ja']
        ledger = r['ledger']
        if o in FULLSCAN_ALIAS or ledger != 'UNLEDGERED':
            # map to existing coverage unit/excluded row by offset or content
            uid = ''
            for c in coverage:
                if c['disposition'] in ('unit', 'tile-label') and c['offset_hex'] == hex(o):
                    uid = c['unit_id']
                    break
            if not uid:
                # content match
                key = norm_jp(ja)
                best = None
                for u in units.values():
                    if key and (key in u['jp_norm'] or (u['jp_norm'] and u['jp_norm'] in key)):
                        score = min(len(key), len(u['jp_norm']))
                        if score >= 3 and (best is None or score > best[0]):
                            best = (score, u['unit_id'])
                if best:
                    uid = best[1]
            if uid:
                add_cov('jp_pristine_fullscan_distinct.tsv', i, 'unit', uid=uid,
                        offset=o, length=int(r['bytes']), cls=units[uid]['class'],
                        reason='fullscan row aliases existing ledgered unit' if ledger != 'UNLEDGERED' else 'fullscan duplicate of existing unit',
                        evidence='build/tr/jp_pristine_fullscan_distinct.tsv')
            else:
                # ledgered ui_strings fragment that was excluded
                add_cov('jp_pristine_fullscan_distinct.tsv', i, 'excluded',
                        offset=o, length=int(r['bytes']), cls='fullscan-alias-excluded',
                        reason=f'ledgered row ({ledger}) already disposed as excluded',
                        evidence='build/tr/jp_pristine_fullscan_distinct.tsv')
            continue
        if o in FULLSCAN_REAL:
            jp = re.sub(r'^(\{1E\})+', '', ja)
            uid = add_unit(jp, 'fullscan-candidate', offset=o, length=int(r['bytes']),
                           status='EN' if o in corpus_by_off else 'JP',
                           max_slot=int(r['bytes']),
                           en_hint=corpus_by_off.get(o, {}).get('en', ''),
                           notes=f'jp_pristine_fullscan distinct; start_how={r["start_how"]}; live={r["live"]}; copies={r["copies"]}')
            inst = add_instance(uid, 'fullscan-candidate', 'inline-candidate',
                                f'bank_{o // SCENE_BANK_RAW:03d}', offset=o, length=int(r['bytes']),
                                vm_opcode='0x1E' if r['start_how'] == '1E' else 'scan-hit',
                                pointer_chain=f'fullscan-{r["start_how"]}-evidence-only',
                                location=f'fullscan {r["start_how"]} hit',
                                evidence='build/tr/jp_pristine_fullscan_distinct.tsv',
                                confidence='static-unverified', status='liveness-unmeasured',
                                notes=f'copies={r["copies"]}; live={r["live"]}')
            add_cov('jp_pristine_fullscan_distinct.tsv', i, 'unit', uid=uid,
                    iid=inst['instance_id'], offset=o, length=int(r['bytes']),
                    cls='fullscan-candidate', reason='real JP text from JP-FULLSCAN-1 triage',
                    evidence='build/tr/jp_pristine_fullscan_distinct.tsv')
            fullscan_candidates += 1
            if r['live'] != 'yes':
                add_unresolved('liveness', 'live', f'bank_{o // SCENE_BANK_RAW:03d}',
                               f'fullscan candidate {r["ja"][:24]!r} ({r["copies"]} copies); unmeasured live',
                               unit_id=uid, instance_id=inst['instance_id'], offset=o,
                               evidence='build/tr/jp_pristine_fullscan_distinct.tsv')
        else:
            add_cov('jp_pristine_fullscan_distinct.tsv', i, 'excluded', offset=o,
                    length=int(r['bytes']), cls='fullscan-bytecode',
                    reason='bytecode decoded as kana / excluded span (dev/voice/copyright/warning)',
                    evidence='build/tr/jp_pristine_fullscan_distinct.tsv')

    # explicit exclusion spans (documented scope fence)
    add_cov('region', 'devtool', 'excluded', offset=DEV_LO, length=DEV_HI - DEV_LO,
            cls='devtool', reason='devtool/editor strings region 0x90000-0x94000 (rules.md)',
            evidence='build/notes/rules.md; build/ui_string_scan.py')
    add_cov('region', 'hudson_copyright', 'excluded', offset=0x8412D, length=0,
            cls='copyright', reason='Hudson copyright block (boot-verified bytes, build/protected.py)',
            evidence='build/tr/crawl_strategy_s28.md')
    add_cov('region', 'voice_sample', 'excluded', offset=0x17D3910, length=0x10,
            cls='audio-false-positive', reason='ADPCM voice-sample region (AUDIO-1 root cause)',
            evidence='build/tr/audio_bug_briefing_s46.md')
    add_cov('region', 'boot_sector_230', 'excluded', offset=0, length=0,
            cls='boot-protected', reason='boot-protected sector 230 / BIOS credits / IPL (not rewritten)',
            evidence='build/protected.py')

    # ---------- 12. scene ordering / neighbors ----------
    by_scene = defaultdict(list)
    for inst in instances:
        by_scene[inst['scene_id']].append(inst)
    for scene, arr in by_scene.items():
        def keyf(x):
            oh = x['order_hint']
            if isinstance(oh, tuple):
                oh = (oh[0], oh[1])
            elif oh is None:
                oh = 0
            off = x['offset'] if x['offset'] is not None else -1
            return (off, str(oh), x['instance_id'])
        arr.sort(key=keyf)
        cluster = 1
        prev_end = None
        for pos, inst in enumerate(arr, 1):
            inst['order_in_scene'] = pos
            if prev_end is not None and inst['offset'] is not None and inst['offset'] - prev_end > 0x400:
                cluster += 1
            inst['cluster'] = cluster
            if inst['offset'] is not None:
                prev_end = inst['offset'] + max(inst.get('length') or 0, 1)
        # Neighbor chain over top-level instances only (audit s69-5): a strict `page` lies inside its
        # own record and an instance starting inside the previous span is a nested view, so chaining
        # them made 1,482 rows their own `next_unit`.  Nested rows point at their container instead.
        top = []
        top_end = -1
        for inst in arr:
            off = inst['offset']
            if inst['role'] == 'page' or (isinstance(off, int) and off < top_end and top):
                inst['prev_instance'] = top[-1]['instance_id'] if top else ''
                inst['prev_unit'] = top[-1]['unit_id'] if top else ''
                inst['notes'] = (inst['notes'] + '; nested in ' + (top[-1]['instance_id'] if top else '?')).strip('; ')
                continue
            top.append(inst)
            if isinstance(off, int):
                top_end = max(top_end, off + max(inst.get('length') or 0, 1))
        for k, inst in enumerate(top):
            if k > 0:
                inst['prev_instance'] = top[k - 1]['instance_id']
                inst['prev_unit'] = top[k - 1]['unit_id']
            if k + 1 < len(top):
                inst['next_instance'] = top[k + 1]['instance_id']
                inst['next_unit'] = top[k + 1]['unit_id']

    # scene speaker/call-site gaps
    speaker_scenes = {}
    for inst in instances:
        if inst['scene_id'].startswith('bank_') or inst['scene_id'].startswith('voice_group_'):
            speaker_scenes.setdefault(inst['scene_id'], 0)
            if inst['class'] in ('dialogue', 'dialogue-strict', 'markerless-script', 'markerless-plain'):
                speaker_scenes[inst['scene_id']] += 1
    for scene, cnt in sorted(speaker_scenes.items()):
        if cnt == 0:
            continue
        add_unresolved('context', 'speaker/listener', scene,
                       f'{cnt} dialogue/markerless instance(s) in scene; no structured speaker name tag in record — infer from neighbors/dossier before translation',
                       evidence='build/rewrite_registry.py; static scene order only')
        add_unresolved('relocation', 'script_pc/pointer_chain', scene,
                       f'{cnt} dialogue/markerless instance(s): static scene-bank + offset grouping only; exact VM PC/pointer chain not traced for this scene',
                       evidence='build/rewrite_registry.py')

    # ---------- 12b. image-authority max_slot ----------
    # max_slot is the image's byte slot, not the legacy ledger's length.  Re-derive it for every
    # copy from the shipped text-stage image with the SAME reinsert.slot_spec + corpus next-offset
    # rule the fitter (build/rewrite_fit.py / build/dte_fit.py) uses: the legacy ledgers disagreed
    # with the image on 73 units (e.g. a record that reaches a sector wall and is page-bounded by
    # the next row: ledger 47 B, image 36 B; or a merged page run the ledger capped short:
    # 34 B -> 53 B).  A unit must fit every copy, so keep the max for display and let the fit
    # report bind against the smallest slot.
    import bisect
    import reinsert as R
    slot_img = (ROOT / 'build' / 't2_vwf.bin').read_bytes()
    slot_order = sorted(corpus_by_off)
    slot_sets = defaultdict(set)
    for inst in instances:
        if inst['role'] in ('record', 'legacy-corpus', 'ui-string', 'inline-candidate') \
                and isinstance(inst['offset'], int):
            slot_sets[inst['unit_id']].add(inst['offset'])
    for u in units.values():
        sizes = []
        for o in sorted(slot_sets.get(u['unit_id'], ())):
            k = bisect.bisect_right(slot_order, o)
            n, _t = R.slot_spec(slot_img, o, slot_order[k] if k < len(slot_order) else None)
            if n:
                sizes.append(n)
        if sizes:
            u['max_slot'] = max(sizes)

    # ---------- 13. write TSVs ----------
    def write_tsv(path, fieldnames, rows):
        with open(path, 'w', encoding='utf-8', newline='') as f:
            w = csv.DictWriter(f, fieldnames=fieldnames, delimiter='\t', extrasaction='ignore',
                               lineterminator='\n')
            w.writeheader()
            for r in rows:
                w.writerow(r)

    unit_rows = []
    for u in sorted(units.values(), key=lambda x: (x['class'], x['unit_id'])):
        insts = [x for x in instances if x['unit_id'] == u['unit_id']]
        # constraints string
        constraints = []
        if u['max_slot']:
            constraints.append(f'max_slot={u["max_slot"]}')
        if u['max_cells']:
            constraints.append(f'max_cells={u["max_cells"]}')
        if u['lines_max']:
            # JP drawn-line count of the original record: descriptive metadata, NOT a display cap
            # (the box holds 5 drawn lines per page and the fitter paginates; shipped legacy EN
            # exceeds the JP count on 1,021 of 2,505 rows).
            constraints.append(f'jp_lines={u["lines_max"]}')
        if u['parent_unit']:
            constraints.append(f'parent={u["parent_unit"]}')
        unit_rows.append({
            'unit_id': u['unit_id'], 'class': u['class'],
            'classes': ','.join(sorted(u['classes'])),
            'jp_text': u['jp_text'], 'jp_norm': u['jp_norm'], 'jp_bytes_hex': u['jp_hex'],
            'length': u['length'], 'source_offsets': ';'.join(hex(x) for x in u['source_offsets'][:20]),
            'copies': len(insts), 'display_constraints': ';'.join(constraints),
            'glossary_mentions': '', 'parent_unit': u['parent_unit'],
            'variant_reason': u['variant_reason'], 'status': u['status'],
            'legacy_en_hint': u['en_hint'], 'notes': u['notes'],
        })
    write_tsv(OUT / 'units.tsv', [
        'unit_id', 'class', 'classes', 'jp_text', 'jp_norm', 'jp_bytes_hex', 'length',
        'source_offsets', 'copies', 'display_constraints', 'glossary_mentions',
        'parent_unit', 'variant_reason', 'status', 'legacy_en_hint', 'notes'], unit_rows)

    inst_rows = []
    for x in instances:
        inst_rows.append({
            'instance_id': x['instance_id'], 'unit_id': x['unit_id'], 'class': x['class'],
            'role': x['role'], 'pristine_offset': '' if x['offset'] is None else hex(x['offset']),
            'length': x.get('length', ''), 'bank': x['bank'],
            'bank_offset': '' if x['bank_offset'] == '' else hex(x['bank_offset']),
            'scene_id': x['scene_id'], 'order_in_scene': x.get('order_in_scene', ''),
            'cluster': x.get('cluster', ''), 'speaker': x['speaker'],
            'listener': x['listener'], 'script_pc': x['script_pc'],
            'vm_opcode': x['vm_opcode'], 'pointer_chain': x['pointer_chain'],
            'location': x['location'], 'branch_trigger': x['branch_trigger'],
            'prev_instance': x['prev_instance'], 'prev_unit': x['prev_unit'],
            'next_instance': x['next_instance'], 'next_unit': x['next_unit'],
            'confidence': x['confidence'], 'evidence_path': x['evidence'],
            'status': x['status'], 'notes': x['notes'],
        })
    write_tsv(OUT / 'instances.tsv', [
        'instance_id', 'unit_id', 'class', 'role', 'pristine_offset', 'length',
        'bank', 'bank_offset', 'scene_id', 'order_in_scene', 'cluster', 'speaker',
        'listener', 'script_pc', 'vm_opcode', 'pointer_chain', 'location',
        'branch_trigger', 'prev_instance', 'prev_unit', 'next_instance', 'next_unit',
        'confidence', 'evidence_path', 'status', 'notes'], inst_rows)

    write_tsv(OUT / 'coverage.tsv', [
        'coverage_id', 'source', 'source_row', 'disposition', 'unit_id', 'instance_id',
        'offset_hex', 'length', 'class', 'reason', 'evidence'], coverage)

    write_tsv(OUT / 'tile_labels_canon.tsv', [
        'key', 'class', 'jp', 'jp_hex', 'en', 'cells', 'art_cells',
        'patch_location', 'surface', 'note'], canon_rows)

    write_tsv(OUT / 'unresolved.tsv', [
        'id', 'kind', 'field', 'scope', 'unit_id', 'instance_id', 'offset_hex',
        'detail', 'evidence', 'status'], unresolved)

    # ---------- 14. context dossiers ----------
    unit_by_id = units
    scene_index = []
    for scene in sorted(by_scene):
        arr = by_scene[scene]
        folder = CTX / scene
        folder.mkdir(parents=True, exist_ok=True)
        offsets = [x['offset'] for x in arr if x['offset'] is not None]
        lo, hi = (min(offsets), max(offsets)) if offsets else (None, None)
        classes = Counter(x['class'] for x in arr)
        lines = []
        lines.append(f'# Scene dossier `{scene}`')
        lines.append('')
        lines.append(f'- instances: {len(arr)}; distinct units: {len(set(x["unit_id"] for x in arr))}')
        lines.append(f'- offsets: {hex(lo)}..{hex(hi)}' if lo is not None else '- offsets: (no raw offset; audio/table group)')
        lines.append(f'- classes: ' + ', '.join(f'{k}={v}' for k, v in sorted(classes.items())))
        lines.append(f'- confidence: static scene-bank/offset grouping; speaker/listener unresolved unless listed; see `build/tr/rewrite/unresolved.tsv`')
        if scene.startswith('bank_'):
            lines.append(f'- bank stride: raw 0x{SCENE_BANK_RAW:x} (32 sectors) = 0x{SCENE_BANK_UD:x} user bytes; scene index = raw_offset // 0x{SCENE_BANK_RAW:x}')
        lines.append('')
        lines.append('## Translation context (JP -> current EN)')
        lines.append('')
        lines.append('| order | instance | offset | class | unit | JP (pristine) | legacy EN | speaker |')
        lines.append('|---:|---|---|---|---|---|---|---|')
        for x in arr[:400]:
            u = unit_by_id.get(x['unit_id'])
            jp = u['jp_text'] if u else ''
            if u and u['class'] == 'voice-subtitle':
                jp = '(audio cue: ' + u['notes'][:120] + ')'
            jp = jp.replace('\n', '\\n')
            lines.append('| {} | {} | {} | {} | {} | {} | {} | {} |'.format(
                x.get('order_in_scene', ''), x['instance_id'],
                '' if x['offset'] is None else hex(x['offset']),
                esc_md(x['class']), x['unit_id'], esc_md(jp[:220]),
                esc_md((u or {}).get('en_hint', '')[:160]), esc_md(x.get('speaker', ''))))
        if len(arr) > 400:
            lines.append('')
            lines.append(f'_... {len(arr)-400} more instances omitted from this dossier preview; see instances.tsv._')
        lines.append('')
        lines.append('## Neighbor chains')
        lines.append('')
        shown = 0
        for x in arr:
            if x['class'] in ('dialogue', 'dialogue-strict', 'markerless-script', 'markerless-plain', 'ui-string', 'fullscan-candidate'):
                if shown < 120:
                    offs = hex(x["offset"]) if x["offset"] is not None else "-"
                    lines.append(f'- `{x["instance_id"]}` ({offs}): prev `{x["prev_unit"] or "-"}` -> this `{x["unit_id"]}` -> next `{x["next_unit"] or "-"}`')
                    shown += 1
        if shown == 0:
            lines.append('- (no dialogue-like instances in this scene)')
        lines.append('')
        (folder / 'dossier.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
        scene_index.append({
            'scene_id': scene, 'file': f'context/{scene}/dossier.md',
            'instances': len(arr), 'units': len(set(x['unit_id'] for x in arr)),
            'offset_lo': '' if lo is None else hex(lo),
            'offset_hi': '' if hi is None else hex(hi),
            'classes': ','.join(f'{k}:{v}' for k, v in sorted(classes.items())),
        })
    write_tsv(CTX / 'index.tsv', [
        'scene_id', 'file', 'instances', 'units', 'offset_lo', 'offset_hi', 'classes'], scene_index)

    # ---------- 15. report ----------
    disp_counts = Counter((c['source'].split('.')[0], c['disposition']) for c in coverage)
    class_counts = Counter(u['class'] for u in units.values())
    role_counts = Counter(x['role'] for x in instances)
    scene_counts = Counter(x['scene_id'].split('_')[0] for x in instances)
    unresolved_counts = Counter((x['kind'], x['field']) for x in unresolved)
    no_inst = [u['unit_id'] for u in units.values() if not any(x['unit_id'] == u['unit_id'] for x in instances)]
    rep = []
    rep.append('# Instance map report — Phase 1 registry (Monbit rewrite)')
    rep.append('')
    rep.append('Generated by `build/rewrite_registry.py` (read-only against existing artifacts; deterministic).')
    rep.append('')
    rep.append('## Summary')
    rep.append('')
    rep.append(f'- units: **{len(units)}**; instances: **{len(instances)}**; coverage rows: **{len(coverage)}**')
    rep.append(f'- frozen tile-label canon rows: **{len(canon_rows)}**')
    rep.append(f'- scenes/dossiers: **{len(by_scene)}** under `build/tr/rewrite/context/`')
    rep.append(f'- unresolved gap rows: **{len(unresolved)}**')
    rep.append(f'- units with zero instances: **{len(no_inst)}**')
    rep.append('')
    rep.append('## Method')
    rep.append('')
    rep.append('- **Scene grouping:** raw Track-2 offsets are grouped into scene banks by the measured')
    rep.append(f'  `0x{SCENE_BANK_RAW:x}`-byte stride (32 MODE1 sectors = `0x{SCENE_BANK_UD:x}` user-data bytes;')
    rep.append('  156 item-name copy blocks prove the stride). Within a bank, instances are ordered by')
    rep.append('  raw offset; clusters split when a gap exceeds `0x400` bytes. Dialogue/tables/UI/labels all')
    rep.append('  carry `scene_id`, `order_in_scene`, `prev_unit`/`next_unit`, `confidence=static` and evidence path.')
    rep.append('- **Units** are content-deduplicated by normalized decoded JP body; copies are separate instances')
    rep.append('  of the same unit. Tile labels, table names, dialogue, markerless strings, UI, fullscan')
    rep.append('  candidates and voice cues are all in the same registry.')
    rep.append('- **Speaker/PC gaps are not invented:** they are explicitly listed in `unresolved.tsv`')
    rep.append('  (per-scene speaker/listener and script_pc/pointer_chain, plus liveness and ASR checks).')
    rep.append('')
    rep.append('## Coverage by source / disposition')
    rep.append('')
    rep.append('| source | unit | tile-label | excluded |')
    rep.append('|---|---:|---:|---:|')
    sources = sorted(set(k for k, _ in disp_counts))
    for s in sources:
        rep.append(f'| {s} | {disp_counts.get((s,"unit"),0)} | {disp_counts.get((s,"tile-label"),0)} | {disp_counts.get((s,"excluded"),0)} |')
    rep.append('')
    rep.append('## Units by class')
    rep.append('')
    for k, v in sorted(class_counts.items()):
        rep.append(f'- `{k}`: {v}')
    rep.append('')
    rep.append('## Instances by role')
    rep.append('')
    for k, v in sorted(role_counts.items()):
        rep.append(f'- `{k}`: {v}')
    rep.append('')
    rep.append('## Reconciliation notes')
    rep.append('')
    rep.append(f'- markerless tables: every instance sits at the ledger text start `offset + head`, and the ledger `ja`')
    rep.append(f'  is the unit text. **{ml_head_corrections}** script rows have their corpus row exactly at `offset + head`')
    rep.append(f'  (reconciled, no text change); **{ml_alias_selfmark}** self-marking rows are aliases of the `0x1E` record at `offset-1`.')
    rep.append('  (2026-12-16 fix, `build/tr/audit_s68_s69.md`: s69 had searched the whole block for any corpus row and')
    rep.append('  re-pointed 98 self-marking rows to the NEXT string, keeping the block offset on 177 instances.)')
    rep.append(f'- legacy corpus-only rows: **{mapped_legacy}** mapped to existing units by exact content, **{new_legacy}** created')
    rep.append('  new units (substring matching removed; near-duplicates are `dedupe` rows in `unresolved.tsv`); rows in')
    rep.append('  not-text spans (voice clips, `nontext_records`, `untranslated_skip`) are `excluded`.')
    rep.append(f'- strict-only records (absent from `dialogue_msg_rec.tsv`): decoded from PRISTINE, not the ledger `ja`;')
    rep.append(f'  **{len(strict_extra_units)}** instances kept, not-text rows excluded.')
    rep.append('- gate `instance_map` decodes pristine at every text instance and requires the unit text there (disc truth).')
    rep.append(f'- items: **{item_parsed}** table-name instances parsed across {INP.COPIES} copies x 3 regions')
    rep.append(f'  ({len(item_variants)} distinct JP item names seen; {item_empty} empty slots; {item_bad} parse issues).')
    rep.append(f'- spells: **{spell_parsed}** table-name instances across 156 copies x 67 spell records;')
    rep.append(f'  {len(spell_units)} spell name units; {bad_spell} issue(s).')
    rep.append(f'- enemies: **{len(enemy_units)}** name units; **{sum(1 for x in instances if x["role"] == "battle-record")}** matching LZSS battle-record instances.')
    rep.append(f'- JP-FULLSCAN-1 distinct: **{fullscan_candidates}** rows promoted to candidate units; the rest are aliases/excluded')
    rep.append('  (bytecode decoded as kana, devtool, copyright, warning, voice). Only Dewgrass `0x132CE4` has live=yes today.')
    rep.append('')
    rep.append('## Unresolved gaps')
    rep.append('')
    for (kind, field), v in sorted(unresolved_counts.items()):
        rep.append(f'- `{kind}` / `{field}`: {v}')
    rep.append('')
    rep.append('## Caveats')
    rep.append('')
    rep.append('- No emulator/MCP/build/disc write was performed by this registry.')
    rep.append('- Exact VM script PC and pointer chains are not traced in Phase 1 static grouping; every scene')
    rep.append('  records that gap in `unresolved.tsv`. Dialogue record opcode is `0x1E` inline; markerless')
    rep.append('  bodies are direct-pointer strings with measured or inferred head bytes.')
    rep.append('- Current English is carried only as `legacy_en_hint` (regression reference); it is not the translation source.')
    rep.append('- Voice subtitles have no Japanese text box; units carry ASR-timing notes and draft EN, and three low-confidence cues are flagged.')
    rep.append('')

    (OUT / 'instance_map_report.md').write_text('\n'.join(rep) + '\n', encoding='utf-8')

    # print summary
    print(f'units={len(units)} instances={len(instances)} coverage={len(coverage)} canon={len(canon_rows)} unresolved={len(unresolved)} scenes={len(by_scene)}')
    print(f'no_instance_units={len(no_inst)}')
    print(f'ml_head_corrections={ml_head_corrections} ml_selfmark_aliases={ml_alias_selfmark} legacy_mapped={mapped_legacy} legacy_new={new_legacy}')
    print(f'items={item_parsed} item_bad={item_bad} item_empty={item_empty} distinct_item_names={len(item_variants)}')
    print(f'spells={spell_parsed} spell_bad={bad_spell} spell_units={len(spell_units)}')
    print(f'enemies={len(enemy_units)} enemy_recs={sum(1 for x in instances if x["role"]=="battle-record")}')
    print(f'fullscan_candidates={fullscan_candidates}')


if __name__ == '__main__':
    main()
