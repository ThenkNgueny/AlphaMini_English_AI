$ErrorActionPreference = "Continue"
$required = @(8765,8766,8770)
$found = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $required -contains $_.LocalPort } | Select-Object -ExpandProperty LocalPort -Unique)
foreach($port in $required){ if($found -contains $port){Write-Host "$port LISTENING"} else {Write-Host "$port STOPPED"} }
try {
  $response=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8765/api/health' -TimeoutSec 5
  Write-Host "Web HTTP $($response.StatusCode)" -ForegroundColor Green
} catch {Write-Host "Web unavailable" -ForegroundColor Yellow}

try {
  $asr = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8798/health' -TimeoutSec 8
  $info = $asr.Content | ConvertFrom-Json
  Write-Host "Whisper ASR ready: $($info.model) / $($info.compute_type)" -ForegroundColor Green
} catch { Write-Host "Whisper ASR unavailable (native recognition fallback)" -ForegroundColor Yellow }

$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$preview = Join-Path $root "tools\camera\silent_preview.dex"
if ((Test-Path -LiteralPath $preview) -and (Get-Item -LiteralPath $preview).Length -gt 1024) {
  Write-Host "Silent Camera helper packaged (real frame requires robot)" -ForegroundColor Green
} else {
  Write-Host "Silent Camera helper MISSING: $preview" -ForegroundColor Red
}
Write-Host "System Health Center: http://127.0.0.1:8765/system.html (PIN required)"
