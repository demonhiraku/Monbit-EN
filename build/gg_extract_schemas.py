"""Regenerate build/gg_tools.json from a Geargrafx checkout: python build/gg_extract_schemas.py <geargrafx>/platforms/shared/desktop/mcp/mcp_server.cpp build/gg_tools.json

The schemas are nlohmann::json initializer lists in mcp_server.cpp; a braced list is an object when every
element is a {"key", value} pair (nlohmann's own rule), otherwise an array. gg_harness.py validates against the
LIVE binary's tools/list at run time; this file only serves `gg_harness.py schema` offline and the self-test.
"""
import json, re, sys
src = open(sys.argv[1], encoding='utf-8').read()
TOK = re.compile(r'\s+|//[^\n]*|"(?:\\.|[^"\\])*"|json::object\(\)|json::array\(|[{}(),]|-?\d+(?:\.\d+)?|true|false|nullptr|\.\w+\(\)|[A-Za-z_:][\w:]*(?:\(\))?')
def tokens(s):
    out=[]; i=0
    while i < len(s):
        m = TOK.match(s, i)
        if not m: raise ValueError(s[i:i+40])
        t = m.group(0); i = m.end()
        if t.isspace() or t.startswith('//'): continue
        out.append(t)
    return out
def parse(ts, i):
    t = ts[i]
    if t == '{':
        items=[]; i+=1
        while ts[i] != '}':
            v,i = parse(ts,i); items.append(v)
            if ts[i] == ',': i+=1
        i+=1
        if items and all(isinstance(x,list) and len(x)==2 and isinstance(x[0],str) and getattr(x,'_braced',True) for x in items):
            return {k:v for k,v in items}, i
        return items, i
    if t == 'json::object()': return {}, i+1
    if t == 'json::array(':
        i+=1
        if ts[i] == ')': return [], i+1
        v,i = parse(ts,i)
        assert ts[i] == ')'; return (v if isinstance(v,list) else [v]), i+1
    if t.startswith('"'):
        s = json.loads(t); i+=1
        while i < len(ts) and ts[i].startswith('"'): s += json.loads(ts[i]); i+=1   # adjacent literal concat
        return s, i
    if t in ('true','false'): return t=='true', i+1
    if t == 'nullptr': return None, i+1
    if re.fullmatch(r'-?\d+(?:\.\d+)?', t): return (float(t) if '.' in t else int(t)), i+1
    i += 1
    while i < len(ts) and ts[i].startswith('.'): t += ts[i]; i += 1     # obj.Method() chains
    return f'<{t}>', i          # an expression we cannot evaluate - keep its text
tools = {}
for m in re.finditer(r'tools\.push_back\(\s*\{', src):
    start = m.end()-1; depth=0
    for j in range(start, len(src)):
        if src[j]=='{': depth+=1
        elif src[j]=='}':
            depth-=1
            if depth==0: break
    obj,_ = parse(tokens(src[start:j+1]),0)
    if isinstance(obj, dict) and 'name' in obj: tools[obj['name']] = obj
json.dump(tools, open(sys.argv[2],'w'), indent=1)
print(len(tools), 'tools')
