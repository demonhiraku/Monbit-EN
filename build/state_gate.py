"""State gate — assert on machine states, so visual/runtime bugs can regress-proof.

Why (2026-12-04): four open cards (T2 digits, L1 strip, NAME-DATA-1 enemy names, R1 item clear) are
only observable at run time. Everything else in `build/` gates text or code statically, so those
classes ship on "looks right in one screenshot" and nobody can tell a fix from a coincidence.

Shape, borrowed from shipped harnesses rather than invented:
  * PCSX2's PINE harness (`pcsx2-frame`): load a savestate, step a *verified* frame count with held
    buttons, then assert on the paused frame — and prove the load is bit-exact with a RAM digest.
  * snesrecomp: dump WRAM+VRAM snapshots and diff them to find the first divergence.
  * BrokenNes: save-state round-trip diagnostics plus a `--poison` mode that must make the test fail.

This file is the ASSERTION half: it reads a Geargrafx `.ggs` (a full machine state: WRAM, CDRAM,
VRAM, palette) and checks it. The CAPTURE half is a documented MCP sequence, because only the agent
can drive the emulator and loading a state into a live instance has frozen the core before:

    load_bios -> load_media(<disc>) -> controller_macro(<macro>) -> save_state_file(<path>)

Capture from a COLD BOOT only (never `load_state` into the running window), and save the state at the
exact frame the assertion is about. Recipes name the state they need; `--capture` prints the plan.

State layout (verified in `build/tr/state_format.md`): WRAM at file 0x15 (32 KiB), CDRAM at 0x8019
(64 KiB), palette at 0x48867 (512 u16), VRAM at 0x48C67 (64 KiB). CPU->memory follows the MPR bank:
  CDRAM offset = (bank - 0x80) * 0x2000 + (cpu & 0x1FFF)
  WRAM  offset = (bank - 0xF8) * 0x2000 + (cpu & 0x1FFF)
so `$355E` with MPR[1] = `$F8` is WRAM 0x155E, and `$7658` with MPR[3] = `$81` is CDRAM 0x3658.

Modes: `expect_clean` fails the gate when the check fails. `known_defect` reports the failure as
"KNOWN DEFECT" and passes — that is how a recipe ships before its fix lands. Flipping one word is the
whole transition, and `--strict` fails on known defects too (use it once the fixes are in).
`dormant` is a recipe that is written down but NOT yet enabled: it neither runs nor counts, because
its check cannot pass until a specific capture exists (a state that was made on a disc nobody has
booted yet). A dormant recipe is a queued capture, not a pass — enable it by changing one word.

Two recipes were retired on 2026-12-04 because they could never tell a fixed machine from a broken
one, and a gate that cannot pass (or cannot fail) is worse than no gate:
  * `t2-digit-ascii` asserted WRAM `$155E` holds 1-byte ASCII. T2 is a DRAW-SIDE fix (`build/t2_fix.py`
    patches the advance at `$C960`); the slot legitimately keeps `82 50`, so the recipe failed on a
    fixed machine forever. Replaced by `card_advstride`, which asserts the patched routine in the CARD
    RAM the machine actually loaded.
  * `item-lead-cell` asserted BAT `0x5C9`/`0x609` hold a blank cell. The BAT words are IDENTICAL on
    the fixed and the broken screen (`0xF690`/`0xF6A6` — the `D` was ink inside tile `0x690`), so it
    failed both. Replaced by `tile_zero`, which reads the PATTERN block (dormant: needs a post-fix
    item-menu capture).

Usage
  python build/state_gate.py                 # all recipes, table + exit code
  python build/state_gate.py --strict        # known defects count as failures
  python build/state_gate.py --recipe card_advstride --poison   # prove the check can fail
  python build/state_gate.py --recipe card_advstride --state /tmp/x.ggs   # try a scratch capture
  python build/state_gate.py --capture       # print the capture plan per recipe
"""
import argparse
import pathlib
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

WRAM, WRAM_SIZE = 0x15, 0x8000
CDRAM = 0x8019
CDRAM_SIZE = 0x10000
VRAM, VRAM_SIZE = 0x48C67, 0x10000
# CARD RAM (bank $68-$7F, 192 KiB) — the installer bank lives here at boot, so a change inside the
# 8 KB blob ($68) IS visible in a state, unlike a change to the disc's copy of it (t2_fix_plan.md §3.2).
CARD = 0x1801D
CARD_SIZE = 0x30000

