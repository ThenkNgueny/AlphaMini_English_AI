from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\scripts\start.ps1')
bak=p.with_name('start.pre-gemini-web.ps1')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
marker="$Logs = Join-Path $Root 'logs'\n"
block=r'''$GeminiBridgeDir = 'D:\KB\tools\gemini-web2api'
$GeminiBridgeScript = Join-Path $GeminiBridgeDir 'gemini_web2api.py'
$GeminiBridgeConfig = Join-Path $ProjectDir 'config\gemini-alphamini.json'
$GeminiBridgePort = 8083

'''
if '$GeminiBridgePort = 8083' not in s:
    if marker not in s: raise SystemExit('logs marker not found')
    s=s.replace(marker,marker+block,1)
marker2="New-Item -ItemType Directory -Force -Path $Logs | Out-Null\n"
block2=r'''
# AlphaMini uses a dedicated Gemini Web bridge. Start it only when the port is not already listening.
$geminiListener = Get-NetTCPConnection -State Listen -LocalPort $GeminiBridgePort -ErrorAction SilentlyContinue
if (-not $geminiListener) {
    if ((Test-Path $GeminiBridgeScript) -and (Test-Path $GeminiBridgeConfig)) {
        $geminiStdout = Join-Path $Logs 'gemini-web-8083.out.log'
        $geminiStderr = Join-Path $Logs 'gemini-web-8083.err.log'
        $systemPython = 'C:\Python314\python.exe'
        if (-not (Test-Path $systemPython)) {
            $systemPython = (Get-Command python.exe -ErrorAction Stop).Source
        }
        Start-Process -FilePath $systemPython `
            -ArgumentList @($GeminiBridgeScript, '--config', $GeminiBridgeConfig) `
            -WorkingDirectory $GeminiBridgeDir -WindowStyle Hidden `
            -RedirectStandardOutput $geminiStdout -RedirectStandardError $geminiStderr
        $geminiDeadline = (Get-Date).AddSeconds(20)
        do {
            Start-Sleep -Milliseconds 250
            $geminiListener = Get-NetTCPConnection -State Listen -LocalPort $GeminiBridgePort -ErrorAction SilentlyContinue
        } until ($geminiListener -or (Get-Date) -ge $geminiDeadline)
    }
}
if (-not $geminiListener) {
    Write-Host 'Gemini Web bridge :8083 is not available; AI Assistant will not answer.' -ForegroundColor Yellow
}

'''
if 'Gemini Web bridge :8083 is not available' not in s:
    if marker2 not in s: raise SystemExit('directory marker not found')
    s=s.replace(marker2,marker2+block2,1)
p.write_text(s,encoding='utf-8')
print('PATCHED',p)
print('BACKUP',bak)
