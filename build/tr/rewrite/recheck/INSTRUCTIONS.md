# Line check: does the English still say what the Japanese says?

You are checking the English script of a 1990s Japanese console RPG. Each pack row has a number, the Japanese, and the English.
Rows are in disc order, so neighbours are often from the same scene and help with context.

The standard is "same content and context", not word for word. Rewording and tightening to save space is wanted. Flag a row only when
a player would learn something different, or would miss something the Japanese tells them.

Flag:
- MISSING: a fact, instruction, name, place, number, condition, reason or whole sentence is gone.
- WRONG: the English says something the Japanese does not say: wrong meaning, opposite, wrong direction or number, wrong person doing it,
  question turned into statement, wrong speaker attitude (a threat made friendly).
- NAME: a name does not match `names.tsv`, or is cut or abbreviated.
- UNCLEAR: the English is so clipped or garbled that a player could not follow it.

Do not flag: style, tone nuances, dropped filler (ね, よ, まあ, hesitation), repeated words, line layout, honorifics, or a wording you would
just prefer differently. If the Japanese is itself unclear, do not flag.

Markup, not text: `\n` line break, `{1A}` space/soft break, `{1B}` or `[1B]` end mark, `{1E}` new page. `@[10]`..`@[17]` and `＠·10·`..`＠·17·` are
the same filled-in names or numbers (mapping is by number); `@M @D @Q @S` = `＠Ｍ ＠Ｄ ＠Ｑ ＠Ｓ` = party members. `·11··10·` style digits are digits.
The Japanese is mostly kana, so think about which word is meant before flagging.

Read every row one by one. Do not write a script to judge rows, and do not sample.

Output: one file, tab-separated, one line for EVERY row in the pack, in order, no header:
    n<TAB>OK
    n<TAB>MISSING|WRONG|NAME|UNCLEAR<TAB>high|low<TAB>what is lost or wrong, in one short sentence<TAB>suggested English, about as short as the current one
`high` = you are sure and a player would be misled or miss real information. `low` = minor or unsure.
