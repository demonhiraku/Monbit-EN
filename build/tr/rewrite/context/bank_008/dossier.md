# Scene dossier `bank_008`

- instances: 9; distinct units: 9
- offsets: 0xa3480..0xa45c2
- classes: ui-string=9
- confidence: static scene-bank/offset grouping; speaker/listener unresolved unless listed; see `build/tr/rewrite/unresolved.tsv`
- bank stride: raw 0x12600 (32 sectors) = 0x10000 user bytes; scene index = raw_offset // 0x12600

## Translation context (JP -> current EN)

| order | instance | offset | class | unit | JP (pristine) | legacy EN | speaker |
|---:|---|---|---|---|---|---|---|
| 1 | i_16565_a3480 | 0xa3480 | ui-string | u_65f46d5011da | わかちゃん　　 | Waka | unknown |
| 2 | i_16566_a348f | 0xa348f | ui-string | u_8482f00d2161 | うりちゃん　　 | Uri | unknown |
| 3 | i_16567_a349e | 0xa349e | ui-string | u_e059fa105fed | おかちゃん　　 | Oka | unknown |
| 4 | i_16568_a34ad | 0xa34ad | ui-string | u_b6f47c6c8f97 | ながちゃん　　 | Naga | unknown |
| 5 | i_16569_a34bc | 0xa34bc | ui-string | u_fa4aa3b4ab6c | さんちゃん　　 | San | unknown |
| 6 | i_16570_a34cb | 0xa34cb | ui-string | u_e3a25128c0d7 | よんちゃん　　 | Yon | unknown |
| 7 | i_16571_a34da | 0xa34da | ui-string | u_d8827204dff2 | ごんちゃん　　 | Gon | unknown |
| 8 | i_16572_a45b6 | 0xa45b6 | ui-string | u_231100596c0b | 逃げる | Flee | unknown |
| 9 | i_16573_a45c2 | 0xa45c2 | ui-string | u_ee03f2e69253 | 影の戦士 | Shadow | unknown |

## Neighbor chains

- `i_16565_a3480` (0xa3480): prev `-` -> this `u_65f46d5011da` -> next `u_8482f00d2161`
- `i_16566_a348f` (0xa348f): prev `u_65f46d5011da` -> this `u_8482f00d2161` -> next `u_e059fa105fed`
- `i_16567_a349e` (0xa349e): prev `u_8482f00d2161` -> this `u_e059fa105fed` -> next `u_b6f47c6c8f97`
- `i_16568_a34ad` (0xa34ad): prev `u_e059fa105fed` -> this `u_b6f47c6c8f97` -> next `u_fa4aa3b4ab6c`
- `i_16569_a34bc` (0xa34bc): prev `u_b6f47c6c8f97` -> this `u_fa4aa3b4ab6c` -> next `u_e3a25128c0d7`
- `i_16570_a34cb` (0xa34cb): prev `u_fa4aa3b4ab6c` -> this `u_e3a25128c0d7` -> next `u_d8827204dff2`
- `i_16571_a34da` (0xa34da): prev `u_e3a25128c0d7` -> this `u_d8827204dff2` -> next `u_231100596c0b`
- `i_16572_a45b6` (0xa45b6): prev `u_d8827204dff2` -> this `u_231100596c0b` -> next `u_ee03f2e69253`
- `i_16573_a45c2` (0xa45c2): prev `u_231100596c0b` -> this `u_ee03f2e69253` -> next `-`

