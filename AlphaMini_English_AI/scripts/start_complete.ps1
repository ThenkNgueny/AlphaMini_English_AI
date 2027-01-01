# Local services, no hardware connection. Reuse existing healthy services.
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$workspace=Split-Path -Parent (Split-Path -Parent $root)
$logs=Join-Path $root '.runtime'
New-Item -ItemType Directory -Force $logs | Out-Null
& (Join-Path $PSScriptRoot 'start_dependencies.ps1')
. (Join-Path $PSScriptRoot 'activate_e5_local.ps1')
$env:PYTHONUTF8='1'
function StartLocal($name,$port,$exe,$arguments){
    if(!(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)){
        if(!(Test-Path $exe)){throw "Missing executable: $exe"}
        $proc=Start-Process -FilePath $exe -ArgumentList $arguments -WorkingDirectory $root -RedirectStandardOutput (Join-Path $logs "$name.out.log") -RedirectStandardError (Join-Path $logs "$name.err.log") -WindowStyle Hidden -PassThru
        $deadline=(Get-Date).AddSeconds(90)
        while(!(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)){
            $proc.Refresh(); if($proc.HasExited -or (Get-Date) -ge $deadline){throw "$name startup failed; inspect logs"}; Start-Sleep -Seconds 1
        }
    }
}
StartLocal 'pronunciation' 8801 (Join-Path $workspace 'environments/pronunciation/Scripts/python.exe') @('-m','uvicorn','src.pronunciation.api:app','--host','127.0.0.1','--port','8801')
StartLocal 'web_start' 8000 (Join-Path $root '.venv/Scripts/python.exe') @('-m','scripts.start_web')
$missing=@('data/datasets','data/rag/kb','data/working/unit_profiles_v1') | Where-Object {!(Test-Path (Join-Path $root $_))}
if($missing){Write-Warning ('Production RAG requires original data: '+($missing -join ', '))}
foreach($port in 8000,3030,11434,8801,8770,8766,8798,8799){Write-Output "Port $port listening=$([bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue))"}
Write-Output 'Physical robot LAN requires manual connection. Listener status is not a functional health check.'
