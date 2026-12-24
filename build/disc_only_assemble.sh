#!/usr/bin/env bash
# One command: rebuild the disc-only image (renderer + bootstrap + dispatcher + installer), patch the
# IPL block, fix EDC/ECC, and verify the result. Replaces the old two-step dance.
#
#   bash build/disc_only_assemble.sh            # -> build/t2_en_disc.bin + build/monbit_disc.cue
#
# BUILD FREEZE (standing instruction, 2026-11-30 session 13): DO NOT REBUILD until the full translated
# corpus is in. The build is correct right now; every rebuild churns 832 sectors of EDC/ECC and makes it
# harder to tell a corpus change from a code change. To build deliberately:
#
#   ALLOW_BUILD=1 bash build/disc_only_assemble.sh        # bypass once
#   rm build/BUILD_FREEZE                                 # lift the freeze entirely
#
if [ -f build/BUILD_FREEZE ] && [ "${ALLOW_BUILD:-0}" != "1" ]; then
  echo "BUILD FROZEN: build/BUILD_FREEZE is present."
  echo "Reason: $(head -1 build/BUILD_FREEZE)"
  echo "Rebuild only when the translated corpus is complete. Bypass with ALLOW_BUILD=1 (one run)"
  echo "or delete build/BUILD_FREEZE (lifts it)."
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
# Gates run at the end (all must pass, the script exits non-zero otherwise):
#   1. the blob layout matches the WLA outputs byte for byte
#   2. the image still boots COLD on the stock System Card to the title screen
#   3. the page-1 bootstrap + bank-$68 dispatcher pass build/tramp_test.py (12/12)

# PER-STAGE WALL TIME (2026-12-01, build_speed_plan item 6). Elapsed at the START of each
# stage; the delta between two lines is that stage's cost. Costs nothing and ends the guessing.
T0=$SECONDS
hdr() { printf '[%7.1fs] %s\n' "$((SECONDS-T0))" "$*"; }
#
# A cold boot is the only boot that runs the IPL block; --state never does.
set -euo pipefail
cd "$(dirname "$0")/.."
echo
hdr "== 0pre. environment switches: nothing ships because of a variable nobody set (env_switch_gate.py)"
# s51: the NAME-FADE-1 hook was opt-in behind BANNER_HOOK=1 and a normal rebuild dropped it. This fails on
# an undeclared or opt-in switch in any script this build runs, a probe switch left set (PROBE_CALLER), or
# a shipped feature switched off without ALLOW_OPT_OUT=1.
python build/env_switch_gate.py --build || {
  echo "STOP: an environment switch would change what ships - see above"; exit 1; }
hdr "== 0. box budget gate on the fitted body (GATE-1)"
# BLOCKING: the disc is built from build/t2_en_dte_rec.bin, whose drawn stream is dte_out_rec.tsv.
# A box over 5 lines reaches slot 6 and the 邪帝ギール mask band paints the stray glyph bits.
python build/box_budget.py --table build/tr/dte_out_rec.tsv || {
  echo "STOP: the body this disc would carry is over the box budget"; exit 1; }
# WRITE-1 (blocking): the prose of the corpus this body was fitted from.
python build/prose_lint.py --fail-on orphan,dbl_space,curly,emdash,filler,ai_vocab,editorial || {
  echo "STOP: the body this disc would carry fails the prose gate"; exit 1; }
hdr "== 0a. code/tiles awareness: no text claim may sit on code, tiles or a font bitmap"
# BLOCKING at baseline 0 (gate_baselines.json `code_aware`). Every text-side tool below assumes its input
# is text; measured on the 275,751 UNOWNED regions: 76.2 % data, 23.7 % text-shaped, 134 too small to judge
# (build/tr/region_class_s28.md). Fails the build if a corpus/draft offset classifies as code.
python build/code_aware_gate.py --bin build/t2_vwf.bin --ratchet build/gate_baselines.json || {
  echo "STOP: a text claim is aimed at code/tiles - see the offsets above"; exit 1; }
hdr "== 0a2. System Card spec: the EX_ slot table must match the card we build against"
# Re-derived from syscard3.pce every build (slot N = JMP at $E000+3N, labelled by the VDC register it selects).
# If the card, the bank offset or our documented map drifts, this stops the build.
python build/bios_spec.py --ratchet || {
  echo "STOP: the BIOS EX_ map does not match syscard3.pce"; exit 1; }
hdr "== 0a3. bank-switch safety: no unprotected tam in code we patched"
# Baseline 1 (the 0x01FB3 DTE hook, TASKS row 41). Fails the build if a second unprotected tam appears.
python build/tam_guard_gate.py --patched build/card_dte_rec.pce --base build/card_noop.pce \
       --ratchet build/gate_baselines.json || {
  echo "STOP: an unprotected tam in patched card code"; exit 1; }
