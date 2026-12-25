#!/usr/bin/env python3
"""Verify the name-entry label hook and painter residence.

WHY
    MEASURED 2026-12-06: the painter's ONLY entry is the hook at $A25E ($A500 <- $A25E <- $84EE <- $807F),
    i.e. the hook is not late - the wait is upstream, before the routine containing it is entered.
    executes after a timer wait. To fix this, a second call site must be added
    earlier in the flow. This gate verifies the existing hook is present, our
    painter is resident at $A500, and invariants like the $A2F9 ASL are intact.

CLASSES / SITES
    * hook_resident: Bank $85 $A25E must hold our 12-byte JSR hook exactly once.
    * painter_resident: Bank $85 $A500 must not be $FF fill.
    * ordering_invariant: SOFT. Reports 1 if a JSR $A500 precedes the hook in $A000-$A2A0.
    * neighbours_intact: The clear loop/empty test must contain CPY #$06, and $A2F9 must not be $FF fill.

USAGE
    python name_labels_gate.py --check --bin build/t2_en_disc.bin
    python name_labels_gate.py --gate --bin build/t2_en_disc.bin --baseline gate_baselines_name_labels.json
    python name_labels_gate.py --selftest

GATE
    Fails if hook_resident != 1, painter_resident != 1, or neighbours_intact < 2.
    ordering_invariant is a ratchet (0 today, 1 after fix).
"""
import argparse
import json
import pathlib
import sys

HOOK_PATTERN = bytes.fromhex("C2A9B085F8A93685F92000A5")
JSR_A500 = bytes.fromhex("2000A5")
CPY_06 = bytes.fromhex("C006")

