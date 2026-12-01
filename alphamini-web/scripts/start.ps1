$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root '.venv\Scripts\python.exe'
$Backend = Join-Path $Root 'backend'
$Workers = Join-Path $Backend 'workers'
$Sdk = Join-Path $Root 'sdk'
$Logs = Join-Path $Root 'logs'
$GeminiBridgeDir = 'D:\KB\tools\gemini-web2api'
$GeminiBridgeScript = Join-Path $GeminiBridgeDir 'gemini_web2api.py'
$GeminiBridgeConfig = Join-Path $Root 'config\gemini-alphamini.json'
$GeminiBridgePort = 8083
$AsrPython = 'D:\KB\tools\alphamini-asr-venv\Scripts\python.exe'
$AsrServiceScript = Join-Path $Backend 'multilingual_asr_service.py'
$AsrServicePort = 8798
# Favor the multilingual small model on 16 GB PCs. Override with base for
# low-memory machines or if the small model is not yet cached/downloaded.
if (-not $env:ALPHA_ASR_MODEL) { $env:ALPHA_ASR_MODEL = 'small' }
if (-not $env:ALPHA_ASR_BEAM_SIZE) { $env:ALPHA_ASR_BEAM_SIZE = '3' }


New-Item -ItemType Directory -Force -Path $Logs | Out-Null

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

# Shared faster-whisper service. Keep it alive across normal AlphaMini restarts so
# the multilingual model remains warm in memory.
$asrListener = Get-NetTCPConnection -State Listen -LocalPort $AsrServicePort -ErrorAction SilentlyContinue
if (-not $asrListener) {
    if ((Test-Path $AsrPython) -and (Test-Path $AsrServiceScript)) {
        $asrStdout = Join-Path $Logs 'asr-8798.out.log'
        $asrStderr = Join-Path $Logs 'asr-8798.err.log'
        Start-Process -FilePath $AsrPython -ArgumentList $AsrServiceScript `
            -WorkingDirectory $Backend -WindowStyle Hidden `
            -RedirectStandardOutput $asrStdout -RedirectStandardError $asrStderr
        $asrDeadline = (Get-Date).AddSeconds(90)
        do {
            Start-Sleep -Milliseconds 300
            $asrListener = Get-NetTCPConnection -State Listen -LocalPort $AsrServicePort -ErrorAction SilentlyContinue
        } until ($asrListener -or (Get-Date) -ge $asrDeadline)
    }
}
if (-not $asrListener) {
    Write-Host 'AlphaMini multilingual ASR :8798 is unavailable; command ASR will fall back to robot en_US.' -ForegroundColor Yellow
}


if (-not (Test-Path $Python)) {
    if (Get-Command py.exe -ErrorAction SilentlyContinue) {
        & py.exe -3 -m venv (Join-Path $Root '.venv')
    } elseif (Get-Command python.exe -ErrorAction SilentlyContinue) {
        & python.exe -m venv (Join-Path $Root '.venv')
    } else {
        throw 'Khong tim thay Python tren Windows.'
    }
    & $Python -m pip install -r (Join-Path $Root 'requirements.txt')
}

$wifiIp = Get-NetIPAddress -AddressFamily IPv4 -InterfaceAlias 'Wi-Fi' -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike '169.254.*' } |
    Select-Object -First 1 -ExpandProperty IPAddress
if (-not $wifiIp) {
    $wifiIp = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
        Select-Object -First 1 -ExpandProperty IPAddress
}