hdr "== 0a4. encoded line budget: every shipped line fits the 26-byte line"
python build/enc_line_gate.py --ratchet build/gate_baselines.json || {
  echo "STOP: an encoded line is over the 26-byte budget"; exit 1; }
hdr "== 0b. L1 cumulative budget: records whose TOTAL lines exceed 5 (reported, ratcheted in selftest)"
# The per-box gate above counts each {1E} page on its own, which is why 470 records that sum past 5
# drawn lines still shipped (session 24). This prints the true set every build; the RATCHET lives in
# selftest_build_tools.py (`box-total-ratchet`, fails if the number grows past 470). Do not make this
# stage blocking until the count is 0 - the fix is a corpus/engine decision, not a build error.
python build/box_budget.py --table build/tr/en_all_rec.tsv --total || true

hdr "== 1/6 assemble the disc-only routines (WLA DX)"
# s56 voice subtitles: bank69.bin + the cue table that subs.asm includes. FIRST, so the assembly below
# links the cue table that matches the bank it will ship with. Fails closed (set -e): a line whose text
# cannot finish typing before its clip ends stops the build.
python build/voice_subs_build.py
python build/enemy_names_patch.py --build-table || exit 1
python build/item_narrow_patch.py --build || exit 1
python build/spell_names.py
bash build/helpers/build.sh

echo
hdr "== 2/6 renderer bank + bootstrap + dispatcher + installer"
python build/disc_only.py

echo
hdr "== 2b/6 T1 gate: the decoder flag must not alias name slot 0 (t1_gate.py)"
# WHY (2026-12-04): the half-pair flag used to be $353E, which is entry 0 of the marker slot table at
# $7658 - every expand zeroed the first byte of the name that slot pointed at. The flag is now $35B5
# (free in 56/56 states, unreferenced: build/t1_soak.py). This asserts the assembled blob carries the
# new operand at all five sites, that no "3E 35" survives in the decoder, and that bank68.bin and
# bank68_install.bin agree (a stale blob otherwise ships the old flag while the source looks right).
python build/t1_gate.py || { echo "FATAL: T1 - the built decoder still aliases the name slot"; exit 1; }

echo
hdr "== 3/6 append the blob, patch the IPL block, edcre"
# FAIL CLOSED: this stage used to end in `|| true`, so a failed install shipped a disc whose
# appended records were missing or stale and the build still reported success (2026-11-30: the DTE
# table never reached bank $68 and every text code expanded to $00). The stage's real status decides.
if ! python build/disc_only_install.py > build/install_step.log 2>&1; then
    grep -Ev '^Progress' build/install_step.log | tail -25
    echo "FATAL: disc_only_install.py failed - disc NOT built" >&2
    exit 1
fi
# display only from here; the exit status above is what gates the build
grep -Ev '^Progress' build/install_step.log | grep -Ev '^[[:space:]]*$' || true
# WRITE LEDGER (s55): baseline here - everything already differs from the JP track as corpus text.
python build/write_ledger.py --reset

echo
hdr "== 3b/6a menu labels: PLAIN ASCII (the menu draw path never expands DTE codes)"
# Measured 2026-11-28: $6DCE (cooked $FB rows) paints literal bytes only, so a dictionary code in a
# menu label renders as a hole ("Mag" -> "M", "Message" -> "Mse", "Flee" -> "Fe"). These slots hold
# the words literally, and a literal byte is also correct in the message pump. Runs BEFORE edcre so
# the sectors carry the final bytes in their checksums.
python build/plain_label_patch.py build/t2_en_disc.bin
python build/write_ledger.py --step plain_label
# MODE panel row 0 (道具) is TEXT drawn from the tile row's own bytes at 0x0B6C93 - unrewritable in
# place (the same bytes are tile indices for the field menu). Repoint that one $FB record at
# "Item" in the zero fill after `Fast`. Runs BEFORE edcre, like every disc-stage writer.
python build/mode_item_patch.py build/t2_en_disc.bin
# s59 menu name row: the stock copy at bank $83 $AD56 moves the name two bytes per pass and writes an
# odd-length ASCII name's 00 into the row (short highlight bar). Hand it to namepad (bank $68, index B),
# which copies byte by byte and pads to the 72-px canvas. Runs BEFORE edcre like every disc-stage writer.
python build/namerow_pad_patch.py build/t2_en_disc.bin
python build/write_ledger.py --step mode_item
# Battle command slot 1 (戦う) is still raw SJIS and blanks out. Its 5-byte slot cannot hold
# "Fight" + terminator, so pack it together with the adjacent "Mag " slot (10 bytes in, 10 out) and
# repoint the 6 copies of the battle-row stream from $A201 to $A202. Runs BEFORE edcre.
python build/battle_fight_patch.py build/t2_en_disc.bin
python build/write_ledger.py --step battle_fight

