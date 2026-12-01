$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) { throw 'Missing .venv Python' }

Write-Host '[1/4] Python syntax'
& $Python -m py_compile `
    (Join-Path $Root 'backend\bridge.py') `
    (Join-Path $Root 'backend\multilingual_asr_service.py') `
    (Join-Path $Root 'backend\workers\windows_alpha_worker.py') `
    (Join-Path $Root 'backend\workers\ble_bridge_windows.py')

Write-Host '[2/4] Structure smoke tests'
& $Python -m unittest discover -s (Join-Path $Root 'tests\smoke') -p 'test_*.py' -v

Write-Host '[3/4] Frontend JavaScript syntax'
$Node = Get-Command node.exe -ErrorAction SilentlyContinue
if ($Node) {
    $Tmp = Join-Path $env:TEMP 'alphamini-jscheck'
    New-Item -ItemType Directory -Force -Path $Tmp | Out-Null
    & $Python -c "from pathlib import Path; import re,sys; root=Path(sys.argv[1]); out=Path(sys.argv[2]); [(out/(p.stem+'.js')).write_text('\n'.join(re.findall(r'<script(?:[^>]*)>(.*?)</script>',p.read_text(encoding='utf-8'),re.S|re.I)),encoding='utf-8') for p in root.glob('*.html')]" (Join-Path $Root 'frontend') $Tmp
    Get-ChildItem $Tmp -Filter '*.js' | ForEach-Object { & $Node.Source --check $_.FullName }
} else {
    Write-Host 'node.exe not found; JS syntax check skipped.' -ForegroundColor Yellow
}

Write-Host '[4/4] Project structure manifest'
if (-not (Test-Path (Join-Path $Root 'project-structure.json'))) { throw 'Missing project-structure.json' }
Write-Host 'VERIFY OK' -ForegroundColor Green
