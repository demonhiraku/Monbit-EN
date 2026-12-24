"""Minimal headless libretro host for PC Engine CD QA.

Runs a core with no GUI, injects joypad input on chosen frames, writes PNG
screenshots and RAM dumps. Python 3 standard library only (ctypes + zlib).

Usage:
  python pceharness.py --frames 900 --shot out.png --press START:120 --ram ram.bin
  python pceharness.py --frames 600 --press START:120,RUN:400 --shot a.png
"""
import argparse
import ctypes
import os
from ctypes import CFUNCTYPE, POINTER, byref, c_bool, c_char_p, c_double, c_float
from ctypes import c_int16, c_int, c_size_t, c_uint, c_uint16, c_uint32, c_void_p
import pathlib
import struct
import zlib

_VENDOR_CORE = pathlib.Path(__file__).resolve().parent / "vendor/mednafen_pce_libretro.dll"
CORE = str(_VENDOR_CORE) if _VENDOR_CORE.is_file() else r"D:/ROMS/RetroArch/cores/mednafen_pce_libretro.dll"
CUE = r"C:/AIProject/Games/Seiryuu Densetsu - Monbit (Japan) (Rev 4).cue"
_VENDOR_SYS = pathlib.Path(__file__).resolve().parent / "vendor/stocksys"
SYSDIR = str(_VENDOR_SYS).encode() if _VENDOR_SYS.is_dir() else b"D:/ROMS/RetroArch/system"

# RETRO_DEVICE_ID_JOYPAD_*
PAD = {"B": 0, "Y": 1, "SELECT": 2, "START": 3, "UP": 4, "DOWN": 5, "LEFT": 6,
       "RIGHT": 7, "A": 8, "X": 9, "L": 10, "R": 11, "L2": 12, "R2": 13}
PCE_RUN = PAD["START"]  # PC Engine RUN == retro START


class Geometry(ctypes.Structure):
    _fields_ = [("base_width", c_uint), ("base_height", c_uint),
                ("max_width", c_uint), ("max_height", c_uint), ("aspect_ratio", c_float)]


class Timing(ctypes.Structure):
    _fields_ = [("fps", c_double), ("sample_rate", c_double)]


class AVInfo(ctypes.Structure):
    _fields_ = [("geometry", Geometry), ("timing", Timing)]


class GameInfo(ctypes.Structure):
    _fields_ = [("path", c_char_p), ("data", c_void_p), ("size", c_size_t), ("meta", c_char_p)]


ENV_CB = CFUNCTYPE(c_bool, c_uint, c_void_p)
VIDEO_CB = CFUNCTYPE(None, c_void_p, c_uint, c_uint, c_size_t)
AUDIO_CB = CFUNCTYPE(None, c_int16, c_int16)
AUDIO_BATCH_CB = CFUNCTYPE(c_size_t, POINTER(c_int16), c_size_t)
POLL_CB = CFUNCTYPE(None)
STATE_CB = CFUNCTYPE(c_int16, c_uint, c_uint, c_uint, c_uint)

frames_out = []          # (w, h, pitch, bytes) of the latest frame
pressed = set()          # joypad ids currently held
pixel_fmt = [2]          # 2 = RGB565
_warned = []

# The core keeps the pointers we hand it beyond the callback, so they must live
# in real buffers. Returning a pointer to a temporary crashes the core later.
SYSDIR_BUF = ctypes.create_string_buffer(SYSDIR)
SYSDIR_PTR = ctypes.cast(SYSDIR_BUF, c_char_p)


def set_sysdir(path):
    """Point the core at a different System Card directory (e.g. a patched syscard)."""
    global SYSDIR_BUF, SYSDIR_PTR
    SYSDIR_BUF = ctypes.create_string_buffer(str(path).encode())
    SYSDIR_PTR = ctypes.cast(SYSDIR_BUF, c_char_p)


class RetroLogCallback(ctypes.Structure):
    _fields_ = [("log", CFUNCTYPE(None, c_int, c_char_p))]


def log_cb(level, fmt):
    if fmt:
        try:
            print("  [core]", fmt.decode("utf-8", "replace"))
        except Exception:
            pass


_LOG_CB = RetroLogCallback(CFUNCTYPE(None, c_int, c_char_p)(log_cb))


def env_cb(cmd, data):
    if os.environ.get("PCE_TRACE"):
        print(f"  env cmd={cmd} ptr={'yes' if data else 'NULL'}", flush=True)
    if cmd == 27:  # GET_LOG_INTERFACE — declining leaves the core a NULL logger
        ctypes.cast(data, POINTER(RetroLogCallback))[0] = _LOG_CB
        return True
    # 9 = GET_SYSTEM_DIRECTORY, 31 = GET_SAVE_DIRECTORY
    if cmd in (9, 31):
        p = ctypes.cast(data, POINTER(c_char_p))
        p[0] = SYSDIR_PTR
        return True
    if cmd == 10:  # SET_PIXEL_FORMAT
        pixel_fmt[0] = ctypes.cast(data, POINTER(c_uint))[0]
        return True
    if cmd in (15, 16, 25, 27, 36, 37, 38, 39, 40, 52, 53, 54, 55, 56, 57, 58, 59, 60):
        # GET_VARIABLE*, GET_LOG_INTERFACE, core-option and message commands:
        # declining makes the core fall back to its own defaults.
        return False
    if len(_warned) < 12 and cmd not in _warned:
        _warned.append(cmd)
    return False


