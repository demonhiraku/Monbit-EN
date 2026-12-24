#!/usr/bin/env python3
"""Agent-friendly Geargrafx harness: one command runs a whole emulator test in a PRIVATE headless instance.

WHY (2026-12-06, measured from ~17 MB of Hermes agent logs): driving Geargrafx one MCP call at a time fails
in the same ways over and over. Most errors are arguments: missing `size`/`bytes`/`file_path`, invented
names (`count`, `execute` on remove_breakpoint, `hex` on memory_find), `area: "ZP"` instead of an integer,
`frames` > 1000, `write_memory` bytes not space-separated. After those: `load_state_file` on a state from
another build (17+), `controller_macro` interrupted by a breakpoint with the button left held, a dead stdio
subprocess silently respawned (state lost), screenshots sent to a text-only model, and 500k-token contexts
full of status/continue/read calls. This tool removes those failure modes by construction:

  * a scenario is ONE atomic run in a PRIVATE instance (`--headless --mcp-stdio --portable` from its own copy
    of the Geargrafx folder), so it never touches the user's GUI emulator, its settings file, or its state;
  * every call is validated against the real schemas (`gg_tools.json`, extracted from Geargrafx's source)
    BEFORE it is sent, with aliases fixed and a precise message when something cannot be fixed;
  * friendly inputs: area NAMES (`zp`, `vram`, `cd_ram` …), integer or hex offsets, bytes as `"8000"`,
    `"80 00"`, `[128, 0]`; frames > 1000 are chunked; every frame step is `sync`;
  * a state is loaded only after its header `content_crc` matches the media (pre-flight, not try-and-see);
  * held buttons are released after every load, breakpoint and interrupted macro;
  * the core is health-checked (PC 0000 / dead-core signature) and a dead process FAILS the run, never respawns;
  * output is small: one line per step on stdout, everything else (PNGs, memory dumps, traces, registers)
    goes to files in `--out`, listed in `result.json`. Nothing binary or large reaches the agent's context.

USAGE
    python build/gg_harness.py doctor                         # binary, version, schema drift, isolation
    python build/gg_harness.py state-info FILE.ggs [--media CUE]   # crc / cycles / MPR, offline
    python build/gg_harness.py fixtures [--strict]            # which .ggs the CURRENT media accepts
    python build/gg_harness.py schema TOOL                    # exact parameters of one MCP tool
    python build/gg_harness.py preset boot [--frames N] [--state F.ggs] [--png F]
                                                              # boot + screenshot (+ state with sidecar)
    python build/gg_harness.py run SCENARIO.json [--out DIR]  # the main entry point
    python build/gg_harness.py call TOOL '{"json":"args"}' [--media CUE] [--state GGS]
                                                              # one validated call in a fresh instance
Exit: 0 all steps passed · 1 a step/assertion failed · 2 harness/emulator problem (setup, dead core, schema).

Every rebuild of a data track keeps the .ggs `content_crc` (a layout id) and invalidates the
`<file>.sha256` sidecar, so run `fixtures` after a build to see which states are still usable.

Scenario format: see `build/gg_scenarios/README.md` (and the examples next to it).
Binary: env `GEARGRAFX_EXE` (Hermes' MCP config names it) or `--exe`.
"""
import argparse
import base64
import hashlib
import json
import os
import pathlib
import queue
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
SCHEMAS = HERE / 'gg_tools.json'

AREAS = {  # read_memory / write_memory / memory_find `area` ids (gui_debug_memory.h MEMORY_EDITOR_*)
    'ram': 0, 'system_ram': 0, 'wram': 0, 'zp': 1, 'zero_page': 1, 'cd_ram': 2, 'cdram': 2, 'cdrom_ram': 2,
    'rom': 3, 'vram': 4, 'vram1': 4, 'vram2': 5, 'sat': 6, 'sat1': 6, 'sat2': 7, 'palette': 8, 'palettes': 8,
    'card_ram': 9, 'backup_ram': 10, 'bram': 10, 'adpcm': 11, 'adpcm_ram': 11, 'arcade': 12, 'mb128': 13,
    'logical': 14, 'cpu': 14, 'physical': 15,
}
BP_AREAS = ['cpu_addr', 'rom_ram', 'vram', 'zp', 'palette', 'huc6270_reg', 'huc6260_reg', 'system_ram', 'rom',
            'card_ram', 'cd_ram', 'backup_ram']
TRACE_FILTERS = ['adpcm.dma', 'adpcm.irqs', 'adpcm.playback', 'adpcm.registers', 'adpcm.transfers', 'cdrom.audio',
                 'cdrom.control', 'cdrom.irqs', 'cpu.instructions', 'cpu.irqs', 'input.reads', 'input.turbolink',
                 'input.turbolink.cable', 'input.turbolink.drive', 'input.turbolink.samples', 'input.turbolink.writes',
                 'input.writes', 'psg.channel', 'psg.frequency', 'psg.global_lfo', 'psg.noise', 'psg.wave_dda',
                 'scsi.commands', 'scsi.phases', 'scsi.problems', 'scsi.response_bytes', 'scsi.responses',
                 'scsi.transfers', 'system.interrupts', 'system.mapper', 'system.mpr', 'timer.irqs', 'timer.registers',
                 'vce.registers', 'vce.timing', 'vdc.dma', 'vdc.irqs', 'vdc.missed_vblank', 'vdc.registers',
                 'vdc.sprite_budget', 'vdc.sprite_limit']   # exact names (Geargrafx 969ded4); a family name expands


def norm_filters(fs, valid=None):
    """Exact filter names for THIS binary. `valid` = the live schema's items enum (older builds may take family
    names like `psg` as-is: the s40 traces were captured that way). A family name the binary does not take
    expands to its members."""
    valid = valid or TRACE_FILTERS
    out = []
    for f in fs:
        f = f.strip().lower()
        if f in valid:
            out.append(f)
        elif any(t.startswith(f + '.') for t in valid):              # 'psg' -> every psg.* filter
            out += [t for t in valid if t.startswith(f + '.') and t.count('.') == 1]
        else:
            raise HarnessError(f'unknown trace filter {f!r} for this binary; valid: {valid}')
    return list(dict.fromkeys(out))


BUTTONS = ['up', 'down', 'left', 'right', 'select', 'run', 'I', 'II', 'III', 'IV', 'V', 'VI']
ALIASES = {  # wrong argument names actually used by agents -> the real name (None = drop it)
    'debug_step_frame': {'count': 'frames', 'n': 'frames'},
    'memory_find': {'hex': 'hex_bytes', 'bytes': 'hex_bytes', 'pattern': 'hex_bytes', 'limit': None},
    'read_memory': {'address': 'offset', 'length': 'size', 'len': 'size', 'count': 'size'},
    'write_memory': {'address': 'offset', 'data': 'bytes', 'value': 'bytes'},
    'set_breakpoint': {'type': None, 'area': 'memory_area'},
    'remove_breakpoint': {'execute': None, 'read': None, 'write': None, 'address2': 'end_address', 'area': 'memory_area'},
    'get_disassembly': {'start': 'start_address', 'end': 'end_address', 'address': 'start_address'},
    'load_state': {'file_path': None},
    'list_sprites': {'limit': None},
}


class HarnessError(Exception):
    """Setup / emulator / schema problem (exit 2), as opposed to a failed assertion (exit 1)."""


# ---------------------------------------------------------------------------------------------- schema
def load_schemas():
    if not SCHEMAS.exists():
        raise HarnessError(f'{SCHEMAS} missing - regenerate with build/gg_extract_schemas.py')
    return json.loads(SCHEMAS.read_text(encoding='utf-8'))


