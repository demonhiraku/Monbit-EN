"""Prove the on-disk build artifacts are CURRENT and CORRECT before anything ships.

Why this exists: on 2026-11-30 a stale `bank68_install.bin` (4096 B, from an abandoned 2-record design)
was appended to the disc because a generator printed a warning and carried on. The runtime DTE table was
never installed, every text code expanded to $00, and dialogue lost all compressed pairs. Nothing in the
tree objected. This script is the objection.

    python build/verify_outputs.py            # verify, exit 1 on any failure
    python build/verify_outputs.py -v         # list every check, pass or fail

Checks, cheapest first:
  1. inputs exist and are non-empty (build/helpers/install.bin, dispatch.bin, tramp.bin, the DTE table)
  2. sizes are the design values (bank68.bin = bank68_install.bin = 8192, install blob = 4 records)
  3. content: the DTE table is at bank offset $1E00 in BOTH bank68.bin and the install blob, and it
     matches build/tr/dte_dict_rec96.bin byte for byte
  4. content: the disc's appended records carry the table, and the IPL block says IPLBLN = 4
  5. freshness: every derived artifact is at least as new as the input that produces it
  6. freshness, TEXT CHAIN: the work set reaches the disc. Six pairs, one per `rec_assemble.sh` step:

        en_all_rec.tsv -> en_all_rec.cfit.tsv -> dte_out_rec.tsv -> t2_en_dte_rec.bin -> t2_en_disc.bin
        dte_table_rec.bin -> dte_out_rec.tsv,  dte_table_rec.bin -> t2_en_dte_rec.bin

     The last two exist because both the hex output and the image encode against whatever
     `dte_table_rec.bin` holds NOW: a fresh table with an old image means the disc still expands the
     OLD codes. This chain is the reason the script exists in its present form - on 2026-12-01 the work
     set was 895 rewrites ahead of the image (02:46 vs 01:38) and every structural check above was
     green, because not one of them named the corpus.
  7. the cue points at a track file that exists and is not older than its inputs

Check count: 38 in the current tree = 32 on the machine-code chain (1-5, 7) + 6 on the text chain (6).
A link whose two ends are both absent is skipped, so a tree without the text artifacts still verifies.
"""
from __future__ import annotations

import argparse
import hashlib
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
B = ROOT / "build"
H = B / "helpers"

TABLE_OFF = 0x1E00          # bank offset of $DE00 (the DTE table)
BANK_SIZE = 8192
RECORDS = 4
SECTOR = 2352
IPL_SECTOR = 230 + 1        # track-relative sector holding the IPL block

fails: list[str] = []
notes: list[str] = []


def check(ok: bool, label: str, detail: str = "") -> bool:
    if not ok:
        fails.append(f"{label}: {detail}" if detail else label)
    notes.append(("PASS  " if ok else "FAIL  ") + label + ("" if ok or not detail else f"  ({detail})"))
    return ok