# T2 — bank-$68 $C960 (blob offset 0x960). Pinned literals: the stock routine and the 38-byte
# replacement (build/tr/t2_fix_plan.md §4). Duplicated from `t2_fix.py` on purpose: a gate that
# imports the patcher's constant agrees with the patcher by construction, not by evidence.
# v3 (2026-12-05): the digit test reads the SOURCE pair at ($79),($79),1. v2 tested $F9/$F8, which
# the re-encoder $74B6 has already rewritten and swapped by the time the advance runs.
STOCK_T2_ADV = bytes.fromhex('ad2d35f004a9018003ad2e354c9875')
EXPECT_T2_ADV = bytes.fromhex('b279c982d010a001b179c94f9008c959b004a9028007ad2d35f005a9014c9875'
                              'ad2e354c9875')
GLYPH_MAP = bytes.fromhex('c94f902cc959b00838e94f1869308023')      # $C83A: $82 $4F..$58 -> '0'..'9'
GLYPH_OFF = 0x83A       # ... at bank-$68 $C800 + $3A: the record the 2-byte advance depends on

# Tiles a menu's cursor/leading cell may legitimately hold: 0x0A0 = blank (blink off), 0x175/0x176 =
# the arrow (blink on). Measured in the title menu and the battle item window; see build/tr/r1_item_menu.md.
CURSOR_TILES = (0x0A0, 0x175, 0x176)

RECIPES = [
    {
        # RETIRED 2026-12-04: `t2-digit-ascii` asserted WRAM $155E is 1-byte ASCII. T2 is draw-side
        # (`build/t2_fix.py` widens the ADVANCE at $C960); the slot keeps `82 50` by design, so the
        # recipe could never pass - and its `--poison` "passed" by corrupting a byte no fix touches.
        # Replaced by `card_advstride` below.
        "name": "card_advstride",
        # Frame-independent: checks the loaded bank-$68 routine in CARD RAM. Pointed at a permanent
        # build/states_in/ capture (originally build/scratch/qa_s27_v3_dmg_live.ggs, pruned in s85).
        "state": "build/states_in/s46_panel_ok.ggs",
        "mode": "expect_clean",
        "check": "card_advstride",
        "args": {"off": 0x960, "want": EXPECT_T2_ADV},
        "claim": "the RUNNING machine's bank-$68 $C960 treats a full-width digit as ONE cell "
                 "($82 $4F..$58 -> advance 2, splice latch or not)",
        "fix": "(done) verified against preserved state in build/states_in/; built disc also gated by patches_gate.py",
    },
    {
        # DORMANT (s85): pre-s47 scratch capture pruned; NAME-DATA-1 landed and is statically gated
        # on the built disc by build/enemy_names_patch.py --check. Re-enable with a fresh post-s84 battle state.
        "name": "enemy-name-ascii",
        "state": "build/scratch/qa_t1_fix_battle_msg.ggs",
        "mode": "dormant",
        "check": "wram_ascii",
        "args": {"off": 0x154E, "n": 10},
        "claim": "the enemy name (slot 1, WRAM $154E) is 1-byte ASCII",
        "fix": "NAME-DATA-1 — shipped & gated by build/enemy_names_patch.py --check; capture a fresh battle state to re-enable",
    },
    {
        # DORMANT (s85): pre-s41 scratch capture pruned; L1 strip was root-caused (BG tile map claim,
        # build/notes/archive/l1_strip_root_cause_s41.md) and is gated by map_claim_gate.py / markerless_guard.py.
        "name": "strip-row-scene",
        "state": "build/scratch/qa_strip_frame.ggs",
        "mode": "dormant",
        "ref": "build/states_captured/s22_jp_cutscene_band.ggs",
        "check": "vram_matches_ref",
        "args": {"word": 0x60, "n": 0x20},
        "claim": "the BAT row at VRAM 0x60..0x7F still holds scene tiles, not text cells",
        "fix": "L1 — fixed in s41 (map_claim_gate.py); capture a fresh cutscene state to re-enable",
    },
    {
        # REPLACES `item-lead-cell` (retired 2026-12-04). That recipe asserted BAT 0x5C9/0x609 hold a
        # blank/cursor cell, but the BAT words are IDENTICAL on the fixed and the broken screen
        # (0xF690/0xF6A6 - the leftover `D` was ink inside tile 0x690, not a different BAT word), so it
        # failed BOTH. The observable that actually moves is the PATTERN block: after R1 the leading
        # cells are untouched map tiles (all-zero patterns) and the names start at cells 1 and 12.
        #
        # DORMANT - NOT ENABLED. The only item-menu capture on disk (qa_item_menu_artifact.ggs) is the
        # DEFECTIVE screen: tile 0x690 carries the leftover `D` (6 non-zero words) and 0x69C is empty
        # because slot 2 is drawn at cell 1. Both assertions would fail on it, and no state exists that
        # was captured on the disc carrying R1 (1b7f87ad…). Enabling therefore needs exactly ONE
        # post-fix capture: cold boot on that disc, open the item menu, save the state. Then flip
        # "mode" to "expect_clean" - nothing else changes.
        "name": "tile_zero",
        "state": "build/scratch/qa_item_menu_artifact.ggs",
        "mode": "dormant",
        "check": "tile_zero",
        "args": {"tiles": [0x690, 0x6A6], "inked": [0x691, 0x69C]},
        "claim": "line 1's leading cells (BAT 0x5C9/0x609 -> tiles 0x690/0x6A6) are blank PATTERNS "
                 "and the two name columns start at cells 1 and 12 (tiles 0x691/0x69C inked)",
        "fix": "R1 — $90A5 in pixel units (build/r1_fix.py); enable after one post-fix capture",
    },
]