def hexstr(v, width=None):
    if isinstance(v, str):
        s = v.strip().lower()
        s = s[1:] if s.startswith('$') else s
        s = s[2:] if s.startswith('0x') else s
        int(s, 16)
        return '0x' + s.upper()
    return f'0x{int(v):0{width or 1}X}'


def norm_bytes(v):
    if isinstance(v, (bytes, bytearray)):
        b = bytes(v)
    elif isinstance(v, list):
        b = bytes(int(x, 16) if isinstance(x, str) else int(x) for x in v)
    else:
        s = str(v).replace(',', ' ').replace('$', '').replace('0x', '').split()
        s = [t for t in s if t]
        if len(s) == 1 and len(s[0]) > 2:           # "8000" -> 80 00
            if len(s[0]) % 2:
                raise HarnessError(f'bytes "{v}" has an odd number of hex digits')
            s = [s[0][i:i + 2] for i in range(0, len(s[0]), 2)]
        b = bytes(int(t, 16) for t in s)
    return ' '.join(f'{x:02X}' for x in b)


def normalize(tool, args, schemas):
    """Fix the argument mistakes agents make, then validate strictly. Returns (args, notes)."""
    if tool not in schemas:
        near = [t for t in schemas if tool.split('_')[-1] in t][:6]
        raise HarnessError(f'unknown tool {tool!r}; similar: {near}')
    sch = schemas[tool].get('inputSchema', {})
    props, req = sch.get('properties', {}), sch.get('required', []) or []
    a, notes = dict(args), []
    for bad, good in ALIASES.get(tool, {}).items():
        if bad in a and bad not in props:
            v = a.pop(bad)
            if good:
                a.setdefault(good, v)
                notes.append(f'{bad}->{good}')
            else:
                notes.append(f'dropped {bad}')
    if 'area' in props and 'area' in a and isinstance(a['area'], str) and not a['area'].isdigit():
        key = a['area'].lower()
        if key not in AREAS:
            raise HarnessError(f'unknown area {a["area"]!r}; use one of {sorted(set(AREAS))}')
        a['area'] = AREAS[key]
    for k in ('offset', 'address', 'end_address', 'start_address', 'bank', 'vblank_watch_address'):
        if k in a and k in props and props[k].get('type') == 'string':
            a[k] = hexstr(a[k])
    if tool == 'write_memory' and 'bytes' in a:
        a['bytes'] = norm_bytes(a['bytes'])
    if tool == 'memory_find' and 'hex_bytes' in a:
        a['hex_bytes'] = norm_bytes(a['hex_bytes'])
    if tool == 'set_trace_log' and a.get('filters'):
        a['filters'] = norm_filters(a['filters'], props.get('filters', {}).get('items', {}).get('enum'))
    if tool == 'debug_step_frame' and 'mode' in props:     # older binaries have no `mode`
        a.setdefault('mode', 'sync')
    # strict validation (the server rejects the same things, but with less useful text)
    if sch.get('additionalProperties') is False:
        extra = [k for k in a if k not in props]
        if extra:
            raise HarnessError(f'{tool}: unexpected argument(s) {extra}; allowed {sorted(props)}')
    missing = [k for k in req if k not in a]
    if missing:
        raise HarnessError(f'{tool}: missing required {missing}; schema: `gg_harness.py schema {tool}`')
    for k, v in a.items():
        p = props.get(k, {})
        t = p.get('type')
        if t == 'integer' and not (isinstance(v, int) and not isinstance(v, bool)):
            raise HarnessError(f'{tool}.{k} must be an integer, got {v!r}')
        if t == 'boolean' and not isinstance(v, bool):
            raise HarnessError(f'{tool}.{k} must be true/false, got {v!r}')
        if 'enum' in p and v not in p['enum']:
            raise HarnessError(f'{tool}.{k}={v!r} not in {p["enum"]}')
        if 'minimum' in p and isinstance(v, int) and v < p['minimum']:
            raise HarnessError(f'{tool}.{k}={v} below minimum {p["minimum"]}')
        if 'maximum' in p and isinstance(v, int) and v > p['maximum']:
            raise HarnessError(f'{tool}.{k}={v} above maximum {p["maximum"]}')
    return a, notes


# ---------------------------------------------------------------------------------------------- .ggs
def ggs_info(path):
    """Header of a Geargrafx savestate: content_crc (build key), master clock, MPR (memory.cpp SaveState)."""
    b = pathlib.Path(path).read_bytes()
    if len(b) < 0x15:
        raise HarnessError(f'{path}: too short to be a .ggs')
    return {'path': str(path), 'bytes': len(b), 'cdrom': bool(b[0]),
            'content_crc': f'{struct.unpack_from("<I", b, 1)[0]:08X}',
            'master_clock': struct.unpack_from('<Q', b, 5)[0],
            'mpr': b[0x0D:0x15].hex(' ')}


# ---------------------------------------------------------------------------------------------- process
def find_exe(explicit=None):
    for c in (explicit, os.environ.get('GEARGRAFX_EXE')):
        if c and pathlib.Path(c).is_file():
            return pathlib.Path(c)
    w = shutil.which('geargrafx') or shutil.which('Geargrafx')
    if w:
        return pathlib.Path(w)
    raise HarnessError('Geargrafx binary not found: set GEARGRAFX_EXE (copy the command from Hermes\' MCP '
                       'config for the geargrafx server) or pass --exe')


def isolated_copy(exe):
    """Copy the Geargrafx folder once to a private place and run it --portable there.

    Headless Geargrafx writes its settings file on exit (main.cpp), and skips the single-instance check, so
    a second instance on the per-user config races the GUI. A portable copy has its own config, saves and
    screenshots folders. The copy is keyed by the binary's size+mtime, so an upgrade re-copies."""
    st = exe.stat()
    dest = pathlib.Path(os.environ.get('GG_HARNESS_HOME', pathlib.Path(tempfile.gettempdir()) / 'gg_harness')) \
        / f'{exe.stem}_{st.st_size}_{int(st.st_mtime)}'
    if not (dest / exe.name).exists():
        dest.mkdir(parents=True, exist_ok=True)
        for f in exe.parent.iterdir():               # the exe and its DLLs; skip big user folders
            if f.is_file() and f.suffix.lower() in ('.exe', '.dll', '.so', '.dylib', '') and f.stat().st_size < 64 << 20:
                shutil.copy2(f, dest / f.name)
        (dest / 'portable.ini').touch()
    return dest / exe.name