def sha(p: pathlib.Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()

    table_p = B / "tr" / "dte_dict_rec96.bin"
    install_p = H / "install.bin"
    bank_p = B / "bank68.bin"
    blob_p = B / "bank68_install.bin"
    disc_p = B / "t2_en_disc.bin"
    cue_p = B / "monbit_disc.cue"

    # 1. inputs
    for p, label in ((table_p, "DTE table"), (install_p, "installer stub"),
                     (H / "dispatch.bin", "dispatcher"), (H / "tramp.bin", "trampoline")):
        if not check(p.exists(), f"input exists: {p.relative_to(ROOT)}"):
            continue
        check(p.stat().st_size > 0, f"input non-empty: {p.relative_to(ROOT)}", "0 bytes")
    if fails:
        report(a.verbose)
        return 1

    table = table_p.read_bytes()
    check(len(table) == 192, "DTE table is 192 B (96 codes)", f"{len(table)} B")
    install = install_p.read_bytes()
    check(install[:5] != b"\x00" * 5, "installer stub is not zero fill")

    # 2/3. the two disc-bound images
    for p in (bank_p, blob_p):
        if not check(p.exists(), f"artifact exists: {p.relative_to(ROOT)}"):
            continue
        data = p.read_bytes()
        check(len(data) == BANK_SIZE, f"{p.name} is {BANK_SIZE} B", f"{len(data)} B")
        if len(data) == BANK_SIZE:
            check(data[TABLE_OFF:TABLE_OFF + len(table)] == table,
                  f"{p.name} carries the DTE table at ${TABLE_OFF + 0xC000:04X}",
                  "table bytes differ from dte_dict_rec96.bin")
        if p is blob_p:
            # only the install blob is supposed to carry the installer stub; bank68.bin is the
            # renderer image and never holds it.
            check(install in data, "bank68_install.bin contains the installer stub",
                  "install.bin not found inside the blob")

    # 4. the disc actually got the install
    if check(disc_p.exists(), "disc image exists: build/t2_en_disc.bin"):
        disc = disc_p.read_bytes()
        check(len(disc) % SECTOR == 0, "disc image is whole sectors", f"{len(disc) % SECTOR} leftover")
        if len(disc) % SECTOR == 0:
            ipl = IPL_SECTOR * SECTOR + 16
            if ipl + 4 <= len(disc):
                check(disc[ipl + 3] == RECORDS, "IPL block asks for 4 records",
                      f"IPLBLN = {disc[ipl + 3]}")
            # the records the BIOS loads are the ones IPLBLK names: since s56 the voice-subtitle
            # bank $69 follows them, so "the last 4 sectors" is no longer bank $68
            blk = int.from_bytes(disc[ipl:ipl + 3], 'big')
            o = (IPL_SECTOR - 1 + blk) * SECTOR
            tail = disc[o:o + RECORDS * SECTOR]
            check(table in tail, "disc IPLBLK records carry the DTE table",
                  f"table absent from the 4 records at IPLBLK {blk} - the install did not land")

    # 5. freshness: where the "assemble -> generate -> install" chain can silently go stale
    if bank_p.exists() and blob_p.exists() and install_p.exists():
        check(blob_p.stat().st_mtime >= install_p.stat().st_mtime,
              "bank68_install.bin is newer than install.bin",
              "the blob predates its own input - regenerate before shipping")
        check(bank_p.stat().st_mtime >= install_p.stat().st_mtime,
              "bank68.bin is newer than install.bin")
    if disc_p.exists() and blob_p.exists():
        check(disc_p.stat().st_mtime >= blob_p.stat().st_mtime,
              "disc image is newer than the install blob",
              "the disc predates the blob - the new install never reached it")
    # Each helper blob must be newer than ITS OWN source. The old form compared the blob against
    # min(mtime of every *.asm), which is vacuous the moment one .asm is older than the rest: on
    # 2026-12-06 disc_glyph.asm gained the $81A5 next-page-marker branch and an unchanged sibling
    # kept the check green, so a fix could sit in source and never reach the disc. Pair them.
    stale = []
    for asm in sorted(H.glob("*.asm")):
        bin_p = asm.with_suffix(".bin")
        if bin_p.exists() and bin_p.stat().st_mtime < asm.stat().st_mtime:
            stale.append(f"{bin_p.name} < {asm.name}")
    check(not stale,
          "every helper .bin is newer than its own .asm"
          + (f" (STALE: {', '.join(stale)})" if stale else ""),
          "re-assemble with build/tools/wla (wla-huc6280 then wlalink -b) before building the disc")

    # THE STAGE EDGE (2026-12-06). The disc stage assembles helpers but NEVER compiles text, so a
    # text-stage .py edited after the body image means the body does not contain that code - and
    # every gate stays green because they all read the (stale) body. This is the exact gap that let a
    # `compose()`/`enc_body()` change "pass" while the disc shipped the old text.
    #
    # s46c: this used to be an MTIME comparison against a hand-written six-name list. Two measured
    # problems (s34 audit): a `git checkout` bumps a module's mtime without changing a byte, so the
    # release gate went permanently red - and a red gate gets ignored; and the list was wrong, since
    # rec_assemble.sh runs 21 stages (`rewrap_corpus`, `tr_shorten`, `short_record_apply`,
    # `indent_patch` were all missing, two of which write into the body). Now `rec_assemble.sh` stamps
    # the body with the sha256 of every module it invokes - derived from the script itself - and this
    # check compares CONTENT.
    body_img = ROOT / 'build/t2_en_dte_rec.bin'
    if body_img.exists():
        import text_stage_stamp as TS
        ok_stamp, why = TS.check()
        check(ok_stamp, 'body image is newer than every text-stage module (by content)', why)

    # 6. freshness, TEXT CHAIN. Sections 1-5 only know the machine code. On 2026-12-01 the work set was
    # 895 rewrites ahead of the image and all 32 checks above were green, because no pair named the
    # corpus: the text edit reached no artifact and the release gate still said OK. Each link below is
    # one `rec_assemble.sh` step, so a downstream file older than its input means that step has not been
    # re-run since the text changed.
    work_p = B / "tr" / "en_all_rec.tsv"       # step 0: the merged work set (replay of corpus.tsv)
    fit_p = B / "tr" / "en_all_rec.cfit.tsv"   # step 1: dte_fit --out-fit
    hex_p = B / "tr" / "dte_out_rec.tsv"       # step 1: dte_fit --out-hex, then fix_line_starts.py
    ttab_p = B / "dte_table_rec.bin"           # step 1: dte_fit --out-dict (frozen 96-code table)
    rec_p = B / "t2_en_dte_rec.bin"            # step 3: reinsert --out
    # (t2_en_disc.bin is disc_p, bound in section 1; disc_only_install.py --src defaults to rec_p.)
    chain = (
        (fit_p, work_p, "en_all_rec.cfit.tsv is newer than en_all_rec.tsv",
         "the fit predates the work set - the text changed after it; re-run dte_fit "
         "(rec_assemble.sh step 1)"),
        (hex_p, fit_p, "dte_out_rec.tsv is newer than en_all_rec.cfit.tsv",
         "the hex table predates the fit - re-run dte_fit --out-hex"),
        (hex_p, ttab_p, "dte_out_rec.tsv is newer than the DTE table it was encoded with",
         "the hex rows expand against an older dte_table_rec.bin - re-run dte_fit, then "
         "fix_line_starts.py"),
        (rec_p, hex_p, "t2_en_dte_rec.bin is newer than dte_out_rec.tsv",
         "the rec body predates the hex table - reinsert never wrote the new rows"),
        (rec_p, ttab_p, "t2_en_dte_rec.bin is newer than the DTE table it must carry",
         "the image predates the table - the disc would expand the old codes"),
        (disc_p, rec_p, "disc image is newer than the rec body",
         "t2_en_disc.bin predates t2_en_dte_rec.bin - disc_only_assemble.sh never re-ran"),
    )
    for newer, older, label, why in chain:
        if not newer.exists() and not older.exists():
            continue                    # neither end of this link is in this tree: not modelled here
        if not (newer.exists() and older.exists()):
            gone = newer if not newer.exists() else older
            check(False, label, f"chain broken: {gone.relative_to(ROOT)} is missing")
            continue
        # mtime, not content: the disc is NOT a prefix of the body (disc_only_assemble re-applies the
        # label / item-name / short-record / outside-class patches and re-checksums 323 sectors), so a
        # byte comparison cannot prove anything here. A rebuild that reproduces identical bytes is
        # handled where it happens: `selftest_build_tools.check_dry_run` restores the mtimes of the
        # files whose content did not change.
        check(newer.stat().st_mtime >= older.stat().st_mtime, label, why)

    # 7. the cue must point at a real, fresh track file
    if check(cue_p.exists(), "cue exists: build/monbit_disc.cue"):
        cue = cue_p.read_text(errors="replace")
        for m in re.finditer(r'FILE\s+"([^"]+)"', cue):
            ref = pathlib.Path(m.group(1))
            ref = ref if ref.is_absolute() else (ROOT / ref)
            ok = check(ref.exists(), f"cue target exists: {m.group(1)}")
            if ok and disc_p.exists() and ref.resolve() == disc_p.resolve():
                check(ref.stat().st_size == disc_p.stat().st_size, "cue target size matches disc image")

    report(a.verbose)
    return 1 if fails else 0


def report(verbose: bool) -> None:
    if verbose:
        for n in notes:
            print(" ", n)
    if fails:
        print(f"\n{len(fails)} CHECK(S) FAILED - artifacts are stale or malformed:")
        for f in fails:
            print("  -", f)
        print("\nDo not ship. A stale text-chain link (check 6) is rebuilt by "
              "`bash build/rec_assemble.sh` (frozen: needs ALLOW_BUILD=1 plus a reason); a stale disc "
              "by `bash build/disc_only_assemble.sh`.")
    else:
        print(f"all {len(notes)} checks passed - artifacts are current and carry the 96-code table")


if __name__ == "__main__":
    sys.exit(main())
