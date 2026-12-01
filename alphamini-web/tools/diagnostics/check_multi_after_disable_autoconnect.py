import json,urllib.request
for port in (8770,8771,8772,8773):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/status',timeout=3) as r:
            d=json.loads(r.read() or b'{}')
        print(json.dumps({'port':port,'connected':d.get('connected'),'device':d.get('device'),'last_error':d.get('last_error'),'auto_connect_enabled':d.get('auto_connect_enabled')},ensure_ascii=False))
    except Exception as e:
        print(json.dumps({'port':port,'error':str(e)},ensure_ascii=False))