class GG:
    """One private headless Geargrafx speaking MCP over stdio. Never respawns: a dead process is an error."""

    def __init__(self, exe, isolate=True, timeout=30.0, log=None, argv=None, env=None):
        self.schemas = load_schemas()
        self.exe = (isolated_copy(exe) if isolate else exe) if exe else pathlib.Path(argv[-1])
        self.timeout = timeout
        self.log = log
        args = argv or ([str(self.exe), '--headless', '--mcp-stdio'] + (['--portable'] if isolate else []))
        try:
            self.p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      cwd=str(self.exe.parent), text=True, encoding='utf-8', bufsize=1,
                                      env={**os.environ, **(env or {})})
        except OSError as e:
            raise HarnessError(f'cannot start {self.exe}: {e}')
        self.q = queue.Queue()
        threading.Thread(target=self._reader, daemon=True).start()
        threading.Thread(target=self._drain_err, daemon=True).start()
        self.id = 0
        r = self.rpc('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {},
                                    'clientInfo': {'name': 'gg_harness', 'version': '1'}})
        self.server = r.get('serverInfo', {})
        self._send({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        # Validate against THIS binary's schemas, not the file: an older Geargrafx may lack a tool or a
        # parameter (e.g. debug_step_frame `mode`). The file is only the offline reference.
        live = self.rpc('tools/list', {}).get('tools', [])
        if live:
            self.file_schemas = self.schemas
            self.schemas = {t['name']: {'description': t.get('description'), 'inputSchema': t.get('inputSchema', {})}
                            for t in live}
        sf = self.schemas.get('debug_step_frame', {}).get('inputSchema', {}).get('properties', {})
        self.has_sync = 'mode' in sf

    def _reader(self):
        for line in self.p.stdout:
            line = line.strip()
            if line:
                try:
                    self.q.put(json.loads(line))
                except ValueError:
                    pass                              # stray non-JSON output; MCP lines are JSON
        self.q.put(None)

    def _drain_err(self):
        for _ in self.p.stderr:
            pass

    def _send(self, msg):
        if self.p.poll() is not None:
            raise HarnessError(f'emulator process exited (code {self.p.returncode}) - state is gone; rerun the scenario')
        self.p.stdin.write(json.dumps(msg) + '\n')
        self.p.stdin.flush()

    def rpc(self, method, params, timeout=None):
        self.id += 1
        rid = self.id
        self._send({'jsonrpc': '2.0', 'id': rid, 'method': method, 'params': params})
        end = time.time() + (timeout or self.timeout)
        while True:
            try:
                m = self.q.get(timeout=max(0.05, end - time.time()))
            except queue.Empty:
                raise HarnessError(f'{method}: no answer in {timeout or self.timeout:.0f}s')
            if m is None:
                raise HarnessError(f'emulator process died during {method} - state is gone; rerun the scenario')
            if m.get('id') != rid:
                continue
            if 'error' in m:
                raise HarnessError(f'{method}: {m["error"].get("message", m["error"])}')
            return m.get('result', {})

    def call(self, tool, args=None, timeout=None):
        """Validated tool call. Returns the parsed JSON result (dict) or {'image_png': bytes}. Tool errors raise."""
        a, notes = normalize(tool, args or {}, self.schemas)
        try:
            r = self.rpc('tools/call', {'name': tool, 'arguments': a}, timeout)
        except HarnessError as e:
            raise HarnessError(f'{tool}: {e}')
        out = {}
        for c in r.get('content', []):
            if c.get('type') == 'image':
                out['image_png'] = base64.b64decode(c['data'])
            elif c.get('type') == 'text':
                try:
                    v = json.loads(c['text'])
                    out.update(v if isinstance(v, dict) else {'value': v})
                except ValueError:
                    out['text'] = c['text']
        if self.log:
            self.log(tool, a, notes, out)
        if r.get('isError') or 'error' in out:
            raise ToolError(tool, a, out.get('error') or out.get('text') or r)
        return out

    def close(self):
        try:
            if self.p.poll() is None:
                self.p.stdin.close()
                self.p.wait(timeout=5)
        except Exception:
            pass
        if self.p.poll() is None:
            self.p.kill()

    # ---- composite operations (each one leaves the machine in a KNOWN state) --------------------------------
    def status(self):
        return self.call('debug_get_status')

    def health(self):
        """The dead-core signature seen on 1.8.9: PC=0000, A/X/Y/S=00, speed 1.79 MHz. Fail loudly on it."""
        cpu = self.call('get_huc6280_status')
        txt = json.dumps(cpu).lower()
        pc = str(cpu.get('PC', '')).upper()
        if pc in ('0', '0000') and str(cpu.get('SP', '')).upper() in ('2100', '21FF', ''):
            raise HarnessError(f'dead core: PC=0000 ({txt[:160]}) - reload BIOS+media')
        return cpu

    def release_all(self):
        st = self.call('get_input_state')
        released = []
        for p in st.get('players', []) if isinstance(st.get('players'), list) else []:
            for b in p.get('pressed', []) or []:
                self.call('controller_button', {'player': p.get('player', 1), 'button': b, 'action': 'release'})
                released.append(b)
        return released

    def frames(self, n, chunk=1000):
        """Run n frames synchronously, in chunks of <= `chunk` (max 1000). Stops early at a breakpoint and
        returns (frames_before_the_hit_chunk, True); the hit lies within the next `chunk` frames."""
        done = 0
        while done < n:
            k = min(chunk, 1000, n - done)
            try:
                if self.has_sync:
                    self.call('debug_step_frame', {'frames': k, 'mode': 'sync'}, timeout=max(30, k / 20))
                else:                                   # older binary: async step, then wait until it pauses
                    self.call('debug_step_frame', {'frames': k})
                    end = time.time() + max(30, k / 20)
                    time.sleep(k / 60.0)
                    while not self.status().get('paused'):
                        if time.time() > end:
                            raise HarnessError(f'debug_step_frame({k}) did not finish')
                        time.sleep(0.05)
            except ToolError as e:
                if self.status().get('at_breakpoint'):
                    return done, True
                raise e
            done += k
            if self.status().get('at_breakpoint'):
                return done, True
        return done, False


class ToolError(Exception):
    def __init__(self, tool, args, err):
        super().__init__(f'{tool} {json.dumps(args)} -> {err}')
        self.tool, self.args, self.err = tool, args, err


def _hex2(v):
    """A byte-ish register value as two uppercase hex digits ('81', 0x81, '0x0081', 129 -> '81')."""
    if isinstance(v, bool):
        return '01' if v else '00'
    if isinstance(v, int):
        return f'{v & 0xFF:02X}'
    s = str(v).strip().upper().replace('0X', '').replace('$', '')
    return s[-2:].zfill(2)


def _cpu_field(cpu, name):
    """One register out of `get_huc6280_status`, tolerant of its shapes.

    The tool has reported banks as flat keys ('MPR3': '0x81'). Accept a list/dict under 'MPR' as well, and
    a case/underscore-insensitive key match, so a rename cannot silently make an `until` filter pass.
    """
    n = str(name).upper().replace('_', '')
    for k, v in (cpu or {}).items():
        if str(k).upper().replace('_', '') == n:
            return _hex2(v)
    m = re.fullmatch(r'MPR([0-7])', n)
    if m:
        bank = (cpu or {}).get('MPR') or (cpu or {}).get('mpr')
        i = int(m.group(1))
        if isinstance(bank, dict):
            for k, v in bank.items():
                if _hex2(k) == f'{i:02X}'[-2:] or str(k) in (str(i), f'0x{i}', f'MPR{i}'):
                    return _hex2(v)
        elif isinstance(bank, (list, tuple)) and len(bank) > i:
            # measured shape: [{'index': 0, 'value': 'FF'}, {'index': 1, 'value': 'F8'}, ...]
            item = bank[i]
            if isinstance(item, dict):
                for k in ('value', 'bank', 'v'):
                    if k in item:
                        return _hex2(item[k])
                return ''
            return _hex2(item)
        elif isinstance(bank, str):
            parts = [p for p in re.split(r'[^0-9A-Fa-fx]+', bank) if p]
            if len(parts) > i:
                return _hex2(parts[i])
    return ''


# ---------------------------------------------------------------------------------------------- scenario
class Run:
    def __init__(self, gg, out, scen):
        self.gg, self.out, self.s = gg, out, scen
        self.results, self.media_crc, self.media, self.bios = [], None, None, None
        self.allow_write = bool(scen.get('allow_write'))
        self._msha = None

    def art(self, name, data):
        p = self.out / name
        p.parent.mkdir(parents=True, exist_ok=True)
        (p.write_bytes if isinstance(data, bytes) else p.write_text)(data)
        return str(p)

    def path(self, v):
        p = pathlib.Path(v)
        return str(p if p.is_absolute() else (ROOT / p))

    def media_files(self):
        """MODE1 tracks the cue points at, resolved; a plain image is itself. Audio tracks are not patched."""
        if not self.media:
            return []
        p = pathlib.Path(self.media)
        if not p.exists():
            return []
        if p.suffix.lower() != '.cue':
            return [p]
        out, cur = [], None
        for line in p.read_text(encoding='utf-8', errors='replace').splitlines():
            ln = line.strip()
            m = re.match(r'FILE\s+"([^"]+)"', ln, re.I)
            if m:
                cur = pathlib.Path(m.group(1))
                if not cur.is_absolute():
                    cur = p.parent / cur
                continue
            if ln.upper().startswith('TRACK') and cur is not None:
                parts = ln.split()
                if len(parts) > 2 and parts[2].upper().startswith('MODE1'):
                    out.append(cur)
        return [f for f in out if f.exists()] or [p]

    def media_sha(self):
        """sha256 over the DATA tracks — the BUILD identity the .ggs header cannot carry.

        `content_crc` in a state is a LAYOUT id: two builds with the same track sizes share it
        (measured s43: the s40 EN state loads on the completed s43 disc, both BC4F2DCA). States this
        harness saves get a `<file>.sha256` sidecar with this digest; loading one back refuses when the
        media's bytes changed. States from the user's GUI have no sidecar and keep the layout check only.
        """
        if self._msha is not None:
            return self._msha
        files = self.media_files()
        if not files:
            self._msha = ''
            return ''
        h = hashlib.sha256()
        for f in self.media_files():
            with open(f, 'rb') as fh:
                for chunk in iter(lambda: fh.read(1 << 22), b''):
                    h.update(chunk)
        self._msha = h.hexdigest()
        return self._msha

    def save_state(self, f):
        pathlib.Path(f).parent.mkdir(parents=True, exist_ok=True)
        self.gg.call('save_state_file', {'file_path': str(f)})
        sha = self.media_sha() if self.media else ''
        if sha:
            pathlib.Path(str(f) + '.sha256').write_text(sha + '\n', encoding='utf-8')
        return f

    # each op returns (ok, summary, artifacts)
    def op_boot(self, st):
        g = self.gg
        if st.get('bios'):
            g.call('load_bios', {'file_path': self.path(st['bios']), 'type': st.get('bios_type', 'syscard')})
        self.media, self.bios = self.path(st['media']), (self.path(st['bios']) if st.get('bios') else None)
        # Geargrafx 1.8.9's load_media takes only file_path; older builds also accepted stop_at_start.
        # Build the call from the LIVE schema (same rule as debug_step_frame's `mode`) instead of
        # hard-coding a parameter this binary will refuse before it is even sent.
        lm = g.schemas.get('load_media', {}).get('inputSchema', {}).get('properties', {})
        margs: dict = {'file_path': self.media}
        if 'stop_at_start' in lm:
            margs['stop_at_start'] = True
        g.call('load_media', margs)
        info = g.call('get_media_info')
        self.media_crc = str(info.get('crc', '')).upper().replace('0X', '')
        n = int(st.get('frames', 0))
        if n:
            g.frames(n)
        return True, f'media crc {self.media_crc}, ran {n} frames', [self.art('media_info.json', json.dumps(info, indent=1))]

    def op_load_state(self, st):
        g, f = self.gg, self.path(st['file'])
        info = ggs_info(f)
        if self.media_crc and info['content_crc'].lstrip('0') != self.media_crc.lstrip('0'):
            raise HarnessError(f'state {f} was saved on build {info["content_crc"]} but the media is '
                               f'{self.media_crc}; pick a state from build/STATE_MAP.md for this disc')
        sc = pathlib.Path(str(f) + '.sha256')
        if sc.exists() and self.media:
            want = sc.read_text(encoding='utf-8').strip()
            have = self.media_sha()
            if want and want != have:
                raise HarnessError(f'state {f} was saved on a different BUILD with the same layout '
                                   f'(media sha256 {want[:12]}.. != {have[:12]}..); the .ggs header crc '
                                   f'cannot tell rebuilds apart - rebuild or re-capture the state')
        g.call('load_state_file', {'file_path': f})
        rel = g.release_all()                                # loading a state releases/holds inconsistently
        g.health()
        return True, f'loaded (crc {info["content_crc"]}, clock {info["master_clock"]:,})' + \
            (f', released {rel}' if rel else ''), []

    def op_frames(self, st):
        n, hit = self.gg.frames(int(st['n']))
        return (not hit) or st.get('allow_break', False), f'{n} frames' + (' (stopped at breakpoint)' if hit else ''), []

    def op_input(self, st):
        cmds = st.get('macro') or ([{'tap': st['tap']}] if 'tap' in st else None)
        if not cmds:
            raise HarnessError('input step needs "macro" or "tap"')
        for c in cmds:
            for k in ('tap', 'press', 'release'):
                if k in c and c[k] not in BUTTONS:
                    up = c[k].upper() if c[k].upper() in BUTTONS else c[k].lower()
                    if up not in BUTTONS:
                        raise HarnessError(f'button {c[k]!r} not in {BUTTONS}')
                    c[k] = up
        try:
            self.gg.call('controller_macro', {'commands': cmds, 'player': int(st.get('player', 1))},
                         timeout=60 + sum(c.get('wait', 1) for c in cmds) / 30)
            # the call answers only when the macro has finished (it runs its own frames and leaves the
            # machine paused), so no extra stepping here: that would silently advance the game
            rel = self.gg.release_all()
            return True, f'{len(cmds)} input command(s)' + (f', released {rel}' if rel else ''), []
        except ToolError as e:
            rel = self.gg.release_all()                       # an interrupted macro leaves the button HELD
            if 'interrupted by breakpoint' in str(e.err):
                return st.get('allow_break', False), f'macro interrupted by breakpoint; released {rel}', []
            raise

    WORD_AREAS = {4, 5, 6, 7, 8}          # VRAM1/2, SAT1/2, palettes: offset counts WORDS, size counts BYTES

    def op_read(self, st):
        """Read memory. For word areas give `words: N` (offset in words) and the summary shows words.
        Units are the server's: VRAM/SAT/palette `offset` is a WORD index but `size` is BYTES (little-endian)."""
        area = AREAS.get(str(st['area']).lower(), st['area'])
        words = st.get('words')
        size = int(words) * 2 if words else int(st['size'])
        data = self.gg.call('read_memory', {'area': area, 'offset': st['offset'], 'size': size})
        raw = bytes.fromhex(data.get('data', '').replace(' ', ''))
        arts = [self.art(st['save'], raw)] if st.get('save') else []
        if words or area in self.WORD_AREAS:
            w = [raw[i] | raw[i + 1] << 8 for i in range(0, len(raw) - 1, 2)]
            msg = f'{len(w)} words ' + ' '.join(f'{x:04X}' for x in w[:10]) + (' …' if len(w) > 10 else '')
        else:
            msg = f'{len(raw)} B {raw[:16].hex(" ")}{" …" if len(raw) > 16 else ""}'
        ok = True
        if 'expect_words' in st:
            want = b''.join(struct.pack('<H', int(x, 16) if isinstance(x, str) else x)
                            for x in (st['expect_words'].split() if isinstance(st['expect_words'], str) else st['expect_words']))
        elif 'expect' in st:
            want = bytes.fromhex(norm_bytes(st['expect']).replace(' ', ''))
        else:
            want = None
        if want is not None:
            ok = raw[:len(want)] == want
            if not ok:
                d = next(i for i in range(len(want)) if i >= len(raw) or raw[i] != want[i])
                msg += f'  MISMATCH at byte +{d}: want {want[d:d + 8].hex(" ")} got {raw[d:d + 8].hex(" ")}'
        if st.get('expect_not'):                       # e.g. "this BAT row must NOT equal the text bytes"
            bad = bytes.fromhex(norm_bytes(st['expect_not']).replace(' ', ''))
            if raw[:len(bad)] == bad:
                ok, msg = False, msg + '  MATCHES the forbidden bytes'
        return ok, msg, arts

    def op_write(self, st):
        if not self.allow_write:
            raise HarnessError('write step refused: set "allow_write": true in the scenario (rules.md: live RAM '
                               'patches are tests, never fixes; locate the site by byte pattern first)')
        self.gg.call('write_memory', {'area': st['area'], 'offset': st['offset'], 'bytes': st['bytes']})
        return True, f'wrote {norm_bytes(st["bytes"])} at {st["area"]}:{hexstr(st["offset"])}', []

    def op_find(self, st):
        args = {'area': st.get('area', 'physical')}
        args['hex_bytes' if 'hex' in st else 'text'] = st.get('hex', st.get('text'))
        r = self.gg.call('memory_find', args)
        hits = r.get('addresses', [])
        n = int(r.get('total_matches', r.get('count', len(hits))))
        ok = n == st['expect_count'] if 'expect_count' in st else True
        return ok, f'{n} hit(s) {json.dumps(hits)[:120]}', [self.art(st['save'], json.dumps(r, indent=1))] if st.get('save') else []

    def op_screenshot(self, st):
        r = self.gg.call('get_screenshot')
        png = r.get('image_png')
        if not png:
            raise HarnessError('get_screenshot returned no image')
        return True, f'{len(png):,} B PNG (live framebuffer; may lag the core - `render` draws the state itself)', \
            [self.art(st.get('save', f'shot_{len(self.results):02d}.png'), png)]

    def op_render(self, st):
        """Save a state and draw it EXACTLY with Geargrafx's own core (build/ggs_frame.py, libretro core): raster
        splits, sprites and priorities as the emulator draws them. Needs GEARGRAFX_LIBRETRO (or RetroArch's
        geargrafx core) and the booted disc. Without a core it falls back to ggs_render.py and SAYS so: that
        register render shows one scroll band only and must not be used to judge a split screen."""
        f = self.out / f'render_{len(self.results):02d}.ggs'
        self.save_state(f)
        png = self.out / st.get('save', f'render_{len(self.results):02d}.png')
        sys.path.insert(0, str(HERE))
        try:
            import ggs_frame
            if not self.media:
                raise ggs_frame.RenderError('no booted media in this scenario')
            w, h, rgb = ggs_frame.core_frame(f.read_bytes(), self.media, self.bios or os.environ.get(
                'PCE_BIOS', str(HERE / 'vendor/stocksys/syscard3.pce')), ggs_frame.find_core(None), 1)
            n = int(st.get('scale', 3))
            ggs_frame.write_png(png, *ggs_frame.scale_nearest(w, h, ggs_frame.pce_exact(rgb), n))
            return True, f'{png.name}: exact frame drawn by the Geargrafx core ({w}x{h}, x{n} nearest)', [str(png), str(f)]
        except Exception as e:                              # ImportError, RenderError, core load failure
            why = str(e)[:120]
        try:
            import ggs_render
            ggs_render.render(str(f), str(png))
        except Exception as e2:
            raise HarnessError(f'render failed: core ({why}); fallback ggs_render ({e2})')
        return True, (f'{png.name}: APPROXIMATE register render (core unavailable: {why}) - one scroll band only, '
                      f'do not judge split screens from it'), [str(png), str(f)]

    def op_tool(self, st):
        """Run one of the project's OFFLINE state tools on the machine as it is NOW: saves a state, substitutes it
        for `{state}` in `args`, runs `build/<script>`, writes stdout+stderr to a file. This is how the existing
        Geargrafx tools plug in: ggs_render.py, bat_crawl.py (--state {state}, --diff), ggs_probe.py (--walk
        {state}), ggs_state.py, state_dump_lib-based dumps. `expect_rc` (default 0) is the pass condition;
        `expect_in` a substring the output must contain."""
        f = self.out / f'tool_{len(self.results):02d}.ggs'
        self.save_state(f)
        script = HERE / st['script']
        if not script.exists():
            raise HarnessError(f'tool step: {script} not found (give the file name in build/)')
        args = [str(f) if x == '{state}' else self.path(x) if str(x).startswith('build/') else str(x)
                for x in st.get('args', ['{state}'])]
        r = subprocess.run([sys.executable, str(script)] + args, cwd=str(ROOT), capture_output=True, text=True,
                           timeout=int(st.get('timeout', 300)))
        log = self.art(st.get('save', f'tool_{len(self.results):02d}_{script.stem}.txt'), r.stdout + r.stderr)
        ok = r.returncode == int(st.get('expect_rc', 0))
        if ok and st.get('expect_in'):
            ok = st['expect_in'] in r.stdout
        last = (r.stdout.strip().splitlines() or [''])[-1][:120]
        return ok, f'{script.name} rc={r.returncode}: {last}', [log, str(f)]

    def op_save_state(self, st):
        f = self.path(st['file'])
        self.save_state(f)
        return True, f'saved {f} (crc {ggs_info(f)["content_crc"]}, media sha {self.media_sha()[:12] if self.media else "-"})', [f]

    def op_regs(self, st):
        cpu = self.gg.call('get_huc6280_status')
        out = {'cpu': cpu}
        if st.get('vdc'):
            out['vdc'] = self.gg.call('get_huc6270_registers')
        if st.get('stack'):
            # get_huc6280_status reports SP as 0x2100|S (the stack page through MPR1); RAM area 0 starts at
            # CPU $2000, so the pushed return address (JSR pushes PC+2) sits at RAM SP-0x2000+1 (lo), +2 (hi).
            sp = int(str(cpu.get('SP', '0')), 16)
            stk = self.gg.call('read_memory', {'area': 'ram', 'offset': (sp - 0x2000 + 1) & 0x1FFF, 'size': 2})
            lo, hi = (int(x, 16) for x in stk.get('data', '00 00').split()[:2])
            out['caller_jsr'] = f'{((hi << 8 | lo) - 2) & 0xFFFF:04X}'      # the JSR instruction itself
        return True, json.dumps(cpu)[:150], [self.art(st.get('save', f'regs_{len(self.results):02d}.json'), json.dumps(out, indent=1))]

    def op_break(self, st):
        """Arm a breakpoint, run up to `frames`, capture registers + return address at the hit, disarm, recover."""
        g = self.gg
        acc = st.get('access', 'execute')
        args = {'address': st['address'], 'memory_area': st.get('area', 'cpu_addr'), acc: True}
        g.call('set_breakpoint', args)
        try:
            if st.get('then_input'):
                self.op_input({'macro': st['then_input'], 'allow_break': True})
            ch = int(st.get('chunk', 10))
            n, hit = g.frames(int(st.get('frames', 600)), chunk=ch)
            if not hit and g.status().get('at_breakpoint'):
                hit = True
            arts = []
            if hit:
                arts += self.op_regs({'stack': True, 'vdc': st.get('vdc', False),
                                      'save': st.get('save', f'break_{len(self.results):02d}.json')})[2]
                if st.get('state'):
                    arts += self.op_save_state({'file': st['state']})[2]
            return hit == st.get('expect_hit', True), (f'HIT in frames {n + 1}-{n + ch}' if hit else f'no hit in {n} frames'), arts
        finally:
            try:
                g.call('remove_breakpoint', {'address': st['address'], 'memory_area': st.get('area', 'cpu_addr')})
            except ToolError:
                pass
            if g.status().get('at_breakpoint'):               # removing a BP does not clear the hit state
                g.call('debug_continue')
                g.call('debug_pause')
            g.release_all()

    def op_break_until(self, st):
        """Like `op_break`, but steps past hits whose registers do not match `until`.

        `$742B` runs on every message, field lines included, so the battle-canvas write is not the first
        hit. `until: {"MPR3": "81", "MPR6": "86"}` runs the breakpoint in a loop, re-arming after each
        non-matching hit, and stops on the first hit whose banks match the values measured at the battle
        draw. `hits` in the summary says how many were skipped; `seen` lists their MPR3/MPR6.
        """
        g = self.gg
        acc = st.get('access', 'execute')
        addr = st['address']
        area = st.get('area', 'cpu_addr')
        until = {str(k).upper(): _hex2(v) for k, v in (st.get('until') or {}).items()}
        args = {'address': addr, 'memory_area': area, acc: True}
        budget = int(st.get('frames', 3000))
        ch = int(st.get('chunk', 20))
        spent, hits, seen, hit, arts, log = 0, 0, [], False, [], []
        try:
            if st.get('then_input'):
                self.op_input({'macro': st['then_input'], 'allow_break': True})
            while spent < budget:
                g.call('set_breakpoint', args)
                n, h = g.frames(min(ch, budget - spent), chunk=min(ch, budget - spent))
                spent += max(n, 1)
                if not h and g.status().get('at_breakpoint'):
                    h = True
                if not h:
                    continue                     # no hit in this chunk: keep running toward the budget
                hits += 1
                if st.get('log'):                        # s58: record every hit, never stop (JP/EN diffing)
                    cpu = g.call('get_huc6280_status')
                    c = cpu.get('cpu', cpu)
                    rec = {'frame': spent, **{k: c.get(k) for k in ('PC', 'A', 'X', 'Y', 'S', 'P')},
                           'MPR': ' '.join(_cpu_field(cpu, f'MPR{i}') or '??' for i in range(8))}
                    for lab, (off, size) in (st.get('peek') or {}).items():
                        d = g.call('read_memory', {'area': 'logical', 'offset': off, 'size': int(size)})
                        rec[lab] = d.get('data', '')
                    log.append(rec)
                cpu = g.call('get_huc6280_status') if until else {}
                got = {k: _cpu_field(cpu, k) for k in until}
                seen.append('/'.join(f'{k}={got.get(k)}' for k in until) or f'hit{hits}')
                if not st.get('log') and (not until or all(got.get(k) == v for k, v in until.items())):
                    hit = True
                    break                                # leave it paused AT the breakpoint: the
                    #                                      registers must be read here, not after a resume
                try:                                         # not the hit we want: drop it and re-arm
                    g.call('remove_breakpoint', {'address': addr, 'memory_area': area})
                except ToolError:
                    pass
                if g.status().get('at_breakpoint'):          # removing a BP does not clear the hit state
                    g.call('debug_continue')
                    g.call('debug_pause')
            if st.get('log'):
                arts.append(self.art(st.get('log_save', f'breaklog_{len(self.results):02d}.json'),
                                     json.dumps(log, indent=1)))
                return True, f'{hits} hit(s) logged in {spent} frames', arts
            if hit:
                arts += self.op_regs({'stack': True, 'vdc': st.get('vdc', False),
                                      'save': st.get('save', f'break_{len(self.results):02d}.json')})[2]
                if st.get('state'):
                    arts += self.op_save_state({'file': st['state']})[2]
            where = f'{hits} hit(s) in {spent} frames: ' + ', '.join(seen[-4:]) if seen else f'no hit in {spent} frames'
            return hit == st.get('expect_hit', True), where, arts
        finally:
            try:
                g.call('remove_breakpoint', {'address': addr, 'memory_area': area})
            except ToolError:
                pass
            if g.status().get('at_breakpoint'):
                g.call('debug_continue')
                g.call('debug_pause')
            g.release_all()

    def op_trace(self, st):
        """Capture a trace window to a FILE through the in-memory logger (no 1 GB files, no context)."""
        g = self.gg
        g.call('set_trace_log', {'enabled': True, 'output': 'memory', 'memory_size': st.get('memory_size', '5M'),
                                 'filters': st.get('filters', ['cpu.instructions'])})
        try:
            if st.get('macro'):                  # s59: input INSIDE the trace window (an `input` step before
                #                                  `trace` runs its frames untraced, so the press is lost)
                self.op_input({'macro': st['macro'], 'allow_break': True})
            n, hit = g.frames(int(st.get('frames', 60)))
            meta = g.call('get_trace_log', {'count': 1})
            first = meta.get('oldest_sequence', 0)
            nxt = meta.get('next_sequence', first)
            lines, start, overrun = [], first, bool(meta.get('overrun'))
            while start < nxt:
                r = g.call('get_trace_log', {'start': start, 'count': 1000})
                chunk = r.get('lines', [])
                if not chunk:
                    break
                lines += [c if isinstance(c, str) else json.dumps(c) for c in chunk]
                overrun |= bool(r.get('overrun'))
                start = r.get('next_sequence', start + len(chunk))
            p = self.art(st.get('save', f'trace_{len(self.results):02d}.txt'), '\n'.join(lines) + '\n')
            return True, f'{len(lines):,} lines over {n} frames' + (' OVERRUN: raise memory_size or shorten' if overrun else ''), [p]
        finally:
            g.call('set_trace_log', {'enabled': False})

    def op_call(self, st):
        r = self.gg.call(st['tool'], st.get('args', {}))
        if 'image_png' in r:
            return True, 'image', [self.art(st.get('save', f'call_{len(self.results):02d}.png'), r.pop('image_png'))]
        p = self.art(st.get('save', f'call_{len(self.results):02d}.json'), json.dumps(r, indent=1))
        return True, json.dumps(r)[:150], [p]

    def run(self):
        ok_all = True
        for i, st in enumerate(self.s.get('steps', [])):
            op = st.get('op')
            fn = getattr(self, f'op_{op}', None)
            t0 = time.time()
            if not fn:
                raise HarnessError(f'step {i}: unknown op {op!r}')
            try:
                ok, msg, arts = fn(st)
            except ToolError as e:
                ok, msg, arts = False, f'TOOL ERROR {e}', []
            ms = int((time.time() - t0) * 1000)
            self.results.append({'i': i, 'op': op, 'name': st.get('name', ''), 'ok': ok, 'ms': ms,
                                 'summary': msg, 'artifacts': arts})
            print(f'[{i:02d}] {"PASS" if ok else "FAIL"} {op:<11} {st.get("name", "")[:30]:<30} {msg}', flush=True)
            ok_all &= ok
            if not ok and st.get('stop_on_fail', self.s.get('stop_on_fail', True)):
                break
        return ok_all



# ---------------------------------------------------------------------------------------------- scenario loading
def load_scenario(path):
    """JSON, forgiving the mistakes deepseek-flash makes (measured in the Hermes logs: `"size": 0x60` made the
    sanitizer drop a whole call): bare hex numbers, trailing commas, // comments. Errors name line and column."""
    import re
    txt = pathlib.Path(path).read_text(encoding='utf-8')
    out, i, n, in_str = [], 0, len(txt), False
    while i < n:                                     # strip // comments outside strings
        c = txt[i]
        if c == '"' and (i == 0 or txt[i - 1] != '\\'):
            in_str = not in_str
        if not in_str and txt.startswith('//', i):
            while i < n and txt[i] != '\n':
                i += 1
            continue
        out.append(c)
        i += 1
    txt = ''.join(out)
    txt = re.sub(r'(?<=[:\[,\s])0[xX]([0-9A-Fa-f]+)(?=\s*[,\]}])', lambda m: str(int(m.group(1), 16)), txt)
    txt = re.sub(r',(\s*[\]}])', r'\1', txt)        # trailing commas
    try:
        scen = json.loads(txt)
    except json.JSONDecodeError as e:
        line = txt.splitlines()[e.lineno - 1] if e.lineno <= len(txt.splitlines()) else ''
        raise HarnessError(f'{path}: invalid JSON at line {e.lineno} col {e.colno}: {e.msg}\n    {line.strip()[:100]}')
    if not isinstance(scen, dict) or not isinstance(scen.get('steps'), list) or not scen['steps']:
        raise HarnessError(f'{path}: a scenario is {{"name": "...", "steps": [ {{"op": ...}}, ... ]}}')
    for i, st in enumerate(scen['steps']):
        if not isinstance(st, dict) or 'op' not in st:
            raise HarnessError(f'{path}: step {i} has no "op" (valid: boot load_state frames input read write find '
                               f'break trace regs screenshot render tool save_state call)')
    return scen


# ---------------------------------------------------------------------------------------------- selftest
FAKE = HERE / 'gg_fake_server.py'


def selftest():
    """Run the harness against gg_fake_server.py (no emulator): each case must end with its expected outcome.
    Poison cases OVERWRITE behaviour (a wrong-build state, a dead process, a held button), never delete."""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='gg_selftest_'))
    good, other = tmp / 'good.ggs', tmp / 'other.ggs'
    good.write_bytes(b'\x01' + struct.pack('<I', 0x1B764E84) + struct.pack('<Q', 1) + bytes(72))
    other.write_bytes(b'\x01' + struct.pack('<I', 0xBC4F2DCA) + struct.pack('<Q', 1) + bytes(72))
    boot = {'op': 'boot', 'media': str(tmp / 'x.cue'), 'frames': 3}
    cases = [  # name, scenario, env, expected: 'pass' | 'fail' | 'error'
        ('smoke: sloppy inputs fixed', {'allow_write': True, 'steps': [boot, {'op': 'frames', 'n': 1500},
            {'op': 'write', 'area': 'zp', 'offset': '$1C', 'bytes': '8000'},
            {'op': 'read', 'area': 'zp', 'offset': 28, 'size': 2, 'expect': '80 00'},
            {'op': 'input', 'macro': [{'press': 'right'}, {'wait': 3}, {'release': 'right'}, {'tap': 'i'}]},
            {'op': 'call', 'tool': 'debug_step_frame', 'args': {'count': 2}},
            {'op': 'break', 'address': '4250', 'frames': 20},
            {'op': 'trace', 'frames': 4}, {'op': 'save_state', 'file': str(tmp / 's.ggs')},
            {'op': 'load_state', 'file': str(tmp / 's.ggs')}, {'op': 'screenshot'}]}, {}, 'pass'),
        ('older binary without sync', {'steps': [boot, {'op': 'frames', 'n': 12}]}, {'FAKE_GG_NO_SYNC': '1'}, 'pass'),
        ('state from another build refused', {'steps': [boot, {'op': 'load_state', 'file': str(other)}]}, {}, 'error'),
        ('assertion mismatch fails', {'steps': [boot, {'op': 'read', 'area': 'ram', 'offset': '1F6', 'size': 2,
                                                         'expect': '52 BA'}]}, {}, 'fail'),
        ('write needs allow_write', {'steps': [boot, {'op': 'write', 'area': 'zp', 'offset': 0, 'bytes': '00'}]}, {}, 'error'),
        ('missing required arg named', {'steps': [boot, {'op': 'call', 'tool': 'read_memory',
                                                           'args': {'area': 0, 'offset': '0'}}]}, {}, 'error'),
        ('interrupted macro releases', {'steps': [boot, {'op': 'call', 'tool': 'set_breakpoint', 'args': {'address': '4250'}},
            {'op': 'input', 'macro': [{'press': 'right'}, {'wait': 10}], 'allow_break': True}]}, {}, 'pass'),
        ('dead process is an error', {'steps': [boot, {'op': 'frames', 'n': 5}]}, {'FAKE_GG_DIE_ON': 'debug_step_frame'}, 'error'),
    ]
    ok_all = True
    for name, scen, env, want in cases:
        out = tmp / name.split(':')[0].replace(' ', '_')
        out.mkdir()
        gg, extra = None, ''
        try:
            gg = GG(None, isolate=False, argv=[sys.executable, str(FAKE)], env=env)
            r = Run(gg, out, scen)
            got = 'pass' if r.run() else 'fail'
            if name.startswith('interrupted') and "released ['right']" not in r.results[-1]['summary']:
                got, extra = 'fail', ' (the held button was NOT released)'
        except HarnessError:
            got = 'error'
        finally:
            if gg:
                gg.close()
        ok = got == want
        ok_all &= ok
        print(f'  selftest {"OK  " if ok else "BAD "} {name}: expected {want}, got {got}{extra}')
    shutil.rmtree(tmp, ignore_errors=True)
    print('gg_harness selftest:', 'OK' if ok_all else 'FAILED')
    return 0 if ok_all else 1

