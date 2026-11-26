# Usage: powershell -ExecutionPolicy Bypass -File scripts\setup_e5_local.ps1 -Stage all
# Stages: install (CPU dependencies), model (download), verify (offline), all.
param(
    [ValidateSet('install','model','verify','all')]
    [string]$Stage = 'all'
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'activate_e5_local.ps1') -Backend e5
$root = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw "Project .venv missing: $python" }
Push-Location $root
try {
    & $python -c "import sys,pathlib; p=pathlib.Path(sys.prefix).resolve(); expected=(pathlib.Path.cwd()/'.venv').resolve(); assert p==expected, f'Python escaped project venv: {p} != {expected}'; print('Project Python:',p)"
    if ($LASTEXITCODE -ne 0) { throw 'Refusing to install outside the project .venv.' }

    if ($Stage -in @('install','all')) {
        Write-Host '[1/3] Installing CPU PyTorch into .venv only...'
        & $python -m pip install --disable-pip-version-check --no-cache-dir 'torch==2.15.0+cpu' --index-url https://download.pytorch.org/whl/cpu
        if ($LASTEXITCODE -ne 0) { throw 'CPU torch install failed.' }
        Write-Host '[1/3] Installing E5 inference dependencies into .venv only...'
        & $python -m pip install --disable-pip-version-check --no-cache-dir 'sentence-transformers==6.3.0' 'huggingface_hub==2.4.0' 'transformers==5.23.0'
        if ($LASTEXITCODE -ne 0) { throw 'sentence-transformers install failed.' }
    }
    if ($Stage -in @('model','all')) {
        Write-Host '[2/3] Downloading only model files into data/models/semantic-e5...'
        $env:HF_HUB_OFFLINE = '0'
        $env:TRANSFORMERS_OFFLINE = '0'
        @'
from pathlib import Path
from huggingface_hub import snapshot_download
target = Path("data/models/semantic-e5").resolve()
snapshot_download(
    repo_id="intfloat/multilingual-e5-small",
    revision="614241f622f53c4eeff9890bdc4f31cfecc418b3",
    local_dir=str(target),
    allow_patterns=["*.json", "*.txt", "*.model", "*.safetensors", "*.md"],
    ignore_patterns=["onnx/*", "openvino/*", "tf_model*", "flax_model*", "*.bin"],
    max_workers=2,
)
print("E5 model downloaded to:", target)
'@ | & $python -
        if ($LASTEXITCODE -ne 0) { throw 'E5 model download failed; do not activate E5 yet.' }
        $env:HF_HUB_OFFLINE = '1'
        $env:TRANSFORMERS_OFFLINE = '1'
    }
    if ($Stage -in @('verify','all')) {
        Write-Host '[3/3] Offline E5 validation...'
        @'
from pathlib import Path
from src.rag.e5_embedder import E5SmallEmbedder
import os, sys
root = Path.cwd().resolve()
model = Path(os.environ["ALPHAMINI_E5_MODEL_PATH"]).resolve()
assert model.is_relative_to(root), f"Model escaped project: {model}"
e = E5SmallEmbedder()
p = e.embed(["protect the environment"])[0]
q = e.embed_query(["bao ve moi truong"])[0]
assert len(p) == len(q) == 384
assert abs(sum(x*x for x in q) - 1.0) < 1e-3
print("E5 offline OK: 384 dimensions; model:", model)
print("Model signature:", e.model_signature[:20])
'@ | & $python -
        if ($LASTEXITCODE -ne 0) { throw 'E5 model runtime validation failed.' }
    }
} finally {
    Pop-Location
}
