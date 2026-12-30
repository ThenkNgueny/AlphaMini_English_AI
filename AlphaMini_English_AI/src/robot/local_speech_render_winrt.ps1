$ErrorActionPreference='Stop'
[Console]::InputEncoding=[Text.UTF8Encoding]::new($false)
$plan = [Console]::In.ReadToEnd() | ConvertFrom-Json
if (@($plan).Count -lt 1 -or @($plan).Count -gt 24) { throw 'invalid speech plan' }
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$Synth=[Windows.Media.SpeechSynthesis.SpeechSynthesizer,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime]
$Stream=[Windows.Media.SpeechSynthesis.SpeechSynthesisStream,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime]
$bridge=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetParameters().Count -eq 1 -and
    $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -like 'IAsyncOperation*'
} | Select-Object -First 1
if (-not $bridge) { throw 'WinRT speech task bridge unavailable' }
$convert=$bridge.MakeGenericMethod($Stream)
$vi=$Synth::AllVoices | Where-Object Language -eq 'vi-VN' | Select-Object -First 1
$en=$Synth::AllVoices | Where-Object Language -eq 'en-GB' | Select-Object -First 1
if (-not $en) { $en=$Synth::AllVoices | Where-Object { $_.Language -eq 'en-US' -and $_.DisplayName -eq 'Microsoft Zira' } | Select-Object -First 1 }
if (-not $en) { $en=$Synth::AllVoices | Where-Object Language -eq 'en-US' | Select-Object -First 1 }
if (-not $vi -or -not $en) { throw 'required offline language voice missing' }
function Escape([string]$v) { return [Security.SecurityElement]::Escape($v) }
$tts=$Synth::new()
try {
  $tts.Voice=if ($plan[0].language -eq 'vi') {$vi} else {$en}
  $ssml='<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="'+(Escape $tts.Voice.Language)+'">'
  $last=''
  $total=0
  foreach($s in $plan) {
    if ($s.language -notin @('vi','en') -or -not $s.text -or ([string]$s.text).Length -gt 320) { throw 'invalid segment' }
    $total+=([string]$s.text).Length
    if($total -gt 900) { throw 'speech exceeds budget' }
    $voice=if($s.language -eq 'vi'){$vi}else{$en}
    if($last -and $last -ne $s.language){$ssml+='<break time="120ms"/>'}
    $ssml+='<voice name="'+(Escape $voice.DisplayName)+'" xml:lang="'+(Escape $voice.Language)+'">'+(Escape ([string]$s.text))+'</voice>'
    $last=$s.language
  }
  $ssml+='</speak>'
  $op=$tts.SynthesizeSsmlToStreamAsync($ssml)
  $task=$convert.Invoke($null,@($op))
  $task.GetAwaiter().GetResult() | Out-Null
  $src=[System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($task.Result)
  $stdout=[Console]::OpenStandardOutput()
  try {$src.CopyTo($stdout);$stdout.Flush()} finally {$src.Dispose();$stdout.Dispose()}
} finally {$tts.Dispose()}