# ---------------------------------------------------------------------------------------------- CLI
def cue_track_files(cue):
    """MODE1 tracks the .cue names, resolved — the set `save_state` hashes into the sidecar.

    Audio tracks are excluded on purpose: they are never patched, and including them would make a
    CD-DA-only re-master look like a different build. Must stay identical to `Run.media_files`.
    """
    p = pathlib.Path(cue)
    if not p.exists():
        return []
    if p.suffix.lower() != '.cue':
        return [p]
    out, cur = [], None
    for line in p.read_text(encoding='utf-8', errors='replace').splitlines():
        ln = line.strip()
        m = re.match(r'FILE\s+"([^"]+)"', ln, re.I)
        if m:
            cur = pathlib.Path(m.group(1))
            if not cur.is_absolute():
                cur = p.parent / cur
            continue
        if ln.upper().startswith('TRACK') and cur is not None:
            parts = ln.split()
            if len(parts) > 2 and parts[2].upper().startswith('MODE1'):
                out.append(cur)
    return [f for f in out if f.exists()] or [p]


def digest_files(files):
    h = hashlib.sha256()
    for f in files:
        with open(f, 'rb') as fh:
            for chunk in iter(lambda: fh.read(1 << 22), b''):
                h.update(chunk)
    return h.hexdigest()


