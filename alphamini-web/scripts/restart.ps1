$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'stop.ps1')
Start-Sleep -Milliseconds 500
& (Join-Path $PSScriptRoot 'start.ps1')
