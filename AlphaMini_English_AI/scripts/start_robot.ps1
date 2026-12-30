# Start only project-owned robot processes; never stop Core/Fuseki or a foreign port.
$ErrorActionPreference = 'Stop'
$Project = Split-Path -Parent $PSScriptRoot
$Root = Join-Path $Project '.runtime\robot'
$Source = Join-Path $Project 'src\robot'
$Runtime = Join-Path $Root 'runtime'
$Logs = Join-Path $Root 'logs'
New-Item -ItemType Directory -Force -Path $Runtime,$Logs | Out-Null
$Python = Join-Path $Root '.venv\Scripts\python.exe'
if ($env:ALPHAMINI_SDK_PYTHON) { $Python = $env:ALPHAMINI_SDK_PYTHON }
if (!(Test-Path $Python)) { throw "SDK environment is missing. Create .runtime/robot/.venv and install config/robot/requirements-education.lock.txt before launch." }
$env:PYTHONPATH = Join-Path $Source 'vendor'
$env:PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION = 'python'
$env:PYTHONDONTWRITEBYTECODE = '1'
& $Python -c "from mini import mini_sdk; import bleak; print('SDK dependencies ready')"
if ($LASTEXITCODE -ne 0) { throw 'SDK dependency preflight failed; no robot service started.' }
Invoke-RestMethod 'http://127.0.0.1:8000/api/ontology/domains' -TimeoutSec 8 | Out-Null
$env:ALPHA_MINI_HOST = '127.0.0.1'
$env:ALPHA_MINI_PORT = '8000'
$env:ALPHA_WORKER_HOST = '127.0.0.1'
$env:ALPHA_MINI_BLE_HOST = '127.0.0.1'
$env:ALPHA_MINI_WORKER_URL = 'http://127.0.0.1:8770'
$env:ALPHA_MINI_BLE_BRIDGE_URL = 'http://127.0.0.1:8766'
$env:ALPHA_AUTO_CONNECT = 'false'
$env:ALPHA_AUTO_RECONNECT = 'false'
$env:ALPHA_MINI_AUTO_RECONNECT = 'false'
$env:ALPHA_MINI_WORKER_POOL_SIZE = '16'
$env:ALPHA_MINI_WORKER_POOL_START_PORT = '8770'
$env:ALPHA_WORKER_PORT = '8770'
$env:ALPHA_MULTILINGUAL_ASR_URL = 'http://127.0.0.1:8798'
$env:ALPHA_MULTILINGUAL_ASR_ENABLED = 'false'
$env:ALPHA_ASR_HOST = '127.0.0.1'
# Explicit per-machine, per-robot audio route; no global firewall changes.
$audioConfig = Join-Path $Runtime 'audio_network.json'
if (Test-Path $audioConfig) {
    $audio = Get-Content -LiteralPath $audioConfig -Raw | ConvertFrom-Json
    $env:ALPHA_PC_LAN_IP = [string]$audio.pc_lan_ip
    if (!(Get-NetIPAddress -AddressFamily IPv4 -IPAddress $env:ALPHA_PC_LAN_IP -ErrorAction SilentlyContinue)) {
        throw 'Configured audio LAN IP changed. Update runtime/audio_network.json.'
    }
}
if (!$env:ALPHA_PC_LAN_IP) { throw 'Missing audio LAN configuration: .runtime/robot/runtime/audio_network.json' }
$env:ALPHA_ASR_LAN_IP = [string]$env:ALPHA_PC_LAN_IP
$env:ALPHA_SOUND_TRACKING_ENABLED = 'false'
$env:HF_HOME = Join-Path $Runtime 'huggingface'
$env:HF_HUB_CACHE = Join-Path $env:HF_HOME 'hub'
$env:HUGGINGFACE_HUB_CACHE = $env:HF_HUB_CACHE
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$ports = @(8766) + @(8770..8785)
$asr = $env:ALPHAMINI_ASR_PYTHON
if (!$asr) { $asr = Join-Path $Root '.asr-venv\Scripts\python.exe' }
$asrReady = $false
if (Test-Path $asr) {
    & $asr -c "import faster_whisper, numpy"
    $asrReady = $LASTEXITCODE -eq 0
}
if (!$asrReady) { throw 'Whisper Small environment missing or invalid. Install config/robot/requirements-asr.lock.txt.' }
$ports += 8798
$occupied = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object {$ports -contains $_.LocalPort}
if ($occupied) { throw ('Robot service port already occupied: ' + (($occupied | Select-Object -ExpandProperty LocalPort -Unique) -join ', ')) }
$owned = [System.Collections.Generic.List[object]]::new()
function Start-Owned($exe,$relative,$port) {
    $file = Join-Path $Source $relative
    $proc = Start-Process -FilePath $exe -ArgumentList ('"' + $file + '"') -WorkingDirectory $Root -WindowStyle Hidden -RedirectStandardOutput (Join-Path $Logs "$port.out.log") -RedirectStandardError (Join-Path $Logs "$port.err.log") -PassThru
    $owned.Add([pscustomobject]@{pid=$proc.Id;script=$file;port=$port})
    return $proc
}
function Wait-Port($proc,$port,$seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    do {
        if ($proc.HasExited) { throw "Service on $port exited; inspect logs." }
        $listener = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Where-Object {
            $owner = Get-CimInstance Win32_Process -Filter "ProcessId=$($_.OwningProcess)" -ErrorAction SilentlyContinue
            $_.OwningProcess -eq $proc.Id -or ($owner -and $owner.ParentProcessId -eq $proc.Id)
        }
        if ($listener) { return }
        Start-Sleep -Milliseconds 500
    } until ((Get-Date) -ge $deadline)
    throw "Service on $port did not become ready."
}
try {
    $p = Start-Owned $asr 'multilingual_asr_service.py' 8798
    Wait-Port $p 8798 300
    $asrHealth = Invoke-RestMethod 'http://127.0.0.1:8798/health' -TimeoutSec 8
    if ($asrHealth.runtime -ne 'alphamini-native' -or $asrHealth.model -ne 'small' -or !$asrHealth.offline -or !$asrHealth.lan_ip) {
        throw 'Whisper Small runtime is not ready for LAN audio.'
    }
    $env:ALPHA_MULTILINGUAL_ASR_ENABLED = 'true'
    $p = Start-Owned $Python 'workers\ble_bridge_windows.py' 8766
    Wait-Port $p 8766 15
    $p = Start-Owned $Python 'workers\windows_alpha_worker.py' 8770
    Wait-Port $p 8770 20
    $owned | ConvertTo-Json -Depth 4 | Set-Content (Join-Path $Runtime 'education-processes.json') -Encoding UTF8
    Invoke-RestMethod 'http://127.0.0.1:8770/api/status' -TimeoutSec 8 | Out-Null
    Write-Host 'Chat: http://127.0.0.1:8000/robot/chat'
    Write-Host 'Local learning mode. Connect robot manually; press Start to listen.'
} catch {
    foreach ($row in $owned) {
        $process = Get-CimInstance Win32_Process -Filter "ProcessId=$($row.pid)" -ErrorAction SilentlyContinue
        if ($process -and $process.CommandLine -like "*$($row.script)*") { Stop-Process -Id $row.pid -ErrorAction SilentlyContinue }
    }
    throw
}
