# Restart only AlphaMini's local ASR daemon, never while a robot is listening.
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$root = Join-Path $project '.runtime\robot'
$logs = Join-Path $root 'logs'
$runtime = Join-Path $root 'runtime'
$stateFile = Join-Path $runtime 'education-processes.json'
$asrSource = Join-Path $project 'src\robot\multilingual_asr_service.py'
$python = Join-Path $root '.asr-venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $stateFile) -or !(Test-Path -LiteralPath $python)) { throw 'Missing ASR process record or environment.' }
$rawRecords = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json
$records = @(foreach ($record in $rawRecords) { $record })
$entry = @($records | Where-Object { [int]$_.port -eq 8798 })
if ($entry.Count -ne 1 -or [IO.Path]::GetFullPath([string]$entry[0].script) -ne $asrSource) { throw 'Wrong ASR project record.' }
$entry = $entry[0]
$web = 'http://127.0.0.1:8000'
$daemon = 'http://127.0.0.1:8798'
$robots = Invoke-RestMethod ($web+'/api/robot/robots') -TimeoutSec 8
foreach ($robot in $robots.robots) {
    if ($robot.connected -eq $true) {
        $rid = [uri]::EscapeDataString([string]$robot.robot_id)
        $status = Invoke-RestMethod ($web+"/api/robot/education/state?robot_id=$rid") -TimeoutSec 8
        if ($status.assistant.running -eq $true) { throw 'Robot microphone is active; no process stopped.' }
    }
}
$listeners = @(Get-NetTCPConnection -LocalPort 8798 -State Listen -ErrorAction SilentlyContinue)
$ids = @($listeners | Select-Object -ExpandProperty OwningProcess -Unique)
if ($ids.Count -ne 1) { throw 'ASR listener missing or ambiguous; no process stopped.' }
$health = Invoke-RestMethod ($daemon+'/health') -TimeoutSec 4
if ($health.runtime -ne 'alphamini-native' -or $health.model -ne 'small' -or
    $health.offline -ne $true -or $health.preview_only -eq $true) { throw 'ASR health does not match the project.' }
$owner = Get-CimInstance Win32_Process -Filter "ProcessId=$($ids[0])"
if (!$owner -or !$owner.CommandLine -or !$owner.CommandLine.Contains($asrSource)) { throw 'Unverified ASR listener.' }
$parent = $owner
if ($owner.ExecutablePath -ne $python) {
    # On-demand Web launch may leave a stale PID in the terminal record.
    # Require the live child and exact pinned venv parent to run this script.
    $parent = Get-CimInstance Win32_Process -Filter "ProcessId=$($owner.ParentProcessId)"
}
if (!$parent -or $parent.ExecutablePath -ne $python -or !$parent.CommandLine -or
    !$parent.CommandLine.Contains($asrSource)) { throw 'Unverified project launcher; no process stopped.' }
# Preserve the existing verified LAN binding; the old terminal config can
# contain an expired DHCP lease after an on-demand Web launch.
$lanIp = [string]$health.lan_ip
if (!$lanIp -or $lanIp -like '127.*' -or $lanIp -eq '0.0.0.0' -or
    !($listeners | Where-Object LocalAddress -eq $lanIp) -or
    !(Get-NetIPAddress -AddressFamily IPv4 -IPAddress $lanIp -ErrorAction SilentlyContinue)) {
    throw 'Current LAN binding cannot be verified. No process stopped.'
}
$env:ALPHA_ASR_HOST = '127.0.0.1'
$env:ALPHA_ASR_PORT = '8798'
$env:ALPHA_ASR_PREVIEW_ONLY = '0'
$env:ALPHA_ASR_LAN_IP = $lanIp
$env:HF_HOME = Join-Path $runtime 'huggingface'
$env:HF_HUB_CACHE = Join-Path $env:HF_HOME 'hub'
$env:HUGGINGFACE_HUB_CACHE = $env:HF_HUB_CACHE
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
if ($owner.ProcessId -ne $parent.ProcessId) { Stop-Process -Id $owner.ProcessId -ErrorAction Stop }
Stop-Process -Id $parent.ProcessId -ErrorAction SilentlyContinue
$deadline = (Get-Date).AddSeconds(12)
while (@(Get-NetTCPConnection -LocalPort 8798 -State Listen -ErrorAction SilentlyContinue).Count) {
    if ((Get-Date) -ge $deadline) { throw 'Old daemon did not exit; no duplicate started.' }
    Start-Sleep -Milliseconds 400
}
$timestamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$outLog = Join-Path $logs "8798-restart-$timestamp.out.log"
$errLog = Join-Path $logs "8798-restart-$timestamp.err.log"
$proc = Start-Process -FilePath $python -ArgumentList ('"' + $asrSource + '"') -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput $outLog -RedirectStandardError $errLog -PassThru
$deadline = (Get-Date).AddSeconds(90)
$healthy = $false
while ((Get-Date) -lt $deadline) {
    $proc.Refresh()
    if ($proc.HasExited) { break }
    try {
        $h = Invoke-RestMethod ($daemon+'/health') -TimeoutSec 3
        if ($h.ok -eq $true -and $h.model -eq 'small' -and $h.lan_ip -eq $lanIp) { $healthy = $true; break }
    } catch {}
    Start-Sleep -Milliseconds 500
}
if (!$healthy) { throw "New ASR did not initialize. Inspect $errLog" }
$entry.pid = $proc.Id
$tmp = $stateFile + '.asr-update.tmp'
$backup = $stateFile + '.before-asr-restart-' + $timestamp + '.bak'
$json = ConvertTo-Json -InputObject @($records) -Depth 8
[IO.File]::WriteAllText($tmp, $json + [Environment]::NewLine, [Text.UTF8Encoding]::new($false))
[IO.File]::Replace($tmp, $stateFile, $backup)
Write-Output ('ASR restarted; model=' + $h.model + ' mixed=' + $h.mixed_lexical_review)
