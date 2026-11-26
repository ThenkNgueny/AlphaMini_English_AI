# Project-local runtime for AlphaMini English AI multilingual E5-small.
# Dot-source this file: . .\scripts\activate_e5_local.ps1
param(
    [ValidateSet('e5','hash')]
    [string]$Backend = 'e5'
)

$projectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$runtimeRoot = Join-Path $projectRoot '.runtime\embedding'
$dirs = @(
    (Join-Path $runtimeRoot 'huggingface'),
    (Join-Path $runtimeRoot 'torch'),
    (Join-Path $runtimeRoot 'tmp'),
    (Join-Path $runtimeRoot 'pip-cache'),
    (Join-Path $projectRoot 'data\models\semantic-e5')
)
foreach ($dir in $dirs) {
    New-Item -Path $dir -ItemType Directory -Force | Out-Null
}

$env:ALPHAMINI_RAG_EMBEDDER = $Backend
$env:ALPHAMINI_E5_MODEL_PATH = Join-Path $projectRoot 'data\models\semantic-e5'
$env:HF_HOME = Join-Path $runtimeRoot 'huggingface'
$env:HF_HUB_CACHE = Join-Path $runtimeRoot 'huggingface\hub'
$env:HUGGINGFACE_HUB_CACHE = $env:HF_HUB_CACHE
$env:TORCH_HOME = Join-Path $runtimeRoot 'torch'
$env:XDG_CACHE_HOME = $runtimeRoot
$env:PIP_CACHE_DIR = Join-Path $runtimeRoot 'pip-cache'
$env:TEMP = Join-Path $runtimeRoot 'tmp'
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:HF_HUB_DISABLE_TELEMETRY = '1'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'

Write-Host "AlphaMini embedding backend: $Backend"
Write-Host "Project-only E5 model: $env:ALPHAMINI_E5_MODEL_PATH"
Write-Host "Project-only caches: $runtimeRoot"
