# Scene dossier `bank_161`

- instances: 16; distinct units: 16
- offsets: 0xb90784..0xb907f7
- classes: fullscan-candidate=1, ui-string=15
- confidence: static scene-bank/offset grouping; speaker/listener unresolved unless listed; see `build/tr/rewrite/unresolved.tsv`
- bank stride: raw 0x12600 (32 sectors) = 0x10000 user bytes; scene index = raw_offset // 0x12600

## Translation context (JP -> current EN)

| order | instance | offset | class | unit | JP (pristine) | legacy EN | speaker |
|---:|---|---|---|---|---|---|---|
| 1 | i_57657_b90784 | 0xb90784 | fullscan-candidate | u_6796239673ce | トビー |  | unknown |
| 2 | i_17869_b9078b | 0xb9078b | ui-string | u_3057bbf6ade1 | トモホン | Tomohon | unknown |
| 3 | i_17870_b90794 | 0xb90794 | ui-string | u_2946bb2d3544 | 旅の少年 | Wanderer | unknown |
| 4 | i_17871_b9079d | 0xb9079d | ui-string | u_90e57b41f0f8 | 勇者のバーサン | Hero's Barzan | unknown |
| 5 | i_17872_b907ac | 0xb907ac | ui-string | u_7925ac129c9b | オンアダ | Onada | unknown |
| 6 | i_57658_b907b5 | 0xb907b5 | ui-string | u_9306530b48ac | ツノ |  | unknown |
| 7 | i_57659_b907ba | 0xb907ba | ui-string | u_9ee67bd63cba | ツメ |  | unknown |
| 8 | i_17873_b907bf | 0xb907bf | ui-string | u_13bd9c8df1db | かみつき | Bite | unknown |
| 9 | i_57660_b907c8 | 0xb907c8 | ui-string | u_9dc0bd2d5b54 | パンチ |  | unknown |
| 10 | i_57661_b907cf | 0xb907cf | ui-string | u_e97aa2bff454 | しっぽ |  | unknown |
| 11 | i_57662_b907d6 | 0xb907d6 | ui-string | u_951dc6e009f3 | キック |  | unknown |
| 12 | i_17874_b907dd | 0xb907dd | ui-string | u_60d9b0638dfe | 攻撃力 | Atk | unknown |
| 13 | i_17875_b907e4 | 0xb907e4 | ui-string | u_2557c1078773 | 防御力 | DefPwr | unknown |
| 14 | i_17876_b907eb | 0xb907eb | ui-string | u_037b0f62d5bf | 素早さ | Speed | unknown |
| 15 | i_57663_b907f2 | 0xb907f2 | ui-string | u_c317455a1041 | ＨＰ |  | unknown |
| 16 | i_57664_b907f7 | 0xb907f7 | ui-string | u_a8eb37969631 | ＭＰ |  | unknown |

## Neighbor chains

- `i_57657_b90784` (0xb90784): prev `-` -> this `u_6796239673ce` -> next `u_3057bbf6ade1`
- `i_17869_b9078b` (0xb9078b): prev `u_6796239673ce` -> this `u_3057bbf6ade1` -> next `u_2946bb2d3544`
- `i_17870_b90794` (0xb90794): prev `u_3057bbf6ade1` -> this `u_2946bb2d3544` -> next `u_90e57b41f0f8`
- `i_17871_b9079d` (0xb9079d): prev `u_2946bb2d3544` -> this `u_90e57b41f0f8` -> next `u_7925ac129c9b`
- `i_17872_b907ac` (0xb907ac): prev `u_90e57b41f0f8` -> this `u_7925ac129c9b` -> next `u_9306530b48ac`
- `i_57658_b907b5` (0xb907b5): prev `u_7925ac129c9b` -> this `u_9306530b48ac` -> next `u_9ee67bd63cba`
- `i_57659_b907ba` (0xb907ba): prev `u_9306530b48ac` -> this `u_9ee67bd63cba` -> next `u_13bd9c8df1db`
- `i_17873_b907bf` (0xb907bf): prev `u_9ee67bd63cba` -> this `u_13bd9c8df1db` -> next `u_9dc0bd2d5b54`
- `i_57660_b907c8` (0xb907c8): prev `u_13bd9c8df1db` -> this `u_9dc0bd2d5b54` -> next `u_e97aa2bff454`
- `i_57661_b907cf` (0xb907cf): prev `u_9dc0bd2d5b54` -> this `u_e97aa2bff454` -> next `u_951dc6e009f3`
- `i_57662_b907d6` (0xb907d6): prev `u_e97aa2bff454` -> this `u_951dc6e009f3` -> next `u_60d9b0638dfe`
- `i_17874_b907dd` (0xb907dd): prev `u_951dc6e009f3` -> this `u_60d9b0638dfe` -> next `u_2557c1078773`
- `i_17875_b907e4` (0xb907e4): prev `u_60d9b0638dfe` -> this `u_2557c1078773` -> next `u_037b0f62d5bf`
- `i_17876_b907eb` (0xb907eb): prev `u_2557c1078773` -> this `u_037b0f62d5bf` -> next `u_c317455a1041`
- `i_57663_b907f2` (0xb907f2): prev `u_037b0f62d5bf` -> this `u_c317455a1041` -> next `u_a8eb37969631`
- `i_57664_b907f7` (0xb907f7): prev `u_c317455a1041` -> this `u_a8eb37969631` -> next `-`