echo
hdr "== 3b/6 labels: \$6DE9 column table -> pixels, then START/CONTINUE in ASCII"
python build/column_table.py build/t2_en_disc.bin
python build/write_ledger.py --step column_table
python build/labels_patch.py build/t2_en_disc.bin
python build/write_ledger.py --step labels

echo
hdr "== 3c/6 item names (all three tables x 156 copies) + the shop price row"
python build/item_names_patch.py build/t2_en_disc.bin
python build/write_ledger.py --step item_names
# DISABLED 2026-11-28: the 82C220FE76 site turned out to be the $3868 (equipment screen) draw,
# NOT the shop list's price — patching its Y moved the wrong screen's text and the shop list was
# unchanged. Re-enable only after the real price caller is identified (TASKS.md).
# python build/price_row_patch.py build/t2_en_disc.bin

echo
hdr "== 3c/6b romaji name entry: grid A-Z, label tiles, ASCII converter"
# Three writes, each measured on hardware (build/archive/docs_2026-11-30/romaji_build_kickoff.md):
#   $A3B6 block 1 -> $41..$5A (the field font already has A-Z at those codes, so the input half is
#          one table edit), the 30 grid label tiles repainted from the same font through a routine
#          hooked at $A25E, and the name expander's pump entry $CFE4 rerouted to a 1-byte ASCII
#          copier so $3695/$369E/$36A7 hold "SCOT\0" instead of SJIS pairs.
# Idempotent and pattern-located; before edcre like every disc-stage writer.
python build/romaji_name_patch.py build/t2_en_disc.bin
python build/write_ledger.py --step romaji_name

echo
hdr "== 3c/6c file-select message rows (were still Japanese -> junk on screen)"
# These three rows were byte-identical to the JP track and drew as junk because their katakana bytes
# land in the DTE code space. Translated 2026-11-30 in the SAME format as their already-done
# neighbours (encoded body + 0x20 pad + 1B 00). Runs BEFORE edcre like every disc-stage writer.
# VERIFY-ONLY (2026-12-01): `rec_assemble`'s corpus merge owns these three rows now and writes them
# with the corpus encoder (different DTE codes, `00` terminator), so this patcher's write path can
# never match its anchor again - and its old shape is obsolete. Keep it as a REGRESSION check:
# each row must no longer be the pristine JP bytes.
python build/ui_msg_patch.py build/t2_en_disc.bin --verify-only

echo
hdr "== 3c/6d T2 digit advance + R1 item position table (byte-anchored, check then write)"
# T2: $C960 hard-codes an advance of 1 while the name-splice latch $352D is set, so the second byte of
# a widened digit draws on its own (the `1P` shape). 38 B in the installer bank: the 15-byte stock
# body plus 23 B grown into the $C96F-$C9FF run (145 B of $00, no jump target in $C96F-$DFFF,
# verified in the image and all 61 states; the body now ends at $C985, leaving 122 B free).
# R1: the English renderer changed the unit of X ($771C `jsr $7919`, $78E5 `lsr x3` -> cell = X>>3) and
# the position table $90A5 was never re-scaled, so both columns collapse into cells 0/1 (7 px apart).
# The patch re-scales the table to pixels: cells 1 and 12. 77 anchored copies in both images.
# Both refuse on an unanchored/mixed image, both are idempotent ("already"), both run BEFORE edcre.
# T2 is now emitted by the ASSEMBLY (build/helpers/romaji_stride.asm, .org $C960), so this stage only
# ASSERTS it: if the blob loses the wide-digit test, the source is wrong and the build must stop here
# rather than being papered over by a post-hoc binary patch. (2026-12-04: moving it into the asm
# reproduced the image byte for byte — build/t2_en_disc.bin sha256 unchanged.)
# NOTE (2026-12-05): do NOT pipe these checks into `grep -q`. grep exits on the first match and
# closes the pipe, so the producer gets EPIPE/OSError 22 on its next write and `set -o pipefail`
# turns a PASSING check into a build failure (measured: the build died here on a green image).
# Capture the output instead; the status is the producer's, not grep's.
T2_CHECK=$(python build/t2_fix.py build/t2_en_disc.bin --check) || {
  echo "FATAL: T2 - t2_fix.py --check failed"; exit 1; }
case "$T2_CHECK" in
  *"already patched"*) ;;
  *) echo "FATAL: T2 - the assembled \$C960 stride does not carry the wide-digit test"; exit 1;;
