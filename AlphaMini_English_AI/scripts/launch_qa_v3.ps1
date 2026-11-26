# AlphaMini English AI: ONLY the existing Fuseki :3030 /AlphaminiEnglishAi.
# & .\scripts\launch_qa_v3.ps1          # check configuration, no service starts
# & .\scripts\launch_qa_v3.ps1 -StartWeb # user-triggered web start only
param([switch]$StartWeb, [switch]$SkipSync)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $Root
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (!(Test-Path $Python)) { throw "Virtual environment .venv missing" }
if (!(Get-NetTCPConnection -LocalPort 3030 -State Listen -ErrorAction SilentlyContinue)) {
    throw "Fuseki 3030 must already be running. No separate Fuseki is started."
}
$env:ALPHAMINI_QA_BACKEND = "v3"
$env:ALPHAMINI_QA_V3_URL = "http://127.0.0.1:3030"
$env:ALPHAMINI_QA_V3_DATASET = "AlphaminiEnglishAi"
$env:FUSEKI_BASE_URL = "http://127.0.0.1:3030"
$env:FUSEKI_DATASET = "AlphaminiEnglishAi"
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONPATH = ""
$env:PYTHONNOUSERSITE = "1"
$check = @'
from src.web.qa_backend_v3 import create_web_qa
from src.question_answering.service import ConversationContext
selected = create_web_qa(ConversationContext())
assert selected.dataset == "AlphaminiEnglishAi"
print("Chat NLP: localhost:3030 /AlphaminiEnglishAi, source graphs:", len(selected.service._graph_index().dataset_graphs))
'@
$check | & $Python -
if ($LASTEXITCODE -ne 0) {
    throw "Primary KB does not contain required v3 source graphs. Upload/sync requires an approved, verified publish."
}
Write-Output "No new Dataset created. No Fuseki process started. No automatic stage sync."
if ($StartWeb) {
    & $Python -m scripts.start_web
    if ($LASTEXITCODE -ne 0) { throw "Web start/port check failed" }
} else {
    Write-Output "Start Web manually: .venv\Scripts\python.exe -m scripts.start_web"
}
