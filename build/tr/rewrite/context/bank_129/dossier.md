# Scene dossier `bank_129`

- instances: 19; distinct units: 19
- offsets: 0x944784..0x9468a8
- classes: fullscan-candidate=1, markerless-plain=2, record=1, ui-string=15
- confidence: static scene-bank/offset grouping; speaker/listener unresolved unless listed; see `build/tr/rewrite/unresolved.tsv`
- bank stride: raw 0x12600 (32 sectors) = 0x10000 user bytes; scene index = raw_offset // 0x12600

## Translation context (JP -> current EN)

| order | instance | offset | class | unit | JP (pristine) | legacy EN | speaker |
|---:|---|---|---|---|---|---|---|
| 1 | i_57422_944784 | 0x944784 | fullscan-candidate | u_6796239673ce | トビー |  | unknown |
| 2 | i_17376_94478b | 0x94478b | ui-string | u_3057bbf6ade1 | トモホン | Tomohon | unknown |
| 3 | i_17377_944794 | 0x944794 | ui-string | u_2946bb2d3544 | 旅の少年 | Wanderer | unknown |
| 4 | i_17378_94479d | 0x94479d | ui-string | u_90e57b41f0f8 | 勇者のバーサン | Hero's Barzan | unknown |
| 5 | i_17379_9447ac | 0x9447ac | ui-string | u_7925ac129c9b | オンアダ | Onada | unknown |
| 6 | i_57423_9447b5 | 0x9447b5 | ui-string | u_9306530b48ac | ツノ |  | unknown |
| 7 | i_57424_9447ba | 0x9447ba | ui-string | u_9ee67bd63cba | ツメ |  | unknown |
| 8 | i_17380_9447bf | 0x9447bf | ui-string | u_13bd9c8df1db | かみつき | Bite | unknown |
| 9 | i_57425_9447c8 | 0x9447c8 | ui-string | u_9dc0bd2d5b54 | パンチ |  | unknown |
| 10 | i_57426_9447cf | 0x9447cf | ui-string | u_e97aa2bff454 | しっぽ |  | unknown |
| 11 | i_57427_9447d6 | 0x9447d6 | ui-string | u_951dc6e009f3 | キック |  | unknown |
| 12 | i_17381_9447dd | 0x9447dd | ui-string | u_60d9b0638dfe | 攻撃力 | Atk | unknown |
| 13 | i_17382_9447e4 | 0x9447e4 | ui-string | u_2557c1078773 | 防御力 | DefPwr | unknown |
| 14 | i_17383_9447eb | 0x9447eb | ui-string | u_037b0f62d5bf | 素早さ | Speed | unknown |
| 15 | i_57428_9447f2 | 0x9447f2 | ui-string | u_c317455a1041 | ＨＰ |  | unknown |
| 16 | i_57429_9447f7 | 0x9447f7 | ui-string | u_a8eb37969631 | ＭＰ |  | unknown |
| 17 | i_18201_946873 | 0x946873 | record | u_9273e5c3b87d | 塔の入口には\n邪悪の力により\n結界が{1A}張られている{1B} | Evil power has sealed\nthe tower entrance\nwith a barrier.[1B] | unknown |
| 18 | i_11833_946897 | 0x946897 | markerless-plain | u_a16a2d3656d1 | ＠Ｓは\n＠·11·を{1A}使った | @S used\n@[11][1B] | unknown |
| 19 | i_11834_9468a8 | 0x9468a8 | markerless-plain | u_ae041e7ca0fc | 邪悪の結界を破った | Broke the evil barrier[1B] | unknown |

## Neighbor chains

- `i_57422_944784` (0x944784): prev `-` -> this `u_6796239673ce` -> next `u_3057bbf6ade1`
- `i_17376_94478b` (0x94478b): prev `u_6796239673ce` -> this `u_3057bbf6ade1` -> next `u_2946bb2d3544`
- `i_17377_944794` (0x944794): prev `u_3057bbf6ade1` -> this `u_2946bb2d3544` -> next `u_90e57b41f0f8`
- `i_17378_94479d` (0x94479d): prev `u_2946bb2d3544` -> this `u_90e57b41f0f8` -> next `u_7925ac129c9b`
- `i_17379_9447ac` (0x9447ac): prev `u_90e57b41f0f8` -> this `u_7925ac129c9b` -> next `u_9306530b48ac`
- `i_57423_9447b5` (0x9447b5): prev `u_7925ac129c9b` -> this `u_9306530b48ac` -> next `u_9ee67bd63cba`
- `i_57424_9447ba` (0x9447ba): prev `u_9306530b48ac` -> this `u_9ee67bd63cba` -> next `u_13bd9c8df1db`
- `i_17380_9447bf` (0x9447bf): prev `u_9ee67bd63cba` -> this `u_13bd9c8df1db` -> next `u_9dc0bd2d5b54`
- `i_57425_9447c8` (0x9447c8): prev `u_13bd9c8df1db` -> this `u_9dc0bd2d5b54` -> next `u_e97aa2bff454`
- `i_57426_9447cf` (0x9447cf): prev `u_9dc0bd2d5b54` -> this `u_e97aa2bff454` -> next `u_951dc6e009f3`
- `i_57427_9447d6` (0x9447d6): prev `u_e97aa2bff454` -> this `u_951dc6e009f3` -> next `u_60d9b0638dfe`
- `i_17381_9447dd` (0x9447dd): prev `u_951dc6e009f3` -> this `u_60d9b0638dfe` -> next `u_2557c1078773`
- `i_17382_9447e4` (0x9447e4): prev `u_60d9b0638dfe` -> this `u_2557c1078773` -> next `u_037b0f62d5bf`
- `i_17383_9447eb` (0x9447eb): prev `u_2557c1078773` -> this `u_037b0f62d5bf` -> next `u_c317455a1041`
- `i_57428_9447f2` (0x9447f2): prev `u_037b0f62d5bf` -> this `u_c317455a1041` -> next `u_a8eb37969631`
- `i_57429_9447f7` (0x9447f7): prev `u_c317455a1041` -> this `u_a8eb37969631` -> next `u_9273e5c3b87d`
- `i_11833_946897` (0x946897): prev `u_9273e5c3b87d` -> this `u_a16a2d3656d1` -> next `u_ae041e7ca0fc`
- `i_11834_9468a8` (0x9468a8): prev `u_a16a2d3656d1` -> this `u_ae041e7ca0fc` -> next `-`