esac
python build/r1_fix.py build/t2_en_disc.bin --check || exit 1
python build/r1_fix.py build/t2_en_disc.bin --write || exit 1
python build/write_ledger.py --step r1_fix
# NAME-LIST-1: entry 0 of the 8x15-byte "…-chan" name list (77 copies) is still JP kana while its
# neighbours were localised to DTE ASCII. Same encoder the shipped entries used (verified byte-for-byte
# against entries 1 and 3), same padding convention (0x20 fill, 0x00 terminator).
python build/name_list_patch.py build/t2_en_disc.bin --check || exit 1
python build/name_list_patch.py build/t2_en_disc.bin --write || exit 1
python build/write_ledger.py --step name_list
# NAME-2: the HUD place-name banners. A 12-byte field inline in a UI command, drawn by $76FE as
# two-byte cells (high byte = char, low byte 0x20, terminator 00 00) - blank until now because the
# field holds kana and the ASCII font rejects kana. Same length, no code change; spans proved free
# of every other claim by tr/banner_overlap_check.py.
python build/ui_banner_patch.py --check || exit 1
python build/ui_banner_patch.py --write || exit 1
python build/write_ledger.py --step ui_banner
# NAME-3: the save payload's name tail. `TII $99B3,$36B5,#$0005` (CPU $999D, bank $82) stamped the
# literal tail `8F 19 11 99 FF` onto $36B5 - the SIXTH character's cell - so a six-character name
# always saved as five. One cell later and one byte shorter keeps all six and moves nothing else:
# same 16-byte block, same 420-byte payload, same length word, same checksum, same offsets.
# Runs BEFORE edcre like every disc-stage writer.
python build/name_tail_patch.py --check || exit 1
python build/name_tail_patch.py --write || exit 1
python build/write_ledger.py --step name_tail
# RENDER-1 (s45): the $FC name-row hook. $6D86-$6DA2 in bank $81 becomes `jsr $7919 / bcs / the
# stock loop moved 8 B down`, so four packed tiles replace the six tile words the stock drawer emits
# (the panel flush is only $33DA = 8 bytes wide). The bank-$68 half (PRE, tables, NAME) rides in the
# install blob. Runs BEFORE edcre like every disc-stage writer; refuses on an unanchored image.
python build/name4x7_patch.py build/t2_en_disc.bin --check || exit 1
python build/name4x7_patch.py build/t2_en_disc.bin --write || exit 1
python build/write_ledger.py --step name4x7
# The blob's own bytes, before they are installed: the sim runs the linked $DAC1.. code against the
# Python packer spec. s45 shipped a stale blob (pre-guard) and s46 a wrong $4250 count ($80 words to a
# 128-BYTE payload), and the name rendered blank both times because NOTHING ran this file. Now it is a
# build step: a blob whose guard, tile table, payload, X/Y or upload length disagrees cannot ship.
python build/tr/name4x7_sim.py || { echo "FATAL: the name4x7 blob does not match the packer spec"; exit 1; }
# BUG-4 (s46): the panel's compass third row is drawn as literal record bytes `63 64 65`, and $6C50
# maps `byte + $80`, so the row lit up the resident font page's lowercase slots - the `cde` under the
# name. Data only: the JP art for page cells $63-$65 moves to the blank cells $EF-$F1 (tiles $16F-$171)
# and the record's three literals are repointed. Bytes $F2/$F4/$F9/$FB/$FC/$FD/$21 are opcodes and
# $FE/$FF end the composer, so $EF/$F0/$F1 are the only legal literals in that run (the site is unique).
# Runs BEFORE edcre like every disc-stage writer; anchored, idempotent, refuses on an unanchored image.
python build/compass_slot_patch.py build/t2_en_disc.bin --check || exit 1
python build/compass_slot_patch.py build/t2_en_disc.bin --write || exit 1
python build/write_ledger.py --step compass_slot
python build/compass_slot_gate.py || exit 1
# STATUS-PANEL-1 (s50b, formalised s51): the `つよさ` panel's eight labels are a byte-string composer
# block (`FE FE 20 <7 cells> FD <val lo> <val hi> 02`) at raw 0x9D8D8, contiguous, 14 bytes each. The
# composer draws `tile = byte + $80` out of the resident page at ud 0x93000, so ASCII letters are
# their own codes but the COLON is the game's own byte $DE - ASCII $3A maps to page tile $BA, which is
# BLANK (the s50 hand edit wrote $3A, so the shipped labels had no colon at all). Anchored on the JP
# cells, idempotent, refuses on a moved block. Runs BEFORE edcre like every disc-stage writer.
python build/status_labels_patch.py --check || exit 1
python build/status_labels_patch.py --write || exit 1
python build/write_ledger.py --step status_labels
# MENU-KANA-1 (s53): the field menu block at ud 0x890A2-0x890EA plus the item-menu rows. The nine
# commands (`はなす` …) are 3 cells each and "Magic"/"Stats"/"Equip" do not fit 3 bold-ASCII letters,
# so each word is packed at the 4x7 font's 5 px pitch into page tiles allocated from the cells that
# nothing draws once the rows are rewritten: 8 pristine blanks + the dakuten katakana rows + each
# label's own former kana = 44 cells, 32 wanted (tr/page_budget_s53.md, whose 27-cell figure was the
# s53 miscount). The census that decides it is re-derived from the image on every run, so this
# refuses rather than paint over a glyph a live string still draws.
# s55 (CENSUS-1): `--allow-wide` replaced `--allow-dakuten` - the pool is now every cell no live
# string draws (4 blank + 83 inked = 87), after live_codes() learned the flag-tested rows, the
# block-opening rows, the six place-name fields and the companion name `8F 19 11 99`. Five s54 pins
# were drawn by still-Japanese rows ($14 パンチ, $B5/$C8 おかね, $BD すばやさ, $C5 なめる, $CF ま) and
# were re-pinned; the ledger comment carries the evidence.
python build/menu_labels_patch.py --check --allow-wide || exit 1
python build/menu_labels_patch.py --write --allow-wide || exit 1
python build/write_ledger.py --step menu_labels
# ATTR-ORBS-1 (s53): the attribute screen's pip meters load page codes $61/$62, which are ROUND ORB
# ART in the Japanese page and `a`/`b` after the lowercase upload - every 5-pip bar (ゆうき / うん /
# ちえ / あい …) drew two letters. This copies the two pristine orb cells into two page cells nothing
# draws and repoints the two `LDY #` operands; 5 other `A0 61`/`A0 62` hits are address high bytes
# (`4c a5 61` = JMP $61A5), not tile loads.
python build/attr_orbs_patch.py --write || exit 1
python build/write_ledger.py --step attr_orbs
# PLACE NAMES (MENU-KANA-1b, wired s55): the six 6-byte fields at ud 0x89071 (field-menu gold box +
# save-slot list) become 48x8 art strips at the same 5 px pitch as the labels, one page cell per 8 px,
# short names padded with the stock space byte $20 that field 6 already pads with. The s52 allocator
# walked a hardcoded list and would have painted パンチ's $14 and おかね's $B5 - it now draws from
# `menu_labels_patch.pool()`, the single budget rule, and pads no shared blank tile. 29 cells.
python build/place_names_patch.py --check || exit 1
python build/place_names_patch.py --write || exit 1
python build/write_ledger.py --step place_names
# UI BADGES + BATTLE SHADOW + 9F FLY TOWNS (s85): PSN/CRS rounded status pills in the 4 remaining free
# page cells ($CC/$CF, $D0/$ED), battle Shadow Warrior label (SHD x77), and 24 Fly town names (9F-BLOCK-1).
python build/ui_badges_patch.py --check || exit 1
python build/ui_badges_patch.py --write || exit 1
python build/write_ledger.py --step ui_badges
# ENEMY NAMES (BUG-5 part 2, s58): every monster's name lives in its LZSS-compressed 79-byte battle
# record (+$41, Shift-JIS), decompressed by bank $80 $5D09 at battle start; our 1-byte engine drew
# `スパイの男` as `X p C f j`. The patcher re-encodes each record with an English name to EXACTLY its
# original compressed length (the loader reads the next item from the end pointer). 670 streams,
# 280 names (tr/enemy_names.tsv); 21 names were shortened to fit (src `fit:`).
python build/enemy_names_patch.py --write || exit 1
python build/write_ledger.py --step enemy_names
python build/item_narrow_patch.py --write || exit 1
python build/write_ledger.py --step item_narrow
# RUNTIME-NAMES-1 (s86g): $354E battle zone names (前/後/横 -> the front/back/side via bank-$68 bdir, x77)
# and $353E racetrack monster racers (ウシッペ..トリタン -> Ushippe..Toritan, 5x10 B).
python build/runtime_names_patch.py build/t2_en_disc.bin --check || exit 1
python build/runtime_names_patch.py build/t2_en_disc.bin --write || exit 1
python build/write_ledger.py --step runtime_names
build/vendor/edcre/edcre-v1.1.0-windows-x86_64-static/edcre.exe -k -s 230 -i build/t2_en_disc.bin \
    2>&1 | grep -o 'Updated EDC/ECC in [0-9]* sectors' | tail -1