def video_cb(data, width, height, pitch):
    if not data:
        return  # duped frame
    n = pitch * height
    frames_out.append((width, height, pitch, ctypes.string_at(data, n)))


def audio_cb(l, r):
    return


def audio_batch_cb(buf, count):
    return count


def poll_cb():
    return


def state_cb(port, device, index, ident):
    if port != 0:
        return 0
    return 1 if ident in pressed else 0


def rgb565_to_rgb(buf, width, height, pitch):
    rows = []
    for y in range(height):
        off = y * pitch
        row = bytearray()
        for x in range(width):
            v = buf[off + x * 2] | (buf[off + x * 2 + 1] << 8)
            r = ((v >> 11) & 0x1F) * 255 // 31
            g = ((v >> 5) & 0x3F) * 255 // 63
            b = (v & 0x1F) * 255 // 31
            row += bytes((r, g, b))
        rows.append(bytes(row))
    return b"".join(rows)


def write_png(path, rgb, width, height):
    raw = b"".join(b"\x00" + rgb[y * width * 3:(y + 1) * width * 3] for y in range(height))

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n" +
           chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    pathlib.Path(path).write_bytes(png)


# Callback objects must be kept alive for the whole run: passing them inline lets
# CPython collect them, and the core then calls freed memory (access violation).
_ENV = ENV_CB(env_cb)
_VIDEO = VIDEO_CB(video_cb)
_AUDIO = AUDIO_CB(audio_cb)
_AUDIO_BATCH = AUDIO_BATCH_CB(audio_batch_cb)
_POLL = POLL_CB(poll_cb)
_STATE = STATE_CB(state_cb)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", type=int, default=600)
    ap.add_argument("--shot", default=None)
    ap.add_argument("--shots", default="", help="comma-separated frame numbers to capture")
    ap.add_argument("--ram", default=None, help="dump system RAM here at the end")
    ap.add_argument("--mem", default=None, help="directory: dump every memory region at the end")
    ap.add_argument("--state", default=None, help="load a .state savestate before running")
    ap.add_argument("--press", default="", help="NAME:frame,NAME:frame (held 8 frames)")
    ap.add_argument("--core", default=CORE)
    ap.add_argument("--content", default=CUE)
    ap.add_argument("--sysdir", default=None, help="directory holding syscard3.pce (default: RetroArch system)")
    ap.add_argument("--save-state", default=None, help="serialize the machine to this file at the end")
    a = ap.parse_args()

    if a.sysdir:
        set_sysdir(a.sysdir)

    plan = {}
    if a.press:
        for item in a.press.split(","):
            name, _, fr = item.partition(":")
            name = name.strip().upper()
            if name in PAD:
                plan.setdefault(int(fr), []).append(PAD[name])

    core = ctypes.CDLL(a.core)
    core.retro_set_environment.argtypes = [ENV_CB]
    core.retro_set_video_refresh.argtypes = [VIDEO_CB]
    core.retro_set_audio_sample.argtypes = [AUDIO_CB]
    core.retro_set_audio_sample_batch.argtypes = [AUDIO_BATCH_CB]
    core.retro_set_input_poll.argtypes = [POLL_CB]
    core.retro_set_input_state.argtypes = [STATE_CB]
    core.retro_load_game.restype = c_bool
    core.retro_load_game.argtypes = [POINTER(GameInfo)]
    core.retro_get_system_av_info.argtypes = [POINTER(AVInfo)]
    core.retro_get_memory_size.restype = c_size_t
    core.retro_get_memory_size.argtypes = [c_uint]
    core.retro_get_memory_data.restype = c_void_p
    core.retro_get_memory_data.argtypes = [c_uint]
    core.retro_set_controller_port_device.argtypes = [c_uint, c_uint]

    core.retro_set_environment(_ENV)
    core.retro_set_video_refresh(_VIDEO)
    core.retro_set_audio_sample(_AUDIO)
    core.retro_set_audio_sample_batch(_AUDIO_BATCH)
    core.retro_set_input_poll(_POLL)
    core.retro_set_input_state(_STATE)
    core.retro_init()

    gi = GameInfo(c_char_p(a.content.encode()), None, 0, None)
    if not core.retro_load_game(byref(gi)):
        print("FAIL: retro_load_game rejected the content")
        core.retro_deinit()
        return 1

    av = AVInfo()
    core.retro_get_system_av_info(byref(av))
    print(f"loaded: {av.geometry.base_width}x{av.geometry.base_height} @ {av.timing.fps:.2f} fps")
    core.retro_set_controller_port_device(0, 1)  # JOYPAD

    if a.state:
        core.retro_serialize_size.restype = c_size_t
        core.retro_unserialize.restype = c_bool
        core.retro_unserialize.argtypes = [c_void_p, c_size_t]
        blob = pathlib.Path(a.state).read_bytes()
        buf = ctypes.create_string_buffer(blob, len(blob))
        ok = core.retro_unserialize(ctypes.cast(buf, c_void_p), c_size_t(len(blob)))
        print(f"state: {a.state} -> {'loaded' if ok else 'REJECTED'} ({len(blob)} bytes)")

    shot_frames = {int(x) for x in a.shots.split(",") if x.strip().isdigit()}

    for f in range(a.frames):
        pressed.clear()
        for start, keys in plan.items():
            if start <= f < start + 8:
                pressed.update(keys)
        core.retro_run()
        if f in shot_frames and frames_out:
            w, h, pitch, buf = frames_out[-1]
            name = f"{a.shot.rsplit('.', 1)[0]}_{f}.png" if a.shot else f"frame_{f}.png"
            write_png(name, rgb565_to_rgb(buf, w, h, pitch), w, h)
            print(f"shot: {name}")

    if a.shot and frames_out:
        w, h, pitch, buf = frames_out[-1]
        write_png(a.shot, rgb565_to_rgb(buf, w, h, pitch), w, h)
        print(f"shot: {a.shot} ({w}x{h})")

    if a.ram:
        size = core.retro_get_memory_size(2)  # RETRO_MEMORY_SYSTEM_RAM
        ptr = core.retro_get_memory_data(2)
        if size and ptr:
            pathlib.Path(a.ram).write_bytes(ctypes.string_at(ptr, size))
            print(f"ram: {a.ram} ({size} bytes)")

    if a.save_state:
        core.retro_serialize_size.restype = c_size_t
        core.retro_serialize.restype = c_bool
        core.retro_serialize.argtypes = [c_void_p, c_size_t]
        n = core.retro_serialize_size()
        buf = ctypes.create_string_buffer(n)
        if core.retro_serialize(ctypes.cast(buf, c_void_p), c_size_t(n)):
            pathlib.Path(a.save_state).write_bytes(ctypes.string_at(buf, n))
            print(f"state: {a.save_state} ({n} bytes)")
        else:
            print("state: serialize FAILED")

    if a.mem:
        outdir = pathlib.Path(a.mem)
        outdir.mkdir(parents=True, exist_ok=True)
        names = {0: "save_ram", 1: "rtc", 2: "system_ram", 3: "video_ram", 4: "card_ram"}
        got = set()
        for t in range(5):
            size = core.retro_get_memory_size(t)
            ptr = core.retro_get_memory_data(t)
            if size and ptr:
                fn = outdir / f"mem{t}_{names.get(t, 'x')}.bin"
                fn.write_bytes(ctypes.string_at(ptr, size))
                got.add(t)
                print(f"mem{t} {names.get(t, '?'):<10} {size:>7} bytes -> {fn.name}")
        # mednafen_pce exposes no VIDEO_RAM region through retro_get_memory_data,
        # so pull VRAM out of a serialize blob instead (simple var stream:
        # u8 namelen, name, u32 size LE, data).
        if 3 not in got:
            core.retro_serialize_size.restype = c_size_t
            core.retro_serialize.restype = c_bool
            core.retro_serialize.argtypes = [c_void_p, c_size_t]
            n = core.retro_serialize_size()
            buf = ctypes.create_string_buffer(n)
            if core.retro_serialize(ctypes.cast(buf, c_void_p), c_size_t(n)):
                blob = ctypes.string_at(buf, n)
                pos, vram = 0, None
                while pos < len(blob) - 6:
                    ln = blob[pos]
                    name = blob[pos + 1:pos + 1 + ln]
                    if 1 <= ln <= 64 and all(32 <= c < 127 for c in name):
                        sz = struct.unpack("<I", blob[pos + 1 + ln:pos + 5 + ln])[0]
                        if sz and pos + 5 + ln + sz <= len(blob):
                            if name == b"VRAM" and sz == 0x10000:
                                vram = blob[pos + 5 + ln:pos + 5 + ln + sz]
                            pos += 5 + ln + sz
                            continue
                    pos += 1
                if vram:
                    fn = outdir / "mem3_video_ram.bin"
                    fn.write_bytes(vram)
                    print(f"mem3 video_ram   {len(vram):>7} bytes -> {fn.name} (from serialize)")
                else:
                    print("mem3 video_ram  NOT FOUND in serialize blob")


    core.retro_unload_game()
    core.retro_deinit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
