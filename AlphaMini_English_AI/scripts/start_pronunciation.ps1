# Separate experimental pronunciation runtime; never restarts Web or KB/RAG.
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$workspace=Split-Path -Parent (Split-Path -Parent $root)
$python=Join-Path $workspace 'environments\pronunciation\Scripts\python.exe'
if($env:ALPHAMINI_PRONUNCIATION_PYTHON){$python=$env:ALPHAMINI_PRONUNCIATION_PYTHON}
if(!(Test-Path $python)){throw 'Pronunciation Python environment missing'}
if(Get-NetTCPConnection -LocalPort 8801 -State Listen -ErrorAction SilentlyContinue){throw 'Port 8801 occupied; no process stopped'}
Set-Location $root
$env:HF_HUB_OFFLINE='1'
$env:TRANSFORMERS_OFFLINE='1'
$env:PYTHONUTF8='1'
& $python -m uvicorn src.pronunciation.api:app --host 127.0.0.1 --port 8801
exit $LASTEXITCODE

