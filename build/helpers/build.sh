#!/usr/bin/env bash
# Assemble the three disc-only routines with WLA DX (both binaries are vendored) and byte-check them.
#   bash build/helpers/build.sh          -> build/helpers/*.bin
# Then `python build/disc_only.py` folds them into build/bank68.bin.
set -euo pipefail
cd "$(dirname "$0")"
WLA=../tools/wla
# A .bin whose bytes did NOT change is left untouched: `verify_outputs` check 5 reads mtimes
# (bank68_install.bin must not be newer than install.bin), so rewriting every output on a no-op
# rebuild forges a "stale chain" red out of nothing (hit 2026-12-07).
for n in helper_shift helper_adv disc_glyph install tramp dispatch romaji_labels romaji_labels_v2 romaji_name romaji_stride name4x7 subs namecopy enemyname itemdraw itembank bdir; do
  # the .o/.link are scratch: a stale one beside a fresh .asm is indistinguishable from a current
  # build product, and one of these (install.bin) silently shipped a 4096 B blob from an abandoned
  # design when it was missing (2026-11-30). The .bin itself is only replaced when it changes.
  rm -f "$n.o" "$n.link" "$n.bin.new"
  "$WLA/wla-huc6280.exe" -o "$n.o" "$n.asm"
  printf '[objects]\n%s.o\n' "$n" > "$n.link"
  "$WLA/wlalink.exe" -b "$n.link" "$n.bin.new"
  if [ ! -s "$n.bin.new" ]; then
    echo "FATAL: $n.bin was not produced by the assembler" >&2
    exit 1
  fi
  if cmp -s "$n.bin.new" "$n.bin"; then
    rm -f "$n.bin.new"
    # The bytes are proven identical to THIS source, but verify_outputs pairs each .bin with its
    # .asm by mtime - so a comment-only edit would leave a "stale" helper forever (hit 2026-12-12:
    # tramp.asm, comment only, failed the disc stage's final artifact gate). Stamp only when the
    # source is newer, so untouched helpers keep their mtimes and the install/blob chain is unchanged.
    if [ "$n.asm" -nt "$n.bin" ]; then touch "$n.bin"; fi
    printf '%-14s %4d bytes (unchanged)\n' "$n.bin" "$(stat -c %s "$n.bin")"
  else
    mv "$n.bin.new" "$n.bin"
    printf '%-14s %4d bytes\n' "$n.bin" "$(stat -c %s "$n.bin")"
  fi
done
