$ErrorActionPreference = 'Continue'

$Root = Split-Path -Parent $PSScriptRoot
$Logs = Join-Path $Root 'logs'
New-Item -ItemType Directory -Force -Path $Logs | Out-Null

$ports = @(8765, 8766) + @(8770..8785)
foreach ($port in $ports) {
    Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue | ForEach-Object {
        Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
    }
}

Add-Content -LiteralPath (Join-Path $Logs 'lifecycle.log') -Value "STOP $(Get-Date -Format s)" -Encoding UTF8
Write-Host 'AlphaMini Web stopped.' -ForegroundColor Yellow
