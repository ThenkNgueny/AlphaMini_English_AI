# Refresh only idle loopback browser-preview ASR; never touch Web/native robot services.
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$asrExe = Join-Path $project '.runtime\robot\.asr-venv\Scripts\python.exe'
$webExe = Join-Path $project '.venv\Scripts\python.exe'
$script = Join-Path $project 'src\robot\multilingual_asr_service.py'
$policy = 'speech_boundary_and_lexical_confidence_v2'
$port=8799
$healthUrl="http://127.0.0.1:$port/health"
if (!(Test-Path -LiteralPath $asrExe) -or !(Test-Path -LiteralPath $webExe) -or !(Test-Path -LiteralPath $script)) { throw 'Thiếu môi trường ASR của dự án.' }
$health=$null
try {$health=Invoke-RestMethod $healthUrl -TimeoutSec 4} catch {}
if ($health -and $health.ok -and $health.review_policy -eq $policy -and $health.preview_only -eq $true) {
    Write-Output "Preview ASR already current: $policy"
    return
}
$listeners=@(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
if ($listeners.Count) {
    if ($listeners.Count -ne 1 -or $listeners[0].LocalAddress -ne '127.0.0.1') { throw 'Cổng preview không phải một listener loopback duy nhất; không dừng.' }
    if (!$health -or $health.runtime -ne 'alphamini-native' -or !$health.ok -or $health.model -ne 'small' -or $health.offline -ne $true -or $health.preview_only -ne $true -or $health.lan_ip) { throw 'ASR preview không xác minh được; không dừng.' }
    $id=[int]$listeners[0].OwningProcess
    $owner=Get-CimInstance Win32_Process -Filter "ProcessId=$id"
    if (!$owner -or !$owner.CommandLine -or !$owner.CommandLine.Contains($script)) { throw 'Không đúng tiến trình ASR của dự án.' }
    $parent=$owner
    if ($owner.ExecutablePath -ne $asrExe) {
        $parent=Get-CimInstance Win32_Process -Filter "ProcessId=$($owner.ParentProcessId)"
    }
    if (!$parent -or $parent.ExecutablePath -ne $asrExe -or !$parent.CommandLine -or !$parent.CommandLine.Contains($script)) { throw 'Không xác minh được ASR venv launcher.' }
    $busy=@(Get-NetTCPConnection -LocalPort $port -ErrorAction SilentlyContinue | Where-Object {$_.State -notin @('Listen','TimeWait','Closed','Bound')})
    if ($busy.Count) {throw 'Preview đang xử lý hoặc còn kết nối; không dừng. Thử lại sau.'}
    Start-Sleep -Milliseconds 250
    $busy=@(Get-NetTCPConnection -LocalPort $port -ErrorAction SilentlyContinue | Where-Object {$_.State -notin @('Listen','TimeWait','Closed','Bound')})
    if ($busy.Count) {throw 'Preview vừa có kết nối; không dừng.'}
    $recheck=@(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
    if ($recheck.Count -ne 1 -or $recheck[0].OwningProcess -ne $id) {throw 'Listener thay đổi; không dừng.'}
    if ($owner.ProcessId -ne $parent.ProcessId) { Stop-Process -Id $owner.ProcessId -ErrorAction Stop }
    Stop-Process -Id $parent.ProcessId -ErrorAction SilentlyContinue
    $deadline=(Get-Date).AddSeconds(10)
    while (@(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue).Count) {
        if ((Get-Date) -ge $deadline) {throw 'Không giải phóng được cổng; không tạo tiến trình trùng.'}
        Start-Sleep -Milliseconds 300
    }
}
Push-Location $project
try {
    # No PCM upload, microphone, native robot connection, or user history.
    & $webExe -B -X utf8 -c "from src.robot.voice_runtime import _ensure_asr, PREVIEW_PORT; h=_ensure_asr('',PREVIEW_PORT,90); assert h.get('preview_only') is True and h.get('review_policy')=='speech_boundary_and_lexical_confidence_v2', h.get('review_policy'); print('Browser preview ASR READY:',h.get('review_policy'))"
    if ($LASTEXITCODE -ne 0) {throw 'Preview ASR chưa nạp được bản mới.'}
} finally {Pop-Location}