python build/write_ledger.py --step edcre
python build/write_ledger.py --finish || exit 1
# after edcre: all three must read "already" (proves the writes are in user data, not sector tails)
python build/t2_fix.py build/t2_en_disc.bin --check || exit 1
python build/r1_fix.py build/t2_en_disc.bin --check || exit 1
NL_CHECK=$(python build/name_list_patch.py build/t2_en_disc.bin --check) || exit 1
case "$NL_CHECK" in *"already patched"*) ;; *) echo "FATAL: NAME-LIST-1 write is not in the image"; exit 1;; esac
python build/name_tail_patch.py --gate || exit 1
python build/status_labels_patch.py --gate || exit 1
python build/menu_labels_patch.py --gate --allow-wide || exit 1
python build/attr_orbs_patch.py --gate || exit 1
python build/place_names_patch.py --gate || exit 1
python build/ui_badges_patch.py --gate || exit 1
python build/enemy_names_patch.py --gate || exit 1
python build/item_narrow_patch.py --gate || exit 1
python build/runtime_names_patch.py build/t2_en_disc.bin --gate || exit 1
# NAME-FADE-1: the 4 bytes at bank $80 $5C9C that call the painter EARLY. They were opt-in behind
# BANNER_HOOK=1 and a normal rebuild dropped them, so the name screen stayed kana through the fade
# while every gate passed (tr/fade_hook_dropped_s51.md). The patcher is default-on now; this gate is
# what makes a silent drop impossible: site unique, hook bytes, dispatcher F -> $CD40, routine head.
python build/fade_hook_gate.py || exit 1

