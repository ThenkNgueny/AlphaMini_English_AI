$ErrorActionPreference='Stop'
$dir='.runtime/mixed_retry_20261221'
New-Item -ItemType Directory -Force $dir | Out-Null
Add-Type -AssemblyName System.Speech
$tts=New-Object System.Speech.Synthesis.SpeechSynthesizer
$fmt=New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(32000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
try {
 foreach($speaker in @('David','Zira')) {
  $tts.SelectVoice("Microsoft $speaker Desktop")
  foreach($term in @('garden','pencil','weather','kitchen','book','bike','vegetable','playground')) {
   $tts.SetOutputToWaveFile((Join-Path (Resolve-Path $dir).Path "$speaker-$term.wav"),$fmt)
   $tts.Speak($term)
   $tts.SetOutputToNull()
  }
 }
} finally {$tts.Dispose()}
