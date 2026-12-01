$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $Root "python\python.exe"
$Sdk = Join-Path $Root "sdk"
$Vendor = Join-Path $Root "vendor"
$AsrVendor = Join-Path $Root "asr_vendor"
$AsrSmall = Join-Path $Root "models\whisper-small"
$AsrBase = Join-Path $Root "models\whisper-base"
$AsrPort = 8798
$Backend = Join-Path $Root "backend"
$Workers = Join-Path $Backend "workers"
$Logs = Join-Path $Root "logs"
$Runtime = Join-Path $Root "runtime"
$PinFile = Join-Path $Runtime "control-pin.txt"
$PidFile = Join-Path $Runtime "pids.json"
if (-not (Test-Path -LiteralPath $Python)) { throw "Missing bundled Python runtime: $Python. Extract the complete ZIP first." }
if (-not (Test-Path (Join-Path $Vendor "bleak"))) { throw "Missing vendor dependencies. Do not run directly inside the ZIP." }
New-Item -ItemType Directory -Force -Path $Logs, $Runtime | Out-Null

# Never terminate applications belonging to other people on colliding ports.
$ownedPorts = @(8765,8766,8798) + @(8770..8785)
$busy = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $ownedPorts -contains $_.LocalPort } | Select-Object LocalPort, OwningProcess -Unique)
if ($busy.Count -gt 0) {
    $busy | Format-Table -AutoSize | Out-Host
    throw "Ports already occupied. Run STOP-MINI.bat if this copy is running, or close the conflicting application."
}
$env:PYTHONPATH = "$Sdk;$Vendor"
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION = "python"
$env:ALPHA_MINI_HOST = "0.0.0.0"
$env:ALPHA_MINI_WORKER_URL = "http://127.0.0.1:8770"
$env:ALPHA_MINI_BLE_BRIDGE_URL = "http://127.0.0.1:8766"
$env:ALPHA_WORKER_HOST = "127.0.0.1"
$env:ALPHA_MINI_BLE_HOST = "127.0.0.1"
$env:ALPHA_AUTO_CONNECT = "false"
$env:ALPHA_AUTO_RECONNECT = "false"
$env:ALPHA_MINI_AUTO_RECONNECT = "false"
$env:ALPHA_MINI_HEARTBEAT_INTERVAL = "1.5"
$env:ALPHA_MINI_RECONNECT_BASE_DELAY = "1.0"
$env:ALPHA_MINI_WORKER_POOL_SIZE = "16"
$env:ALPHA_MINI_WORKER_POOL_START_PORT = "8770"
# The CPU ASR runtime and local model weights are bundled in this release.
# Never require pip, Python, CUDA, or a model download on the destination PC.
$env:ALPHA_MULTILINGUAL_ASR_URL = "http://127.0.0.1:8798"
$env:ALPHA_MULTILINGUAL_ASR_ENABLED = "false"
$wifiIp = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notmatch "^(127\.|169\.254\.)" -and $_.PrefixOrigin -ne "WellKnown" } |
    Sort-Object @{Expression={if($_.InterfaceAlias -match "Wi-Fi|Wireless|WLAN") {0} else {1}}} |
    Select-Object -First 1 -ExpandProperty IPAddress)