echo
hdr "== 3c.5/6 fragment/pair gate: half a translated line reads mixed (fragment_gate.py)"
# The outside-record class is strings that run past their sector WALL and continue at the NEXT
# sector's user start. The two halves are written by different rows, so one can land without the
# other: the box then draws English into Japanese. No byte gate sees it (each half is decided on its
# own), so this one compares both halves against the pristine track and refuses a one-sided write.
python build/fragment_gate.py --bin build/t2_en_disc.bin || exit 1

echo
hdr "== 3d/6 no-Japanese gate: BOTH record kinds (untranslated_scan.py, no emulator)"
# The 0x1E record SET comes from strict_scan.scan_records(). The marker-less class (no 0x1E at all)
# cannot come from that walk, so its per-occurrence ledger is REGENERATED here - every build - and the
# gate walks it as a second record kind. A marker-less body that is still pristine fails like a 0x1E
# one; a block whose opcode head has never been MEASURED cannot be written at all (writing from a
# guessed boundary overwrites opcodes: the chest softlock), so it must be listed in
# build/tr/markerless_pending.tsv with a reason. Heads come from build/tr/markerless_heads.tsv, which
# is measurement only (`python build/head_measure.py <state.ggs> --write-heads`).
python build/markerless_enumerate.py --scan-image --ledger build/tr/markerless_enum.tsv
python build/markerless_runs.py --append-ledger | tail -2
python build/ui_string_scan.py --out build/tr/ui_strings.tsv --work build/tr/ui_work.tsv | tail -3
# --allow-pending: pending lists are a WORK QUEUE, not an exemption (2026-11-30). Without the flag the
# gate fails on all ~1,038 still-Japanese pending rows, which is correct but would block every build until
# the retranslation lands. The flag keeps the build green while the gate PRINTS the true count every run --
# watch that number fall. Remove the flag (making the build red until the queue is empty) when the
# retranslation is done; that is the whole point of the exercise.
# The SHORT-RECORD class (`1E` + body <=8 B + `00`): NPC barks and greetings the record scanner drops.
# Found 2026-11-30 by standing at an NPC: the line on screen was identical to the JP track and in no ledger.
# Generated before the gate so the gate can see the class; it FAILS the build while any remain Japanese.
python build/short_record_scan.py --min-glyphs 2 > /dev/null
python build/untranslated_scan.py --bin build/t2_en_disc.bin --allow-pending || exit 1
# RATCHET, because --allow-pending is an exemption the scan cannot see past: it empties the whole
# marker-less fail list, so 196 still-Japanese occurrences (105 JP + 42 mixed + quarantine, C2e) would
# ship green. jp_census --ratchet charges EVERY class against build/gate_baselines.json and fails on
# growth only, so the queue keeps falling without blocking the build. `--strict` is the done state.
python build/jp_census.py --ratchet build/gate_baselines.json || exit 1

echo
hdr "== 3e/6 substitution integrity: every runtime call the JP makes must survive (subst_gate.py)"
# The gates above ask "is it still Japanese?". This one asks "does the substitution STRUCTURE survive?" -
# a row can be perfect English and still have lost the `81 97` prefix of a name/item call, which then draws
# as a literal ASCII '@' or a bare DIGIT (`0x10-0x19` are digit glyphs). Measured 2026-11-30: 20 units in the
# 0x1E/UI/short classes plus 43 marker-less battle texts x ~75 copies shipped through a green build.
# Tokens: name `81 97 82 xx` (4 B), entities `81 97 10/11/12` (3 B). Fails on a per-type shortfall, on a bare
# byte the JP does not itself carry, and on a literal '@' the JP has no counterpart for; REPORTS extra calls.
# Deliberate vocative drops belong in the allowlist that `subst_gate.py --write-allow` creates at
# build/tr/subst_allow.tsv (the file is ABSENT today, which is the correct state: no allowance has
# ever been accepted - every lost call was restored). Policy: build/scanner_notes.md 9.6. Spec 9.1-9.5.
python build/subst_gate.py --bin build/t2_en_disc.bin || exit 1

