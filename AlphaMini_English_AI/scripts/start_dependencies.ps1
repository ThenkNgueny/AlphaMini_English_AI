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
    $fusekiBase='D:\DuAn\apache-jena-fuseki-6.1.0'
    $fusekiJar=Join-Path $fusekiBase 'fuseki-server.jar'
    $fusekiRun=Join-Path $fusekiBase 'run'
    $fusekiUrl='http://127.0.0.1:3030/$/ping'
    if (!(Ready $fusekiUrl)) {
        if (!(Test-Path $fusekiJar) -or !(Test-Path (Join-Path $fusekiRun 'databases\AlphaminiEnglishAi'))) {
            throw 'Missing official Fuseki jar or existing AlphaminiEnglishAi dataset'
        }
        $java='C:\Program Files\Java\jdk-21\bin\java.exe'
        if (!(Test-Path $java)) { throw 'Java 21 missing' }
        $env:FUSEKI_BASE=$fusekiRun
        StartOnce 'fuseki' $fusekiUrl $java @('-Xmx4G','-cp','fuseki-server.jar','org.apache.jena.fuseki.main.cmds.FusekiServerUICmd') $fusekiBase 120
    } else { Write-Host 'Fuseki already healthy' }
    $d=Invoke-RestMethod 'http://127.0.0.1:3030/$/datasets' -TimeoutSec 8
    if (@($d.datasets | Where-Object { $_.'ds.name' -eq '/AlphaminiEnglishAi' -and $_.'ds.state' -eq $true }).Count -ne 1) {
        throw 'Required persistent Fuseki dataset not active'
    }
}
if ($Service -in @('all','ollama')) {
    $ollama=Get-Command ollama.exe -ErrorAction SilentlyContinue
    if (!$ollama) { throw 'Ollama executable missing' }
    $tagsUrl='http://127.0.0.1:11434/api/tags'
    StartOnce 'ollama' $tagsUrl $ollama.Source @('serve') $root 90
    $tags=Invoke-RestMethod $tagsUrl -TimeoutSec 6
    if (@($tags.models | ForEach-Object {$_.name}) -notcontains 'qwen3:1.7b') {
        throw 'Required model missing: ollama pull qwen3:1.7b'
    }
}
