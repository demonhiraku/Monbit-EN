#!/usr/bin/env bash
# Recovery build: the same chain as ext_assemble.sh, over the extended corpus PLUS the 763 recovered
# write units. Writes parallel artifacts (t2_en_dte_rec.bin / dte_table_rec.bin / card_dte_rec.pce)
# so neither the release path nor the extended candidate is touched until this passes.
#
# BUILD FREEZE (standing instruction, 2026-11-30 session 13): DO NOT REBUILD until the full translated
# corpus is in. This script is the one that churns message slots + EDC/ECC, so it is frozen too.
#   ALLOW_BUILD=1 bash build/rec_assemble.sh     # bypass once
#   rm build/BUILD_FREEZE                        # lift entirely
if [ -f build/BUILD_FREEZE ] && [ "${ALLOW_BUILD:-0}" != "1" ]; then
  echo "BUILD FROZEN: build/BUILD_FREEZE is present."
  echo "Reason: $(head -1 build/BUILD_FREEZE)"
  echo "Rebuild only when the translated corpus is complete. Bypass with ALLOW_BUILD=1 or rm build/BUILD_FREEZE."
  exit 2
fi

# BYPASS ACCOUNTING (2026-12-01). ALLOW_BUILD=1 used to override build/BUILD_FREEZE silently, which
# makes "just this once" indistinguishable from the default. A bypass now needs a written reason, is
# logged with the git HEAD that was built, and announces itself.
if [ "${ALLOW_BUILD:-0}" = "1" ]; then
  REASON_FILE=build/ALLOW_BUILD.reason
  if [ ! -s "$REASON_FILE" ]; then
    echo "STOP: ALLOW_BUILD=1 requires a non-empty $REASON_FILE"
    echo "Write WHY this freeze is being bypassed into that file, then re-run."
    exit 2
  fi
  GITEXE="~/AppData/Local/hermes/git/cmd/git.exe"
  HEAD=$("$GITEXE" rev-parse --short HEAD 2>/dev/null || echo unknown)
  REASON=$(tr '\n' ' ' < "$REASON_FILE" | cut -c1-300)
  printf '%s\t%s\t%s\t%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$(basename "$0")" "$HEAD" "$REASON" \
      >> build/_build_bypass.log
  echo "****************************************************************"
  echo "  BYPASS: BUILD_FREEZE ignored for this run"
  echo "  reason : $REASON"
  echo "  git    : $HEAD   (logged to build/_build_bypass.log)"
  echo "****************************************************************"
fi
#
#   bash build/rec_assemble.sh
#
# Prerequisites: build/tr/draft_rec_*.tsv (build/rec_run.sh) and build/dialogue_msg_rec.tsv +
# build/tr/draft_manual_rec.tsv (build/rec_fold.py).
set -u
set -o pipefail          # a `python … | tail -N` pipeline must fail the build when the python fails:
                         # without this, dte_fit returning 2 left a STALE en_all_rec.cfit.tsv on disk
                         # and the rest of the build happily fitted the previous row set.
cd /c/AIProject || exit 1

# PER-STAGE WALL TIME (2026-12-01, build_speed_plan item 6). Elapsed at the START of each
# stage; the delta between two lines is that stage's cost. Costs nothing and ends the guessing.
T0=$SECONDS
hdr() { printf '[%7.1fs] %s\n' "$((SECONDS-T0))" "$*"; }
SRC=build/t2_vwf.bin
OUT=build/t2_en_dte_rec.bin
CARD=build/card_dte_rec.pce
TABLE=build/dte_table_rec.bin
FIT=build/tr/en_all_rec.cfit.tsv
HEX=build/tr/dte_out_rec.tsv
WORK=build/tr/en_all_rec.tsv
CORPUS=build/dialogue_msg_rec.tsv
DICT=build/tr/dte_dict_rec96.bin    # 96 codes: the frozen 88 + the 8 spare bytes $F8-$FF

chk() { [ -f "$1" ] || { echo "STOP: missing $1"; exit 1; }; }
chk "$CORPUS"

hdr "== 0. assemble the work set"
# CONSOLIDATED WORK SET (2026-12-01). The merge reads 160 draft files / 36,749 definitions for 17,776
# offsets - 52 % of every definition is shadowed, 51 files win nothing, and precedence is a filename
# sort no report exposes. `build/tr/corpus_snapshot.py snapshot` freezes the result of exactly the chain
# below into ONE file (`build/tr/corpus.tsv`) with its provenance, and `fit-compare` proves the frozen
# file fits byte-identically. USE_SNAPSHOT=1 therefore skips the whole merge.
# Safety: the copy is refused if ANY draft, the corpus or this script changed after the snapshot was
# frozen, so a forgotten re-snapshot cannot silently ship stale text.
if [ "${USE_SNAPSHOT:-1}" = "1" ]; then
  echo "  work set from the frozen snapshot (USE_SNAPSHOT=0 forces a full merge)"
  python build/tr/corpus_snapshot.py fresh || exit 1
  cp build/tr/corpus.tsv "$WORK" || exit 1
  echo "  work set: $(wc -l < "$WORK") lines, sha256 $(sha256sum "$WORK" | cut -c1-16)…"
