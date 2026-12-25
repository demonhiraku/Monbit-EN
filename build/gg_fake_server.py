#!/usr/bin/env python3
"""Stand-in for `geargrafx --headless --mcp-stdio`: lets `gg_harness.py --selftest` run without the emulator.

Mimics the real server where the harness depends on it (read from Geargrafx 969ded4 source):
newline JSON-RPC on stdout; tools/call -> content[text JSON | image] + isError; error objects {"error": ...};
debug_get_status reports at_breakpoint/pc only while paused; get_huc6280_status PC/SP as hex strings
(SP = 0x2100|S); write_memory bytes are space-separated hex pairs; debug_step_frame frames 1..1000 and a
breakpoint interrupts a sync step; controller_macro answers after it ran, and an execute breakpoint
interrupts it leaving the pressed button HELD; load_state_file refuses a state whose header crc != media crc.
Behaviour switches via env FAKE_GG_BP_FRAME (frame at which any armed breakpoint hits, default 5).
"""
import base64
import json
import os
import struct
import sys
import zlib

CRC = 0x1B764E84
ram = bytearray(0x8000)
vram = bytearray(0x10000)
ram[0x1F6:0x1F8] = bytes([0x52, 0xB9])        # a pushed return address ($B952 -> JSR at $B950)
st = {'paused': True, 'pc': 0xE000, 'frame': 0, 'media': False, 'bp': [], 'hit': False, 'pressed': set(),
      'trace': None, 'seq': 0, 'lines': []}
BP_FRAME = int(os.environ.get('FAKE_GG_BP_FRAME', '5'))


def png():
    raw = b'\x00' + b'\x00\x00\x00' * 4
    def chunk(t, d):
        c = t + d
        return struct.pack('>I', len(d)) + c + struct.pack('>I', zlib.crc32(c) & 0xFFFFFFFF)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 4, 1, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def step(n):
    for _ in range(n):
        st['frame'] += 1
        if st['trace'] is not None:
            for k in range(3):
                st['seq'] += 1
                st['lines'].append(f'{st["seq"]:06d} 80:{0x4250 + k:04X}  LDA ($05),Y  frame {st["frame"]}')
        if st['bp'] and st['frame'] % BP_FRAME == 0:
            st['hit'], st['paused'], st['pc'] = True, True, 0x4250
            return False
    return True


