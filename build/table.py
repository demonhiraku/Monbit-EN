"""Monbit hybrid-encoding tables (single source of truth).

VERIFIED STRUCTURE (this session):
- ENGINE-DERIVED (s57 KANA-DECODE-2): the JP dispatcher ($740D-$74DD, T2 raw 0x9A2FA = `85 F8 A9 CD`)
  turns every single-byte code into Shift-JIS by a per-range bias, so this table is arithmetic, not guesswork:
    $740D  cmp #$80 / bcc single ; cmp #$A0 / bcs single ; else 0x80-0x9F = TWO-byte SJIS lead
    single: 0x10-0x19 digits (+$3F, $82) ; 0x1A-0x1F tag table $750C ; then
            0x20-0x72 : SJIS = $82:(code+$7F)     hiragana, $829F ぁ .. $82F1 ん
            0x73-0x7F : SJIS = $82:(code+$CD)+c   katakana $8340 ァ .. $834C キ
            0xA0-0xE6 : SJIS = $82:(code+$AD)+c   katakana $834D ギ .. $8393 ン ($837F gap = 0xD2)
  So kana follow plain SJIS order (small BEFORE full: ぁあぃい…), 0x20 is ぁ (not 、), 0x73 is ァ, and 0x80 is
  NOT a kana. Every slot below is that arithmetic; KANA-DECODE-1 (0x7D-0x80) and -2 (the rest) fixed the old
  hand-built order. Corpus confirms each change: はぁー, なせぇ, くそおぅ, フィアンセ, ジェントル, モォー,
  ムフフフ/トムス, ワシも/ワッセ, ヘイワヲ.
- Hiragana: 0x20-0x72 (0x20 lives in SPECIAL), SJIS order ぁあぃいぅうぇえぉお かが…
  [0x6D ゎ] わ [0x6F ゐ][0x70 ゑ] を ん
- Katakana: single-byte in TWO segments split by the kanji-lead zone:
    0x73-0x7F: ァアィイゥウェエォオカガキ
    0xA0-0xE6: ギクグケゲコゴサザシジスズセゼソゾタダチヂッツヅテデトドナニヌネノ
               ハバパヒビピフブプヘベペホボポマミ[0xD2 = SJIS gap $837F]ムメモャヤュユョヨラリルレロ
               ヮワヰヱヲン
  (0x80-0x9F are two-byte SJIS leads in the engine; katakana resume at 0xA0)
- Kanji: standard Shift-JIS pairs, lead 0x81-0x9F ONLY (0xE0-0xE6 are katakana).
- Control/special: 0x0D line break; 0x1A/0x1B/0x1E/0x00 markup;
  0x1D = ー; 0x1C = ？; 0x20 = ぁ (s57: was read as 、; the engine draws $829F).
- Proof lines: 邪帝ギールを倒してくださいね (8ED7 92E9 A0 1D DE 71 …);
  ドラゴンのタマゴか… (BB DC A6 E6 4D B1 D0 A6 2A 8163); スパイ (AB C3 76).

Confidence: 'solid' = verified anchor or >=2 unambiguous text contexts;
'structure' = gojuuon-position inference, not yet seen in text;
'context' = single clear context; 'unattributed' = never observed in script;
'engine' = derived from the dispatcher arithmetic above, not (yet) seen in text.
"""
import json
import pathlib

