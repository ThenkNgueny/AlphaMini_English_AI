# Foreground Web by default; -StatusOnly observes an existing stack without starting it.
param(
    [switch]$StatusOnly, [switch]$WithRobot, [switch]$RestartWeb,
    [int]$IntervalSeconds = 2, [int]$HeartbeatSeconds = 10, [int]$MaxPolls = 0
)
$ErrorActionPreference = 'Stop'
if (!$StatusOnly) {
    & (Join-Path $PSScriptRoot 'dev_web.ps1')
    return
}
if ($RestartWeb) { throw '-StatusOnly never restarts services.' }
$Project = Split-Path -Parent $PSScriptRoot
$LogDir = Join-Path $Project '.runtime'
if ($IntervalSeconds -lt 1 -or $HeartbeatSeconds -lt 1 -or $MaxPolls -lt 0) {
    throw 'Invalid monitoring interval, heartbeat, or poll limit.'
}
try { $Host.UI.RawUI.WindowTitle = 'AlphaMini Dev Monitor' } catch {}
function Get-ServiceState([string]$Name, [string]$Url) {
    try {
        $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3
        if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 400) { return 'READY' }
        return "HTTP $($response.StatusCode)"
    } catch { return 'DOWN' }
}
$services = @(
    @{Name='Web / Chat NLP / Robot Chat'; Url='http://127.0.0.1:8000/health'},
    @{Name='Fuseki KB'; Url='http://127.0.0.1:3030/$/ping'},
    @{Name='Ollama LLM'; Url='http://127.0.0.1:11434/api/tags'}
)
$services += @(
    @{Name='Robot worker'; Url='http://127.0.0.1:8770/api/status'},
    @{Name='BLE bridge'; Url='http://127.0.0.1:8766/api/health'},
    @{Name='Whisper ASR'; Url='http://127.0.0.1:8798/health'},
    @{Name='Whisper Web'; Url='http://127.0.0.1:8799/health'}
)
Write-Host '[AlphaMini] Web: http://127.0.0.1:8000/' -ForegroundColor Green
Write-Host '[AlphaMini] Robot Chat: http://127.0.0.1:8000/robot/chat'
Write-Host '[AlphaMini] SDK/BLE/Whisper are warmed automatically by Web startup.'
Write-Host '[AlphaMini] Status-only: no services are started or restarted.'
Write-Host '[AlphaMini] Watching project log files and a live status heartbeat.' 
Write-Host '[AlphaMini] CSS/JS: refresh browser (Ctrl+R); Ctrl+F5 for stale cached assets.'
Write-Host '[AlphaMini] Ctrl+C stops this terminal monitor, not the services.'
$logNames = @('web_start.out.log','web_start.err.log','fuseki.out.log','fuseki.err.log','ollama.out.log','ollama.err.log')
$robotLogs = Join-Path $LogDir 'robot\logs'
$positions = @{}
$previous = @{}
$nextHeartbeat = [datetime]::MinValue
$polls = 0
while ($true) {
    foreach ($svc in $services) {
        $state = Get-ServiceState $svc.Name $svc.Url
        if (!$previous.ContainsKey($svc.Name) -or $previous[$svc.Name] -ne $state) {
            $color = if ($state -eq 'READY') { 'Green' } else { 'Yellow' }
            Write-Host ('[{0:HH:mm:ss}] {1}: {2}' -f (Get-Date),$svc.Name,$state) -ForegroundColor $color
            $previous[$svc.Name] = $state
        }
    }
    if ((Get-Date) -ge $nextHeartbeat) {
        $snapshot = @($services | ForEach-Object { "$($_.Name)=$($previous[$_.Name])" }) -join ' | '
        Write-Host ('[{0:HH:mm:ss}] {1}' -f (Get-Date), $snapshot) -ForegroundColor Cyan
        $nextHeartbeat = (Get-Date).AddSeconds($HeartbeatSeconds)
    }
    $paths = @($logNames | ForEach-Object { Join-Path $LogDir $_ })
    if (Test-Path $robotLogs) {
        $paths += @(Get-ChildItem -Path $robotLogs -File -Filter '*.log' -ErrorAction SilentlyContinue | Select-Object -ExpandProperty FullName)
    }
    foreach ($path in $paths) {
        if (!(Test-Path -LiteralPath $path)) { continue }
        $file = Get-Item -LiteralPath $path
        if (!$positions.ContainsKey($path)) {
            $positions[$path] = $file.Length
            if ($file.Length -gt 0) {
                foreach ($line in @(Get-Content -LiteralPath $path -Tail 4 -Encoding UTF8 -ErrorAction SilentlyContinue)) {
                    Write-Host "[recent][$($file.Name)] $line"
                }
            }
            continue
        }
        if ($file.Length -lt $positions[$path]) { $positions[$path] = 0 }
        if ($file.Length -eq $positions[$path]) { continue }
        # Read only new bytes, avoiding repeated output of old logs.
        $stream = [IO.File]::Open($path,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::ReadWrite)
        try {
            [void]$stream.Seek($positions[$path],[IO.SeekOrigin]::Begin)
            $reader = New-Object IO.StreamReader($stream,[Text.Encoding]::UTF8,$true,4096,$true)
            try { $delta = $reader.ReadToEnd() } finally { $reader.Dispose() }
            $positions[$path] = $stream.Position
        } finally { $stream.Dispose() }
        if ($delta) {
            foreach ($line in ($delta -split '\r?\n' | Where-Object { $_.Trim() })) {
                Write-Host ('[{0:HH:mm:ss}] [{1}] {2}' -f (Get-Date),$file.Name,$line)
            }
        }
    }
    $polls++
    if ($MaxPolls -gt 0 -and $polls -ge $MaxPolls) { break }
    Start-Sleep -Seconds $IntervalSeconds
}