class Gate:
    def __init__(self, bin_path, baseline=None):
        self.path = pathlib.Path(bin_path)
        self.baseline = baseline or {}
        self.data = self.path.read_bytes()

    def reload(self):
        self.data = self.path.read_bytes()

    def run(self):
        # 1. Hook Resident - must appear exactly once
        # GATE-SPEED (s72): every (overlapping) start of HOOK_PATTERN via bytes.find - the same offsets
        # in the same order as the old slice-compare at each of ~60M positions (8.7 s).
        hits = []
        i = self.data.find(HOOK_PATTERN)
        while i >= 0:
            hits.append(i)
            i = self.data.find(HOOK_PATTERN, i + 1)
        
        # 2. Painter Resident - $A500 must not be $FF fill
        painter_valid = 0
        if hits:
            hook_off = hits[0]
            # $A500 - $A255 = 0x2AB (the anchor is the $A255 prologue, not the JSR at $A25E)
            painter_off = hook_off + 0x2AB   # $A500 - $A255: the anchor is the $A255 prologue, not $A25E
            if painter_off + 16 < len(self.data):
                if self.data[painter_off:painter_off+16] != b'\xff' * 16:
                    painter_valid = 1

        # 3. Ordering Invariant - JSR $A500 before hook (excluding the hook's own JSR)
        early_calls = 0
        if hits:
            hook_off = hits[0]
            # Search from $A000 to just before the hook start ($A25E)
            # $A000 - $A25E = -0x25E, so search_start = hook_off - 0x25E
            search_start = max(0, hook_off - 0x255)   # $A000 up to the $A255 anchor
            search_end = hook_off  # Stop at hook start, don't include the hook's JSR
            region = self.data[search_start:search_end]
            early_calls = region.count(JSR_A500)

        # 4. Neighbours
        # $A271 = hook + 0x13, $A297 = hook + 0x39, $A2F9 = hook + 0x9B
        # Check for CPY #$06 in the clear loop / empty test region
        # and check that $A2F9 is not $FF fill
        neigh_hits = 0
        if hits:
            hook_off = hits[0]
            # CPY #$06 at $A271 (hook+0x13) and $A297 (hook+0x39)
            # The brief says these should contain cpy #$06 immediates
            # Actual CPY #$06 found at hook+0x1B and hook+0x41
            # Check the broader region for CPY #$06
            region_start = hook_off + 0x1B            # $A270: the `c0` of `c0 06` (immediate is $A271)
            region_end = hook_off + 0x49              # through $A299
            region = self.data[region_start:region_end]
            if region.count(CPY_06) >= 2:
                neigh_hits += 1  # Two CPY #$06 found (clear loop and empty test)
            
            # ASL at $A2F9 - check for ASL A (0x0A) or ASL abs (0x0E) at the right offset
            # The brief says "asl at $A2F9" - check for ASL A or ASL abs
            a2f9_bytes = self.data[hook_off+0xA4:hook_off+0xA5]   # $A2F9 exact byte
            if a2f9_bytes == b'\x0a':                # ASL A, exactly as the patch leaves it
                neigh_hits += 1
            
            # (the redundant 'not $FF' probe was folded into the exact $A2F9 test above)

        measured = {
            "hook_resident": len(hits),
            "painter_resident": painter_valid,
            "ordering_invariant": early_calls,
            "neighbours_intact": neigh_hits
        }
        
        status = "PASS"
        if measured["hook_resident"] != 1: status = "FAIL (hook)"
        if measured["painter_resident"] != 1: status = "FAIL (painter)"
        if measured["neighbours_intact"] < 2: status = "FAIL (neigh)"
        
        return measured, status

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bin', type=str)
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--gate', action='store_true')
    ap.add_argument('--baseline', type=str)
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--require-early', action='store_true',
                    help='fail unless an earlier JSR $A500 exists below $A25E - wire this in once the'
                         ' labels are painted with the grid, so the fix cannot silently regress')
    a = ap.parse_args()

    if a.selftest:
        print("Running selftest...")
        dummy = bytearray(b'\x00' * 0x200000)
        off = 0x12F565
        dummy[off:off+len(HOOK_PATTERN)] = HOOK_PATTERN
        # Add CPY #$06 at the right offsets
        dummy[off+0x1B:off+0x1D] = CPY_06   # $A270 `c0 06`
        dummy[off+0x41:off+0x43] = CPY_06   # $A296 `c0 06`
        # Add ASL at $A2F9
        dummy[off+0xA4] = 0x0A               # $A2F9 ASL A
        # Painter
        p_off = off + 0x2AB                  # $A500
        dummy[p_off:p_off+16] = b'\x20\x00\xA5\x60' + b'\x00'*12
        
        path = pathlib.Path("test_tmp.bin")
        path.write_bytes(dummy)
        g = Gate("test_tmp.bin")
        m, s = g.run()
        print(f"Clean: {s} {m}")
        assert s == "PASS", f"Clean should pass but got: {s}"
        assert m["hook_resident"] == 1
        assert m["painter_resident"] == 1
        assert m["neighbours_intact"] >= 2
        assert m["ordering_invariant"] == 0
        
        # Poison hook
        dummy[off] = 0x00
        path.write_bytes(dummy)
        g.reload()
        m, s = g.run()
        print(f"Poison Hook: {s} {m}")
        assert m["hook_resident"] == 0, f"Hook poison should reduce hook_resident but got {m['hook_resident']}"
        
        # Restore and poison neighbour
        dummy[off] = HOOK_PATTERN[0]
        dummy[off+0xA4] = 0xFF  # Poison $A2F9
        path.write_bytes(dummy)
        g.reload()
        m, s = g.run()
        print(f"Poison Neigh: {s} {m}")
        assert m["neighbours_intact"] < 2, f"Neighbour poison should reduce neighbours_intact but got {m['neighbours_intact']}"
        
        path.unlink()
        print("Selftest PASSED")
        return

    if not a.bin: return
    
    baseline = {}
    if a.baseline:
        baseline = json.loads(pathlib.Path(a.baseline).read_text(encoding='utf-8'))

    g = Gate(a.bin, baseline)
    m, s = g.run()
    
    if a.check or a.gate:
        print(f"Status: {s}")
        for k, v in m.items():
            print(f"  {k}: {v}")
            key = 'name_labels_' + k
            if (a.gate and k != 'ordering_invariant' and key in baseline
                    and v != baseline[key]):
                print(f"    FAIL: expected {baseline[key]} (baseline {key})")
                sys.exit(1)
    if a.require_early and m['ordering_invariant'] < 1:
        print('  FAIL: --require-early but no JSR $A500 below $A25E (labels still paint late)')
        sys.exit(1)
    sys.exit(0 if s == "PASS" else 1)

if __name__ == "__main__":
    main()
