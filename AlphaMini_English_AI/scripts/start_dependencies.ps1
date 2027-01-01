# Start local Fuseki and Ollama only when unhealthy; preserve existing data.
param([ValidateSet('all','fuseki','ollama')][string]$Service = 'all')
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$logs=Join-Path $root '.runtime'
New-Item -ItemType Directory -Force $logs | Out-Null
function Ready([string]$url) {
    try { $null=Invoke-RestMethod $url -TimeoutSec 4; return $true }
    catch { return $false }
}
function StartOnce([string]$name,[string]$url,[string]$exe,[string[]]$processArguments,[string]$cwd,[int]$seconds) {
    if (Ready $url) { Write-Host "$name already healthy"; return }
    $port=([uri]$url).Port
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
        throw "$name unhealthy but port $port occupied; refusing to replace unrelated process."
    }
    $p=Start-Process -FilePath $exe -ArgumentList $processArguments -WorkingDirectory $cwd -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logs "$name.out.log") -RedirectStandardError (Join-Path $logs "$name.err.log")
    $deadline=(Get-Date).AddSeconds($seconds)
    while (!(Ready $url)) {
        if ($p.HasExited -or (Get-Date) -ge $deadline) { throw "$name startup failed. Inspect .runtime/$name.err.log" }
        Start-Sleep -Seconds 1
    }
    Write-Host "$name started"
}
if ($Service -in @('all','fuseki')) {
    # Prefer explicit installation paths; preserve the legacy machine default.
    $workspace=Split-Path -Parent (Split-Path -Parent $root)
    $portableFuseki=Join-Path $workspace 'tools\apache-jena-fuseki-6.1.0'
    $fusekiBase='D:\DuAn\apache-jena-fuseki-6.1.0'
    if ($env:ALPHAMINI_FUSEKI_HOME) { $fusekiBase=$env:ALPHAMINI_FUSEKI_HOME }
    elseif (!(Test-Path (Join-Path $fusekiBase 'fuseki-server.jar')) -and (Test-Path (Join-Path $portableFuseki 'fuseki-server.jar'))) { $fusekiBase=$portableFuseki }
    $fusekiJar=Join-Path $fusekiBase 'fuseki-server.jar'
    $fusekiRun=Join-Path $fusekiBase 'run'
    if ($env:ALPHAMINI_FUSEKI_BASE) { $fusekiRun=$env:ALPHAMINI_FUSEKI_BASE }
    $fusekiUrl='http://127.0.0.1:3030/$/ping'
    if (!(Ready $fusekiUrl)) {
        if (!(Test-Path $fusekiJar) -or !(Test-Path (Join-Path $fusekiRun 'databases\AlphaminiEnglishAi'))) {
            throw 'Missing official Fuseki jar or existing AlphaminiEnglishAi dataset'
        }
        $java='C:\Program Files\Java\jdk-21\bin\java.exe'
        if ($env:ALPHAMINI_JAVA_EXE) { $java=$env:ALPHAMINI_JAVA_EXE }
        elseif (!(Test-Path $java)) { $javaCommand=Get-Command java.exe -ErrorAction SilentlyContinue; if ($javaCommand) { $java=$javaCommand.Source } }
        if (!(Test-Path $java)) { throw 'Java 21 missing; set ALPHAMINI_JAVA_EXE to an existing Java executable' }
        $env:FUSEKI_BASE=$fusekiRun
        StartOnce 'fuseki' $fusekiUrl $java @('-Xmx4G','-cp','fuseki-server.jar','org.apache.jena.fuseki.main.cmds.FusekiServerUICmd') $fusekiBase 120
    } else { Write-Host 'Fuseki already healthy' }
    $d=Invoke-RestMethod 'http://127.0.0.1:3030/$/datasets' -TimeoutSec 8
    if (@($d.datasets | Where-Object { $_.'ds.name' -eq '/AlphaminiEnglishAi' -and $_.'ds.state' -eq $true }).Count -ne 1) {
        throw 'Required persistent Fuseki dataset not active'
    }
}
if ($Service -in @('all','ollama')) {
    $tagsUrl='http://127.0.0.1:11434/api/tags'
    if (!(Ready $tagsUrl)) {
        $workspace=Split-Path -Parent (Split-Path -Parent $root)
        $portable=Join-Path $workspace 'tools\ollama\0.40.26\ollama.exe'
        $ollama=Get-Command ollama.exe -ErrorAction SilentlyContinue
        $exe=$null
        if ($env:ALPHAMINI_OLLAMA_EXE) { $exe=$env:ALPHAMINI_OLLAMA_EXE }
        elseif ($ollama) { $exe=$ollama.Source }
        elseif (Test-Path $portable) { $exe=$portable }
        if (!$exe -or !(Test-Path $exe)) { throw 'Ollama executable missing; set ALPHAMINI_OLLAMA_EXE' }
        $localModels=Join-Path $workspace 'models\ollama'
        if (!$env:OLLAMA_MODELS -and (Test-Path (Join-Path $localModels 'manifests\registry.ollama.ai\library\qwen3\1.7b'))) { $env:OLLAMA_MODELS=$localModels }
        $env:OLLAMA_HOST='127.0.0.1:11434'
        if (!$env:OLLAMA_NUM_PARALLEL) { $env:OLLAMA_NUM_PARALLEL='1' }
        if (!$env:OLLAMA_MAX_LOADED_MODELS) { $env:OLLAMA_MAX_LOADED_MODELS='1' }
        if (!$env:OLLAMA_KEEP_ALIVE) { $env:OLLAMA_KEEP_ALIVE='2m' }
        StartOnce 'ollama' $tagsUrl $exe @('serve') $root 90
    } else { Write-Host 'Ollama already healthy' }
    $tags=Invoke-RestMethod $tagsUrl -TimeoutSec 6
    if (@($tags.models | ForEach-Object {$_.name}) -notcontains 'qwen3:1.7b') {
        throw 'Required model missing: ollama pull qwen3:1.7b'
    }
}