echo
hdr "== 4/6 blob sanity (layout must match the assembled pieces byte for byte)"
python - <<'PY'
import pathlib, sys
b68  = pathlib.Path('build/bank68.bin').read_bytes()
blob = pathlib.Path('build/bank68_install.bin').read_bytes()
H    = pathlib.Path('build/helpers')
disp = (H / 'dispatch.bin').read_bytes()
ins  = (H / 'install.bin').read_bytes()
tramp= (H / 'tramp.bin').read_bytes()
fail = []
if len(blob) != 8192: fail.append(f'blob is {len(blob)} B, not 4 records (= the whole bank)')
# the DTE table now lives at $DE00 (offset $1E00), inside the 4-record window. This check is the one
# that would have caught the 96-code table never reaching the card (2026-11-30).
try:
    tab = pathlib.Path('build/tr/dte_dict_rec96.bin').read_bytes()
    if blob[0x1E00:0x1E00 + len(tab)] != tab: fail.append('blob $DE00 != dte_dict_rec96.bin')
    if b68[0x1E00:0x1E00 + len(tab)] != tab: fail.append('bank68 $DE00 != dte_dict_rec96.bin')
except FileNotFoundError:
    fail.append('build/tr/dte_dict_rec96.bin missing')
if b68[0xD00:0xD00+len(disp)] != disp: fail.append('bank68 $CD00 != dispatch.bin')
if blob[0xD00:0xD00+len(disp)] != disp: fail.append('blob $CD00 != dispatch.bin')
if blob[0xA00:0xA00+len(ins)] != ins: fail.append('blob $CA00 != install.bin')
if blob[0xC00:0xC00+len(tramp)] != tramp: fail.append('blob $CC00 != tramp.bin')
if blob[0xC3B:0xC3B+5] != bytes.fromhex('203479eaea'): fail.append('blob $CC3B != newline site')
if blob[0xC40:0xC40+5] != bytes.fromhex('203479eaea'): fail.append('blob $CC40 != auto-wrap site')
# the bootstrap must contain: the MPR6 stash, the jmp to the dispatcher, and the indent helper
if bytes.fromhex('8d2d79') not in tramp: fail.append('boot does not stash MPR6 at $792D')
if b68[0x1AC1] != 0x8E or b68[0x1AC7] != 0x4C: fail.append('bank68 $DAC1 is not name4x7 PRE (stx/jmp)')
if bytes.fromhex('4cc1da') not in tramp: fail.append('boot does not jmp PRE ($DAC1)')
if bytes.fromhex('a903857b4c5b77') not in tramp: fail.append('$7934 indent helper missing')
if len(tramp) != 38: fail.append(f'tramp block is {len(tramp)} B, must be 38')
# end-to-end: the BUILT disc must carry IPLBLN=4 and the table in its appended records
try:
    disc = pathlib.Path('build/t2_en_disc.bin').read_bytes()
    ipl = (230 + 1) * 2352 + 16
    if disc[ipl + 3] != 4: fail.append(f'disc IPLBLN is {disc[ipl + 3]}, must be 4')
    # the records the BIOS loads are the ones IPLBLK names (since s56 the voice-subtitle bank $69
    # follows them, so "the last 4 sectors" is no longer bank $68)
    blk = int.from_bytes(disc[ipl:ipl + 3], 'big')
    tail = disc[(230 + blk) * 2352:(230 + blk + 4) * 2352]
    if tab not in tail: fail.append(f'the 4 records at IPLBLK {blk} do not contain the DTE table')
except FileNotFoundError:
    fail.append('build/t2_en_disc.bin missing')
print('  blob $CD00/$CA00/$CC00, bootstrap, indent helper and both line-break sites: OK'
      if not fail else '  FAIL: ' + '; '.join(fail))
sys.exit(1 if fail else 0)
PY

echo
hdr "== 5/6 bootstrap + dispatcher in the emulator (stock card, 14 checks)"
# The state has to be REBUILT first: it carries the bank-$68 image and the patched sites as bytes,
# so a state made by an older build silently tests the code of its own era (this is how the gate
# passed 12/12 while still running an 11-byte advance2). Rebuilding is one command.
python build/disc_only_state.py --state build/boxjustopened_msg.raw --out build/bj_disc.raw \
    | grep -E 'advance2|bank \$68' || true
python build/tramp_test.py | tail -3
python build/reloc_gate.py
python build/reloc_test.py | tail -3

echo
hdr "== 6/6 cold boot on the stock System Card (the only boot that runs the IPL)"
python build/pceharness.py --content build/monbit_disc.cue --sysdir build/vendor/stocksys \
    --frames 4200 --press START:120,START:3800 --shots 4000,4200 --shot build/shots/assemble_boot.png \
    | tail -2
