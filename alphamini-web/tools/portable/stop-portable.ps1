$ErrorActionPreference = "Continue"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = (Join-Path $Root "python\python.exe").ToLowerInvariant()
$Backend = (Join-Path $Root "backend").ToLowerInvariant()
$PidFile = Join-Path $Root "runtime\pids.json"
$ids = New-Object 'System.Collections.Generic.HashSet[int]'
if (Test-Path -LiteralPath $PidFile) {
  try { foreach ($n in @((Get-Content -LiteralPath $PidFile -Raw | ConvertFrom-Json))) { [void]$ids.Add([int]$n) } } catch {}
}
# Catch both pre-warmed workers and any additional workers started dynamically.
foreach ($proc in @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue)) {
  $exepath = [string]$proc.ExecutablePath
  $cmd = [string]$proc.CommandLine
  if ($exepath.ToLowerInvariant() -ne $Python) { continue }
  if ($cmd.ToLowerInvariant().Contains($Backend)) { [void]$ids.Add([int]$proc.ProcessId) }
}
$stopped = 0
foreach ($id in $ids) {
  $p = Get-CimInstance Win32_Process -Filter "ProcessId=$id" -ErrorAction SilentlyContinue
  if (-not $p) { continue }
  if (([string]$p.ExecutablePath).ToLowerInvariant() -ne $Python) { continue }
  if (-not ([string]$p.CommandLine).ToLowerInvariant().Contains($Backend)) { continue }
  Stop-Process -Id $id -Force -ErrorAction SilentlyContinue
  $stopped++
}
Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
Write-Host "AlphaMini Studio stopped ($stopped application processes)." -ForegroundColor Yellow
