#!/usr/bin/env bash
# Translate the recovery work units (build/batches_rec/batch_NNN.tsv) in batches.
#
#   bash build/rec_run.sh [first_batch] [last_batch]
#
# Writes build/tr/draft_rec_NNN.tsv (offset, src_bytes, en). The name matters: tr_merge_all ranks
# draft_* files and takes the last alphabetically, so draft_rec_* wins over draft_ext_* and draft_*.
# Skips a batch whose output already exists and is non-empty, so the run is resumable; never launch
# two copies (two drivers sharing a log filled it with NULs before).
set -u
cd /c/AIProject || exit 1
D=build/batches_rec
OUT=build/tr
LOG=$OUT/rec_log.txt
FIRST=${1:-1}
LAST=${2:-99}
mkdir -p "$OUT"
: > "$LOG"

for f in $(ls "$D"/batch_*.tsv | sort); do
  n=$(basename "$f" .tsv | sed 's/batch_//')
  if [ "$((10#$n))" -lt "$FIRST" ] || [ "$((10#$n))" -gt "$LAST" ]; then continue; fi
  dst="$OUT/draft_rec_$n.tsv"
  if [ -s "$dst" ] && [ "$(wc -l < "$dst")" -gt 1 ]; then
    echo "skip $n (already done)" | tee -a "$LOG"; continue
  fi
  for attempt in 1 2; do
    echo "== batch $n attempt $attempt  $(date +%H:%M:%S)" | tee -a "$LOG"
    python build/tr_api.py --work "$f" --out "$dst" \
        --provider deepseek --model deepseek-chat 2>&1 | tail -6 | tee -a "$LOG"
    if [ -s "$dst" ] && [ "$(wc -l < "$dst")" -gt 1 ]; then break; fi
    sleep 5
  done
done
echo "== done  $(date +%H:%M:%S)" | tee -a "$LOG"
for f in "$OUT"/draft_rec_*.tsv; do
  printf '%s %s rows\n' "$(basename "$f")" "$(( $(wc -l < "$f") - 1 ))"
done | tee -a "$LOG"