def load(path):
    blob = pathlib.Path(path).read_bytes()
    if len(blob) < VRAM + VRAM_SIZE:
        raise SystemExit(f"{path}: too small for a Geargrafx .ggs")
    return blob


def wram(blob):
    return blob[WRAM:WRAM + WRAM_SIZE]


def vram_words(blob):
    return struct.unpack_from("<32768H", blob, VRAM)


def check_wram_ascii(blob, off, n):
    """Every byte up to the NUL terminator (max n) must be < 0x80 — a 1-byte ASCII string."""
    buf = wram(blob)[off:off + n]
    seen = []
    for b in buf:
        if b == 0:
            break
        seen.append(b)
    bad = [f"{b:02X}@{off + i:04X}" for i, b in enumerate(seen) if b >= 0x80]
    if bad:
        return False, f"SJIS byte(s) in a 1-byte field: {', '.join(bad[:4])}"
    return True, f"ASCII: {bytes(seen).decode('latin1')!r}"


def check_vram_matches_ref(blob, word, n, ref_blob):
    """The n BAT words starting at `word` must equal the reference state's (same scene, JP capture).

    The reference is the JP frame of the same cutscene moment, so "equal" means "nothing wrote text
    cells over the scene row". A legitimate scene change invalidates the recipe, not the check: take
    a fresh JP/EN pair of the same frame.
    """
    a = vram_words(blob)[word:word + n]
    b = vram_words(ref_blob)[word:word + n]
    diff = [(i, b[i], a[i]) for i in range(n) if a[i] != b[i]]
    if diff:
        head = ", ".join(f"0x{word + i:X}: {ref:04X}->{cur:04X}" for i, ref, cur in diff[:3])
        return False, f"{len(diff)}/{n} words differ from the scene ({head})"
    return True, f"{n} words identical to the scene reference"


def check_bat_lead_blank(blob, cells, allow=CURSOR_TILES):
    """Each item row's leading (cursor-column) BAT cell must hold a blank or cursor tile.

    The item window's text area is a linear tile map (tile 0x664 + 22*row + col, palette 15 —
    build/tr/r1_item_menu.md §1), so a leading cell nobody cleared still points at a *text* tile and
    shows whatever the last draw left there (LB-11: `DDragonEgg`). Tile index only: the palette is
    ignored because the cursor cell is written 0xF0A0 while the map cells are 0xFxxx.
    """
    w = vram_words(blob)
    want = {a & 0xFFF for a in allow}
    bad = [(c, w[c]) for c in cells if (w[c] & 0xFFF) not in want]
    if bad:
        head = ", ".join(f"0x{c:03X}: {v:04X}" for c, v in bad[:4])
        return False, f"{len(bad)}/{len(cells)} leading cell(s) hold a text tile ({head})"
    return True, f"{len(cells)} leading cell(s) blank/cursor ({', '.join(f'{a:03X}' for a in sorted(want))})"


