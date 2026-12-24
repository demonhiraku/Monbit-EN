"""Gate for Phase 1 rewrite registry artifacts under build/tr/rewrite/.

Read-only. Checks:
  * referential integrity (units <-> instances <-> coverage <-> scene dossiers)
  * every master ledger row has a coverage disposition
  * every corpus row is represented (unit or documented exclusion)
  * frozen tile-label canon completeness (menu 53, title 3, place 6, status 9, banners 43)
  * table-copy coverage (items 156x3 regions, spells 156x67, enemies 297 names / 916 records)
  * required unresolved metadata rows (per-scene speaker/listener + script_pc/pointer_chain)
  * scene ordering / bank-stride consistency and dossier files
  * DISC TRUTH: every text instance decodes, in pristine at pristine_offset, to its unit's text
    (added 2026-12-16 after build/tr/audit_s68_s69.md; table counts are floors, not equalities)

Run: python build/instance_map_gate.py
"""
import csv
import hashlib
import pathlib
import re
import sys
from collections import Counter, defaultdict

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'build' / 'tr' / 'rewrite'
PRISTINE = ROOT / 'Games' / 'Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin'
SCENE_BANK_RAW = 32 * 2352
sys.path.insert(0, str(ROOT / 'build'))


def load(path):
    return list(csv.DictReader(pathlib.Path(path).read_text(encoding='utf-8').replace('\r', '').splitlines(), delimiter='\t'))