def tool(name, a):
    if name == os.environ.get('FAKE_GG_DIE_ON'):
        os._exit(3)
    if name not in ('load_bios', 'load_media', 'get_media_info', 'debug_get_status') and not st['media']:
        if name in ('read_memory', 'controller_macro', 'memory_find', 'load_state_file'):
            return {'error': 'No media loaded'}
    if name == 'load_bios':
        return {'success': True}
    if name == 'load_media':
        st.update(media=True, frame=0, bp=[], hit=False, paused=bool(a.get('stop_at_start')))
        return {'success': True, 'paused': st['paused']}
    if name == 'get_media_info':
        return {'emulator': 'Geargrafx', 'emulator_version': 'fake', 'ready': st['media'], 'crc': f'{CRC:08X}'}
    if name == 'debug_get_status':
        r = {'paused': st['paused']}
        if st['paused']:
            r.update(at_breakpoint=st['hit'], pc=f'{st["pc"]:04X}')
        else:
            r['at_breakpoint'] = False
        return r
    if name == 'debug_continue':
        st.update(paused=False, hit=False)
        return {'success': True}
    if name == 'debug_pause':
        st['paused'] = True
        return {'success': True}
    if name == 'debug_step_frame':
        f = a.get('frames', 1)
        if not 1 <= f <= 1000:
            return {'error': 'Invalid frames value (must be 1-1000)'}
        st['hit'] = False
        ok = step(f)
        st['paused'] = True
        if not ok and a.get('mode') == 'sync':
            return {'error': 'Synchronous frame step interrupted before all requested frames completed'}
        return {'success': True, 'mode': a.get('mode', 'async'), 'frames': f}
    if name == 'get_huc6280_status':
        return {'P': '24', 'PC': f'{st["pc"]:04X}', 'physical_PC': '104250', 'SP': '21F5', 'A': '00', 'X': '00'}
    if name == 'get_huc6270_registers':
        return {'registers': {'BXR': '0100', 'BYR': '0000'}}
    if name in ('read_memory', 'write_memory'):
        mem = {0: ram, 1: ram, 4: vram}.get(a['area'])
        if mem is None:
            return {'error': 'Invalid area number'}
        off = int(a['offset'], 16) + (0 if a['area'] != 1 else 0)
        if name == 'read_memory':
            return {'area': a['area'], 'offset': a['offset'],
                    'data': ' '.join(f'{b:02X}' for b in mem[off:off + a['size']])}
        out = []
        for t in a['bytes'].split():
            t2 = t[2:] if t.lower().startswith('0x') else t
            if len(t2) > 2:
                return {'error': 'Invalid byte format'}
            out.append(int(t2, 16))
        mem[off:off + len(out)] = bytes(out)
        return {'success': True}
    if name == 'memory_find':
        pat = bytes.fromhex(a.get('hex_bytes', '').replace(' ', ''))
        hits, i = [], ram.find(pat)
        while i >= 0 and pat:
            hits.append(f'{i:06X}')
            i = ram.find(pat, i + 1)
        return {'area': a['area'], 'count': len(hits), 'addresses': hits, 'total_matches': len(hits)}
    if name == 'get_input_state':
        return {'players': [{'player': 1, 'pressed': sorted(st['pressed'])}]}
    if name == 'controller_button':
        (st['pressed'].discard if a['action'] == 'release' else st['pressed'].add)(a['button'])
        return {'success': True}
    if name == 'controller_macro':
        for c in a['commands']:
            if 'press' in c or 'tap' in c:
                st['pressed'].add(c.get('press', c.get('tap')))
            if st['bp'] and 'wait' in c:
                if not step(c['wait']):
                    return {'error': 'Controller macro interrupted by breakpoint'}
            elif 'wait' in c:
                step(c['wait'])
            if 'release' in c:
                st['pressed'].discard(c['release'])
            if 'tap' in c:
                st['pressed'].discard(c['tap'])
        st['paused'] = True
        return {'success': True}
    if name == 'set_breakpoint':
        st['bp'].append(a['address'])
        return {'success': True, 'address': a['address']}
    if name == 'remove_breakpoint':
        st['bp'] = [x for x in st['bp'] if x != a['address']]
        return {'success': True}
    if name == 'save_state_file' and os.environ.get('FAKE_GG_STATE'):
        open(a['file_path'], 'wb').write(open(os.environ['FAKE_GG_STATE'], 'rb').read())   # a real .ggs
        return {'success': True}
    if name == 'save_state_file':
        with open(a['file_path'], 'wb') as f:
            f.write(b'\x01' + struct.pack('<I', CRC) + struct.pack('<Q', st['frame'] * 119318) +
                    bytes([0xFF, 0xF8, 0x80, 0x81, 0x82, 0x83, 0x86, 0x00]) + bytes(64))
        return {'success': True}
    if name == 'load_state_file':
        b = open(a['file_path'], 'rb').read()
        if struct.unpack_from('<I', b, 1)[0] != CRC:
            return {'error': 'Failed to load state file'}
        st['pressed'].add('right')          # simulate a stale held button across the load
        return {'success': True}
    if name == 'get_screenshot':
        return {'__image__': base64.b64encode(png()).decode()}
    if name == 'set_trace_log':
        if a['enabled']:
            st['trace'] = a.get('filters', [])
        else:
            st['trace'] = None
        return {'enabled': a['enabled']}
    if name == 'get_trace_log':
        oldest = st['seq'] - len(st['lines']) + 1
        if 'start' not in a:
            n = a.get('count', 100)
            return {'oldest_sequence': oldest, 'next_sequence': st['seq'] + 1, 'lines': st['lines'][-n:], 'overrun': False}
        s0 = max(a['start'], oldest)
        chunk = st['lines'][s0 - oldest: s0 - oldest + a.get('count', 100)]
        return {'oldest_sequence': oldest, 'start': s0, 'next_sequence': s0 + len(chunk), 'count': len(chunk),
                'lines': chunk, 'overrun': a['start'] < oldest}
    return {'error': f'fake server does not implement {name}'}


TOOLS = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gg_tools.json')))
for line in sys.stdin:
    try:
        m = json.loads(line)
    except ValueError:
        continue
    if 'id' not in m:
        continue
    meth, p = m.get('method'), m.get('params', {})
    if meth == 'initialize':
        res = {'protocolVersion': p.get('protocolVersion'), 'serverInfo': {'name': 'geargrafx-fake', 'version': '0'},
               'capabilities': {'tools': {}}}
    elif meth == 'tools/list':
        tl = json.loads(json.dumps([{'name': k, 'inputSchema': v.get('inputSchema')} for k, v in TOOLS.items()]))
        if os.environ.get('FAKE_GG_NO_SYNC'):
            for t in tl:
                if t['name'] == 'debug_step_frame':
                    t['inputSchema']['properties'].pop('mode', None)
        res = {'tools': tl}
    elif meth == 'tools/call':
        r = tool(p['name'], p.get('arguments', {}))
        if '__image__' in r:
            res = {'content': [{'type': 'image', 'data': r['__image__'], 'mimeType': 'image/png'}], 'isError': False}
        else:
            res = {'content': [{'type': 'text', 'text': json.dumps(r)}], 'isError': 'error' in r}
    else:
        res = {}
    sys.stdout.write(json.dumps({'jsonrpc': '2.0', 'id': m['id'], 'result': res}) + '\n')
    sys.stdout.flush()
