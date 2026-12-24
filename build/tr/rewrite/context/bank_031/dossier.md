# Scene dossier `bank_031`

- instances: 16; distinct units: 16
- offsets: 0x23bb84..0x23bbf7
- classes: fullscan-candidate=1, ui-string=15
- confidence: static scene-bank/offset grouping; speaker/listener unresolved unless listed; see `build/tr/rewrite/unresolved.tsv`
- bank stride: raw 0x12600 (32 sectors) = 0x10000 user bytes; scene index = raw_offset // 0x12600

## Translation context (JP -> current EN)

| order | instance | offset | class | unit | JP (pristine) | legacy EN | speaker |
|---:|---|---|---|---|---|---|---|
| 1 | i_57212_23bb84 | 0x23bb84 | fullscan-candidate | u_6796239673ce | トビー |  | unknown |
| 2 | i_16927_23bb8b | 0x23bb8b | ui-string | u_3057bbf6ade1 | トモホン | Tomohon | unknown |
| 3 | i_16928_23bb94 | 0x23bb94 | ui-string | u_2946bb2d3544 | 旅の少年 | Wanderer | unknown |
| 4 | i_16929_23bb9d | 0x23bb9d | ui-string | u_90e57b41f0f8 | 勇者のバーサン | Hero's Barzan | unknown |
| 5 | i_16930_23bbac | 0x23bbac | ui-string | u_7925ac129c9b | オンアダ | Onada | unknown |
| 6 | i_57213_23bbb5 | 0x23bbb5 | ui-string | u_9306530b48ac | ツノ |  | unknown |
| 7 | i_57214_23bbba | 0x23bbba | ui-string | u_9ee67bd63cba | ツメ |  | unknown |
| 8 | i_16931_23bbbf | 0x23bbbf | ui-string | u_13bd9c8df1db | かみつき | Bite | unknown |
| 9 | i_57215_23bbc8 | 0x23bbc8 | ui-string | u_9dc0bd2d5b54 | パンチ |  | unknown |
| 10 | i_57216_23bbcf | 0x23bbcf | ui-string | u_e97aa2bff454 | しっぽ |  | unknown |
| 11 | i_57217_23bbd6 | 0x23bbd6 | ui-string | u_951dc6e009f3 | キック |  | unknown |
| 12 | i_16932_23bbdd | 0x23bbdd | ui-string | u_60d9b0638dfe | 攻撃力 | Atk | unknown |
| 13 | i_16933_23bbe4 | 0x23bbe4 | ui-string | u_2557c1078773 | 防御力 | DefPwr | unknown |
| 14 | i_16934_23bbeb | 0x23bbeb | ui-string | u_037b0f62d5bf | 素早さ | Speed | unknown |
| 15 | i_57218_23bbf2 | 0x23bbf2 | ui-string | u_c317455a1041 | ＨＰ |  | unknown |
| 16 | i_57219_23bbf7 | 0x23bbf7 | ui-string | u_a8eb37969631 | ＭＰ |  | unknown |

## Neighbor chains

- `i_57212_23bb84` (0x23bb84): prev `-` -> this `u_6796239673ce` -> next `u_3057bbf6ade1`
- `i_16927_23bb8b` (0x23bb8b): prev `u_6796239673ce` -> this `u_3057bbf6ade1` -> next `u_2946bb2d3544`
- `i_16928_23bb94` (0x23bb94): prev `u_3057bbf6ade1` -> this `u_2946bb2d3544` -> next `u_90e57b41f0f8`
- `i_16929_23bb9d` (0x23bb9d): prev `u_2946bb2d3544` -> this `u_90e57b41f0f8` -> next `u_7925ac129c9b`
- `i_16930_23bbac` (0x23bbac): prev `u_90e57b41f0f8` -> this `u_7925ac129c9b` -> next `u_9306530b48ac`
- `i_57213_23bbb5` (0x23bbb5): prev `u_7925ac129c9b` -> this `u_9306530b48ac` -> next `u_9ee67bd63cba`
- `i_57214_23bbba` (0x23bbba): prev `u_9306530b48ac` -> this `u_9ee67bd63cba` -> next `u_13bd9c8df1db`
- `i_16931_23bbbf` (0x23bbbf): prev `u_9ee67bd63cba` -> this `u_13bd9c8df1db` -> next `u_9dc0bd2d5b54`
- `i_57215_23bbc8` (0x23bbc8): prev `u_13bd9c8df1db` -> this `u_9dc0bd2d5b54` -> next `u_e97aa2bff454`
- `i_57216_23bbcf` (0x23bbcf): prev `u_9dc0bd2d5b54` -> this `u_e97aa2bff454` -> next `u_951dc6e009f3`
- `i_57217_23bbd6` (0x23bbd6): prev `u_e97aa2bff454` -> this `u_951dc6e009f3` -> next `u_60d9b0638dfe`
- `i_16932_23bbdd` (0x23bbdd): prev `u_951dc6e009f3` -> this `u_60d9b0638dfe` -> next `u_2557c1078773`
- `i_16933_23bbe4` (0x23bbe4): prev `u_60d9b0638dfe` -> this `u_2557c1078773` -> next `u_037b0f62d5bf`
- `i_16934_23bbeb` (0x23bbeb): prev `u_2557c1078773` -> this `u_037b0f62d5bf` -> next `u_c317455a1041`
- `i_57218_23bbf2` (0x23bbf2): prev `u_037b0f62d5bf` -> this `u_c317455a1041` -> next `u_a8eb37969631`
- `i_57219_23bbf7` (0x23bbf7): prev `u_c317455a1041` -> this `u_a8eb37969631` -> next `-`

