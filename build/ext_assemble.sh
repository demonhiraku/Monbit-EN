#!/usr/bin/env bash
# Extended-corpus build: the same chain as dte_assemble.sh, but over the corpus EXTENSION, and it
# writes parallel artifacts (t2_en_dte_ext.bin, dte_table_ext.bin, card_dte_ext.pce) so the working
# release is never touched until this passes.
#
#   bash build/ext_assemble.sh
#
# Prerequisites: build/tr/draft_ext_*.tsv (from build/ext_run.sh) + build/dialogue_msg_ext.tsv
# (from build/ext_expand.py).
set -u
cd /c/AIProject || exit 1
SRC=build/t2_vwf.bin
OUT=build/t2_en_dte_ext.bin
CARD=build/card_dte_ext.pce
TABLE=build/dte_table_ext.bin
FIT=build/tr/en_all_ext.cfit.tsv
HEX=build/tr/dte_out_ext.tsv
WORK=build/tr/en_all_ext.tsv
CORPUS=build/dialogue_msg_ext.tsv

chk() { [ -f "$1" ] || { echo "STOP: missing $1"; exit 1; }; }
chk "$CORPUS"

echo "== 0. merge corpus + drafts"
python build/tr_merge_all.py --corpus "$CORPUS" --glob 'draft*.tsv' --out "$WORK" | tail -3 || exit 1

echo
echo "== 1. fit the extended corpus to the compressed budget"
python build/dte_fit.py --work "$WORK" --bin "$SRC" \
    --out-fit "$FIT" --out-dict "$TABLE" --out-hex "$HEX" --draft "$WORK" --verify 2>&1 | tail -12 || exit 1

echo
echo "== 2. compressed budget gate"
python build/reinsert.py --tsv "$HEX" --src "$SRC" --dte-table "$TABLE" --budget --quiet || {
  echo "STOP: rows over slot"; exit 1; }

echo
echo "== 3. write the image"
python build/reinsert.py --tsv "$HEX" --src "$SRC" --out "$OUT" \
    --dte-table "$TABLE" --recheck-n --fix-edc --verify --quiet | tail -2 || exit 1

echo
echo "== 4. code patches + card"
python build/indent_patch.py --disc "$OUT" --disc-out "$OUT" | tail -2
python build/dte_patch.py --table "$TABLE" --card-out "$CARD" --disc "$OUT" --disc-out "$OUT" 2>&1 | tail -3

echo
echo "== 5. gate"
python build/dte_gate.py --bin "$OUT" --src "$SRC" --fit "$FIT" --table "$TABLE" --card "$CARD" || exit 1
