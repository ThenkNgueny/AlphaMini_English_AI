# AlphaMini: Web + E5 with automatic Python code reload and live VS Code logs.
# Usage from repo root: .\scripts\dev_web.ps1
# Ctrl+C stops ONLY the foreground Web. Fuseki/Ollama remain running.
$ErrorActionPreference = 'Stop'
$root = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    throw "Missing Python in project .venv: $python"
}

try { $Host.UI.RawUI.WindowTitle = 'AlphaMini Web' } catch {}
Push-Location $root
try {
    . (Join-Path $PSScriptRoot 'activate_e5_local.ps1') -Backend e5
    Write-Host ""
    Write-Host "AlphaMini Web - http://127.0.0.1:8000/"
    Write-Host "Auto Reload: ON (watch src/ and scripts/ Python files)."
    Write-Host "After saving Python changes, wait for 'Application startup complete' then refresh browser with F5."
    Write-Host "Request/error logs appear in this terminal."
    Write-Host "Press Ctrl+C to stop the foreground Web."
    Write-Host "Integrated SDK, BLE and both Whisper services start automatically; no robot is connected or activated."
    Write-Host "Fuseki and Ollama are managed separately; this command does not start or stop them."
    Write-Host "If a previous project Web occupies 8000, it will be safely restarted."
    Write-Host ""
    & $python -m scripts.start_web --restart --reload
    if ($LASTEXITCODE -ne 0) {
        throw "AlphaMini Web did not start (exit code $LASTEXITCODE). Check the diagnostics above."
    }
} finally {
    Pop-Location
}