python - <<'PY'
import pathlib
# the title screen is the last screen with the game's logo up; require real ink on it
import sys
sys.path.insert(0, 'build')
from png_measure import read_png
for f in ('build/shots/assemble_boot_4000.png', 'build/shots/assemble_boot.png'):
    p = pathlib.Path(f)
    if not p.exists():
        raise SystemExit(f'{f} missing')
    w, h, rows = read_png(f)
    ink = sum(1 for y in range(h) for x in range(w) if rows[y][x * 3] > 48)
    print(f'  {p.name}: {ink} lit pixels')
    if ink < 500:
        raise SystemExit(f'{f}: screen is blank - the install did not reach the title screen')
print('  cold boot reached the title screen: OK')
PY
echo
hdr "== 7/7 coverage gate: is every user-data byte accounted for? (fails on NEW prose)"
# Inverts the no-Japanese question: instead of 'is any listed record still Japanese', ask 'is every byte
# either inside a known text span, protected, or listed as OUTSIDE'. Class details:
# build/tr/battle_text_bugs.md B4. The 51.8 MB noise bucket (code/graphics/audio) is counted, not failed --
# what fails is a prose-looking run that is not in the triaged baseline.
# --fail now means "no NEW prose outside every class" (baseline: build/tr/outside_prose_baseline.tsv, 22
# triaged offsets whose disposition is recorded there). Before 2026-11-30 this printed a count nobody gated
# on; a new untranslated string could appear and the build stayed green. Triage a new hit, add it to the
# baseline with a disposition, re-run.
python build/coverage_gate.py --out build/tr/outside_raw.tsv --fail || exit 1

echo
hdr "== 7b/7 artifact gate: are the files on disk CURRENT and CORRECT?"
# The one check that would have caught the 2026-11-30 incident before it reached the emulator:
# a stale 4 KB install blob from an abandoned design, silently reused because a generator warned
# instead of failing. Exit 1 here means the disc on disk is not the disc this run built.
python build/verify_outputs.py || {
    echo "FATAL: artifact gate failed - do not ship this disc" >&2
    exit 1
}

echo
hdr "== 7c/7 write invariant: no write may cross a record boundary (reads the DISC, not the writers)"
# WHY (2026-12-02): dte_gate proves "nothing changed outside a message slot" from the WRITERS' slot tables -
# circular, and it is why the field menu freezes on a build whose seventeen gates all pass. This asks the
# PRISTINE image instead: every claimed span (fitted rows, short records, the outside class) must fit
# inside ONE 0x00-delimited record, keep a 0x1E marker the pristine had, and leave the pristine terminator
# as 0x00. It runs HERE because 3b/3c just wrote those spans into the disc.
# Containment and overlap FAIL the build. Losing an inline 0x1A/0x1B tag is REPORTED only: replacing a tag
# with translated text is normally correct, but a tag is engine syntax (1B = string end), so it is counted
# every run (2026-12-02: 4,252 records dropped a 1B, 11,769 dropped a 1A - triage, not a verdict).
python build/write_invariant.py --limit 3 || {
    echo "FATAL: a write crossed a record boundary - do not ship this disc" >&2
    exit 1
}

echo
hdr "== 7d/7 T1 on the built image: the decoder that actually reached the disc"
# The 2b gate reads the assembled blob; this reads the image. "Blob right, disc stale" is exactly the
# 2026-11-30 failure mode, so the last thing before `done` re-checks the five operands in situ.
python build/t1_gate.py --disc build/t2_en_disc.bin || {
    echo "FATAL: the decoder on the built disc still aliases the name slot" >&2
    exit 1
}

echo
hdr "== 7e/7 T2 + R1 on the built image: the two fixes no text gate can see (patches_gate.py)"
# T2 (38 B of bank-$68 code at $C960) and R1 (a 10-byte data table at $90A5, 77 copies) change no
# message body, slot or record, so every gate above stays green whether or not stage 3c/6d actually
# wrote them - the screen just draws `1P` and paints one item name over another. This reads the image
# the way t1_gate does: both fixes present, their guards intact (dispatcher index 6 -> $C960, glyph map
# $C83A, the $90AF window record), and the STOCK shapes absent from the whole user-data stream.
# Offline and read-only: `--poison` (run it by hand) proves each check can fail.
python build/patches_gate.py --disc build/t2_en_disc.bin || {
    echo "FATAL: the built disc does not carry both shipped patches (T2 \$C960 / R1 \$90A5)" >&2
    exit 1
}

# the map reports LIVE ledger row counts, so a build makes it stale; regenerate it here rather than
# leaving the next session a map that disagrees with the ledgers it points at
python build/filemap.py || echo "warn: FILEMAP.md not regenerated (build/filemap.py failed)" >&2

echo
echo "done -> build/t2_en_disc.bin, build/monbit_disc.cue"

