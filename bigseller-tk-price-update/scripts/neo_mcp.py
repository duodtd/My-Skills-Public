import os
import json
import sys
import tomllib
import uuid
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')
BASE = Path(os.environ['BIGSELLER_PRICING_WORK_DIR']).resolve()
BASE.mkdir(parents=True,exist_ok=True)
config = tomllib.loads((Path(os.environ.get('CODEX_HOME',str(Path.home()/'.codex')))/'config.toml').read_text(encoding='utf-8'))
URL = config['mcp_servers']['browseros-neo']['url']
SESSION_FILE = BASE / 'neo_mcp_session.json'
session = json.loads(SESSION_FILE.read_text()) if SESSION_FILE.exists() else {}

def rpc(method, params=None):
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'}
    if session.get('id'):
        headers['Mcp-Session-Id'] = session['id']
        headers['MCP-Protocol-Version'] = session.get('protocol', '2024-11-05')
    body = {'jsonrpc': '2.0', 'method': method}
    if not method.startswith('notifications/'):
        body['id'] = uuid.uuid4().hex
    if params is not None:
        body['params'] = params
    request = urllib.request.Request(URL, data=json.dumps(body).encode(), headers=headers)
    with urllib.request.urlopen(request, timeout=55) as response:
        sid = response.headers.get('Mcp-Session-Id')
        if sid:
            session['id'] = sid
        raw = response.read().decode()
    if not raw.strip():
        return {}
    if raw.lstrip().startswith('{'):
        return json.loads(raw)
    for line in raw.splitlines():
        if line.startswith('data:'):
            try:
                item = json.loads(line[5:].strip())
            except json.JSONDecodeError:
                continue
            if 'result' in item or 'error' in item:
                return item
    return {'raw': raw[:12000]}

if not session:
    init = rpc('initialize', {'protocolVersion': '2024-11-05', 'capabilities': {}, 'clientInfo': {'name': 'codex-neo-tutorial', 'version': '1.0'}})
    if 'raw' in init:
        print(json.dumps(init, ensure_ascii=False))
        sys.exit(1)
    if 'error' in init:
        print(json.dumps(init, ensure_ascii=False))
        sys.exit(1)
    session['protocol'] = init.get('result', {}).get('protocolVersion', '2024-11-05')
    rpc('notifications/initialized')
    SESSION_FILE.write_text(json.dumps(session), encoding='utf-8')

method = sys.argv[1] if len(sys.argv) > 1 else 'tools/list'
params = json.loads(Path(sys.argv[2]).read_text(encoding='utf-8')) if len(sys.argv) > 2 else {}
if method == 'tools/call' and session.get('neo'):
    params.setdefault('arguments', {})['session'] = session['neo']
result = rpc(method, params)
neo = result.get('result', {}).get('_meta', {}).get('com.browseros.neo/session')
if neo:
    session['neo'] = neo
    SESSION_FILE.write_text(json.dumps(session), encoding='utf-8')
Path(os.environ.get('BIGSELLER_PRICING_RESULT',str(BASE / 'neo_last_result.json'))).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
structured = result.get('result', {}).get('structuredContent')
if structured is not None:
    print(json.dumps({k: v for k, v in structured.items() if k != 'helpersAvailable'}, ensure_ascii=False))
else:
    print(json.dumps(result, ensure_ascii=False))
