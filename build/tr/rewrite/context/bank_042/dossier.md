# Scene dossier `bank_042`

- instances: 8; distinct units: 8
- offsets: 0x307ccc..0x307d5e
- classes: markerless-plain=8
- confidence: static scene-bank/offset grouping; speaker/listener unresolved unless listed; see `build/tr/rewrite/unresolved.tsv`
- bank stride: raw 0x12600 (32 sectors) = 0x10000 user bytes; scene index = raw_offset // 0x12600

## Translation context (JP -> current EN)

| order | instance | offset | class | unit | JP (pristine) | legacy EN | speaker |
|---:|---|---|---|---|---|---|---|
| 1 | i_07851_307ccc | 0x307ccc | markerless-plain | u_7b10131747f7 | ＠·10·は\n念波を使った | @[10] used\nPsi.[1B] | unknown |
| 2 | i_07852_307cdc | 0x307cdc | markerless-plain | u_f0ccd9053021 | なんと\n＠·11·を\nみつけた | Found @[11]![1B] | unknown |
| 3 | i_07853_307ceb | 0x307ceb | markerless-plain | u_a4c86a2af35f | ＠·10·は\n＠·11·を\n手に入れた | @[10] obtained\n@[11]![1B] | unknown |
| 4 | i_07854_307cfe | 0x307cfe | markerless-plain | u_db1f62fcca11 | ＠·10·が\n＠·11·を\n＠·12·の道具袋に入れた | @[10] put\n@[11] into\n@[12]'s bag[1B] | unknown |
| 5 | i_07855_307d19 | 0x307d19 | markerless-plain | u_158bfd715ecb | ＠·12·は\n＠·11·を\n手に入れた | @[12] got\n@[11].[1B] | unknown |
| 6 | i_07856_307d2c | 0x307d2c | markerless-plain | u_c9ecc52f1061 | しかし{1A}＠·10·は\n持ち物がいっぱいで\n＠·11·をとる事ができない | But @[10]'s bag is\nfull, so @[11] can't\nbe taken.[1B] | unknown |
| 7 | i_07857_307d4f | 0x307d4f | markerless-plain | u_261fe13a57c2 | ＠Ｍは\n＠·11·を使った | @M used @[11] | unknown |
| 8 | i_07858_307d5e | 0x307d5e | markerless-plain | u_c1587e7fe4ed | すると\n目の前に船が{1A}現われた | Then a ship appeared. | unknown |

## Neighbor chains

- `i_07851_307ccc` (0x307ccc): prev `-` -> this `u_7b10131747f7` -> next `u_f0ccd9053021`
- `i_07852_307cdc` (0x307cdc): prev `u_7b10131747f7` -> this `u_f0ccd9053021` -> next `u_a4c86a2af35f`
- `i_07853_307ceb` (0x307ceb): prev `u_f0ccd9053021` -> this `u_a4c86a2af35f` -> next `u_db1f62fcca11`
- `i_07854_307cfe` (0x307cfe): prev `u_a4c86a2af35f` -> this `u_db1f62fcca11` -> next `u_158bfd715ecb`
- `i_07855_307d19` (0x307d19): prev `u_db1f62fcca11` -> this `u_158bfd715ecb` -> next `u_c9ecc52f1061`
- `i_07856_307d2c` (0x307d2c): prev `u_158bfd715ecb` -> this `u_c9ecc52f1061` -> next `u_261fe13a57c2`
- `i_07857_307d4f` (0x307d4f): prev `u_c9ecc52f1061` -> this `u_261fe13a57c2` -> next `u_c1587e7fe4ed`
- `i_07858_307d5e` (0x307d5e): prev `u_261fe13a57c2` -> this `u_c1587e7fe4ed` -> next `-`

