from pathlib import Path
import shutil
# Force all dynamically spawned workers to loopback.
b=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=b.with_name('bridge.pre-worker-loopback-prewarm.py')
if not bak.exists(): shutil.copy2(b,bak)
s=b.read_text(encoding='utf-8-sig')
needle='''    env["ALPHA_WORKER_PORT"] = str(port)\n    env["ALPHA_AUTO_CONNECT"] = "false"\n'''
repl='''    env["ALPHA_WORKER_PORT"] = str(port)\n    env["ALPHA_WORKER_HOST"] = "127.0.0.1"\n    env["ALPHA_AUTO_CONNECT"] = "false"\n'''
if needle not in s: raise SystemExit('dynamic worker env marker missing')
s=s.replace(needle,repl,1)
b.write_text(s,encoding='utf-8')
print('BRIDGE_LOOPBACK_PATCHED')

# Prewarm 4 worker processes total (8770..8773) for low-latency multi-robot connect.
sp=Path(r'D:\KB\english-robot-rag\alphamini-web\scripts\start.ps1')
sbak=sp.with_name('start.pre-multi-prewarm.ps1')
if not sbak.exists(): shutil.copy2(sp,sbak)
ss=sp.read_text(encoding='utf-8-sig')
old="""Start-ServiceProcess (Join-Path $Workers 'windows_alpha_worker.py') $Workers 'lan-8770'\nStart-ServiceProcess (Join-Path $Workers 'ble_bridge_windows.py') $Workers 'ble-8766'\nStart-ServiceProcess (Join-Path $Backend 'bridge.py') $Backend 'web-8765'\n"""
new="""# Keep the primary worker auto-connect capable, then pre-warm three idle workers.\n# The bridge can still spawn ports 8774-8785 on demand for up to 16 robots.\n$env:ALPHA_WORKER_PORT = '8770'\n$env:ALPHA_AUTO_CONNECT = 'true'\nStart-ServiceProcess (Join-Path $Workers 'windows_alpha_worker.py') $Workers 'lan-8770'\n$env:ALPHA_AUTO_CONNECT = 'false'\nforeach ($p in 8771..8773) {\n    $env:ALPHA_WORKER_PORT = [string]$p\n    Start-ServiceProcess (Join-Path $Workers 'windows_alpha_worker.py') $Workers (\"lan-$p\")\n}\n$env:ALPHA_WORKER_PORT = '8770'\n$env:ALPHA_AUTO_CONNECT = 'true'\nStart-ServiceProcess (Join-Path $Workers 'ble_bridge_windows.py') $Workers 'ble-8766'\nStart-ServiceProcess (Join-Path $Backend 'bridge.py') $Backend 'web-8765'\n"""
if old not in ss: raise SystemExit('start services marker missing')
ss=ss.replace(old,new,1)
sp.write_text(ss,encoding='utf-8')
print('START_PREWARM_PATCHED')
print('BACKUPS',bak,sbak)
