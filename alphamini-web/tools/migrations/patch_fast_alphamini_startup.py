from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\scripts\start.ps1')
bak=p.with_name('start.pre-fast-port-cleanup.ps1')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
old='''function Stop-Port([int]$Port) {\n    Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue | ForEach-Object {\n        $proc = Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue\n        if ($proc) { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }\n    }\n}\n\n@(8765, 8766) + @(8770..8785) | ForEach-Object { Stop-Port $_ }\nStart-Sleep -Milliseconds 350\n'''
new='''# Stop all AlphaMini services in one socket-table scan. Querying each of the\n# 18 worker ports separately is very slow on some Windows builds.\n$portsToStop = @(@(8765, 8766) + @(8770..8785))\nGet-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |\n    Where-Object { $portsToStop -contains $_.LocalPort } |\n    Select-Object -ExpandProperty OwningProcess -Unique |\n    ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }\nStart-Sleep -Milliseconds 350\n'''
if old not in s: raise SystemExit('old Stop-Port block not found')
s=s.replace(old,new,1)
s=s.replace('# Keep the primary worker auto-connect capable, then pre-warm three idle workers.','# Pre-warm four idle SDK workers. The bridge is the only authority that assigns robots to workers.',1)
p.write_text(s,encoding='utf-8')
print('FAST_PORT_CLEANUP_PATCHED')
print('BACKUP',bak)