else
# --extra declares the files whose rows may sit OUTSIDE the corpus: the marker-less class (no 0x1E)
# is not a corpus record, so it travels in its own draft. The ordinary glob must not add rows.
# The `00`-terminated UI-string class travels the same way once translated (draft_ui_rec.tsv); it is
# optional so a corpus-only build still runs.
# --extra takes a LIST (nargs='*'): both classes go after ONE flag, or the second flag replaces the first
# and the marker-less draft silently drops out of the merge (measured: 13,831 -> 5,225 rows).
# SESSION 18, first on purpose: rewrites of the battle/system templates that lost a word to the fitter
# (`--strict-damage`, 1,458 rows). tr_merge_all keeps the FIRST --extra row for an offset, so this file
# must be prepended; it also outranks draft_markerless_rec.tsv, which owns those offsets today.
EXTRA="build/tr/draft_markerless_rec.tsv"
# SESSION 34 (item-call wording): the corpus already carries these four rows, and only an --extra
# file can override a --corpus row (a glob draft cannot). Prepending AFTER the assignment makes it
# first, so tr_merge_all keeps it.
[ -f build/tr/draft_manual_zzzzzzzzzzz_s34_itemcall.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzz_s34_itemcall.tsv $EXTRA"
# SESSION 34 (chest box 4): disc 0x231CAE is a SECOND copy of the Great Priest speech and had no
# corpus row, so the egg chest drew Japanese there (bytes still identical to the JP track).
[ -f build/tr/draft_manual_zzzzzzzzzzz_s34_chest.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzz_s34_chest.tsv $EXTRA"
# The other half of each sector-wall pair (session 18): the fragment halves are written by the outside
# class, so the continuation rows must carry the MATCHING half of the sentence ("to call it" after
# "Not enough aura", not a second "Not enough"). Distinct offsets; prepended so it beats the drafts
# that supplied the wrong halves.
[ -f build/tr/draft_manual_zzzzzzzz_s18_fragfix.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzz_s18_fragfix.tsv $EXTRA"
# The 22-template word-loss pass, restored as its OWN file (session 18): the delegated pass wrote a
# narrower set under a different name, so this one is prepended and the two COMPOSE - it wins only on
# the offsets it covers (895 rows: battle/system templates at 0x15A1xx-0x15A9xx and their copies).
[ -f build/tr/draft_manual_zzzzzzzzz_s18_wordloss_restore.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzz_s18_wordloss_restore.tsv $EXTRA"
# The 21-row pass and the 6-row pass (session 18) live at the END of the prepend chain (see below):
# their offsets are MARKER-LESS, so --extra is the only route, and --extra is FIRST-wins by shell
# order. Prepending them here lost to wordloss/zz_battle, which are prepended later and therefore
# sat in front (measured 2026-12-01: the merge kept `Maguda took a combat stance{1A}`).
[ -f build/tr/draft_manual_zzzzzzz_s18_wordloss.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzz_s18_wordloss.tsv $EXTRA"
[ -f build/tr/draft_ui_rec.tsv ] && EXTRA="$EXTRA build/tr/draft_ui_rec.tsv"
# Runs 2..N of a marker-less block (markerless_runs.py): a block holds several `...1B 00` messages and
# the enum ledger books only the first, so the rest stayed Japanese and drew as junk.
[ -f build/tr/draft_markerless_runs_rec.tsv ] && EXTRA="$EXTRA build/tr/draft_markerless_runs_rec.tsv"
# Orphaned drafts, consolidated 2026-11-30: wordloss/wordloss2/markerfix2/m9_draft/m9_redo_fixed held ~2,900
# finished rows that NO consumer read. `_merge_orphans.py` keeps only the rows whose current source is
# missing or a placeholder (1,198 of them) and drops the rest, so this file can never overwrite good English.
# It sits LAST on purpose: tr_merge_all keeps the FIRST row it sees for an offset, so last = lowest priority.
[ -f build/tr/draft_manual_zzzzz_orphans.tsv ] && EXTRA="$EXTRA build/tr/draft_manual_zzzzz_orphans.tsv"
# The 593 word-less rows (bare `@10 / @11` with no verb or noun) must beat EVERY other draft, including the
# manual_zzz_* overrides that still carry the old marker-only text: tr_merge_all keeps the FIRST row per
# offset, so this file is prepended before all of them (measured 2026-11-30: without this, 0x15A423 kept
# drawing `@11 / @12` because draft_manual_zzz_markerfix.tsv supplied the older string).
[ -f build/tr/draft_manual_zzzzz_wordless.tsv ] && EXTRA="build/tr/draft_manual_zzzzz_wordless.tsv $EXTRA"
# The elder's record 3 continues at 0x233500 as a SEPARATE marker-less message (18 B). It is outside
# the corpus, so it can only travel via --extra, and it must be FIRST: tr_merge_all keeps the first
# row it sees for an offset. (The same file also carries the elder's 0x1E rows as overrides.)
[ -f build/tr/draft_manual_zz_elder.tsv ] && EXTRA="build/tr/draft_manual_zz_elder.tsv $EXTRA"
# A manual override for a MARKER-LESS row must come FIRST: tr_merge_all keeps the FIRST --extra row it
# sees for an offset, so a hand rewrite listed after draft_markerless_rec.tsv is silently ignored
# (measured: the Stork-shrine block 0xA29DE7 stayed on its old text and kept failing the page gate).
# No shrine draft exists and none is needed: the 0xA29DE7 fix landed in draft_manual_zz_fitfix.tsv
# (verified 2026-11-30 — the merged winner is the 191-byte English block). Keep the precedence rule.
# The battle box that drew Latin junk: 0x135E6D is a known marker-less record whose JP text
# (スパイの男は…村人Ｂの攻撃) was never rewritten. Measured 2026-11-29: the 37-byte slot takes the
# English at 37 B with the frozen dictionary, 0 rows over slot, page gates clean.
[ -f build/tr/draft_manual_zz_battle.tsv ] && EXTRA="build/tr/draft_manual_zz_battle.tsv $EXTRA"
# THE FITTER'S DAMAGE QUEUE (session 11). `dte_fit` shrinks any row that does not fit, and a shrunk row
# is a failed row: these are the rewrites that make each one fit honestly (formatting, contractions, or
# a shorter English from a lane). It is FIRST because it also overrides marker-less copies, and it is
# picked up by the draft glob as well, which is what lets it override CORPUS rows (an --extra row the
# corpus already has is skipped by tr_merge_all).
[ -f build/tr/draft_manual_zz_fitfix.tsv ] && EXTRA="build/tr/draft_manual_zz_fitfix.tsv $EXTRA"
# Hand-written fixes for rows the lane could not reach (tiny slots, one-line records). FIRST of all:
# these offsets are marker-less, so they reach the work set only through --extra, and --extra is
# first-wins (measured: without this line the hand rows were silently ignored).
[ -f build/tr/draft_manual_zz_fitfix_hand.tsv ] && EXTRA="build/tr/draft_manual_zz_fitfix_hand.tsv $EXTRA"
# FACT-LOSS REPAIRS (session 11, judged by the nous + openrouter audits): rows whose English dropped a
# place, item, relation or clause of the Japanese. FIRST of all - it outranks every other draft, including
# the fitfix set, and a marker-less row only reaches the work set through --extra.
[ -f build/tr/draft_manual_zzz_auditfix.tsv ] && EXTRA="build/tr/draft_manual_zzz_auditfix.tsv $EXTRA"
# Second fact-loss pass: the deterministic check (missing name / glossary term) plus the rows the first
# lane pass could not squeeze. Outranks auditfix (name sorts later).
[ -f build/tr/draft_manual_zzz_auditfix2.tsv ] && EXTRA="build/tr/draft_manual_zzz_auditfix2.tsv $EXTRA"
# Deterministic name-spelling repairs (fact_check.py + name_fix.py): Beran->Belan, Elow->Ero, ... It is
# applied on top of the fact-loss rewrites, so a rewrite that re-introduced a drifting spelling loses.
[ -f build/tr/draft_manual_zzz_namefix.tsv ] && EXTRA="build/tr/draft_manual_zzz_namefix.tsv $EXTRA"
# Majority-spelling normalisation (name_normalize.py): one Japanese name, one English spelling. It runs
# LAST because it is a whole-corpus consistency decision, not a per-row repair.
[ -f build/tr/draft_manual_zzz_namefix2.tsv ] && EXTRA="build/tr/draft_manual_zzz_namefix2.tsv $EXTRA"
# MARKER RESTORATION (marker_repair.py): 2,509 rows had a runtime marker flattened to a bare '@', which
# the game draws literally. It runs LAST so it wins over any rewrite that re-introduced a bare '@'.
[ -f build/tr/draft_manual_zzz_markerfix.tsv ] && EXTRA="build/tr/draft_manual_zzz_markerfix.tsv $EXTRA"
# Safe mechanical hygiene (hygiene_fix.py): leading blank line, edge spaces, double spaces. Applied to the
# MARKER-FIXED text, so it must outrank it (4 z's sorts last for corpus rows, first in --extra).
[ -f build/tr/draft_manual_zzzz_hygiene.tsv ] && EXTRA="build/tr/draft_manual_zzzz_hygiene.tsv $EXTRA"
# SESSION 18, LAST OF ALL (moved here 2026-12-01 - this is the fix): the 21 single-row word-loss
# repairs and the 6 short-phrasing rows. Two things had to be true, and only the first was:
#   1) MARKER-LESS rows (the six) reach the work set only through --extra, which keeps the FIRST row
#      it sees. Prepending at the top of this block is not enough - every line below the old position
#      prepends LATER and lands in FRONT. They were wired, listed, and invisible.
#   2) CORPUS rows (the fifteen) are decided by the GLOB, where `rank()` sorts manual drafts by NAME
#      and the later name wins. A name starting `draft_manual_a_` sorts FIRST among manual files, so
#      every zzz* manual draft beat it. Hence the 10/11-z names (tr_merge_all.py:86-96).
# Both files were measured losing that way: 15 rows kept shrunk text and 6 kept over-slot text
# (`Maguda took a combat stance{1A}`, 19-32 B) while the fixes sat on disk.
# Order inside these two: last6 is prepended AFTER last21 and sorts later (11 z vs 10 z), so it wins
# on the six they both carry.
[ -f build/tr/draft_manual_zzzzzzzzzz_s18_last21.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzz_s18_last21.tsv $EXTRA"
[ -f build/tr/draft_manual_zzzzzzzzzzz_s18_last6.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzz_s18_last6.tsv $EXTRA"
# STRANDED MARKER-LESS ROWS (session 18 audit). `draft_rest.tsv` holds 12 real marker-less sentences
# (stone-statue placements, the Great Priest's sword, the telescope line) that were never in ANY chain,
# so the Japanese stayed on screen while English sat in a dead file. Triaged: the other rows in that
# file are data/fragments/already-latin. LAST on purpose - it only fills offsets nothing else claims.
[ -f build/tr/draft_markerless_rest.tsv ] && EXTRA="$EXTRA build/tr/draft_markerless_rest.tsv"
# s59 GATE-AUDIT-1: draft_markerless_s22.tsv (session 22) drafted the 30-copy `@[10] used / Psi` battle line,
# the 4+4 Great Priest's sword lines and the sobered-up/fake-beard line, verified to fit, but it was never put
# on this list, so all 39 rows shipped Japanese (strict untranslated_scan, tr/gate_audit_s59.md). Marker-less
# rows travel only via --extra; no other draft claims these offsets, so it goes last.
[ -f build/tr/draft_markerless_s22.tsv ] && EXTRA="$EXTRA build/tr/draft_markerless_s22.tsv"
# SESSION 44 (S1): 30 messages that start 1-9 B before a sector wall (merge of the phantom tails)
[ -f build/tr/draft_s44_heads.tsv ] && EXTRA="build/tr/draft_s44_heads.tsv $EXTRA"
# WRAP-EDGE-1 / END-MARK / NAME-WIDTH (s56): layout-only rows (same words as the merged winner, laid by
# tr/wrap_edge_fit.py to fit their byte slot). 70+ are MARKER-LESS battle lines ("@M was defeated...")
# that only travel via --extra, which is first-wins - so it is prepended LAST, i.e. read first.
[ -f build/tr/draft_manual_zzzzzzzzzzzz_s56_wrapedge.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzzz_s56_wrapedge.tsv $EXTRA"
# s56 editorial rewrites (user-approved wording); some are marker-less (the king's speech), so FIRST of all.
[ -f build/tr/draft_manual_zzzzzzzzzzzz_s56_wrapedge_lang.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzzz_s56_wrapedge_lang.tsv $EXTRA"
# NAME-CANON-1 (s57): the banner fields ship ONE spelling per place, so 27 dialogue rows take the
# banner spelling (name_consistency.py --canon). It outranks everything: a later fact-loss or fitfix
# rewrite is exactly how most of the drifting spellings got there. Newest z-name, so the glob ranks
# it last for CORPUS rows too; listed here so marker-less rows see it FIRST.
[ -f build/tr/draft_manual_zzzzzzzzzzzzz_canon_s57.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzzzz_canon_s57.tsv $EXTRA"
# SESSION 58c (CORPUS-REVIEW-1): the corpus review's rewrites (review_final.py assemble + review_merge.py).
# Prepended AFTER canon's line, so it is FIRST: it overrides canon at 199 offsets. Safe because the review text
# carries no non-canon spelling (checked against name_normalize.NAMES at merge, 0 hits) and name_canon gates it.
[ -f build/tr/draft_manual_zzzzzzzzzzzzzz_review_s58.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzzzzz_review_s58.tsv $EXTRA"
# SESSION 58c QA cleanup (tr/qa_cleanup.py): {1A}-as-space, glued slots, two 75-offset battle templates. Applied to
# the corpus AFTER the review, so it is first of all.
[ -f build/tr/draft_manual_zzzzzzzzzzzzzzz_cleanup_s58.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzzzzzz_cleanup_s58.tsv $EXTRA"
# s61 CORPUS-REVIEW-1 round 2 MERGE (the user OK 2026-12-15): Hermes's s60 Gemini/DeepSeek rewrites (tr/review_s60/out),
# filtered: 24 dev-tool pairs dropped (inert fragment, the user 2026-12-05), each pair checked against the JP
# (tr/review_s61/verdicts.tsv: 170 NEW, 13 FIX, 2 kept OLD), trailing raw [81] stripped, pig_s60 offsets and 12
# slot-mismatch offsets held back (tr/review_s61/held_back.tsv). Placed BEFORE the s59/s60 overrides so they win.
[ -f build/tr/draft_manual_zzzzzzzzzzzzzzzz_review_s61.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzzzzzzz_review_s61.tsv $EXTRA"
# s59 GATE-AUDIT-1: three interjection rows the fitter squeezed past what their slot needed (needed 1/1/4 B,
# cut 4/2/5 B). Hand-trimmed to the byte; prepended last so it is read first.
[ -f build/tr/draft_manual_zzzzzzzzzzzzzzzz_trim_s59.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzzzzzzz_trim_s59.tsv $EXTRA"
# s59 FIELD-CAST-1: the pig line (both copies) was claimed 1 byte early - 0X12B4EF swallowed the HIGH BYTE of the
# VM operand `E0 B0 30 AA` (bank $85 $AA2C, the field-magic message table base), so every field cast message
# drew bank $80 code. The string starts at the next byte (JP `ブタになって…`, 28 B). Old offsets removed from the
# s57 canon / s58 review drafts; gate `vm_operand` keeps claims off E0 B0 operands.
[ -f build/tr/draft_manual_zzzzzzzzzzzzzzzzz_vmop_s59.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzzzzzzzz_vmop_s59.tsv $EXTRA"
[ -f build/tr/draft_manual_zzzzzzzzzzzzzzzzzz_fit_s61.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzzzzzzzzz_fit_s61.tsv $EXTRA"   # s61: page fits the user flagged (4x3 like JP)
# s60 PIG-NOISE-1: the 8 pig-grunt rows of the medicine scene (0x8A1BC4..0x8A1C06, JP ブヒィ/フッ/ピギー)
# were kana transliterations ("Buh Bu", "Huf Huf go", "Piggy Pig"). Real English grunts, each within its
# own DTE budget (review_fit.check clean). First in the merge chain.
[ -f build/tr/draft_manual_zzzzzzzzzzzzzzzzz_pig_s60.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzzzzzzzz_pig_s60.tsv $EXTRA"
# s60 MISS-1: the 75 battle miss lines (JP ＠·10·の攻撃ミス) read "@[10] miss" — the user wants "missed".
# 8/12 DTE bytes, review_fit.check clean. Prepend last so it is first in the merge chain.
[ -f build/tr/draft_manual_zzzzzzzzzzzzzzzzzz_miss_s60.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzzzzzzzzz_miss_s60.tsv $EXTRA"
# s60 URA-1: 0x88F254 chant fragment read "Uula Uula" (old draft_manual_rec row, shadowing the s61 review draft);
# siblings read "Ura! Ura!". 9/11 DTE bytes, review_fit.check clean (no warnings).
[ -f build/tr/draft_manual_zzzzzzzzzzzzzzzzzzz_ura_s60.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzzzzzzzzzz_ura_s60.tsv $EXTRA"
# s61 DESC-NAME-1 (the user: "Full name alone"): 65 item description rows open with the full English name instead
# of `@[10]` + name ("Vigor Vigor Moss"); 19 bodies reworded from the JP. tr/s61_desc/desc_names.py, gate desc_names.
[ -f build/tr/draft_manual_zzzzzzzzzzzzzzzzzzzz_descname_s61.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzzzzzzzzzzz_descname_s61.tsv $EXTRA"
# s62 DIGIT-PX-1: digit bytes 0x10..0x19 draw as ASCII '0'..'9' (8 px advance, '1' 7 px) but the width model
# priced them 12 px, so 7 rows wrapped early; repriced (rewrap_corpus.raw_px, reinsert.line_width,
# page_sep_gate.px_of) and those whole-line breaks re-joined. tr/s62_digit_px/digit_join.py.
[ -f build/tr/draft_manual_zzzzzzzzzzzzzzzzzzzzz_digitpx_s62.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzzzzzzzzzzzz_digitpx_s62.tsv $EXTRA"
# s63 EQUIP-DESC-1: the four shop/equip description templates (0x1341FB/0x13423E/0x134264/0x134289) said
# "@[11] points" without the stat; now "Equip to raise / attack|defense|speed by @[11] points" (JP 攻撃力/防御力/素早さ).
# @[12] measured in Beetle save monbit_disc.state2 = full item name. tr/s63_equip/equip_descs.py.
[ -f build/tr/draft_manual_zzzzzzzzzzzzzzzzzzzzzz_equip_s63.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzzzzzzzzzzzzz_equip_s63.tsv $EXTRA"
# s64 SHOP-DESC-1: the 84 shop "Look" description copies (older translation, e.g. Energy Moss / Great Energy
# Moss / Numbing Powder / Napple Bullet / Burst Mushroom, old bodies) take the DESC-NAME-1 canon text; JP proves
# same item (reading + body identical; 5 Napple rows are the 「敵に投げつけると」 variant, canon name + own body).
# tr/s64_shopdesc/shop_descs.py.
[ -f build/tr/draft_manual_zzzzzzzzzzzzzzzzzzzzzzz_shopdesc_s64.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzzzzzzzzzzzzzz_shopdesc_s64.tsv $EXTRA"
# the rewritten script: GENERATED by build/final_en_draft.py from tr/rewrite/final_en.tsv; it must stay LAST so it wins (s83)
[ -f build/tr/draft_manual_zzzzzzzzzzzzzzzzzzzzzzzzzz_final_en.tsv ] && EXTRA="build/tr/draft_manual_zzzzzzzzzzzzzzzzzzzzzzzzzz_final_en.tsv $EXTRA"
python build/tr_merge_all.py --corpus "$CORPUS" --glob 'draft*.tsv' --out "$WORK" \
    --extra $EXTRA | tail -6 || exit 1

# Re-shape rows whose KIND disagrees with the image (2026-11-29): the kind comes from the disc
# (`pristine[off] == 0x1E` -> a marked record), but a marker-less work list carries a leading page
# token `\n{1E}\n` and the `[1B]` terminator. On a marked record both are wrong - `0x1B` counts as a
# control byte in the body and `dte_fit` rejects the row, and the leading token splits off an EMPTY
# first page, which `page_bad` rejects. It has to live HERE, on the merged work set: the offending rows
# came from a different one of the 133 draft files each, and the merge is first-wins.
python build/tr/fix_kind_drafts.py --draft "$WORK" --write || exit 1

echo
hdr "== 0b. no body may encode to nothing (a blank box is the chest-softlock shape)"
# An answer that is only `{1A}`/`{1B}` costs zero bytes, so every budget test lets it through and the
# game opens an EMPTY box. The guard writes a visible placeholder and tracks the row for translation.
python build/empty_guard.py --work "$WORK" --fix || exit 1
fi   # end of the USE_SNAPSHOT branch (the guards below always run)

echo
hdr "== 0f. rewrap the drawn text to the box budget (REWRAP-1)"
# The engine has no word wrap: a 0x0D is a drawn line and a 0x1E is the next box. Rewrap here, on
# the merged work set, so the prose gate and the fitter see the same repaired layout. The pass is
# layout-only (word multiset proven identical per row) and idempotent.
python build/rewrap_corpus.py --work "$WORK" --write --quiet || exit 1
python build/box_budget.py --table "$WORK" --quiet --out build/_build_scratch || {
  echo "STOP: the work set is over the box budget (see build/_build_scratch/box_budget.worklist.tsv)"; exit 1; }

echo
hdr "== 0f.5 prose gate (WRITE-1, blocking)"
# BLOCKING. The gate that was missing from the build for a whole session: a corpus with orphan lines,
# double spaces or an in-band `[wide N - cut M]` note passed every other check and shipped.
python build/prose_lint.py --fail-on orphan,dbl_space,curly,emdash,filler,ai_vocab,editorial || {
  echo "STOP: the work set fails the prose gate (worklist build/tr/prose_lint.tsv)"; exit 1; }

echo
hdr "== 0a. corpus safety: nothing translated may go missing"
# WHY (2026-12-02): every row of English lives in one of 86 `draft*.tsv` files plus the --extra chain, and
# the corpus is DERIVED from them. Three ways that silently loses text, none of which any gate saw:
#   * an --extra file is renamed/moved - the `[ -f ]` guards in the EXTRA block are soft on purpose (a
#     retired file must not break the build), so its rows just vanish (measured class: the s18 last21/last6
#     pair sat on disk, wired, listed and invisible, and 15+6 rows shipped shrunk);
#   * a draft file is deleted outright - it is no longer in the declared list, so the guards cannot see it;
#   * a whole draft stops contributing for any other reason - the gates only check the rows that ARE there.
# This stage runs on EVERY build (snapshot or full merge) and is cheap: one shell loop and 91 hashes.
for f in $(python -c "import sys; sys.path.insert(0,'build'); import corpus_guard as G; print(' '.join(G.extra_files()))"); do
    [ -f "$f" ] || { echo "FATAL: --extra file is declared but missing: $f"; exit 1; }
done
# The manifest catches a draft that vanished from disk entirely. Only MISSING files fail; an edit is a
# warning on purpose (editing a draft is the normal case - commit it, then re-run `corpus_guard.py make`).
python build/corpus_guard.py check || exit 1
# A row-count FLOOR: 17,209 is the session-19 pin. Growth is fine, decay is not.
ROWS=$(($(wc -l < "$WORK") - 1))
# FLOOR 17,202 (was 17,209): 8 mis-targeted rows were removed on purpose - 0X250B51 wrote
# "Piba, Biba" over the already-English dev table at 0x250AF0, and 7 rows (0x3E3EEE,
# 0xA25D50/70, 0xA260DE/FE, 0xA263B1/D1) translated printable binary blobs. Both classes were
# produced by the scanner decoding ASCII bytes as kana; see ui_string_scan.py entry_region.
# FLOOR 17,199 (was 17,201), session 44: -32 +30 on purpose. The marker-less walk booked 32 phantom
# tails at the sector boundary inside a marked record's body (merge S1, e.g. 0x136A80 inside
# 0x13694C); they are folded into their heads, and the 30 translated heads (`draft_s44_heads.tsv`)
# replace them. 10 heads remain queued (over-slot / page structure), so the floor moves by exactly
# the measured delta, not by a round number.
# The guard still catches a whole draft dropping out: that would lose hundreds, not one.
[ "$ROWS" -ge 17199 ] || {
    echo "FATAL: the work set has $ROWS rows, below the 17,199 floor - a draft stopped contributing"; exit 1; }
echo "   work set: $ROWS rows (floor 17199)"

# The sources themselves must be READ-ONLY for the whole run. Several stages can write, and
# `markerless_guard --draft` / `empty_guard --work` take paths that COULD name a source file. If one of
# them ever rewrites a draft, translated text disappears with every gate still green. Record, then compare
# at the end of the run.
DRAFT_SIG=$(python build/corpus_guard.py sig)

echo
hdr "== 0c. no marker-less row may overwrite a VM script (the chest softlock, 2026-11-28)"
# A marker-less "body" can be a SCRIPT: `E0 xx` VM opcodes whose tail is the string the engine points
# at. Writing English over the head destroys the opcodes AND leaves the engine's pointer in padding,
# so the box paints blank and the game waits forever (measured: 0x231AE7, the chest's 念波 message;
# its 14-byte opcode prefix + `＠Ｍは\n念波を使って` were replaced by "@M used\ntelepathy.").
python build/markerless_guard.py || exit 1

echo
hdr "== 0d. no placeholder text may ship as if it were a translation"
# Six rows of the shipped corpus still read `(no machine draft - translate from the Japanese)` (audit
# 2026-12-01, §3: 0x4FE78D 0x4FEA64 0x4FEAB9 0x4FED6E 0x4FEDE9 0x51D14D). A placeholder is 52 bytes of
# valid English, so it fits, decodes and DRAWS - `empty_guard` above only catches a body that encodes
# to nothing. TSV-level, so the fit never spends a round on a row nobody translated; match is the whole
# cell or a whole bracketed/slash segment (or a dash-separated clause of one), so `I'll do it tomorrow`
# does not fire.
python build/placeholder_scan.py --work "$WORK" || exit 1

echo
hdr "== 0e. preflight"
# Static TSV checks before any image I/O. Exits non-zero on failures.
python build/preflight.py --work "$WORK" --dict "$DICT" || exit 1

echo
hdr "== 1. fit the corpus to the compressed budget"
# The dictionary is a SHIPPED ASSET, frozen at build/tr/dte_dict_rec96.bin (96 codes). The 176-byte
# build/tr/dte_dict_rec.bin is the SUPERSEDED 88-code table - do not pass it to --fixed-dict.
# Rebuilding the dictionary from whatever
# the corpus happens to hold reshuffles which 88 pairs win: adding 70 rows cost 74 already-translated
# rows their fit (shrunk 180 -> 250) with no visible cause in any diff. Pass --fixed-dict to keep the
# table (and every existing row's fit) stable; change it only as a deliberate act.
python build/dte_fit.py --work "$WORK" --bin "$SRC" \
    --out-fit "$FIT" --out-dict "$TABLE" --out-hex "$HEX" --draft "$WORK" --verify \
    --strict-damage \
    ${DICT:+--fixed-dict "$DICT"} 2>&1 | tail -14 || exit 1


echo
hdr "== 1b. keep DTE codes out of line starts where the slot can afford it"
python build/fix_line_starts.py --hex "$HEX" --fit "$FIT" --table "$TABLE" --out "$HEX" | tail -3
# THE ASCII LANE (session 34). Battle/script text has no DTE - $FC turns each byte into a BAT
# word (byte+$80) and $FB goes through $76FE, where our $C800 patch maps byte0<$80 to one
# ASCII glyph. A label row (pristine body = pure SJIS run, 322 of 17,202) must therefore
# ship expanded, not compressed: the fitter cannot know this, so expand those bodies here,
# after fix_line_starts (which only expands) and before reinsert writes the image.
python build/label_ascii_apply.py --hex "$HEX" --table "$TABLE" --jp "$SRC" | sed "s/^/   /"

echo
hdr "== 1c. box budget gate on the fitted body (GATE-1)"
# BLOCKING: a drawn line <=192 px (<=27 8-px cells), a box <=5 drawn lines (slot 6 is the band).
# Measured on the hex the writer is about to insert, not on the draft.
python build/box_budget.py --table "$HEX" --out build/_build_scratch || {
  echo "STOP: fitted body over the box budget (see build/_build_scratch/box_budget.worklist.tsv)"; exit 1; }

echo
hdr "== 2. compressed budget gate"
python build/reinsert.py --tsv "$HEX" --src "$SRC" --dte-table "$TABLE" --budget --quiet || {
  echo "STOP: rows over slot"; exit 1; }

echo
hdr "== 3. write the image"
python build/reinsert.py --tsv "$HEX" --src "$SRC" --out "$OUT" \
    --dte-table "$TABLE" --recheck-n --fix-edc --verify --quiet | tail -3 || exit 1

echo
hdr "== 3b. short-record class (1E + body <=8 B + 00): NPC barks, greetings, cries"
# 11 such records existed with NO writer at all: they are not in messages_strict.tsv, so reinsert has
# no row for them, and 6 sat byte-identical to the JP track while the build reported green (found
# 2026-11-30 by standing at an NPC: `モーッ！ モーモー` on screen, straight off the JP track).
# The class is not a corpus record, so it is a separate pass: draft -> encode -> 0x20 pad -> in place,
# per offset, with the frame (0x1E ... 00) asserted. It runs HERE because the write needs the finished
# image, and edcre re-runs right after because `reinsert --fix-edc` had already checksummed it.
# dte_gate is told about the same draft (--short-draft), or it would count these 21 body bytes as
# stray writes outside a message slot and fail check 6.
python build/short_record_apply.py --draft build/tr/draft_short_records.tsv --bin "$OUT" --write || exit 1
build/vendor/edcre/edcre-v1.1.0-windows-x86_64-static/edcre.exe -k -s 230 -i "$OUT" \
    2>&1 | grep -o 'Updated EDC/ECC in [0-9]* sectors' | tail -1 || exit 1

echo
hdr "== 3c. \`00\`-headed class: item descriptions CUT at a sector's user-area wall"
# Six item-description records (name + kana reading + effect line) whose head byte is 0x00, not 0x1E,
# so every record walk treats that byte as a terminator and skips them: no ledger, no writer, and the
# disc draws them as katakana/DTE junk. Measured 2026-11-30: the records are CUT by the raw-MODE1
# sector layout (16 B header + 2048 B user data + 4 B EDC + 8 B RESERVED ZEROS + 276 B ECC), so the
# text ends on the wall and the string continues at the NEXT sector's user start. What read as
# "text | F0 1B 90 20 | pad 00x8 | next code" is text | EDC | the Mode-1 reserved run | ECC: `edcre`
# rewrites exactly those 4 EDC bytes (JP `F0 1B 90 20` -> disc `CA 55 0B 8C`) and leaves the zeros.
# The slot table is a MEASUREMENT (build/tr/outside_class_slots.tsv, --measure re-derives it); the
# writer re-measures from the image, refuses any boundary it cannot prove, and only blanks a
# continuation span that no reinsert row owns. It runs HERE, like the short-record class, because the
# write needs the finished image and needs `edcre` straight after.
python build/outside_class_apply.py --measure || exit 1
python build/outside_class_apply.py --draft build/tr/outside_class_draft.tsv \
    --bin "$OUT" --write || exit 1
build/vendor/edcre/edcre-v1.1.0-windows-x86_64-static/edcre.exe -k -s 230 -i "$OUT" \
    2>&1 | grep -o 'Updated EDC/ECC in [0-9]* sectors' | tail -1 || exit 1

echo
hdr "== 3d. engine grammar gate (PAR-2: blocking)"
# The veto. A body that loses the final glyph run where there was room, moves a table entry, or
# (with --strict-glyphs) breaks the glyph count fails the build here. The FIT-TAIL no-room
# rows are BOUNDED, not ignored: --max-short fails the build if that class grows. Per-row
# exemptions are explicit and reviewed in build/tr/engine_syntax_allow.tsv (offset + class only).
# The bound was 853 until s83: the JP end mark (0x1B/0x1C) draws a blank 3 px cell in our build ($750C ships lead
# byte $20) and the new script carries its own punctuation, so a full slot loses nothing visible.
python build/engine_syntax.py --pristine "$SRC" --built "$OUT" --claims "$HEX" \
    --allow build/tr/engine_syntax_allow.tsv --max-short 4500 || {
  echo "STOP: engine syntax gate failed (see the lines above)"; exit 1; }

echo
hdr "== 4. code patches + card"
python build/indent_patch.py --disc "$OUT" --disc-out "$OUT" | tail -2
python build/dte_patch.py --table "$TABLE" --card-out "$CARD" --disc "$OUT" --disc-out "$OUT" 2>&1 | tail -3

echo
hdr "== 5. gate"
python build/dte_gate.py --bin "$OUT" --src "$SRC" --fit "$FIT" --table "$TABLE" --card "$CARD" || exit 1

echo
echo "artifacts: $OUT  $(sha1sum "$OUT" | cut -c1-28)  |  $CARD  $(sha1sum "$CARD" | cut -c1-28)  |  $TABLE  $(sha1sum "$TABLE" | cut -c1-28)"

# The body is final here. Stamp it against the CONTENT of every module this script invokes, so
# verify_outputs #39 compares hashes instead of mtimes (a `git checkout` of a .py used to turn the
# release gate permanently red, and the old hand-written list of six modules missed four stages).
python build/text_stage_stamp.py --write || exit 1

# FINAL: no stage may have touched a source draft (see stage 0a). This is the check that makes "the build
# cannot lose translated text" true rather than intended.
DRAFT_SIG_AFTER=$(python build/corpus_guard.py sig)
if [ "$DRAFT_SIG" != "$DRAFT_SIG_AFTER" ]; then
    echo "FATAL: a build stage REWROTE a source draft - the work set is not the only thing this run wrote." >&2
    echo "       before $DRAFT_SIG" >&2
    echo "       after  $DRAFT_SIG_AFTER" >&2
    echo "       find it: ~/AppData/Local/hermes/git/cmd/git.exe diff build/tr/draft*.tsv" >&2
    exit 1
fi
echo "sources: unchanged ($DRAFT_SIG_AFTER)"
