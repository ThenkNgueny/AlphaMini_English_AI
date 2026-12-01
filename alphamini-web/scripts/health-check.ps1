$ErrorActionPreference = 'Continue'

$ports = @(8765, 8766, 8770)
$rows = foreach ($port in $ports) {
    $connection = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue
    [pscustomobject]@{
        Service = switch ($port) { 8765 {'Web'} 8766 {'BLE'} 8770 {'LAN Worker'} }
        Port = $port
        Listening = [bool]$connection
        PID = if ($connection) { $connection[0].OwningProcess } else { $null }
    }
}
$rows | Format-Table -AutoSize

$urls = @(
    'http://127.0.0.1:8765/api/health',
    'http://127.0.0.1:8766/api/health',
    'http://127.0.0.1:8770/api/status'
)
foreach ($url in $urls) {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 5
        Write-Host "PASS $url HTTP $($response.StatusCode)" -ForegroundColor Green
    } catch {
        Write-Host "FAIL $url :: $($_.Exception.Message)" -ForegroundColor Red
    }
}

$wifiIp = Get-NetIPAddress -AddressFamily IPv4 -InterfaceAlias 'Wi-Fi' -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike '169.254.*' } |
    Select-Object -First 1 -ExpandProperty IPAddress
if ($wifiIp) { Write-Host "Wi-Fi URL: http://$wifiIp`:8765" }
