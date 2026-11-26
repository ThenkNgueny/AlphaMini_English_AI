# AlphaMini official one-command acceptance bundle (NO writes to production Fuseki).
# All three checks run sequentially, E2E uses its own disposable Java/Fuseki.
# Usage (PowerShell from project): .\scripts\run_acceptance.ps1
$ErrorActionPreference = 'Stop'
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw "Missing project-local Python .venv" }
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONIOENCODING = 'utf-8'
Push-Location $root
try {
    Write-Host '1/3 Runtime contract: config/app.yaml + E5 + Web 8000 + Fuseki 3030'
    & $python -m scripts.check_runtime_contract
    if ($LASTEXITCODE -ne 0) { throw "Runtime contract failed; no E2E started" }

    Write-Host '2/3 Disposable Fuseki: Upload -> Canonical -> Dataset -> RDF/SHACL -> KB/RAG Chat'
    & $python -m scripts.acceptance_e2e_isolated
    if ($LASTEXITCODE -ne 0) { throw "Isolated E2E acceptance failed" }

    Write-Host '3/3 Real KB-only QA benchmark: 110 source-anchored VI/EN questions for grades 1-12'
    & $python -m scripts.qa_grade1_12_benchmark --evaluate
    if ($LASTEXITCODE -ne 0) { throw "Grade 1-12 QA benchmark failed to execute" }

    & $python -m scripts.qa_remediation_backlog
    if ($LASTEXITCODE -ne 0) { throw "Could not create source evidence / teacher-review backlog" }

    & $python -m scripts.acceptance_release_summary
    if ($LASTEXITCODE -ne 0) { throw "Could not compile acceptance summary" }

    Write-Host 'Saved: data/reports/acceptance/acceptance_release_summary.json'
    Write-Host 'QA gaps and teacher-review requirements are retained; no release approval is implied.'
} finally {
    Pop-Location
}
