# Scene dossier `bank_032`

- instances: 9; distinct units: 9
- offsets: 0x250378..0x2504bf
- classes: markerless-plain=8, record=1
- confidence: static scene-bank/offset grouping; speaker/listener unresolved unless listed; see `build/tr/rewrite/unresolved.tsv`
- bank stride: raw 0x12600 (32 sectors) = 0x10000 user bytes; scene index = raw_offset // 0x12600

## Translation context (JP -> current EN)

| order | instance | offset | class | unit | JP (pristine) | legacy EN | speaker |
|---:|---|---|---|---|---|---|---|
| 1 | i_57220_250378 | 0x250378 | markerless-plain | u_85e15969098f | ＊＊{1A}警告{1B}{1B}{1A}＊＊\nバックアップＲＡＭが\n初期化されていません{1B}\n一度リセットして\nバックアップＲＡＭを初期化してから\nゲームをスタートして下さい |  | unknown |
| 2 | i_07754_2503d8 | 0x2503d8 | markerless-plain | u_33172218104d | ＊＊{1A}警告{1B}{1B}{1A}＊＊\nファイルをセーブする\n容量が足りません{1B}\n一度リセットして\nいらないファイルを消してから\nゲームをスタートして下さい | **WARNING** Not enough\nspace to save. Please\nreset, delete unnecessary\n{1E}\nfiles, and then start the\ngame. | unknown |
| 3 | i_07755_25042b | 0x25042b | markerless-plain | u_93e603556871 | ロードするファイルを\n選んでください | Choose the file\nto load | unknown |
| 4 | i_18059_250440 | 0x250440 | record | u_aa4728ea37ff | 少々お待ちください | Please wait. | unknown |
| 5 | i_07756_25044d | 0x25044d | markerless-plain | u_14886af62748 | ロードしました | Loaded | unknown |
| 6 | i_07757_250456 | 0x250456 | markerless-plain | u_05567d8f25e0 | ロードできません | Cannot load | unknown |
| 7 | i_07758_250460 | 0x250460 | markerless-plain | u_bfe544d0add1 | その後\n不安と恐怖の支配する\n暗黒の時は{1A}流れた | Thus the dark age\nof fear and dread\ncame to pass. | unknown |
| 8 | i_07759_250484 | 0x250484 | markerless-plain | u_162e827e5e94 | だが{1A}世界の人々は{1A}いつか\nいつの日にか{1A}邪悪の魔族を倒し\n平和の時を{1A}とり戻してくれる | But the people of the world\nwill one day defeat the evil\ndemons and restore peace. | unknown |
| 9 | i_07760_2504bf | 0x2504bf | markerless-plain | u_32621349fd0e | 大いなる人が{1A}現れることを信じ\n希望の灯を{1A}失うことは無かった\nそして{1A}今… | They never lost hope,\nbelieving a great one\nwould come. And now... | unknown |

## Neighbor chains

- `i_57220_250378` (0x250378): prev `-` -> this `u_85e15969098f` -> next `u_33172218104d`
- `i_07754_2503d8` (0x2503d8): prev `u_85e15969098f` -> this `u_33172218104d` -> next `u_93e603556871`
- `i_07755_25042b` (0x25042b): prev `u_33172218104d` -> this `u_93e603556871` -> next `u_aa4728ea37ff`
- `i_07756_25044d` (0x25044d): prev `u_aa4728ea37ff` -> this `u_14886af62748` -> next `u_05567d8f25e0`
- `i_07757_250456` (0x250456): prev `u_14886af62748` -> this `u_05567d8f25e0` -> next `u_bfe544d0add1`
- `i_07758_250460` (0x250460): prev `u_05567d8f25e0` -> this `u_bfe544d0add1` -> next `u_162e827e5e94`
- `i_07759_250484` (0x250484): prev `u_bfe544d0add1` -> this `u_162e827e5e94` -> next `u_32621349fd0e`
- `i_07760_2504bf` (0x2504bf): prev `u_162e827e5e94` -> this `u_32621349fd0e` -> next `-`

