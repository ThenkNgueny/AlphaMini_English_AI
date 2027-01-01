param([Parameter(Mandatory=$true)][string]$ProjectRoot,[int]$Port=8000)
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath $ProjectRoot).Path
if($root -ne (Resolve-Path (Split-Path $PSScriptRoot -Parent)).Path -or $Port -ne 8000){throw 'Invalid Web service scope'}
Set-Location $root
$python=Join-Path $root '.venv\Scripts\python.exe'
if(!(Test-Path $python -PathType Leaf)){throw 'Missing project virtualenv'}
$dir=Join-Path $root '.runtime\web-managed'
New-Item $dir -ItemType Directory -Force|Out-Null
$log=Join-Path $dir 'web.log'
$prev=Join-Path $dir 'web.previous.log'
$enc=[Text.UTF8Encoding]::new($false)
$nl=[Environment]::NewLine
function RotateLog {
 if((Test-Path $log) -and (Get-Item $log).Length -gt 8MB){Move-Item $log $prev -Force}
}
RotateLog
[IO.File]::AppendAllText($log,"$(Get-Date -Format o) ALPHAMINI_MANAGED_WEB_START"+$nl,$enc)
$env:PYTHONUTF8='1'
$env:PYTHONUNBUFFERED='1'
$ErrorActionPreference='Continue'
$lines=0
& $python -m scripts.start_web --foreground --port $Port 2>&1 | ForEach-Object {
 [IO.File]::AppendAllText($log,([string]$_+$nl),$enc)
 $lines++
 if($lines % 100 -eq 0){RotateLog}
}
$code=$LASTEXITCODE
[IO.File]::AppendAllText($log,"$(Get-Date -Format o) ALPHAMINI_MANAGED_WEB_EXIT code=$code"+$nl,$enc)
exit $code
