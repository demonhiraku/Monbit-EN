#!/usr/bin/env python3
"""party_names_gate - the three party names on the BUILT disc (PARTY-NAMES-1, s84).

The save block holds hero $36B0-$36B5, Marble $36B6-$36B8 (unused) and the dragon $36B9-$36BE; $36BF is the first
byte of the story flags. Before s84 the dragon's sixth letter and an $FF landed on the flags, and the panel drew
Marble's and the dragon's names until it met an $FF that was not there: garbage, overwritten RAM, battle crashes.

Checks: (1) the naming screen writes only $36B9-$36BE; (2) both name routines are on the disc as assembled;
(3) the panel routine draws each name in four tiles of its own and stops (name4x7_sim); (4) the dialogue copier,
run in the simulator, gives the right name for all three, never more than six letters.

    python build/party_names_gate.py [disc]
"""
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'build'), str(ROOT / 'build/tr')]
from cpu_sim import CPU                   # noqa: E402
import romaji_name_patch as RN            # noqa: E402

DISC = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'build/t2_en_disc.bin'
H = ROOT / 'build/helpers'
BASE85 = 0x108255 - 0x255                 # user-data offset of bank $85's $A000
fails = 0


def check(ok, msg):
    global fails
    fails += not ok
    print(f'  {"PASS" if ok else "FAIL"} {msg}')


raw = DISC.read_bytes()
ud = b''.join(raw[i + 16:i + 2064] for i in range(0, len(raw), 2352))
at = lambda a, n: ud[BASE85 + a - 0xA000:BASE85 + a - 0xA000 + n]      # noqa: E731
for op in RN.DRAGON_OPS:
    check(at(op - 1, 8) == bytes.fromhex('a9b985f8a93685f9'), f'${op - 1:04X}: dragon slot $36B9 ({at(op - 1, 8).hex()})')
check(at(RN.CLEAR_END, 4) == b'\xEA' * 4, f'${RN.CLEAR_END:04X}: no end byte written on the story flags')
check(at(RN.CLEAR_OP, 1) == at(RN.EMPTY_OP, 1) == b'\x06', 'the screen handles six letters: $36B9-$36BE')
n47, nc = (H / 'name4x7.bin').read_bytes(), (H / 'namecopy.bin').read_bytes()
for name, blob in (('name4x7', n47), ('namecopy', nc)):
    check(ud.count(blob) >= 1, f'{name}.bin is on the disc as assembled')
check(len(nc) == 0xC0 and nc[-6:] == b'Marble', 'the constant "Marble" ends the bank')
r = subprocess.run([sys.executable, str(ROOT / 'build/tr/name4x7_sim.py')], capture_output=True, text=True)
check(r.returncode == 0, 'panel routine: ' + (r.stdout.strip().splitlines() or ['no output'])[-1])


def copy(src, hero, dragon):
    mem = bytearray(0x10000)
    mem[0xDAC1:0xDAC1 + len(n47)] = n47
    mem[0xDF40:0xDF40 + len(nc)] = nc
    mem[0x36B0:0x36BF] = (hero + b'\x1A' * 6)[:6] + b'\x8F\x19\x11' + (dragon + b'\x1A' * 6)[:6]
    mem[0x36BF] = 0xDD
    mem[0x20F8:0x20FC] = bytes([src & 255, src >> 8, 0x00, 0x30])
    mem[0x3000:0x3010] = b'\xEE' * 16
    cpu = CPU(mem)
    cpu.run(0xDF40)
    n = mem[0x20FA]
    return bytes(mem[0x3000:0x3000 + n]), bytes(mem[0x3006:0x3010]) == b'\xEE' * 10


for hero, dragon in ((b'the user', b'Jerry'), (b'ABCDEF', b'UVWXYZ'), (b'A', b'B')):
    for src, want in ((0x36B0, hero), (0x36B5, b'Marble'), (0x36BA, dragon)):
        got, bounded = copy(src, hero, dragon)
        check(got == want and bounded, f'dialogue copier ${src:04X}: {got!r} (want {want!r})')
print('PASS party_names' if not fails else f'FAIL party_names: {fails}')
sys.exit(1 if fails else 0)
