# AlphaMini English AI: one-click local Qwen3-0.6B Knowledge Base launcher.
# Usage: powershell -ExecutionPolicy Bypass -File .\scripts\start_alpha_qwen3.ps1
param([switch]$NoRestartWeb)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$configPath = Join-Path $root 'config\llm\qwen3_0_6b.json'
$config = Get-Content -Raw -Encoding UTF8 $configPath | ConvertFrom-Json
if ($config.scope -ne 'knowledge_base_only' -or $config.provider -ne 'ollama' -or $config.rag_enabled -ne $false) { throw 'Invalid local KB-only configuration' }
if ($config.model -ne 'qwen3:0.6b' -or $config.base_url -ne 'http://127.0.0.1:11434/v1') { throw 'Unexpected model or provider URL' }
$exe = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $exe)) { throw 'Ollama is missing: install Ollama.Ollama first' }
if (-not (Test-Path $python)) { throw 'Project Python virtual environment is missing' }
$env:OLLAMA_MODELS = $config.model_storage
$env:OLLAMA_HOST = '127.0.0.1:11434'
$env:OLLAMA_NUM_PARALLEL = '1'
$env:OLLAMA_MAX_LOADED_MODELS = '1'
New-Item -ItemType Directory -Force -Path $env:OLLAMA_MODELS | Out-Null
$logDir = Join-Path $root '.ai-bridge\ollama-runtime'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

# Start Ollama only when there is no listener on the loopback address.
$listener = Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue | Where-Object { $_.LocalAddress -eq '127.0.0.1' } | Select-Object -First 1
if (-not $listener) {
    $ollama = Start-Process -FilePath $exe -ArgumentList @('serve') -PassThru -WindowStyle Hidden -WorkingDirectory $root -RedirectStandardOutput (Join-Path $logDir 'ollama.stdout.log') -RedirectStandardError (Join-Path $logDir 'ollama.stderr.log')
    Write-Host ('Ollama started, PID=' + $ollama.Id)
    Start-Sleep -Seconds 3
}
$tags = Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 8
if (-not (@($tags.models | ForEach-Object { $_.name }) -contains $config.model)) {
    throw ('Model is not installed. Run ollama pull ' + $config.model)
}

# Scope all semantic config to the AlphaMini Python server, not global Windows.
$env:ALPHAMINI_NL2SPARQL_ENGINE = 'ollama'
$env:ALPHAMINI_NL2SPARQL_MODEL = $config.model
$env:ALPHAMINI_NL2SPARQL_BASE_URL = $config.base_url
$env:ALPHAMINI_LLM_CONTEXT = [string]$config.context_tokens
$env:ALPHAMINI_LLM_MAX_TOKENS = [string]$config.max_output_tokens
$env:ALPHAMINI_LLM_TIMEOUT = [string]$config.timeout_seconds
if ($NoRestartWeb) {
    Write-Host 'Local KB-only Qwen3 environment configured in this PowerShell process.'
    return
}

# Qwen3 shares the SAME foreground Web launcher and E5 configuration.
# Never stop processes by a vague command-line regex or create a second Web.
. (Join-Path $PSScriptRoot 'activate_e5_local.ps1') -Backend e5
Push-Location $root
try {
    Write-Host 'Starting single Web with Qwen3 + E5, logs in this terminal...'
    & $python -m scripts.start_web --restart
    if ($LASTEXITCODE -ne 0) { throw ('Web exit code: '+$LASTEXITCODE) }
} finally {
    Pop-Location
}
