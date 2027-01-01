param(
 [Parameter(Mandatory=$true)][ValidateSet('Status','Ensure','Start','Stop')][string]$Action,
 [Parameter(Mandatory=$true)][ValidatePattern('^AlphaMini-Web-[a-f0-9]{12}-[0-9]{4,5}$')][string]$TaskName,
 [Parameter(Mandatory=$true)][string]$ProjectRoot,
 [Parameter(Mandatory=$true)][int]$Port
)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$root=(Resolve-Path -LiteralPath $ProjectRoot).Path
if($root -ne (Resolve-Path (Split-Path $PSScriptRoot -Parent)).Path){throw 'Project root does not match helper location'}
if($Port -ne 8000){throw 'Managed Web uses only official port 8000'}
$runner=Join-Path $root 'scripts\web_service_runner.ps1'
if(!(Test-Path $runner -PathType Leaf)){throw 'Missing managed Web runner'}
$psExe=Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe'
$arguments='-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -WindowStyle Hidden -File "'+$runner+'" -ProjectRoot "'+$root+'" -Port '+$Port
$identity=[Security.Principal.WindowsIdentity]::GetCurrent().Name
function Existing {
 $t=Get-ScheduledTask -TaskName $TaskName -TaskPath '\' -ErrorAction SilentlyContinue
 if($t){
  $actions=@($t.Actions)
  if($actions.Count -ne 1 -or $actions[0].Execute -ne $psExe -or $actions[0].Arguments -ne $arguments -or $actions[0].WorkingDirectory -ne $root){throw 'Refusing to modify a task not owned by this AlphaMini Web runner'}
  if($t.Principal.UserId -notin @($identity,$env:USERNAME,([Security.Principal.WindowsIdentity]::GetCurrent().User.Value))){throw 'Unexpected task owner'}
 }
 return $t
}
$t=Existing
if($Action -in @('Ensure','Start')){
 if(!$t){
  $a=New-ScheduledTaskAction -Execute $psExe -Argument $arguments -WorkingDirectory $root
  $p=New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
  $s=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
  Register-ScheduledTask -TaskName $TaskName -TaskPath '\' -Action $a -Principal $p -Settings $s -Description 'AlphaMini local Web; on demand, independent of MCP process lifetime'|Out-Null
  $t=Existing
 }
 if($Action -eq 'Start' -and $t.State -ne 'Running'){Start-ScheduledTask -TaskName $TaskName -TaskPath '\'}
}elseif($Action -eq 'Stop'){
 if($t -and $t.State -eq 'Running'){Stop-ScheduledTask -TaskName $TaskName -TaskPath '\'}
}
$t=Existing
$last=$null
if($t){$last=(Get-ScheduledTaskInfo -TaskName $TaskName -TaskPath '\').LastTaskResult}
[pscustomobject]@{exists=[bool]$t;state=if($t){[string]$t.State}else{'Absent'};last_result=$last;task_name=$TaskName}|ConvertTo-Json -Compress
