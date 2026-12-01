from pathlib import Path
p=Path(r'D:\KB\english-robot-rag\alphamini-web\scripts\start.ps1')
s=p.read_text(encoding='utf-8-sig')
s=s.replace("$env:ALPHA_AUTO_CONNECT = 'true'\nStart-ServiceProcess (Join-Path $Workers 'windows_alpha_worker.py') $Workers 'lan-8770'","$env:ALPHA_AUTO_CONNECT = 'false'\nStart-ServiceProcess (Join-Path $Workers 'windows_alpha_worker.py') $Workers 'lan-8770'",1)
s=s.replace("$env:ALPHA_WORKER_PORT = '8770'\n$env:ALPHA_AUTO_CONNECT = 'true'\nStart-ServiceProcess (Join-Path $Workers 'ble_bridge_windows.py')","$env:ALPHA_WORKER_PORT = '8770'\n$env:ALPHA_AUTO_CONNECT = 'false'\nStart-ServiceProcess (Join-Path $Workers 'ble_bridge_windows.py')",1)
p.write_text(s,encoding='utf-8')
print('PRIMARY_AUTO_CONNECT_DISABLED')
