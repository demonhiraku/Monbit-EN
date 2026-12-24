"""Extract PCE VRAM (64 KB) from a mednafen_pce serialize blob.

mednafen_pce exposes no RETRO_MEMORY_VIDEO_RAM region, so VRAM has to be cut
out of the savestate stream. Layout is a flat variable stream:
    u8 namelen, name[namelen], u32 size (LE), data[size]
VRAM is the var named "VRAM" with size 0x10000.

Usage: python build/vram_dump.py [--state raw] [--out bin] [--blob raw]
"""
import argparse
import ctypes
import pathlib
import struct
from ctypes import POINTER, byref, c_bool, c_char_p, c_double, c_float, c_size_t, c_uint, c_void_p

import pceharness as H


def parse_vars(blob, verbose=False):
    out, pos = {}, 0
    while pos < len(blob) - 6:
        ln = blob[pos]
        name = blob[pos + 1:pos + 1 + ln]
        if 1 <= ln <= 64 and all(32 <= c < 127 for c in name):
            sz = struct.unpack("<I", blob[pos + 1 + ln:pos + 5 + ln])[0]
            if sz and pos + 5 + ln + sz <= len(blob):
                out.setdefault(name.decode(), (pos + 5 + ln, sz))
                pos += 5 + ln + sz
                continue
        pos += 1
    if verbose:
        for k, v in out.items():
            if v[1] >= 1024:
                print(f"  {k:<24} off={v[0]:>7} size={v[1]}")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default="build/state_auto.raw")
    ap.add_argument("--out", default="build/mem_font/mem3_video_ram.bin")
    ap.add_argument("--blob", default=None, help="also keep the raw serialize blob here")
    a = ap.parse_args()

    core = ctypes.CDLL(H.CORE)
    for fn, args in (("retro_set_environment", [H.ENV_CB]), ("retro_set_video_refresh", [H.VIDEO_CB]),
                     ("retro_set_audio_sample", [H.AUDIO_CB]),
                     ("retro_set_audio_sample_batch", [H.AUDIO_BATCH_CB]),
                     ("retro_set_input_poll", [H.POLL_CB]), ("retro_set_input_state", [H.STATE_CB])):
        getattr(core, fn).argtypes = args
    core.retro_load_game.restype = c_bool
    core.retro_load_game.argtypes = [POINTER(H.GameInfo)]
    core.retro_unserialize.restype = c_bool
    core.retro_unserialize.argtypes = [c_void_p, c_size_t]
    core.retro_serialize.restype = c_bool
    core.retro_serialize.argtypes = [c_void_p, c_size_t]
    core.retro_serialize_size.restype = c_size_t
    core.retro_set_controller_port_device.argtypes = [c_uint, c_uint]

    core.retro_set_environment(H._ENV)
    core.retro_set_video_refresh(H._VIDEO)
    core.retro_set_audio_sample(H._AUDIO)
    core.retro_set_audio_sample_batch(H._AUDIO_BATCH)
    core.retro_set_input_poll(H._POLL)
    core.retro_set_input_state(H._STATE)
    core.retro_init()
    gi = H.GameInfo(c_char_p(H.CUE.encode()), None, 0, None)
    if not core.retro_load_game(byref(gi)):
        print("FAIL load_game")
        return 1
    core.retro_set_controller_port_device(0, 1)
    core.retro_run()  # one frame so the VDC is initialised

    blob0 = pathlib.Path(a.state).read_bytes()
    buf = ctypes.create_string_buffer(blob0, len(blob0))
    ok = core.retro_unserialize(ctypes.cast(buf, c_void_p), c_size_t(len(blob0)))
    print(f"unserialize {a.state}: {ok}")
    core.retro_run()

    n = core.retro_serialize_size()
    sbuf = ctypes.create_string_buffer(n)
    ok = core.retro_serialize(ctypes.cast(sbuf, c_void_p), c_size_t(n))
    print(f"serialize: {ok} ({n} bytes)")
    blob = ctypes.string_at(sbuf, n)
    if a.blob:
        pathlib.Path(a.blob).write_bytes(blob)

    vars_ = parse_vars(blob)
    print(f"vars found: {len(vars_)}")
    # diagnostics
    big = sorted(((v[1], k) for k, v in vars_.items()), reverse=True)[:8]
    for s, k in big:
        print(f"  {k:<24} {s}")
    if "VRAM" not in vars_:
        print("VRAM not present; trying known-state parse")
        vars_ = parse_vars(blob0)
        blob = blob0
        print(f"  vars in state file: {len(vars_)}; VRAM={'VRAM' in vars_}")
    if "VRAM" in vars_:
        off, sz = vars_["VRAM"]
        vram = blob[off:off + sz]
        print(f"VRAM off={off} size={sz}")
        pathlib.Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(a.out).write_bytes(vram)
        print(f"wrote {a.out}")
    core.retro_unload_game()
    core.retro_deinit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
