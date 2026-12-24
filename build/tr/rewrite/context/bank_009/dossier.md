# Scene dossier `bank_009`

- instances: 24; distinct units: 24
- offsets: 0xb5d34..0xb6ca8
- classes: fullscan-candidate=1, record=1, ui-string=22
- confidence: static scene-bank/offset grouping; speaker/listener unresolved unless listed; see `build/tr/rewrite/unresolved.tsv`
- bank stride: raw 0x12600 (32 sectors) = 0x10000 user bytes; scene index = raw_offset // 0x12600

## Translation context (JP -> current EN)

| order | instance | offset | class | unit | JP (pristine) | legacy EN | speaker |
|---:|---|---|---|---|---|---|---|
| 1 | i_57738_b5d34 | 0xb5d34 | fullscan-candidate | u_6796239673ce | トビー |  | unknown |
| 2 | i_16574_b5d3b | 0xb5d3b | ui-string | u_3057bbf6ade1 | トモホン | Tomohon | unknown |
| 3 | i_16575_b5d44 | 0xb5d44 | ui-string | u_2946bb2d3544 | 旅の少年 | Wanderer | unknown |
| 4 | i_16576_b5d4d | 0xb5d4d | ui-string | u_90e57b41f0f8 | 勇者のバーサン | Hero's Barzan | unknown |
| 5 | i_16577_b5d5c | 0xb5d5c | ui-string | u_7925ac129c9b | オンアダ | Onada | unknown |
| 6 | i_57108_b5d65 | 0xb5d65 | ui-string | u_9306530b48ac | ツノ |  | unknown |
| 7 | i_57109_b5d6a | 0xb5d6a | ui-string | u_9ee67bd63cba | ツメ |  | unknown |
| 8 | i_16578_b5d6f | 0xb5d6f | ui-string | u_13bd9c8df1db | かみつき | Bite | unknown |
| 9 | i_57110_b5d78 | 0xb5d78 | ui-string | u_9dc0bd2d5b54 | パンチ |  | unknown |
| 10 | i_57111_b5d7f | 0xb5d7f | ui-string | u_e97aa2bff454 | しっぽ |  | unknown |
| 11 | i_57112_b5d86 | 0xb5d86 | ui-string | u_951dc6e009f3 | キック |  | unknown |
| 12 | i_16579_b5d8d | 0xb5d8d | ui-string | u_60d9b0638dfe | 攻撃力 | Atk | unknown |
| 13 | i_16580_b5d94 | 0xb5d94 | ui-string | u_2557c1078773 | 防御力 | DefPwr | unknown |
| 14 | i_16581_b5d9b | 0xb5d9b | ui-string | u_037b0f62d5bf | 素早さ | Speed | unknown |
| 15 | i_57113_b5da2 | 0xb5da2 | ui-string | u_c317455a1041 | ＨＰ |  | unknown |
| 16 | i_57114_b5da7 | 0xb5da7 | ui-string | u_a8eb37969631 | ＭＰ |  | unknown |
| 17 | i_18030_b6ac4 | 0xb6ac4 | record | u_7b245bccb8db | 印の輪　 | Signet | unknown |
| 18 | i_16582_b6acd | 0xb6acd | ui-string | u_821e287c6570 | ユーアの印 | Yua's Seal | unknown |
| 19 | i_16583_b6ad8 | 0xb6ad8 | ui-string | u_0fc151d09611 | カリアの印 | Karia Seal | unknown |
| 20 | i_16584_b6ae3 | 0xb6ae3 | ui-string | u_07436eee34e6 | シーアの印 | Shia Seal | unknown |
| 21 | i_16585_b6aee | 0xb6aee | ui-string | u_bf83d5347371 | アメリの印 | Ameri Seal | unknown |
| 22 | i_16586_b6af9 | 0xb6af9 | ui-string | u_d3f2703d11ac | オースの印 | Aus's Seal | unknown |
| 23 | i_16587_b6c9d | 0xb6c9d | ui-string | u_6640e4a39293 | メッセージ | Message | unknown |
| 24 | i_16588_b6ca8 | 0xb6ca8 | ui-string | u_77a668549022 | 世界地図 | World Map | unknown |

