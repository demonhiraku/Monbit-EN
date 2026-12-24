# Scene dossier `bank_125`

- instances: 3; distinct units: 3
- offsets: 0x9050a1..0x9050eb
- classes: dialogue=3
- confidence: static scene-bank/offset grouping; speaker/listener unresolved unless listed; see `build/tr/rewrite/unresolved.tsv`
- bank stride: raw 0x12600 (32 sectors) = 0x10000 user bytes; scene index = raw_offset // 0x12600

## Translation context (JP -> current EN)

| order | instance | offset | class | unit | JP (pristine) | legacy EN | speaker |
|---:|---|---|---|---|---|---|---|
| 1 | i_03924_9050a1 | 0x9050a1 | dialogue | u_2ef2f8987ab9 | おかしい…\n{1A}非常に{1A}ふしぎだ…\n{1A}この地下室は{1A}なんだろう？ | Strange...\nVery mysterious...\nWhat is this basement? | unknown |
| 2 | i_03925_9050c9 | 0x9050c9 | dialogue | u_ceec071baef0 | ここには\n{1A}バニールの町があると\n{1A}聞いて{1A}来たのだが… | I came here hearing Banir\ntown was nearby, but... | unknown |
| 3 | i_03926_9050eb | 0x9050eb | dialogue | u_de5bf95b79bd | 無人の{1A}·11·軒家だけとはなぁ\n{1A}まさか{1A}邪帝ギールには\n{1A}町を無にする力が{1A}あるのか… | Just [11] empty houses? Can\nEmperor Gheel erase a\nwhole town...? | unknown |

## Neighbor chains

- `i_03924_9050a1` (0x9050a1): prev `-` -> this `u_2ef2f8987ab9` -> next `u_ceec071baef0`
- `i_03925_9050c9` (0x9050c9): prev `u_2ef2f8987ab9` -> this `u_ceec071baef0` -> next `u_de5bf95b79bd`
- `i_03926_9050eb` (0x9050eb): prev `u_ceec071baef0` -> this `u_de5bf95b79bd` -> next `-`