HIRAGANA = {
    0x21: ("あ", "solid"), 0x22: ("ぃ", "solid"), 0x23: ("い", "solid"),
    0x24: ("ぅ", "solid"), 0x25: ("う", "solid"), 0x26: ("ぇ", "solid"),
    0x27: ("え", "solid"), 0x28: ("ぉ", "solid"), 0x29: ("お", "solid"),
    0x2A: ("か", "solid"), 0x2B: ("が", "solid"), 0x2C: ("き", "structure"),
    0x2D: ("ぎ", "structure"), 0x2E: ("く", "solid"), 0x2F: ("ぐ", "structure"),
    0x30: ("け", "solid"), 0x31: ("げ", "structure"), 0x32: ("こ", "structure"),
    0x33: ("ご", "structure"), 0x34: ("さ", "solid"), 0x35: ("ざ", "structure"),
    0x36: ("し", "solid"), 0x37: ("じ", "structure"), 0x38: ("す", "structure"),
    0x39: ("ず", "structure"), 0x3A: ("せ", "structure"), 0x3B: ("ぜ", "structure"),
    0x3C: ("そ", "structure"), 0x3D: ("ぞ", "structure"), 0x3E: ("た", "solid"),
    0x3F: ("だ", "solid"), 0x40: ("ち", "solid"), 0x41: ("ぢ", "structure"),
    0x42: ("っ", "solid"), 0x43: ("つ", "structure"), 0x44: ("づ", "structure"),
    0x45: ("て", "solid"), 0x46: ("で", "solid"), 0x47: ("と", "solid"),
    0x48: ("ど", "structure"), 0x49: ("な", "solid"), 0x4A: ("に", "solid"),
    0x4B: ("ぬ", "structure"), 0x4C: ("ね", "solid"), 0x4D: ("の", "solid"),
    0x4E: ("は", "solid"), 0x4F: ("ば", "structure"), 0x50: ("ぱ", "structure"),
    0x51: ("ひ", "structure"), 0x52: ("び", "structure"), 0x53: ("ぴ", "structure"),
    0x54: ("ふ", "structure"), 0x55: ("ぶ", "structure"), 0x56: ("ぷ", "structure"),
    0x57: ("へ", "structure"), 0x58: ("べ", "structure"), 0x59: ("ぺ", "structure"),
    0x5A: ("ほ", "structure"), 0x5B: ("ぼ", "structure"), 0x5C: ("ぽ", "structure"),
    0x5D: ("ま", "solid"), 0x5E: ("み", "solid"), 0x5F: ("む", "structure"),
    0x60: ("め", "structure"), 0x61: ("も", "structure"), 0x62: ("ゃ", "solid"),
    0x63: ("や", "structure"), 0x64: ("ゅ", "structure"), 0x65: ("ゆ", "structure"),
    0x66: ("ょ", "structure"), 0x67: ("よ", "solid"), 0x68: ("ら", "solid"),
    0x69: ("り", "solid"), 0x6A: ("る", "solid"), 0x6B: ("れ", "solid"),
    0x6C: ("ろ", "solid"), 0x6D: ("ゎ", "engine"), 0x6E: ("わ", "solid"),
    0x6F: ("ゐ", "engine"), 0x70: ("ゑ", "engine"),
    0x71: ("を", "solid"), 0x72: ("ん", "solid"),
}

KATAKANA = {
    # segment 1: 0x73-0x7F (below the two-byte lead zone 0x80-0x9F)
    0x73: ("ァ", "solid"),
    0x74: ("ア", "structure"), 0x75: ("ィ", "solid"), 0x76: ("イ", "solid"),
    0x77: ("ゥ", "engine"), 0x78: ("ウ", "structure"), 0x79: ("ェ", "solid"),
    0x7A: ("エ", "structure"), 0x7B: ("ォ", "solid"), 0x7C: ("オ", "solid"),
    # s57 (Claude): 0x7D-0x80 were ォ/カ/ガ/キ - one slot off. Corpus proof: old ォバロ/ォプル/バォ/ォゼ are
    # カバロ/カプル/バカ/カゼ; old カスタ/オーカ/バニーカール/メカネ are ガスタ/オーガ/バニーガール/メガネ;
    # old ガノコ/ラッガー/スッガリ are キノコ/ラッキー/スッキリ. The banner's menu-kana field 2 (`76`=カ in
    # that encoding) independently reads カリアランド. 0x80 never occurs in a translated row.
    0x7D: ("カ", "solid"), 0x7E: ("ガ", "solid"), 0x7F: ("キ", "solid"),
    # 0x80 is NOT a kana: $740D sends 0x80-0x9F down the two-byte SJIS path (s57 KANA-DECODE-2).
    # segment 2: 0xA0-0xE6 (above the kanji-lead zone)
    0xA0: ("ギ", "solid"), 0xA1: ("ク", "structure"),
    0xA2: ("グ", "structure"), 0xA3: ("ケ", "structure"), 0xA4: ("ゲ", "structure"),
    0xA5: ("コ", "context"), 0xA6: ("ゴ", "solid"), 0xA7: ("サ", "structure"),
    0xA8: ("ザ", "structure"), 0xA9: ("シ", "structure"), 0xAA: ("ジ", "structure"),
    0xAB: ("ス", "context"), 0xAC: ("ズ", "structure"), 0xAD: ("セ", "structure"),
    0xAE: ("ゼ", "structure"), 0xAF: ("ソ", "structure"), 0xB0: ("ゾ", "structure"),
    0xB1: ("タ", "solid"), 0xB2: ("ダ", "structure"), 0xB3: ("チ", "structure"),
    0xB4: ("ヂ", "structure"), 0xB5: ("ッ", "solid"), 0xB6: ("ツ", "structure"),
    0xB7: ("ヅ", "structure"), 0xB8: ("テ", "structure"), 0xB9: ("デ", "structure"),
    0xBA: ("ト", "solid"), 0xBB: ("ド", "context"), 0xBC: ("ナ", "structure"),
    0xBD: ("ニ", "structure"), 0xBE: ("ヌ", "structure"), 0xBF: ("ネ", "structure"),
    0xC0: ("ノ", "structure"), 0xC1: ("ハ", "structure"), 0xC2: ("バ", "structure"),
    0xC3: ("パ", "structure"), 0xC4: ("ヒ", "structure"), 0xC5: ("ビ", "solid"),
    0xC6: ("ピ", "structure"), 0xC7: ("フ", "structure"), 0xC8: ("ブ", "structure"),
    0xC9: ("プ", "structure"), 0xCA: ("ヘ", "structure"), 0xCB: ("ベ", "structure"),
    0xCC: ("ペ", "structure"), 0xCD: ("ホ", "structure"), 0xCE: ("ボ", "structure"),
    0xCF: ("ポ", "structure"), 0xD0: ("マ", "solid"), 0xD1: ("ミ", "structure"),
    0xD2: (None, "unattributed"), 0xD3: ("ム", "solid"), 0xD4: ("メ", "solid"),
    0xD5: ("モ", "solid"), 0xD6: ("ャ", "structure"), 0xD7: ("ヤ", "structure"),
    0xD8: ("ュ", "structure"), 0xD9: ("ユ", "structure"), 0xDA: ("ョ", "structure"),
    0xDB: ("ヨ", "structure"), 0xDC: ("ラ", "solid"), 0xDD: ("リ", "structure"),
    0xDE: ("ル", "context"), 0xDF: ("レ", "structure"), 0xE0: ("ロ", "structure"),
    0xE1: ("ヮ", "engine"), 0xE2: ("ワ", "solid"), 0xE3: ("ヰ", "engine"),
    0xE4: ("ヱ", "engine"), 0xE5: ("ヲ", "solid"), 0xE6: ("ン", "solid"),
}

