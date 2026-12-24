# Scene dossier `bank_089`

- instances: 14; distinct units: 14
- offsets: 0x6676c0..0x6678cd
- classes: dialogue=8, markerless-plain=6
- confidence: static scene-bank/offset grouping; speaker/listener unresolved unless listed; see `build/tr/rewrite/unresolved.tsv`
- bank stride: raw 0x12600 (32 sectors) = 0x10000 user bytes; scene index = raw_offset // 0x12600

## Translation context (JP -> current EN)

| order | instance | offset | class | unit | JP (pristine) | legacy EN | speaker |
|---:|---|---|---|---|---|---|---|
| 1 | i_00704_6676c0 | 0x6676c0 | dialogue | u_756c5b52a9c3 | 言っちゃったものは{1A}もうタダでも\n{1A}しょうがないのねん{1B}{1A}温泉入る？\n{1A} | Even if it's already free,\nI can't help it, can I bathe? | unknown |
| 2 | i_00705_6676ea | 0x6676ea | dialogue | u_d84af3b35e93 | タダでもイヤなんてガメツイのねん\n{1A}よっぽど{1A}お金残してるんでしょ？\n{1A}よ{1B}{1A}にくいよ{1A}このお金持ち{1B} | Free and hated. Stingy.\nKept lots of cash, right?\nHate you, rich guy. | unknown |
| 3 | i_02308_667723 | 0x667723 | dialogue | u_20405cd455a7 | どう{1A}いいお湯だったでしょ？\n{1A}え？{1A}ＨＰは回復したけどＭＰが…\n{1A}ぜいたく言っちゃいけないのねん | That was a nice hot bath,\nwasn't it? Huh? HP's back,\nbut MP... Can't be greedy. | unknown |
| 4 | i_02309_66775f | 0x66775f | dialogue | u_58aeb72f3db4 | ぜいたくは{1A}ビンボーの敵なのねん\n{1A}がまんすることも{1A}大切なのよん{1B}\n{1A}弟に会ったら{1A}よろしくなのねん{1B} | Greed is the enemy of the\npoor. Patience matters too.\nSay hi to my brother for me. | unknown |
| 5 | i_00706_66779a | 0x66779a | dialogue | u_6838fdbfcd9a | ひゃあ{1A}人が来るなんて\n{1A}とっても{1A}お久しぶりなのねん{1B}\n{1A}ここは{1A}温泉の島なのよん{1B} | Can't believe someone came.\nIt's been very long.\nThis is a hot spring island. | unknown |
| 6 | i_00707_6677cd | 0x6677cd | dialogue | u_db8cffeddf55 | 弟と二人で{1A}住んでたんだけど\n{1A}ビンボーは{1A}いやだと言って\n{1A}旅に出ちゃったのねん{1B} | I lived there with my\nbrother, but he hated being\npoor and left on a trip | unknown |
| 7 | i_00708_667800 | 0x667800 | dialogue | u_9a7c71444a9e | 旅の疲れには{1A}温泉が一番{1B}\n{1A}ぜひ{1A}入ってくといいのねん\n{1A}入浴料は…んーと{1A}んーと… | Hot springs are best for\ntravel fatigue. Do come in.\nThe fee is... um... um... | unknown |
| 8 | i_00709_667839 | 0x667839 | dialogue | u_fc31f2b487ca | 久しぶりの人で{1A}うれしいから\n{1A}タダにしちゃうのねん{1B}{1B}{1A}あれ…\n{1A}だから{1A}ビンボーなのかしら？ | Long time no see, so it's\nfree. Huh... is that why I'm\nbroke? | unknown |
| 9 | i_10882_66786e | 0x66786e | markerless-plain | u_7b10131747f7 | ＠·10·は\n念波を使った | @[10] used\nPsi.[1B] | unknown |
| 10 | i_10883_66787e | 0x66787e | markerless-plain | u_582149049a11 | なんと\n＠·11·をみつけた | Found\n@[11] | unknown |
| 11 | i_10884_66788c | 0x66788c | markerless-plain | u_a4c86a2af35f | ＠·10·は\n＠·11·を\n手に入れた | @[10] obtained\n@[11]![1B] | unknown |
| 12 | i_10885_66789f | 0x66789f | markerless-plain | u_db1f62fcca11 | ＠·10·が\n＠·11·を\n＠·12·の道具袋に入れた | @[10] put\n@[11] into\n@[12]'s bag[1B] | unknown |
| 13 | i_10886_6678ba | 0x6678ba | markerless-plain | u_158bfd715ecb | ＠·12·は\n＠·11·を\n手に入れた | @[12] got\n@[11].[1B] | unknown |
| 14 | i_10887_6678cd | 0x6678cd | markerless-plain | u_c9ecc52f1061 | しかし{1A}＠·10·は\n持ち物がいっぱいで\n＠·11·をとる事ができない | But @[10]'s bag is\nfull, so @[11] can't\nbe taken.[1B] | unknown |

## Neighbor chains

- `i_00704_6676c0` (0x6676c0): prev `-` -> this `u_756c5b52a9c3` -> next `u_d84af3b35e93`
- `i_00705_6676ea` (0x6676ea): prev `u_756c5b52a9c3` -> this `u_d84af3b35e93` -> next `u_20405cd455a7`
- `i_02308_667723` (0x667723): prev `u_d84af3b35e93` -> this `u_20405cd455a7` -> next `u_58aeb72f3db4`
- `i_02309_66775f` (0x66775f): prev `u_20405cd455a7` -> this `u_58aeb72f3db4` -> next `u_6838fdbfcd9a`
- `i_00706_66779a` (0x66779a): prev `u_58aeb72f3db4` -> this `u_6838fdbfcd9a` -> next `u_db8cffeddf55`
- `i_00707_6677cd` (0x6677cd): prev `u_6838fdbfcd9a` -> this `u_db8cffeddf55` -> next `u_9a7c71444a9e`
- `i_00708_667800` (0x667800): prev `u_db8cffeddf55` -> this `u_9a7c71444a9e` -> next `u_fc31f2b487ca`
- `i_00709_667839` (0x667839): prev `u_9a7c71444a9e` -> this `u_fc31f2b487ca` -> next `u_7b10131747f7`
- `i_10882_66786e` (0x66786e): prev `u_fc31f2b487ca` -> this `u_7b10131747f7` -> next `u_582149049a11`
- `i_10883_66787e` (0x66787e): prev `u_7b10131747f7` -> this `u_582149049a11` -> next `u_a4c86a2af35f`
- `i_10884_66788c` (0x66788c): prev `u_582149049a11` -> this `u_a4c86a2af35f` -> next `u_db1f62fcca11`
- `i_10885_66789f` (0x66789f): prev `u_a4c86a2af35f` -> this `u_db1f62fcca11` -> next `u_158bfd715ecb`
- `i_10886_6678ba` (0x6678ba): prev `u_db1f62fcca11` -> this `u_158bfd715ecb` -> next `u_c9ecc52f1061`
- `i_10887_6678cd` (0x6678cd): prev `u_158bfd715ecb` -> this `u_c9ecc52f1061` -> next `-`