$env:PYTHONPATH = $Sdk
$env:ALPHA_PC_LAN_IP = $wifiIp
$env:ALPHA_MULTILINGUAL_ASR_URL = 'http' + '://127.0.0.1:8798'
$env:ALPHA_MULTILINGUAL_ASR_ENABLED = 'true'
$env:PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION = 'python'
$env:ALPHA_MINI_HOST = '0.0.0.0'
$env:ALPHA_MINI_WORKER_URL = 'http://127.0.0.1:8770'
$env:ALPHA_MINI_BLE_BRIDGE_URL = 'http://127.0.0.1:8766'
# Internal SDK workers are loopback-only; only port 8765 is exposed to the LAN.
$env:ALPHA_WORKER_HOST = '127.0.0.1'
$env:ALPHA_MINI_BLE_HOST = '127.0.0.1'
$env:ALPHA_AUTO_CONNECT_INTERVAL = '1.5'
$env:ALPHA_AUTO_RECONNECT = 'false'
$env:ALPHA_MINI_AUTO_RECONNECT = 'false'
$env:ALPHA_MINI_HEARTBEAT_INTERVAL = '1.5'
$env:ALPHA_MINI_RECONNECT_BASE_DELAY = '1.0'
$Runtime = Join-Path $Root 'runtime'
$PinFile = Join-Path $Runtime 'control-pin.txt'
New-Item -ItemType Directory -Force -Path $Runtime | Out-Null
if (-not $env:ALPHA_MINI_CONTROL_PIN) {
    if (Test-Path $PinFile) {
        $env:ALPHA_MINI_CONTROL_PIN = (Get-Content -Raw -LiteralPath $PinFile).Trim()
    }
    if (-not $env:ALPHA_MINI_CONTROL_PIN) {
        $env:ALPHA_MINI_CONTROL_PIN = (Get-Random -Minimum 100000 -Maximum 999999).ToString()
        Set-Content -LiteralPath $PinFile -Value $env:ALPHA_MINI_CONTROL_PIN -Encoding ASCII
    }
}
$env:ALPHA_MINI_WORKER_POOL_SIZE = '16'
$env:ALPHA_MINI_WORKER_POOL_START_PORT = '8770'

# Stop all AlphaMini services in one socket-table scan. Querying each of the
# 18 worker ports separately is very slow on some Windows builds.
$portsToStop = @(@(8765, 8766) + @(8770..8785))
Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
    Where-Object { $portsToStop -contains $_.LocalPort } |
    Select-Object -ExpandProperty OwningProcess -Unique |
    ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 350

function Start-ServiceProcess([string]$Script, [string]$WorkingDirectory, [string]$Name) {
    $stdout = Join-Path $Logs "$Name.out.log"
    $stderr = Join-Path $Logs "$Name.err.log"
    Start-Process -FilePath $Python -ArgumentList $Script -WorkingDirectory $WorkingDirectory -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr
}

# Pre-warm four idle SDK workers. The bridge is the only authority that assigns robots to workers.
# The bridge can still spawn ports 8774-8785 on demand for up to 16 robots.
$env:ALPHA_WORKER_PORT = '8770'
$env:ALPHA_AUTO_CONNECT = 'false'
Start-ServiceProcess (Join-Path $Workers 'windows_alpha_worker.py') $Workers 'lan-8770'
$env:ALPHA_AUTO_CONNECT = 'false'
foreach ($p in 8771..8773) {
    $env:ALPHA_WORKER_PORT = [string]$p
    Start-ServiceProcess (Join-Path $Workers 'windows_alpha_worker.py') $Workers ("lan-$p")
}
$env:ALPHA_WORKER_PORT = '8770'
$env:ALPHA_AUTO_CONNECT = 'false'
Start-ServiceProcess (Join-Path $Workers 'ble_bridge_windows.py') $Workers 'ble-8766'
Start-ServiceProcess (Join-Path $Backend 'bridge.py') $Backend 'web-8765'

$deadline = (Get-Date).AddSeconds(15)
do {
    Start-Sleep -Milliseconds 300
    $web = Get-NetTCPConnection -State Listen -LocalPort 8765 -ErrorAction SilentlyContinue
    $ble = Get-NetTCPConnection -State Listen -LocalPort 8766 -ErrorAction SilentlyContinue
    $lan = Get-NetTCPConnection -State Listen -LocalPort 8770 -ErrorAction SilentlyContinue
} until (($web -and $ble -and $lan) -or (Get-Date) -ge $deadline)

if (-not ($web -and $ble -and $lan)) {
    Write-Host 'AlphaMini Web khoi dong chua day du. Xem thu muc logs.' -ForegroundColor Yellow
    exit 1
}

Write-Host 'AlphaMini Web started.' -ForegroundColor Green
Write-Host 'Local:   http://127.0.0.1:8765'
if ($wifiIp) { Write-Host "Wi-Fi:   http://$wifiIp`:8765" }
Write-Host 'Internal SDK: 127.0.0.1 ports 8770-8785 | BLE: 127.0.0.1:8766'
Write-Host "Control PIN: $env:ALPHA_MINI_CONTROL_PIN" -ForegroundColor Cyan