$env:ALPHA_PC_LAN_IP = if ($wifiIp.Count -gt 0) { [string]$wifiIp[0] } else { "" }
if (-not $env:ALPHA_MINI_CONTROL_PIN) {
    if (Test-Path -LiteralPath $PinFile) {
        $env:ALPHA_MINI_CONTROL_PIN = (Get-Content -LiteralPath $PinFile -Raw).Trim()
    }
    if (-not $env:ALPHA_MINI_CONTROL_PIN) {
        $env:ALPHA_MINI_CONTROL_PIN = (Get-Random -Minimum 100000 -Maximum 999999).ToString()
        Set-Content -LiteralPath $PinFile -Value $env:ALPHA_MINI_CONTROL_PIN -Encoding ASCII
    }
}
$pids = @()
function Start-MiniWorker([string]$file,[string]$working,[string]$name) {
    $output = Join-Path $Logs "$name.out.log"
    $errorLog = Join-Path $Logs "$name.err.log"
    $p = Start-Process -FilePath $Python -ArgumentList ('"' + $file + '"') -WorkingDirectory $working -WindowStyle Hidden -PassThru -RedirectStandardOutput $output -RedirectStandardError $errorLog
    $script:pids += $p.Id
}
try {
    # Start the optional multilingual ASR service before the robot workers so
    # they inherit the correct availability flag. Native robot ASR remains the
    # fallback when the local Whisper engine cannot load on this CPU.
    $asrReady = $false
    if ((Test-Path (Join-Path $AsrVendor "faster_whisper")) -and
        (Test-Path (Join-Path $AsrBase "model.bin")) -and
        (Test-Path (Join-Path $AsrSmall "model.bin"))) {
        try {
            $ramGb = [Math]::Round((Get-CimInstance -ClassName Win32_ComputerSystem -ErrorAction Stop).TotalPhysicalMemory / 1GB, 1)
        } catch { $ramGb = 8 }
        $env:ALPHA_ASR_HOST = "0.0.0.0"
        $env:ALPHA_ASR_PORT = [string]$AsrPort
        $env:ALPHA_ASR_MODEL = if ($ramGb -lt 8) { $AsrBase } else { $AsrSmall }
        $env:ALPHA_ASR_FALLBACK_MODEL = $AsrBase
        $env:ALPHA_ASR_COMPUTE_TYPE = "int8"
        $env:ALPHA_ASR_CPU_THREADS = [string][Math]::Max(1, [Math]::Min(4, [Environment]::ProcessorCount))
        $env:PYTHONPATH = "$AsrVendor;$Vendor;$Sdk"
        try {
            Start-MiniWorker (Join-Path $Backend "multilingual_asr_service.py") $Backend "asr-8798"
            $asrDeadline = (Get-Date).AddSeconds(90)
            do {
                Start-Sleep -Milliseconds 350
                $asrReady = [bool](Get-NetTCPConnection -LocalPort $AsrPort -State Listen -ErrorAction SilentlyContinue)
            } until ($asrReady -or (Get-Date) -ge $asrDeadline)
        } finally {
            $env:PYTHONPATH = "$Sdk;$Vendor"
        }
    }
    if ($asrReady) {
        $env:ALPHA_MULTILINGUAL_ASR_ENABLED = "true"
        Write-Host "Whisper ASR ready: $($env:ALPHA_ASR_MODEL)" -ForegroundColor Green
    } else {
        Write-Host "Whisper ASR unavailable. Native robot recognition remains available." -ForegroundColor Yellow
    }
    $env:ALPHA_AUTO_CONNECT = "false"
    foreach ($port in 8770..8773) {
        $env:ALPHA_WORKER_PORT = [string]$port
        Start-MiniWorker (Join-Path $Workers "windows_alpha_worker.py") $Workers "lan-$port"
    }
    $env:ALPHA_WORKER_PORT = "8770"
    Start-MiniWorker (Join-Path $Workers "ble_bridge_windows.py") $Workers "ble-8766"
    Start-MiniWorker (Join-Path $Backend "bridge.py") $Backend "web-8765"
    $pids | ConvertTo-Json | Set-Content -LiteralPath $PidFile -Encoding UTF8
    $deadline = (Get-Date).AddSeconds(30)
    $requiredPorts = @(8765,8766,8770)
    do {
        Start-Sleep -Milliseconds 350
        $listening = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $_.LocalPort -in $requiredPorts } | Select-Object -ExpandProperty LocalPort -Unique)
        $readyCount = @($requiredPorts | Where-Object { $listening -contains $_ }).Count
    } until (($readyCount -eq 3) -or (Get-Date) -ge $deadline)
    if ($readyCount -ne 3) { throw "Some components failed to start. Inspect logs folder." }
    $health = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:8765/api/health" -TimeoutSec 8
    if ($health.StatusCode -ne 200) { throw "Web health check failed." }
    Write-Host "ALPHAMINI STUDIO - RUNNING" -ForegroundColor Green
    Write-Host "Local URL: http://127.0.0.1:8765"
    if ($env:ALPHA_PC_LAN_IP) { Write-Host "LAN URL: http://$($env:ALPHA_PC_LAN_IP):8765" }
    Write-Host "Control PIN: $env:ALPHA_MINI_CONTROL_PIN" -ForegroundColor Cyan
    Write-Host "Connect robot manually in the web interface."
    Write-Host "AI API key is not bundled. Offline CPU Whisper ASR: $($env:ALPHA_MULTILINGUAL_ASR_ENABLED)." -ForegroundColor Yellow
    if ($env:ALPHA_MINI_NO_BROWSER -ne "1") { Start-Process "http://127.0.0.1:8765" }
}
catch {
    Write-Host "Start error: $($_.Exception.Message)" -ForegroundColor Red
    & (Join-Path $PSScriptRoot "stop-portable.ps1")
    exit 1
}