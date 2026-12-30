# The two stages, the page pause, and why a gate must import the writer

Session-33 measurements. `rules.md` keeps a two-line pointer; the detail lives here.

## 1. A page break is a PAUSE, not a reset — so a page must FILL the box

The engine never touches the pen on `0x1E`. Off a line start, the next page's first words are drawn past
the box edge and the break itself prints as one blank cell (measured 2026-12-06, `0x2332B7`: the body read
`gs | and stop Gheel's | ambition.` — only the wrapped tail survived). Consequences:

* `enc_body` (both mirrors: `reinsert.py`, `dte_compress.py`) writes the JP's `0D 1E`, except when the break
  is already at a line start or directly follows another break (that is a deliberate empty page).
* gate **19 `page_sep`** (`build/page_sep_gate.py`) asserts this on the SHIPPED body, and that lines split
  on `0x0D` **only** fit 192 px. It found **192** rows on the pre-fix body while every text-level gate was
  green, because they all split on `0x1E` as well.
* The pause only reads as a page turn because the JP fills the box first: over **675** multi-page records
  the JP's pages are **3 drawn lines**, and **558** of ours are not 3. A page that stops at 1, 2, 4 or 5
  leaves the pause mid-box. Fix pagination in `dte_fit` (it owns `PAGE_LINES`), never in `rewrap_corpus`:
  that attempt reflowed 550/729 rows but `box_budget` rejected the work set (718-line worklist, 40-cell
  lines) and `name_canon` drifted 32 → 34 (a re-wrap split a place name across lines).
* Price a page break with `dte_fit.break_cost(text)` — **1 B** at a line start, **2 B** mid-line. Three
  components used to disagree (1 in `dte_fit`, 1 in `fragment_gate`, 3 in `dte_row_budget`); charging 1 made
  the fitter believe it had a byte it did not, and the writer's extra byte ate the final `！` on 5 rows.

## 2. The text stage and the disc stage are different commands

`rec_assemble.sh` compiles the body. `disc_only_assemble.sh` assembles helpers and re-applies patches but
ships **whatever body it finds**. Edit text, run only the disc, and you get the OLD body with a green pin —
session 33 lost three build cycles to exactly that. Guards now:

* `verify_outputs.py` check **#39 (stage edge)**: the body image must be newer than every text-stage `.py`.
* `pin_artifact.record` **refuses** to pin a disc older than its body; each artifact stores its own mtime
  (one shared timestamp made the `disc < body` test permanently false).
* `pin_artifact.check` compares **disk** mtimes, and `--strict-corpus` (parsed-but-ignored before) requires
  the corpus pin to match the work set.

## 3. A gate must import the writer's function, not re-derive its expectation

`dte_gate` recomputed `want = enc_body(en)` instead of importing `reinsert.strip_line_leads`, so a correct
encoder fix read as a gate failure on 2 rows and cost a build cycle. `patches_gate`, `state_gate` and
`t2_fix` had the same shape: they hardcoded the glyph map at `blob+0x83A`, which the new `.marker` branch
moved. They now LOCATE the record by signature (still requiring exactly one hit inside `$C800-$CCFF`).

## 4. The FILL: capacity is not pagination (session 34)

Measured on the JP image: the box holds **5** content lines (`dte_fit.MAX_LINES`; slot 6 is the
邪帝ギール mask band), but the JP **pauses after 3** — 1190 of its 1203 non-final pages draw 3 lines, 662
of 675 multi-page records. 563 of ours paused somewhere else, so the `0x1E` landed mid-box and the engine
printed it as a blank cell.

* `dte_fit.fill_pages()` re-cuts a **multi-page** record into pages of `FILL = 3` drawn lines, last page
  takes the remainder; a record whose lines fit ONE page loses its `{1E}` (nothing to pause on). One-page
  records are untouched — the JP does not page them either.
* It moves **page breaks only**: no word crosses a line, no line changes width, so `name_canon` and
  `box_budget` cannot move (the reverted `rewrap_corpus` route broke both).
* It runs **after the fit converges** and pays only what the slot can afford: the re-cut body is encoded
  with the shipped dictionary and compared to `src_bytes`, and a re-cut that would spend the byte keeping
  the **pristine end run** is refused. 639 records re-cut, 2 refused for size, 8 for the end run.
* Shipped result: 563 → 10 mismatches (all `cost`), 619 records differ from the old body **in breaks only**,
  `END PUNCT` unchanged at 835.

### 4a. "Draws a row" is one rule, and the writer owns it

`dte_fit.drawn_line()` decides it, and every text-level count must use it: a line-head `{1A}` run is
deleted by `strip_line_leads`; `{1A}`/`{1B}`/`{0D}` markup is dropped by `enc_body`; `[1B]`/`[00]` are
string-end bytes that draw nothing **by themselves** but must NOT truncate a line that still has text
after them. Three variants of getting this wrong in one session (8 records, 42 records, 3 records) each
looked like a gate failure and was a model error. `body-parity` in `selftest_build_tools` now asserts
text-vs-bytes agreement per record, so the next variant fails a check instead of a build.
