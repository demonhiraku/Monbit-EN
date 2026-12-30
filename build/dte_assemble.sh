#!/usr/bin/env bash
# DTE path: fit natural English to the COMPRESSED budget -> compress -> insert -> patch -> gate.
# One command; stops before an image is written unless every row passes the compressed budget.
#   bash build/dte_assemble.sh [src_image]
# SUPERSEDED 2026-11-27: the release path is the recovery corpus (build/dialogue_msg_rec.tsv,
# 3,951 rows) and its artifacts are t2_en_dte_rec.bin / dte_table_rec.bin / card_dte_rec.pce. This
# script now delegates so there is exactly one build path; everything below is dead history.
set -u
cd /c/AIProject || exit 1
exec bash build/rec_assemble.sh "$@"
SRC=${1:-build/t2_vwf.bin}
OUT=build/t2_en_dte.bin
CARD=build/card_dte.pce

echo "== 1. fit to the compressed budget (iterates dictionary <-> fit to a fixpoint) =="
python build/dte_fit.py --work build/tr/en_all.tsv --bin "$SRC" \
    --out-fit build/tr/en_all.cfit.tsv --out-dict build/dte_table.bin \
    --out-hex build/tr/dte_out.tsv --draft build/tr/en_all.tsv --verify | head -14 \
  || { echo "STOP: a row cannot be fitted (see the counts above)"; exit 1; }

echo
echo "== 2. compressed budget gate (bytes / 192 px / 6 lines, measured on the expanded text) =="
if ! python build/reinsert.py --tsv build/tr/dte_out.tsv --src "$SRC" --dte-table build/dte_table.bin \
        --budget --quiet; then
  echo "STOP: rows still over their slot.  python build/reinsert.py --tsv build/tr/dte_out.tsv --dte-table build/dte_table.bin --budget | grep OVER"
  exit 1
fi

echo
echo "== 3. write the image (bodies are pre-compressed hex; pad 0x20, terminator stays put) =="
python build/reinsert.py --tsv build/tr/dte_out.tsv --src "$SRC" --out "$OUT" \
    --dte-table build/dte_table.bin --recheck-n --fix-edc --verify --quiet | tail -3 || exit 1

echo
echo "== 4. code: line-break phase, then the pump hook =="
python build/indent_patch.py --disc "$OUT" --disc-out "$OUT" | tail -3
python build/dte_patch.py --table build/dte_table.bin --card-out "$CARD" \
    --disc "$OUT" --disc-out "$OUT" 2>&1 | tail -4
# The harness loads its card from a sysdir, so keep the one it will use in lockstep with the image.
# Skipping this is what made a correct image render as gibberish: new image, previous table in the card.
mkdir -p build/vendor/carddir_dte && cp "$CARD" build/vendor/carddir_dte/syscard3.pce
echo "synced build/vendor/carddir_dte/syscard3.pce <- $CARD"
cmp -s "$CARD" build/vendor/carddir_dte/syscard3.pce && echo "  card/in-sync: OK" 

echo
echo "== 5. end-to-end gate (card table == encoder table, hook present, bodies re-decode, write scope) =="
python build/dte_gate.py --bin "$OUT" --src "$SRC" --fit build/tr/en_all.cfit.tsv \
    --table build/dte_table.bin --card "$CARD" || exit 1

echo
echo "== 6. is any slot still Japanese? =="
python build/coverage_check.py --tsv build/dialogue_msg.tsv --built "$OUT" \
    --pristine "Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4) (Track 2).bin" --show 8
echo "exit=$?   (0 = every slot translated)"
