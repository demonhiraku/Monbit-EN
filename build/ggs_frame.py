#!/usr/bin/env python3
"""Render a Geargrafx `.ggs` state EXACTLY: let Geargrafx's own core draw the frame (libretro core via ctypes).

WHY (2026-12-07): `ggs_render.py` re-implements the VDC from the registers stored in a state, and a state holds
only the LAST scroll values written. Monbit's cutscenes are raster-split (picture band with one BXR/BYR, message
box with another, switched by the RCR interrupt mid-frame), so a register render shows one band and drops the
other - the "renders really bad" picture. It also had to re-derive sprite addressing (it got 16x32 / 16x64 cells
wrong). The emulator core already does all of this correctly, so this tool runs it:

  1. If the state carries the GUI's embedded screenshot (desktop states saved with a preview: 247,808 extra bytes
     = 256x242 RGBA), that IS the frame on screen when it was saved -> write it. No core needed.
  2. Otherwise load the core, the System Card, the disc and the state, run ONE frame, and write what the core's
     video callback delivers: every raster split, sprite, priority and palette as the emulator draws them.

The core is the libretro build of Geargrafx: on Windows RetroArch's `geargrafx_libretro.dll` (RetroArch > Online
Updater > Core Downloader > "NEC - PC Engine / CD (Geargrafx)"), or build it from the Geargrafx repo with
`make -C platforms/libretro`. States must be version-compatible with the core (both Geargrafx; this was written
against savestate version 45) and must match the disc: the core checks the state's content CRC against the media
(first data track, sectors 1-64), so a state only renders on the disc it was saved on.

USAGE
    python build/ggs_frame.py STATE.ggs OUT.png --cue build/monbit_jp.cue [--core PATH] [--bios PATH] [--frames 1]
    python build/ggs_frame.py STATE.ggs OUT.png --embedded-only        # just extract the GUI preview if present
    python build/ggs_frame.py STATE.ggs --info                         # header: version, crc, preview present?
Env: GEARGRAFX_LIBRETRO (core path), PCE_BIOS (syscard3.pce). Exit 0 ok, 2 cannot render (reason printed).
"""
import argparse
import ctypes as C
import os
import pathlib
import struct
import sys
import tempfile
import zlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAGIC = 0x82190619


class RenderError(Exception):
    pass


# ---------------------------------------------------------------------------------------------- .ggs header
def read_header(b):
    """The desktop header sits at the END of the file (geargrafx_core.cpp SaveState): magic, version, size,
    timestamp, rom_name[128], rom_crc, screenshot_size, w, h, scale, emu_build[32]. Located by its magic."""
    i = b.rfind(struct.pack('<I', MAGIC))
    if i < 0:
        raise RenderError('no Geargrafx savestate magic in the file')
    magic, version, size = struct.unpack_from('<III', b, i)
    out = {'version': version, 'header_at': i, 'size_field': size}
    if len(b) - i >= 0xA0:                                   # desktop header (not the 8-byte libretro one)
        ts, = struct.unpack_from('<q', b, i + 16)
        name = b[i + 24:i + 152].split(b'\0')[0].decode('utf-8', 'replace')
        crc, ss, sw, sh = struct.unpack_from('<IIHH', b, i + 152)
        scale = b[i + 164]
        build = b[i + 165:i + 197].split(b'\0')[0].decode('ascii', 'replace')
        out.update(desktop=True, rom_name=name, rom_crc=f'{crc:08X}', screenshot_size=ss, screenshot_w=sw,
                   screenshot_h=sh, screenshot_scale=scale, emu_build=build, timestamp=ts)
    else:
        out['desktop'] = False
    out['content_crc'] = f'{struct.unpack_from("<I", b, 1)[0]:08X}'
    return out


def embedded_screenshot(b, h):
    """The preview the GUI stored with the state: `screenshot_size` bytes right before the header, RGBA8888."""
    ss, w, ht = h.get('screenshot_size', 0), h.get('screenshot_w', 0), h.get('screenshot_h', 0)
    if not ss or not w or not ht:
        return None
    raw = b[h['header_at'] - ss:h['header_at']]
    bpp = ss // (w * ht) if w * ht else 0
    if bpp not in (3, 4):
        return None
    rgb = bytearray()
    for y in range(ht):
        line = raw[y * w * bpp:(y + 1) * w * bpp]
        for x in range(w):
            rgb += line[x * bpp:x * bpp + 3]
    return w, ht, bytes(rgb)