def cmd_fixtures(a):
    """Which .ggs fixtures the CURRENT media accepts — no emulator, no boot.

    A state carries `content_crc` (a LAYOUT id shared by rebuilds) and, for harness-saved states, a
    `<file>.sha256` sidecar with the media digest. A rebuild that changes any data track keeps the
    layout id and invalidates the sidecar, which is exactly the case that used to surface as a
    mid-scenario `wrong disc` error; this lists it up front.
    """
    files = cue_track_files(a.media)
    if not files:
        print(f'fixtures: no media files for {a.media}', file=sys.stderr)
        return 2
    want = digest_files(files)
    states = sorted({p for g in [a.glob] + list(a.more or []) for p in ROOT.glob(g)})
    stale, current, none = [], [], []
    for st in states:
        try:
            info = ggs_info(st)
        except HarnessError as e:
            stale.append((st, f'unreadable: {e}'))
            continue
        sc = pathlib.Path(str(st) + '.sha256')
        if not sc.exists():
            none.append((st, info['content_crc']))
            continue
        have = sc.read_text(encoding='utf-8').strip()
        (current if (have and have == want) else stale).append(
            (st, info['content_crc'] if have else 'no sidecar digest'))
    print(f'media {a.media}  sha256 {want[:16]}..  tracks {len(files)}')
    print(f'current {len(current)}   stale {len(stale)}   no-sidecar(GUI, layout-check only) {len(none)}')
    for st, why in stale:
        print(f'  STALE  {st}  ({why})')
    for st, crc in none:
        print(f'  gui    {st}  (crc {crc})')
    return 1 if (a.strict and stale) else 0


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    ap.add_argument('--exe', help='Geargrafx binary (default: $GEARGRAFX_EXE)')
    ap.add_argument('--no-isolate', action='store_true', help='run the binary in place (shares its config!)')
    ap.add_argument('--timeout', type=float, default=30.0)
    ap.add_argument('--selftest', action='store_true', help='run against gg_fake_server.py (no emulator needed)')
    sub = ap.add_subparsers(dest='cmd')
    sub.add_parser('doctor')
    s = sub.add_parser('state-info'); s.add_argument('file'); s.add_argument('--media')
    s = sub.add_parser('schema'); s.add_argument('tool')
    s = sub.add_parser('fixtures')
    s.add_argument('--media', default=str(ROOT / 'build' / 'monbit_disc.cue'))
    s.add_argument('--glob', default='build/scratch/*.ggs')
    s.add_argument('--more', nargs='*', default=['build/states_in/*.ggs'])
    s.add_argument('--strict', action='store_true', help='exit 1 when any sidecar is stale')
    s = sub.add_parser('preset', help='canned scenarios (boot = media + frames + screenshot + state)')
    s.add_argument('preset', choices=['boot'])
    s.add_argument('--media', default=str(ROOT / 'build' / 'monbit_disc.cue'))
    s.add_argument('--bios', default='build/vendor/stocksys/syscard3.pce')
    s.add_argument('--frames', type=int, default=900)
    s.add_argument('--state', help='save a state at the end (gets a .sha256 sidecar)')
    s.add_argument('--png', default='boot.png')
    s.add_argument('--out', help='artifact directory (default build/scratch/gg_runs/preset_boot_<ts>)')
    s = sub.add_parser('run'); s.add_argument('scenario'); s.add_argument('--out')
    s = sub.add_parser('call'); s.add_argument('tool'); s.add_argument('args', nargs='?', default='{}')
    s.add_argument('--media'); s.add_argument('--bios'); s.add_argument('--state'); s.add_argument('--frames', type=int, default=0)
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.cmd:
        ap.error('a command is required (doctor, state-info, schema, run, call)')
    gg = None
    try:
        if a.cmd == 'schema':
            sch = load_schemas().get(a.tool)
            if not sch:
                raise HarnessError(f'unknown tool {a.tool!r}')
            print(json.dumps({'description': sch.get('description'), 'inputSchema': sch.get('inputSchema')}, indent=1))
            return 0
        if a.cmd == 'state-info':
            print(json.dumps(ggs_info(a.file)))
            return 0
        if a.cmd == 'fixtures':
            return cmd_fixtures(a)
        exe = find_exe(a.exe)
        if a.cmd == 'doctor':
            gg = GG(exe, isolate=not a.no_isolate, timeout=a.timeout)
            live, known = gg.schemas, getattr(gg, 'file_schemas', load_schemas())
            drift = {}
            for t in sorted(set(live) & set(known)):
                lp = set(live[t].get('inputSchema', {}).get('properties', {}))
                kp = set(known[t].get('inputSchema', {}).get('properties', {}))
                if lp != kp:
                    drift[t] = {'only_in_binary': sorted(lp - kp), 'only_in_file': sorted(kp - lp)}
            rep = {'binary': str(exe), 'running_copy': str(gg.exe), 'server': gg.server,
                   'tools_live': len(live), 'tools_in_file': len(known),
                   'missing_from_file': sorted(set(live) - set(known)), 'not_in_binary': sorted(set(known) - set(live)),
                   'param_drift': drift, 'sync_frame_step': gg.has_sync, 'status': gg.status(),
                   'note': 'calls are validated against the LIVE binary; drift only matters for `schema` (offline)'}
            print(json.dumps(rep, indent=1))
            return 0
        if a.cmd == 'call':
            gg = GG(exe, isolate=not a.no_isolate, timeout=a.timeout)
            pre = []
            if a.media:
                pre.append({'op': 'boot', 'media': a.media, 'bios': a.bios, 'frames': a.frames})
            if a.state:
                pre.append({'op': 'load_state', 'file': a.state})
            pre.append({'op': 'call', 'tool': a.tool, 'args': json.loads(a.args)})
            out = pathlib.Path(tempfile.mkdtemp(prefix='gg_call_'))
            ok = Run(gg, out, {'steps': pre}).run()
            print(f'artifacts: {out}')
            return 0 if ok else 1
        if a.cmd == 'preset':
            steps = [{'op': 'boot', 'media': a.media, 'bios': a.bios, 'frames': a.frames},
                     {'op': 'screenshot', 'save': a.png}]
            if a.state:
                steps.append({'op': 'save_state', 'file': a.state})
            scen = {'name': f'preset {a.preset}', 'steps': steps}
            scen_label = f'preset {a.preset}'
            out = pathlib.Path(a.out or (ROOT / 'build' / 'scratch' / 'gg_runs' /
                                         f'preset_{a.preset}_{time.strftime("%Y%m%d_%H%M%S")}'))
        else:
            scen = load_scenario(a.scenario)
            scen_label = a.scenario
            out = pathlib.Path(a.out or (ROOT / 'build' / 'scratch' / 'gg_runs' /
                                         f'{pathlib.Path(a.scenario).stem}_{time.strftime("%Y%m%d_%H%M%S")}'))
        out.mkdir(parents=True, exist_ok=True)
        calls = []
        gg = GG(exe, isolate=not a.no_isolate, timeout=a.timeout,
                log=lambda t, ar, n, r: calls.append({'tool': t, 'args': ar, 'fixed': n,
                                                     'result': {k: v for k, v in r.items() if k != 'image_png'}}))
        r = Run(gg, out, scen)
        try:
            ok = r.run()
        finally:
            (out / 'calls.jsonl').write_text('\n'.join(json.dumps(c)[:4000] for c in calls) + '\n', encoding='utf-8')
            (out / 'result.json').write_text(json.dumps({'scenario': scen_label, 'server': gg.server,
                                                         'steps': r.results}, indent=1), encoding='utf-8')
        print(f'{"PASS" if ok else "FAIL"} — {sum(x["ok"] for x in r.results)}/{len(r.results)} steps — {out / "result.json"}')
        return 0 if ok else 1
    except HarnessError as e:
        print(f'HARNESS ERROR: {e}', file=sys.stderr)
        return 2
    finally:
        if gg:
            gg.close()


if __name__ == '__main__':
    sys.exit(main())