def check_card_advstride(blob, off, want=EXPECT_T2_ADV):
    """The RUNNING machine's installer bank must hold the digit-stride body at $C000 + off.

    T2 is a draw-side fix: the value slot keeps `82 50` by design (build/tr/t2_fix_plan.md §0), so a WRAM
    assertion tests the data, not the fix. The one runtime-visible half is the code the console is
    executing — bank $68 lives in CARD RAM (file 0x1801D, 192 KiB), so this reads what the machine
    actually loaded rather than a file on the build host.

    Deliberately frame-independent: it says nothing about what is on screen, so ANY capture made on the
    patched disc satisfies it. The glyph map is asserted with it because the 2-byte advance is only
    correct while `$C83A` still maps `$82 $4F..$58` to `$30..$39` (otherwise the digit draws blank).
    """
    card = blob[CARD:CARD + CARD_SIZE]
    body = card[off:off + len(want)]
    if body == want:
        ok, detail = True, f'bank-$68 ${0xC000 + off:04X} holds the {len(want)}-byte digit stride'
    elif body[:len(STOCK_T2_ADV)] == STOCK_T2_ADV:
        ok, detail = False, (f'STOCK advstride at bank-$68 ${0xC000 + off:04X}: this state was '
                             f'captured on a disc that does not carry T2 (the installer loaded the '
                             f'old body). The fix is draw-side and machine-side, not slot-side.')
    else:
        ok, detail = False, (f'bank-$68 ${0xC000 + off:04X} is neither stock nor the digit stride: '
                             f'{body[:8].hex(" ")}…')
    # Locate the glyph map instead of assuming its address: `disc_glyph.asm` gained the $81A5
    # next-page-marker branch on 2026-12-06 and every record after it moved +32 B. The gate's job is
    # "the map is present, unique and intact", not "it sits at $C83A" - the old fixed offset made a
    # correct new blob read as a broken one (and, worse, would have read stale bytes and passed if
    # they happened to match).
    hits = []
    i = card.find(GLYPH_MAP)
    while i >= 0:
        hits.append(i)
        i = card.find(GLYPH_MAP, i + 1)
    if len(hits) != 1:
        return False, (f'glyph map is {len(hits)} hit(s) in the bank-$68 block, expected exactly 1 '
                       f'— a 2-byte advance would draw the digit blank (and ' + detail + ')')
    if not (0x800 <= hits[0] < 0x950):
        return False, (f'glyph map found at bank-$68 ${0xC000 + hits[0]:04X}, outside the glyph '
                       f'slot $C800-$C94F — another copy answered (and ' + detail + ')')
    return ok, detail + f'; glyph map at ${0xC000 + hits[0]:04X} maps $82 $4F..$58 -> $30..$39'


def check_tile_zero(blob, tiles, inked=()):
    """Each tile in `tiles` must be an ALL-ZERO 8x16 pattern; each in `inked` must have some ink.

    The R1 observable, and the reason `item-lead-cell` was retired: BAT word 0x5C9 holds 0xF690 on the
    fixed AND the broken screen (the leftover `D` was ink inside tile 0x690, not a different BAT word),
    so only the PATTERN distinguishes them. Reading patterns is also cursor-agnostic — the cursor is a
    BAT override (0xF0A0 / blink 0xF175), so the pattern stays zero when the cursor sits on that line.
    """
    w = vram_words(blob)
    dirty = [(t, n) for t, n in ((t, sum(1 for x in w[t * 16:t * 16 + 16] if x)) for t in tiles) if n]
    blank = [t for t in inked if not any(w[t * 16:t * 16 + 16])]
    bad = []
    if dirty:
        bad.append(', '.join(f'tile {t:03X} has {n} inked word(s)' for t, n in dirty[:3]))
    if blank:
        bad.append('no ink in ' + ', '.join(f'tile {t:03X}' for t in blank[:3]) +
                   ' — a name column is not where the table says')
    if bad:
        return False, '; '.join(bad)
    return True, (f'{len(tiles)} leading tile(s) blank ('
                  f'{", ".join(f"{t:03X}" for t in tiles)}), '
                  f'{len(inked)} name tile(s) inked ({", ".join(f"{t:03X}" for t in inked)})')


