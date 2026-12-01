import sys, os, time, json
sys.path.insert(0, r'D:\KB\english-robot-rag\alphamini-web\backend')
import bridge
for port in (8771,8772):
    slot=bridge._slot_for_port(port)
    bridge._ensure_worker(slot)
    st=bridge._worker_status(slot, timeout=2.0)
    print(json.dumps({'port':port,'ready':st is not None,'connected':bool((st or {}).get('connected'))}, ensure_ascii=True))
