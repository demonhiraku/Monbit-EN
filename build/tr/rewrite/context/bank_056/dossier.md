# Scene dossier `bank_056`

- instances: 6; distinct units: 6
- offsets: 0x409391..0x4093f5
- classes: markerless-plain=6
- confidence: static scene-bank/offset grouping; speaker/listener unresolved unless listed; see `build/tr/rewrite/unresolved.tsv`
- bank stride: raw 0x12600 (32 sectors) = 0x10000 user bytes; scene index = raw_offset // 0x12600

## Translation context (JP -> current EN)

| order | instance | offset | class | unit | JP (pristine) | legacy EN | speaker |
|---:|---|---|---|---|---|---|---|
| 1 | i_08573_409391 | 0x409391 | markerless-plain | u_7b10131747f7 | ＠·10·は\n念波を使った | @[10] used\nPsi.[1B] | unknown |
| 2 | i_08574_4093a1 | 0x4093a1 | markerless-plain | u_aac605a693d9 | 宝箱には＠·11·が\n入っていた | @[11] was in the\nchest[1B] | unknown |
| 3 | i_08575_4093b4 | 0x4093b4 | markerless-plain | u_a4c86a2af35f | ＠·10·は\n＠·11·を\n手に入れた | @[10] obtained\n@[11]![1B] | unknown |
| 4 | i_08576_4093c7 | 0x4093c7 | markerless-plain | u_db1f62fcca11 | ＠·10·が\n＠·11·を\n＠·12·の道具袋に入れた | @[10] put\n@[11] into\n@[12]'s bag[1B] | unknown |
| 5 | i_08577_4093e2 | 0x4093e2 | markerless-plain | u_158bfd715ecb | ＠·12·は\n＠·11·を\n手に入れた | @[12] got\n@[11].[1B] | unknown |
| 6 | i_08578_4093f5 | 0x4093f5 | markerless-plain | u_c9ecc52f1061 | しかし{1A}＠·10·は\n持ち物がいっぱいで\n＠·11·をとる事ができない | But @[10]'s bag is\nfull, so @[11] can't\nbe taken.[1B] | unknown |

## Neighbor chains

- `i_08573_409391` (0x409391): prev `-` -> this `u_7b10131747f7` -> next `u_aac605a693d9`
- `i_08574_4093a1` (0x4093a1): prev `u_7b10131747f7` -> this `u_aac605a693d9` -> next `u_a4c86a2af35f`
- `i_08575_4093b4` (0x4093b4): prev `u_aac605a693d9` -> this `u_a4c86a2af35f` -> next `u_db1f62fcca11`
- `i_08576_4093c7` (0x4093c7): prev `u_a4c86a2af35f` -> this `u_db1f62fcca11` -> next `u_158bfd715ecb`
- `i_08577_4093e2` (0x4093e2): prev `u_db1f62fcca11` -> this `u_158bfd715ecb` -> next `u_c9ecc52f1061`
- `i_08578_4093f5` (0x4093f5): prev `u_158bfd715ecb` -> this `u_c9ecc52f1061` -> next `-`