def run_recipe(r, strict, poison=False, state_override=None):
    if r["mode"] == "dormant" and not poison:
        # Written down but not enabled: it cannot pass yet (see the recipe's comment). It must not
        # count as a pass either — `main` reports it as DORMANT, never PASS.
        return True, "DORMANT — " + r["fix"]
    path = pathlib.Path(state_override) if state_override else ROOT / r["state"]
    if not path.exists():
        return False, f"state missing: {r['state']} (see --capture)"
    blob = bytearray(path.read_bytes())
    if poison:
        # corrupt the first byte the check reads, then require the check to notice
        if r["check"] == "wram_ascii":
            off = r["args"]["off"]
            blob[WRAM + off] = 0x82
        elif r["check"] == "vram_matches_ref":
            w = r["args"]["word"]
            struct.pack_into("<H", blob, VRAM + 2 * w, 0x7D7)
        elif r["check"] == "bat_lead_blank":
            # put a text tile into every cell the assertion reads
            for c in r["args"]["cells"]:
                struct.pack_into("<H", blob, VRAM + 2 * c, 0x7D7)
        elif r["check"] == "card_advstride":
            # zero the routine: neither stock nor ours — the check must say so, not fall back to PASS
            off = r["args"]["off"]
            blob[CARD + off:CARD + off + len(r["args"]["want"])] = bytes(len(r["args"]["want"]))
        elif r["check"] == "tile_zero":
            # ink the tile the recipe says must be blank (a leftover glyph, exactly the defect)
            t = r["args"]["tiles"][0]
            struct.pack_into("<H", blob, VRAM + 2 * t * 16, 0x7E63)
        else:
            return False, "no poison recipe"
    ref = load(ROOT / r["ref"]) if r.get("ref") else None
    ok, detail = globals()["check_" + r["check"]](bytes(blob), **r["args"], **({"ref_blob": ref} if ref else {}))
    if poison:
        return (not ok), ("poison detected: " + detail) if not ok else "POISON NOT DETECTED"
    if ok:
        return True, detail
    if r["mode"] == "known_defect" and not strict:
        return True, f"KNOWN DEFECT — {detail} [fix: {r['fix']}]"
    return False, detail


def capture_plan():
    print("Capture plan (agent-side; cold boot only, never load_state into a live window):\n")
    seen = set()
    for r in RECIPES:
        if r["state"] in seen:
            continue
        seen.add(r["state"])
        print(f"  -> {r['state']}")
        print("     load_bios C:/AIProject/build/vendor/stocksys/syscard3.pce  (type: syscard)")
        print("     load_media <the disc under test>")
        print("     controller_macro [ {tap run} ... ]    # to the exact frame the recipe names")
        print("     save_state_file C:/AIProject/" + r["state"].replace('/', '\\'))
        if r["mode"] == "dormant":
            print("     NOTE    this state is DORMANT: what it needs is a capture on the disc that "
                  "carries the fix,")
            print("             not a new check — flip 'mode' to expect_clean once the capture exists")
        print()
    print("Then: python build/state_gate.py")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true", help="known defects count as failures")
    ap.add_argument("--recipe", help="only this recipe")
    ap.add_argument("--poison", action="store_true", help="corrupt the input and require a failure")
    ap.add_argument("--capture", action="store_true", help="print the capture plan")
    ap.add_argument("--state", help="use this .ggs instead of the recipe's state (a scratch capture, "
                                    "or a copy with its CARD RAM patched)")
    a = ap.parse_args()
    if a.capture:
        return capture_plan()

    rs = [r for r in RECIPES if not a.recipe or r["name"] == a.recipe]
    if not rs:
        print(f"no recipe named {a.recipe}")
        return 2
    worst = 0
    n_dormant = 0
    for r in rs:
        if a.poison and r["mode"] == "dormant":
            # there is nothing to poison: the recipe is not enabled, so it cannot be trusted either
            print(f"{'SKIP':12s} {r['name']:20s} DORMANT — not enabled, so not proven")
            n_dormant += 1
            continue
        ok, detail = run_recipe(r, a.strict, poison=a.poison, state_override=a.state)
        if r["mode"] == "dormant":
            label, n_dormant = "DORMANT", n_dormant + 1
        else:
            label = ("PASS (poison)" if a.poison else "PASS") if ok else "FAIL"
        print(f"{label:12s} {r['name']:20s} {detail}")
        if not ok:
            worst = 1
    if a.poison:
        print("\npoison run: every ENABLED recipe must FAIL for the harness to be trustworthy"
              + (f" ({n_dormant} dormant skipped)" if n_dormant else "") + ".")
    else:
        known = sum(1 for r in rs if r["mode"] == "known_defect" and not a.strict)
        print(f"\n{len(rs)} recipe(s), {known} known defect(s) tolerated"
              f"{', ' + str(n_dormant) + ' dormant (not enabled)' if n_dormant else ''}"
              f"{' — STRICT: none tolerated' if a.strict else ''}")
    return worst


if __name__ == "__main__":
    sys.exit(main())
