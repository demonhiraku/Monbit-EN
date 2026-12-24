# Scene dossier `bank_190`

- instances: 16; distinct units: 16
- offsets: 0xda5584..0xda55f7
- classes: fullscan-candidate=1, ui-string=15
- confidence: static scene-bank/offset grouping; speaker/listener unresolved unless listed; see `build/tr/rewrite/unresolved.tsv`
- bank stride: raw 0x12600 (32 sectors) = 0x10000 user bytes; scene index = raw_offset // 0x12600

## Translation context (JP -> current EN)

| order | instance | offset | class | unit | JP (pristine) | legacy EN | speaker |
|---:|---|---|---|---|---|---|---|
| 1 | i_57721_da5584 | 0xda5584 | fullscan-candidate | u_6796239673ce | トビー |  | unknown |
| 2 | i_18005_da558b | 0xda558b | ui-string | u_3057bbf6ade1 | トモホン | Tomohon | unknown |
| 3 | i_18006_da5594 | 0xda5594 | ui-string | u_2946bb2d3544 | 旅の少年 | Wanderer | unknown |
| 4 | i_18007_da559d | 0xda559d | ui-string | u_90e57b41f0f8 | 勇者のバーサン | Hero's Barzan | unknown |
| 5 | i_18008_da55ac | 0xda55ac | ui-string | u_7925ac129c9b | オンアダ | Onada | unknown |
| 6 | i_57722_da55b5 | 0xda55b5 | ui-string | u_9306530b48ac | ツノ |  | unknown |
| 7 | i_57723_da55ba | 0xda55ba | ui-string | u_9ee67bd63cba | ツメ |  | unknown |
| 8 | i_18009_da55bf | 0xda55bf | ui-string | u_13bd9c8df1db | かみつき | Bite | unknown |
| 9 | i_57724_da55c8 | 0xda55c8 | ui-string | u_9dc0bd2d5b54 | パンチ |  | unknown |
| 10 | i_57725_da55cf | 0xda55cf | ui-string | u_e97aa2bff454 | しっぽ |  | unknown |
| 11 | i_57726_da55d6 | 0xda55d6 | ui-string | u_951dc6e009f3 | キック |  | unknown |
| 12 | i_18010_da55dd | 0xda55dd | ui-string | u_60d9b0638dfe | 攻撃力 | Atk | unknown |
| 13 | i_18011_da55e4 | 0xda55e4 | ui-string | u_2557c1078773 | 防御力 | DefPwr | unknown |
| 14 | i_18012_da55eb | 0xda55eb | ui-string | u_037b0f62d5bf | 素早さ | Speed | unknown |
| 15 | i_57727_da55f2 | 0xda55f2 | ui-string | u_c317455a1041 | ＨＰ |  | unknown |
| 16 | i_57728_da55f7 | 0xda55f7 | ui-string | u_a8eb37969631 | ＭＰ |  | unknown |

## Neighbor chains

- `i_57721_da5584` (0xda5584): prev `-` -> this `u_6796239673ce` -> next `u_3057bbf6ade1`
- `i_18005_da558b` (0xda558b): prev `u_6796239673ce` -> this `u_3057bbf6ade1` -> next `u_2946bb2d3544`
- `i_18006_da5594` (0xda5594): prev `u_3057bbf6ade1` -> this `u_2946bb2d3544` -> next `u_90e57b41f0f8`
- `i_18007_da559d` (0xda559d): prev `u_2946bb2d3544` -> this `u_90e57b41f0f8` -> next `u_7925ac129c9b`
- `i_18008_da55ac` (0xda55ac): prev `u_90e57b41f0f8` -> this `u_7925ac129c9b` -> next `u_9306530b48ac`
- `i_57722_da55b5` (0xda55b5): prev `u_7925ac129c9b` -> this `u_9306530b48ac` -> next `u_9ee67bd63cba`
- `i_57723_da55ba` (0xda55ba): prev `u_9306530b48ac` -> this `u_9ee67bd63cba` -> next `u_13bd9c8df1db`
- `i_18009_da55bf` (0xda55bf): prev `u_9ee67bd63cba` -> this `u_13bd9c8df1db` -> next `u_9dc0bd2d5b54`
- `i_57724_da55c8` (0xda55c8): prev `u_13bd9c8df1db` -> this `u_9dc0bd2d5b54` -> next `u_e97aa2bff454`
- `i_57725_da55cf` (0xda55cf): prev `u_9dc0bd2d5b54` -> this `u_e97aa2bff454` -> next `u_951dc6e009f3`
- `i_57726_da55d6` (0xda55d6): prev `u_e97aa2bff454` -> this `u_951dc6e009f3` -> next `u_60d9b0638dfe`
- `i_18010_da55dd` (0xda55dd): prev `u_951dc6e009f3` -> this `u_60d9b0638dfe` -> next `u_2557c1078773`
- `i_18011_da55e4` (0xda55e4): prev `u_60d9b0638dfe` -> this `u_2557c1078773` -> next `u_037b0f62d5bf`
- `i_18012_da55eb` (0xda55eb): prev `u_2557c1078773` -> this `u_037b0f62d5bf` -> next `u_c317455a1041`
- `i_57727_da55f2` (0xda55f2): prev `u_037b0f62d5bf` -> this `u_c317455a1041` -> next `u_a8eb37969631`
- `i_57728_da55f7` (0xda55f7): prev `u_c317455a1041` -> this `u_a8eb37969631` -> next `-`