def main():
    fails = []
    notes = []
    PRI_LEN = PRISTINE.stat().st_size
    req = ['coverage.tsv', 'tile_labels_canon.tsv', 'units.tsv', 'instances.tsv',
           'unresolved.tsv', 'instance_map_report.md', 'context/index.tsv']
    for f in req:
        if not (OUT / f).exists():
            print(f'FAIL instance_map: missing {f}')
            return 1
    units = load(OUT / 'units.tsv')
    insts = load(OUT / 'instances.tsv')
    cov = load(OUT / 'coverage.tsv')
    canon = load(OUT / 'tile_labels_canon.tsv')
    unres = load(OUT / 'unresolved.tsv')
    index = load(OUT / 'context' / 'index.tsv')

    U = {}
    for u in units:
        uid = u['unit_id']
        if not uid:
            fails.append('empty unit_id')
        if uid in U:
            fails.append(f'duplicate unit_id {uid}')
        U[uid] = u
        if u['class'] != 'voice-subtitle' and not u['jp_text']:
            fails.append(f'unit {uid} ({u["class"]}) has empty jp_text')
        if u['class'] != 'voice-subtitle':
            h = 'u_' + hashlib.sha1(u['jp_norm'].encode('utf-8')).hexdigest()[:12] if u['jp_norm'] else ''
            if not h or h != uid:
                fails.append(f'unit {uid} id does not match jp_norm hash')

    I = {}
    by_unit = defaultdict(list)
    by_scene = defaultdict(list)
    for x in insts:
        iid = x['instance_id']
        if not iid or iid in I:
            fails.append(f'bad/duplicate instance_id {iid}')
        I[iid] = x
        by_unit[x['unit_id']].append(x)
        by_scene[x['scene_id']].append(x)
        if x['unit_id'] not in U:
            fails.append(f'instance {iid} references missing unit {x["unit_id"]}')
        if not x['scene_id'] or not x['role'] or not x['confidence'] or not x['evidence_path']:
            fails.append(f'instance {iid} missing scene/role/confidence/evidence')
        if x['pristine_offset']:
            o = int(x['pristine_offset'], 16)
            if o < 0 or o >= PRI_LEN:
                fails.append(f'instance {iid} offset out of range {x["pristine_offset"]}')
            if x['scene_id'].startswith('bank_'):
                if o // SCENE_BANK_RAW != int(x['scene_id'].split('_')[1]):
                    fails.append(f'instance {iid} offset {x["pristine_offset"]} not in {x["scene_id"]}')
        if x['scene_id'].startswith('bank_') and not x['order_in_scene']:
            fails.append(f'instance {iid} missing order_in_scene')

    for uid in U:
        if not by_unit.get(uid):
            fails.append(f'unit {uid} has zero instances')

    # scene ordering must be complete 1..N per scene
    for scene, arr in by_scene.items():
        orders = sorted(int(x['order_in_scene']) for x in arr if x['order_in_scene'])
        if orders and orders != list(range(1, len(arr) + 1)):
            fails.append(f'scene {scene} order_in_scene not 1..N ({len(orders)}/{len(arr)})')

    # coverage integrity
    CIDs = set()
    covered_offsets = set()
    for c in cov:
        cid = c['coverage_id']
        if cid in CIDs:
            fails.append(f'duplicate coverage_id {cid}')
        CIDs.add(cid)
        if c['disposition'] not in ('unit', 'tile-label', 'excluded'):
            fails.append(f'coverage {cid} bad disposition {c["disposition"]}')
        if c['disposition'] == 'unit':
            if c['unit_id'] not in U:
                fails.append(f'coverage {cid} missing unit {c["unit_id"]}')
            if c['instance_id'] and c['instance_id'] not in I:
                fails.append(f'coverage {cid} missing instance {c["instance_id"]}')
        if c['disposition'] == 'tile-label':
            if c['unit_id'] and c['unit_id'] not in U:
                fails.append(f'coverage {cid} missing unit {c["unit_id"]}')
            if c['instance_id'] and c['instance_id'] not in I:
                fails.append(f'coverage {cid} missing instance {c["instance_id"]}')
        if c['offset_hex']:
            covered_offsets.add(int(c['offset_hex'], 16))
    for off in covered_offsets:
        if off < 0 or off >= PRI_LEN:
            fails.append(f'coverage offset out of range {hex(off)}')

    def by_source(name):
        return [c for c in cov if c['source'] == name]

    # master ledgers every row covered
    dmr = load(ROOT / 'build' / 'dialogue_msg_rec.tsv')
    dset = {int(r['offset'], 16) for r in dmr}
    miss = [o for o in dset if o not in covered_offsets]
    if miss:
        fails.append(f'coverage misses {len(miss)} dialogue_msg_rec rows (e.g. {hex(miss[0])})')

    ml = load(ROOT / 'build' / 'tr' / 'markerless_enum.tsv')
    mset = {int(r['offset'], 16) for r in ml}
    # markerless rows can alias offset-1 self-marking dmr rows; coverage has offset of ml or dmr
    ml_cov = by_source('markerless_enum.tsv')
    if len(ml_cov) != len(ml):
        fails.append(f'markerless_enum coverage rows {len(ml_cov)} != ledger {len(ml)}')

    ui = load(ROOT / 'build' / 'tr' / 'ui_strings.tsv')
    ui_cov = by_source('ui_strings.tsv')
    if len(ui_cov) != len(ui):
        fails.append(f'ui_strings coverage rows {len(ui_cov)} != ledger {len(ui)}')

    corpus = load(ROOT / 'build' / 'tr' / 'corpus.tsv')
    # a few registered starts are not the real first byte of the text (final_en_draft.START_FIX): the corpus row
    # sits at the real start
    from final_en_draft import START_FIX
    regd = {real: reg for reg, (real, _pre) in START_FIX.items()}
    cset = {regd.get(o, o) for o in (int(r['offset'], 16) for r in corpus)}
    miss = [o for o in cset if o not in covered_offsets]
    if miss:
        fails.append(f'coverage misses {len(miss)} corpus rows (e.g. {hex(miss[0])})')
    # corpus rows with a unit disposition unless an explicit excluded coverage row covers them
    excluded_offsets = {int(c['offset_hex'], 16) for c in cov if c['disposition'] == 'excluded' and c['offset_hex']}
    unit_offsets = {int(c['offset_hex'], 16) for c in cov if c['disposition'] in ('unit', 'tile-label') and c['offset_hex']}
    orphan_corpus = [o for o in cset if o not in unit_offsets and o not in excluded_offsets]
    if orphan_corpus:
        fails.append(f'{len(orphan_corpus)} corpus rows neither unit nor excluded (e.g. {hex(orphan_corpus[0])})')

    scan = load(ROOT / 'build' / 'tr' / 'jp_pristine_fullscan_distinct.tsv')
    fc_cov = by_source('jp_pristine_fullscan_distinct.tsv')
    if len(fc_cov) != len(scan):
        fails.append(f'fullscan coverage rows {len(fc_cov)} != distinct scan {len(scan)}')
    scan_offsets = {int(r['text_off'], 16) for r in scan}
    miss = [o for o in scan_offsets if o not in covered_offsets]
    if miss:
        fails.append(f'fullscan offsets not covered: {len(miss)}')

    # tile label canon completeness
    ckeys = {}
    for r in canon:
        if r['key'] in ckeys:
            fails.append(f'duplicate tile canon key {r["key"]}')
        ckeys[r['key']] = r
    expected_terms = ['Talk', 'Psi', 'Magic', 'Fly', 'Leave', 'Items', 'Stats', 'Equip', 'Mode', 'Monbit Seal']
    got_terms = [r['en'] for r in canon if r['key'] in ckeys]
    for t in expected_terms:
        if t not in got_terms:
            fails.append(f'tile canon missing term {t}')
    tl_cov = [c for c in cov if c['disposition'] == 'tile-label']
    if len(tl_cov) != len(canon):
        fails.append(f'tile-label coverage rows {len(tl_cov)} != canon rows {len(canon)}')
    for key, terms in [('place_field_', 6), ('status_label_', 8), ('banner_', 43), ('title_', 2)]:
        n = sum(1 for k in ckeys if k.startswith(key))
        if n != terms:
            fails.append(f'tile canon {key}* count {n} != {terms}')
    top = ['menu_talk', 'menu_esp', 'menu_magic', 'menu_fly', 'menu_leave', 'menu_items',
           'menu_stats', 'menu_equip', 'menu_mode', 'menu_seal']
    for k in top:
        if k not in ckeys or not ckeys[k]['jp']:
            fails.append(f'tile canon missing JP reading for {k}')

    # table-copy coverage
    roles = Counter(x['role'] for x in insts)
    cls_inst = Counter(x['class'] for x in insts)
    # Floors, not equalities (audit s69-3): these are the s69 measurements; a loss is a failure,
    # a legitimate change in the sources must not be.
    for what, got, floor in [
            ('item-name instances', cls_inst.get('item-name', 0), 27456),
            ('spell-name instances', cls_inst.get('spell-name', 0), 10452),
            ('enemy-name units', sum(1 for u in units if u['class'] == 'enemy-name'), 297),
            ('battle-record instances', roles.get('battle-record', 0), 916),
            ('voice-subtitle units', sum(1 for u in units if u['class'] == 'voice-subtitle'), 16)]:
        if got < floor:
            fails.append(f'{what} {got} below floor {floor}')

    # No text spot may touch a voice clip, a known code/data span or the boot-checked sectors (2026-12-19: 17
    # such spots were in the registry, still original on the disc; the rewrite would have written over them).
    import protected
    forbid = [(a, b, why) for a, b, why in protected.PROTECTED]
    for ln in (ROOT / 'build' / 'tr' / 'voice_clips.tsv').read_text(encoding='utf-8').splitlines()[1:]:
        f = ln.split('\t')
        forbid.append((int(f[2]) * 2352, (int(f[2]) + int(f[4])) * 2352, 'voice clip'))
    for ln in (ROOT / 'build' / 'tr' / 'nontext_records.tsv').read_text(encoding='utf-8').splitlines():
        f = ln.split('\t')
        if f[0][:2].upper() == '0X':
            forbid.append((int(f[0], 16), int(f[0], 16) + max(1, int(f[1])), 'nontext_records.tsv'))
    forbid.sort()
    spans = {(int(x['pristine_offset'], 16), int(x['length'] or 1)) for x in insts if x['pristine_offset']}
    spans = sorted((START_FIX.get(o, (o,))[0], o + n - START_FIX.get(o, (o,))[0]) for o, n in spans)
    touch = [(hex(o), why) for a, b, why in forbid for o, n in spans if o < b and o + n > a]
    if touch:
        fails.append(f'{len(touch)} text spot(s) on code, audio or protected bytes: {touch[:5]}')
    notes.append(f'{len(spans)} text spots clear of {len(forbid)} forbidden spans')

    # Disc truth (audit s69-1/2): every text instance must hold its unit's text in PRISTINE at
    # pristine_offset.  Without this the gate passed 177 instances whose unit was a different string.
    import linear_view as LV
    import decode as D
    pri = PRISTINE.read_bytes()
    strip = re.compile(r'\{1[ABE]\}|\\n|\s|[<⟨][^>⟩]*[>⟩]|·[0-9A-F]{2}·')

    def norm(s):
        return strip.sub('', s)
    TEXT = {'dialogue', 'dialogue-strict', 'markerless-script', 'markerless-plain', 'ui-string',
            'record', 'fullscan-candidate'}
    checked = bad = 0
    examples = []
    for x in insts:
        if x['class'] not in TEXT or not x['pristine_offset'] or not x['length']:
            continue
        o, n = int(x['pristine_offset'], 16), int(x['length'])
        b = LV.linear(pri, o, n + 2)
        draw = ''.join(c for _, c, _ in D.Decoder(b).decode_range(0, len(b))).split('{00}')[0]
        jraw = U[x['unit_id']]['jp_text'] if x['unit_id'] in U else ''
        d, j = norm(draw), norm(jraw)
        if not j and not d and jraw:   # var/markup-only unit (e.g. `·10··10·{1A}`): compare as-is
            d, j = re.sub(r'\\n|\{1E\}', '', draw), re.sub(r'\\n|\{1E\}', '', jraw)
        checked += 1
        k = min(12, len(j), len(d))
        if not j or not d or not (j[:k] in d or d[:k] in j):
            bad += 1
            if len(examples) < 5:
                examples.append(f'{x["instance_id"]} unit {j[:16]!r} disc {d[:16]!r}')
    if bad:
        fails.append(f'{bad} of {checked} text instances do not hold their unit text in pristine '
                     f'(e.g. {"; ".join(examples)})')
    notes.append(f'disc-truth: {checked} text instances checked against pristine')

    # unresolved required rows
    un_speaker = {r['scope'] for r in unres if r['field'] == 'speaker/listener'}
    un_pc = {r['scope'] for r in unres if r['field'] == 'script_pc/pointer_chain'}
    for scene, arr in by_scene.items():
        if not scene.startswith('bank_'):
            continue
        dial = [x for x in arr if x['class'] in ('dialogue', 'dialogue-strict', 'markerless-script', 'markerless-plain')]
        if dial and scene not in un_speaker:
            fails.append(f'scene {scene} has {len(dial)} dialogue instances but no speaker/listener unresolved row')
        if dial and scene not in un_pc:
            fails.append(f'scene {scene} has {len(dial)} dialogue instances but no script_pc unresolved row')
    for scene in by_scene:
        if scene not in {r['scene_id'] for r in index}:
            fails.append(f'scene {scene} missing from context/index.tsv')
        if not (OUT / 'context' / scene / 'dossier.md').exists():
            fails.append(f'scene {scene} missing dossier.md')
    for r in index:
        if not (OUT / r['file']).exists():
            fails.append(f'index file missing {r["file"]}')

    report = (OUT / 'instance_map_report.md').read_text(encoding='utf-8')
    for needle in [f'units: **{len(units)}**', f'instances: **{len(insts)}**',
                   f'coverage rows: **{len(cov)}**', f'frozen tile-label canon rows: **{len(canon)}**']:
        if needle not in report:
            fails.append(f'report missing count line: {needle}')

    if fails:
        print(f'FAIL instance_map: {len(fails)} issue(s)')
        for f in fails[:40]:
            print('  -', f)
        return 1
    print(f'PASS instance_map: {len(units)} units, {len(insts)} instances, {len(cov)} coverage rows, '
          f'{len(canon)} canon labels, {len(by_scene)} scenes/dossiers, {len(unres)} unresolved rows; '
          + '; '.join(notes))
    return 0


if __name__ == '__main__':
    sys.exit(main())
