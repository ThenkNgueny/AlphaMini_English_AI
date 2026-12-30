# Single project launcher. -Dev watches Python source and reloads only Web.
param([switch]$Dev, [switch]$SimulatorOnly, [switch]$ReuseWeb)
$ErrorActionPreference = 'Stop'
$Project = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Project '.venv\Scripts\python.exe'
function Test-Ready([string]$url) {
    try { $null=Invoke-RestMethod $url -TimeoutSec 3; return $true } catch { return $false }
}
function Test-WebReload {
    $listeners = @(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue)
    foreach ($listener in $listeners) {
        $owner = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)" -ErrorAction SilentlyContinue
        if (!$owner) { continue }
        $processes = @($owner)
        if ($owner.ParentProcessId) {
            $processes += @(Get-CimInstance Win32_Process -Filter "ProcessId=$($owner.ParentProcessId)" -ErrorAction SilentlyContinue)
        }
        foreach ($process in $processes) {
            if ($process -and $process.CommandLine -match 'scripts\.start_web' -and $process.CommandLine -match '(?<!\S)--reload(?!\S)') {
                return $true
            }
        }
    }
    return $false
}
& (Join-Path $PSScriptRoot 'start_dependencies.ps1')
if ($Dev -and $ReuseWeb -and (Test-Ready 'http://127.0.0.1:8000/health')) {
    if (Test-WebReload) { Write-Host 'Existing Web reused; auto-reload is active.' }
    else { Write-Host 'Existing Web reused; auto-reload could not be verified. No process was stopped.' }
}
elseif ($Dev -and !(Test-WebReload)) {
    . (Join-Path $PSScriptRoot 'activate_e5_local.ps1') -Backend e5
    $logs=Join-Path $Project '.runtime'
    New-Item -ItemType Directory -Force -Path $logs | Out-Null
    $arguments = @('-m','scripts.start_web','--reload')
    if (Test-Ready 'http://127.0.0.1:8000/health') { $arguments += '--restart' }
    $proc=Start-Process -FilePath $Python -ArgumentList $arguments -WorkingDirectory $Project -RedirectStandardOutput (Join-Path $logs 'web_start.out.log') -RedirectStandardError (Join-Path $logs 'web_start.err.log') -WindowStyle Hidden -PassThru
    $deadline=(Get-Date).AddSeconds(90)
    while (!(Test-Ready 'http://127.0.0.1:8000/health') -or !(Test-WebReload)) {
        $proc.Refresh()
        if ($proc.HasExited -or (Get-Date) -ge $deadline) { throw 'Web reload startup failed; inspect .runtime/web_start.err.log. Other services were not restarted.' }
        Start-Sleep -Seconds 1
    }
    Write-Host 'Web auto reload enabled for Python files under src/ and scripts/.'
}
elseif (!(Test-Ready 'http://127.0.0.1:8000/health')) {
    $port=Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
    if ($port) { throw 'Port 8000 is occupied. No process was stopped.' }
    . (Join-Path $PSScriptRoot 'activate_e5_local.ps1') -Backend e5
    $logs=Join-Path $Project '.runtime'
    $proc=Start-Process -FilePath $Python -ArgumentList '-m','scripts.start_web' -WorkingDirectory $Project -RedirectStandardOutput (Join-Path $logs 'web_start.out.log') -RedirectStandardError (Join-Path $logs 'web_start.err.log') -WindowStyle Hidden -PassThru
    $deadline=(Get-Date).AddSeconds(60)
    while (!(Test-Ready 'http://127.0.0.1:8000/health')) {
        if ($proc.HasExited -or (Get-Date) -ge $deadline) { throw 'Core startup failed; inspect .runtime/web_start.err.log' }
        Start-Sleep -Seconds 1
    }
}
if (!$SimulatorOnly) {
    $worker=Test-Ready 'http://127.0.0.1:8770/api/status'
    if ($worker -and (Invoke-RestMethod 'http://127.0.0.1:8770/api/status' -TimeoutSec 3).runtime -ne 'alphamini-native') { throw 'Legacy AlphaMini Web owns port 8770. Stop its recorded workers before starting Base.' }
    $asr=Test-Ready 'http://127.0.0.1:8798/health'
    if ($asr -and (Invoke-RestMethod 'http://127.0.0.1:8798/health' -TimeoutSec 3).runtime -ne 'alphamini-native') { throw 'Legacy ASR owns port 8798. Stop its recorded workers before starting Base.' }
    $blePort=Test-Ready 'http://127.0.0.1:8766/api/health'
    if ($worker -and $asr -and $blePort) {
        $profile = Invoke-RestMethod 'http://127.0.0.1:8798/health' -TimeoutSec 5
        if ($profile.model -ne 'small' -or !$profile.offline -or !$profile.lan_ip) { throw 'Existing ASR does not match the approved local Small profile. Restart recorded robot services.' }
        Write-Host 'Native robot workers and Whisper Small are ready.'
    }
    else {
        if ($worker -or $asr -or $blePort) { throw 'Some robot workers are running. Inspect status or stop recorded workers before restart.' }
        & (Join-Path $PSScriptRoot 'sync_robot_audio_lan.ps1') -Apply
        & (Join-Path $PSScriptRoot 'start_robot.ps1')
    }
} else {
    Write-Host 'Simulator mode: robot LAN, BLE and native robot audio not started.'
}
$core = Invoke-RestMethod 'http://127.0.0.1:8000/health' -TimeoutSec 8
if ($core.fuseki_url -ne 'http://127.0.0.1:3030') { throw 'Core is not using the approved single Fuseki server on 3030.' }
$null = Invoke-WebRequest 'http://127.0.0.1:3030/$/ping' -UseBasicParsing -TimeoutSec 5
$tags = Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 5
if (@($tags.models | ForEach-Object {$_.name}) -notcontains 'qwen3:1.7b') { throw 'Qwen3 1.7B is not loaded in the local model registry.' }
if ($SimulatorOnly) { Write-Host 'Fuseki, Qwen3 and Core verified for the simulator.' }
else { Write-Host 'Fuseki 3030, Qwen3, Core and robot audio services verified.' }
Write-Host 'AlphaMini English AI: http://127.0.0.1:8000/'
if (!$SimulatorOnly) { Write-Host 'Connect the physical robot manually.' }