"""Term-coherence gate for the Phase 3 work TSV (final_en.tsv).

Every prose/UI unit whose JP text names a glossary term must carry the canonical English term.
Menu tables (item/enemy/spell name rows) use legacy 6-cell labels instead and are skipped.
Reads pristine JP from units.tsv + candidate English from --work (default final_en.tsv).
Writes build/tr/rewrite/rewrite_terms_findings.tsv; --selftest checks the rules.
"""
import argparse
import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
RW = ROOT / 'build' / 'tr' / 'rewrite'
FIND = RW / 'rewrite_terms_findings.tsv'
TABLE_CLASSES = {'item-name', 'enemy-name', 'spell-name'}

# (JP surface, canonical English that must appear case-insensitively)
TERMS = [
    ('ユーアの印', "Yua's seal"), ('オースの印', "Aus's seal"),
    ('カリアの印', "Karia's seal"), ('アメリの印', "Ameri's seal"),
    ('シーアの印', "Shia's seal"), ('モンビットの印', 'Monbit seal'),
    ('念波', 'Psi'), ('まじない', 'Charm'), ('経験', 'EXP'),
    ('ダメージ', 'damage'), ('かまえ', 'stance'), ('先制攻撃', 'strikes first'),
    ('浮遊車', 'Hovercar'), ('復活の泉', 'Spring of Revival'),
    ('大神官', 'Great Priest'), ('邪王', 'Evil King'), ('邪帝', 'Evil Emperor'),
    ('コマ要塞', 'Koma Fortress'), ('ドラゴン', 'dragon'), ('モンビット', 'Monbit'),
]


def load_units():
    with open(RW / 'units.tsv', encoding='utf-8', newline='') as f:
        return {r['unit_id']: {'class': r['class'], 'jp': r['jp_text']}
                for r in csv.DictReader(f, delimiter='\t')}


def load_work(path):
    with open(path, encoding='utf-8', newline='') as f:
        return {r['unit_id']: r.get('en', '') for r in csv.DictReader(f, delimiter='\t')}


# The seal menu's labels have 10 letters and no compression (ascii_lane and mode_panel gates): the short form
LABELS = {'u_07436eee34e6': 'Shia Seal', 'u_0fc151d09611': 'Karia Seal', 'u_bf83d5347371': 'Ameri Seal'}


def missing_terms(jp, en):
    out = []
    low = en.lower()
    for j, e in TERMS:
        if j in jp and e.lower() not in low:
            out.append((j, e))
    return out


def check(units, work):
    rows = []
    for uid, r in units.items():
        if r['class'] in TABLE_CLASSES or uid not in work \
                or LABELS.get(uid, '') == work[uid] != '':
            continue
        miss = missing_terms(r['jp'], work[uid])
        for j, e in miss:
            rows.append({'unit_id': uid, 'class': r['class'], 'jp_term': j,
                         'want': e, 'en': work[uid].replace('\t', ' ')})
    return rows


def selftest():
    units = {
        'a': {'class': 'dialogue', 'jp': 'シーアの印だ'},
        'b': {'class': 'item-name', 'jp': 'シーアの印'},
        'c': {'class': 'dialogue', 'jp': 'シーアの印だ'},
    }
    work = {'a': "It is Shia's seal.", 'b': 'Sea Seal', 'c': "It is Aus's seal."}
    rows = check(units, work)
    assert [(x['unit_id'], x['want']) for x in rows] == [('c', "Shia's seal")], rows
    print('selftest PASS')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', default=str(RW / 'final_en.tsv'))
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        selftest()
        return 0
    rows = check(load_units(), load_work(a.work))
    with open(FIND, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=['unit_id', 'class', 'jp_term', 'want', 'en'], delimiter='\t')
        w.writeheader()
        w.writerows(rows)
    print(f"rewrite_terms [{a.work}]: {len(rows)} unit-term finding(s) -> {FIND}")
    return 0 if rows else 0


if __name__ == '__main__':
    sys.exit(main())