LEVEL8 = [v * 255 // 7 for v in range(8)]          # the PCE's 3-bit-per-channel colour steps


def pce_exact(rgb):
    """Snap each channel to the console's 3-bit levels. The core delivers RGB565, so 3-bit values arrive as
    0/33/66/107/140/181/214/255; this maps them back 1:1 to 0/36/72/109/145/182/218/255 (same as ggs_render)."""
    lut = bytes(LEVEL8[min(7, (v * 7 + 127) // 255)] for v in range(256))
    return bytes(rgb).translate(lut)


def scale_nearest(w, h, rgb, n):
    """Integer nearest-neighbour upscale: every source pixel becomes an n x n block (hard edges in any viewer)."""
    if n <= 1:
        return w, h, rgb
    out = bytearray()
    for y in range(h):
        line = rgb[y * w * 3:(y + 1) * w * 3]
        big = b''.join(line[x * 3:x * 3 + 3] * n for x in range(w))
        out += big * n
    return w * n, h * n, bytes(out)


def write_png(path, w, h, rgb):
    def chunk(t, d):
        c = t + d
        return struct.pack('>I', len(d)) + c + struct.pack('>I', zlib.crc32(c) & 0xFFFFFFFF)
    raw = b''.join(b'\0' + rgb[y * w * 3:(y + 1) * w * 3] for y in range(h))
    pathlib.Path(path).write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
                                   + chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))


# ---------------------------------------------------------------------------------------------- libretro
ENV_GET_SYSTEM_DIRECTORY, ENV_SET_PIXEL_FORMAT, ENV_GET_SAVE_DIRECTORY = 9, 10, 31
ENV_GET_CAN_DUPE = 3
PIXEL = {0: '0RGB1555', 1: 'XRGB8888', 2: 'RGB565'}


class GameInfo(C.Structure):
    _fields_ = [('path', C.c_char_p), ('data', C.c_void_p), ('size', C.c_size_t), ('meta', C.c_char_p)]


ENV_CB = C.CFUNCTYPE(C.c_bool, C.c_uint, C.c_void_p)
VIDEO_CB = C.CFUNCTYPE(None, C.c_void_p, C.c_uint, C.c_uint, C.c_size_t)
SAMPLE_CB = C.CFUNCTYPE(None, C.c_int16, C.c_int16)
BATCH_CB = C.CFUNCTYPE(C.c_size_t, C.c_void_p, C.c_size_t)
POLL_CB = C.CFUNCTYPE(None)
STATE_CB = C.CFUNCTYPE(C.c_int16, C.c_uint, C.c_uint, C.c_uint, C.c_uint)


def find_core(explicit):
    cands = [explicit, os.environ.get('GEARGRAFX_LIBRETRO'),
             'D:/ROMS/RetroArch/cores/geargrafx_libretro.dll',
             str(pathlib.Path(os.environ.get('APPDATA', '')) / 'RetroArch/cores/geargrafx_libretro.dll'),
             'C:/RetroArch-Win64/cores/geargrafx_libretro.dll',
             str(ROOT / 'build/vendor/geargrafx_libretro.dll'), str(ROOT / 'build/vendor/geargrafx_libretro.so')]
    for c in cands:
        if c and pathlib.Path(c).is_file():
            return pathlib.Path(c)
    raise RenderError('Geargrafx libretro core not found: set GEARGRAFX_LIBRETRO or --core '
                      '(RetroArch core "geargrafx_libretro", or `make -C platforms/libretro` in the Geargrafx repo)')


class _quiet:
    """The core logs every load step to stdout/stderr (C-level). Keep it out of the agent's context: send
    fd 1/2 to a log file for the duration, and put the tail into any error."""
    def __enter__(self):
        sys.stdout.flush(); sys.stderr.flush()
        self.log = tempfile.TemporaryFile(mode='w+b')
        self.saved = (os.dup(1), os.dup(2))
        os.dup2(self.log.fileno(), 1); os.dup2(self.log.fileno(), 2)
        return self

    def __exit__(self, *exc):
        sys.stdout.flush(); sys.stderr.flush()
        os.dup2(self.saved[0], 1); os.dup2(self.saved[1], 2)
        os.close(self.saved[0]); os.close(self.saved[1])
        self.log.seek(0)
        self.text = self.log.read().decode('utf-8', 'replace')
        self.log.close()
        return False


def core_frame(state_bytes, cue, bios, core_path, frames=1):
    """Load core + BIOS + disc + state, run `frames`, return (w, h, rgb) of the LAST frame delivered."""
    q = _quiet()
    try:
        with q:
            return _core_frame(state_bytes, cue, bios, core_path, frames)
    except RenderError as e:
        errs = [l for l in getattr(q, 'text', '').splitlines() if 'ERROR' in l or 'rror' in l][-2:]
        raise RenderError(f'{e}' + (f' | core: {" / ".join(errs)}' if errs else ''))


def _core_frame(state_bytes, cue, bios, core_path, frames=1):
    lib = C.CDLL(str(core_path))
    sysdir = pathlib.Path(tempfile.mkdtemp(prefix='ggs_frame_sys_'))
    (sysdir / 'syscard3.pce').write_bytes(pathlib.Path(bios).read_bytes())
    sysdir_b = str(sysdir).encode()
    keep = {'sysdir': C.c_char_p(sysdir_b)}
    fmt = {'v': 2}                                            # libretro default would be 0RGB1555; core asks RGB565
    frame = {}

    def env(cmd, data):
        if cmd == ENV_GET_SYSTEM_DIRECTORY or cmd == ENV_GET_SAVE_DIRECTORY:
            C.cast(data, C.POINTER(C.c_char_p))[0] = keep['sysdir']
            return True
        if cmd == ENV_SET_PIXEL_FORMAT:
            fmt['v'] = C.cast(data, C.POINTER(C.c_int))[0]
            return fmt['v'] in (1, 2)
        if cmd == ENV_GET_CAN_DUPE:
            C.cast(data, C.POINTER(C.c_bool))[0] = True
            return True
        return False

    def video(data, w, h, pitch):
        if data:
            frame.update(w=w, h=h, pitch=pitch, buf=C.string_at(data, pitch * h))

    cbs = [ENV_CB(env), VIDEO_CB(video), SAMPLE_CB(lambda l, r: None), BATCH_CB(lambda d, n: n),
           POLL_CB(lambda: None), STATE_CB(lambda p, d, i, k: 0)]
    keep['cbs'] = cbs
    lib.retro_set_environment(cbs[0])
    lib.retro_set_video_refresh(cbs[1])
    lib.retro_set_audio_sample(cbs[2])
    lib.retro_set_audio_sample_batch(cbs[3])
    lib.retro_set_input_poll(cbs[4])
    lib.retro_set_input_state(cbs[5])
    lib.retro_init()
    gi = GameInfo(str(pathlib.Path(cue).resolve()).encode(), None, 0, None)
    lib.retro_load_game.restype = C.c_bool
    if not lib.retro_load_game(C.byref(gi)):
        raise RenderError(f'core refused the disc {cue}')
    lib.retro_unserialize.restype = C.c_bool
    buf = C.create_string_buffer(state_bytes, len(state_bytes))
    if not lib.retro_unserialize(buf, C.c_size_t(len(state_bytes))):
        raise RenderError('core refused the state: wrong disc (content CRC), or a state version this core does not '
                          'read - check `--info` against the disc you passed')
    for _ in range(max(1, frames)):
        lib.retro_run()
    lib.retro_unload_game()
    lib.retro_deinit()
    if 'buf' not in frame:
        raise RenderError('the core delivered no frame')
    w, h, p, b = frame['w'], frame['h'], frame['pitch'], frame['buf']
    rgb = bytearray()
    for y in range(h):
        line = b[y * p:y * p + p]
        for x in range(w):
            if fmt['v'] == 2:                                 # RGB565 little-endian
                v = line[x * 2] | line[x * 2 + 1] << 8
                r, g, bl = (v >> 11) & 31, (v >> 5) & 63, v & 31
                rgb += bytes(((r * 255 + 15) // 31, (g * 255 + 31) // 63, (bl * 255 + 15) // 31))
            else:                                             # XRGB8888
                bl, g, r = line[x * 4], line[x * 4 + 1], line[x * 4 + 2]
                rgb += bytes((r, g, bl))
    return w, h, bytes(rgb)


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('state')
    ap.add_argument('out', nargs='?')
    ap.add_argument('--cue', help='the disc the state was saved on (e.g. build/monbit_jp.cue)')
    ap.add_argument('--bios', default=os.environ.get('PCE_BIOS', str(ROOT / 'build/vendor/stocksys/syscard3.pce')))
    ap.add_argument('--core')
    ap.add_argument('--frames', type=int, default=1, help='frames to run after loading (default 1)')
    ap.add_argument('--embedded-only', action='store_true')
    ap.add_argument('--no-embedded', action='store_true', help='always draw with the core')
    ap.add_argument('--info', action='store_true')
    ap.add_argument('--scale', type=int, default=1, help='integer nearest-neighbour upscale (e.g. 3); never smoothed')
    ap.add_argument('--raw-colours', action='store_true', help='keep the core\'s RGB565 levels (no 3-bit snap)')
    a = ap.parse_args()
    try:
        b = pathlib.Path(a.state).read_bytes()
        h = read_header(b)
        if a.info:
            import json
            print(json.dumps(h, indent=1))
            return 0
        if not a.out:
            raise RenderError('give an output PNG path')
        if not a.no_embedded:
            emb = embedded_screenshot(b, h)
            if emb:
                w, ht, rgb = emb
                w2, h2, rgb = scale_nearest(w, ht, rgb, a.scale)
                write_png(a.out, w2, h2, rgb)
                print(f'wrote {a.out} ({w}x{ht}, x{a.scale}) from the screenshot embedded in the state')
                return 0
            if a.embedded_only:
                raise RenderError('the state has no embedded screenshot (saved over MCP or without preview)')
        if not a.cue:
            raise RenderError('no embedded screenshot: pass --cue <the disc this state was saved on>')
        w, ht, rgb = core_frame(b, a.cue, a.bios, find_core(a.core), a.frames)
        if not a.raw_colours:
            rgb = pce_exact(rgb)
        w2, h2, rgb = scale_nearest(w, ht, rgb, a.scale)
        write_png(a.out, w2, h2, rgb)
        print(f'wrote {a.out} ({w}x{ht}, x{a.scale}, exact PCE colours) drawn by the Geargrafx core, '
              f'{a.frames} frame(s) after the state')
        return 0
    except RenderError as e:
        print(f'ggs_frame: {e}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