SPECIAL = {
    0x0D: ("\\n", "line break"),
    0x1A: ("{1A}", "markup: line/speaker separator"),
    0x1B: ("{1B}", "markup: end of line block"),
    0x1E: ("{1E}", "markup: start of line block"),
    0x1D: ("ー", "long-vowel mark (rendered)"),
    0x1C: ("？", "question mark (rendered)"),
    0x20: ("ぁ", "small a (engine: $829F; read as 、 before s57)"),
    0x00: ("{00}", "markup: terminator"),
}

HIRA_RANGE = (0x21, 0x72)
KATA_RANGES = [(0x73, 0x7F), (0xA0, 0xE6)]
KANJI_LEAD = (0x81, 0x9F)

# Explanatory notes for codes that no real text block exercises.
UNATTR_NOTES = {
    0xD2: "engine bias gives SJIS $837F, the empty slot between ミ and ム: no character exists",
}


def export_json(path: pathlib.Path) -> None:
    def block(table, lo, hi):
        out = {}
        for code in range(lo, hi + 1):
            if code in table:
                ch, conf = table[code]
            else:
                ch, conf = None, "unattributed"
            out[f"0x{code:02X}"] = {
                "code": f"0x{code:02X}",
                "char": ch,
                "confidence": conf,
                "note": UNATTR_NOTES.get(code) if conf == "unattributed" else {
                    "solid": "verified anchor or >=2 unambiguous contexts",
                    "context": "single clear text context",
                    "structure": "gojuuon-position inference, not yet seen in text",
                    "engine": "dispatcher arithmetic (code -> SJIS), not seen in text",
                    "unattributed": "never observed in script",
                }[conf],
            }
        return out

    doc = {
        "_meta": {
            "game": "Seiryuu Densetsu Monbit (PC Engine CD, Rev 4)",
            "encoding": "hybrid: single-byte kana + Shift-JIS kanji (lead 0x81-0x9F only)",
            "hiragana_range": "0x21-0x72",
            "katakana_ranges": ["0x73-0x7F", "0xA0-0xE6"],
            "controls": "0x0D line break; 0x1A/0x1B/0x1E/0x00 markup; "
                        "0x1D=ー; 0x1C=？; 0x20=ぁ",
            "decode_order": "0xE0-0xE6 katakana before any SJIS-lead check",
        },
        "hiragana": block(HIRAGANA, *HIRA_RANGE),
        "katakana": {
            **block(KATAKANA, 0x73, 0x7F),
            **block(KATAKANA, 0xA0, 0xE6),
        },
        "special": {f"0x{k:02X}": {"code": f"0x{k:02X}", "char": v[0], "note": v[1]}
                    for k, v in SPECIAL.items()},
    }
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