## Neighbor chains

- `i_57738_b5d34` (0xb5d34): prev `-` -> this `u_6796239673ce` -> next `u_3057bbf6ade1`
- `i_16574_b5d3b` (0xb5d3b): prev `u_6796239673ce` -> this `u_3057bbf6ade1` -> next `u_2946bb2d3544`
- `i_16575_b5d44` (0xb5d44): prev `u_3057bbf6ade1` -> this `u_2946bb2d3544` -> next `u_90e57b41f0f8`
- `i_16576_b5d4d` (0xb5d4d): prev `u_2946bb2d3544` -> this `u_90e57b41f0f8` -> next `u_7925ac129c9b`
- `i_16577_b5d5c` (0xb5d5c): prev `u_90e57b41f0f8` -> this `u_7925ac129c9b` -> next `u_9306530b48ac`
- `i_57108_b5d65` (0xb5d65): prev `u_7925ac129c9b` -> this `u_9306530b48ac` -> next `u_9ee67bd63cba`
- `i_57109_b5d6a` (0xb5d6a): prev `u_9306530b48ac` -> this `u_9ee67bd63cba` -> next `u_13bd9c8df1db`
- `i_16578_b5d6f` (0xb5d6f): prev `u_9ee67bd63cba` -> this `u_13bd9c8df1db` -> next `u_9dc0bd2d5b54`
- `i_57110_b5d78` (0xb5d78): prev `u_13bd9c8df1db` -> this `u_9dc0bd2d5b54` -> next `u_e97aa2bff454`
- `i_57111_b5d7f` (0xb5d7f): prev `u_9dc0bd2d5b54` -> this `u_e97aa2bff454` -> next `u_951dc6e009f3`
- `i_57112_b5d86` (0xb5d86): prev `u_e97aa2bff454` -> this `u_951dc6e009f3` -> next `u_60d9b0638dfe`
- `i_16579_b5d8d` (0xb5d8d): prev `u_951dc6e009f3` -> this `u_60d9b0638dfe` -> next `u_2557c1078773`
- `i_16580_b5d94` (0xb5d94): prev `u_60d9b0638dfe` -> this `u_2557c1078773` -> next `u_037b0f62d5bf`
- `i_16581_b5d9b` (0xb5d9b): prev `u_2557c1078773` -> this `u_037b0f62d5bf` -> next `u_c317455a1041`
- `i_57113_b5da2` (0xb5da2): prev `u_037b0f62d5bf` -> this `u_c317455a1041` -> next `u_a8eb37969631`
- `i_57114_b5da7` (0xb5da7): prev `u_c317455a1041` -> this `u_a8eb37969631` -> next `u_7b245bccb8db`
- `i_16582_b6acd` (0xb6acd): prev `u_7b245bccb8db` -> this `u_821e287c6570` -> next `u_0fc151d09611`
- `i_16583_b6ad8` (0xb6ad8): prev `u_821e287c6570` -> this `u_0fc151d09611` -> next `u_07436eee34e6`
- `i_16584_b6ae3` (0xb6ae3): prev `u_0fc151d09611` -> this `u_07436eee34e6` -> next `u_bf83d5347371`
- `i_16585_b6aee` (0xb6aee): prev `u_07436eee34e6` -> this `u_bf83d5347371` -> next `u_d3f2703d11ac`
- `i_16586_b6af9` (0xb6af9): prev `u_bf83d5347371` -> this `u_d3f2703d11ac` -> next `u_6640e4a39293`
- `i_16587_b6c9d` (0xb6c9d): prev `u_d3f2703d11ac` -> this `u_6640e4a39293` -> next `u_77a668549022`
- `i_16588_b6ca8` (0xb6ca8): prev `u_6640e4a39293` -> this `u_77a668549022` -> next `-`

