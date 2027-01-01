"""Bounded, offline en-US pronunciation samples for the local Web exercise.

Do not reuse robot playback or a cloud synthesis provider: this endpoint only
accepts an English practice segment and returns a Windows voice WAV.
"""
from __future__ import annotations

import functools
import io
import os
import re
import shutil
import subprocess
import threading
import wave

MAX_TEXT = 160
MAX_WORDS = 12
MAX_AUDIO = 4_000_000
_lock = threading.Lock()

_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$text = [Console]::In.ReadToEnd()
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$memory = New-Object System.IO.MemoryStream
try {
    $voice = $synth.GetInstalledVoices() | Where-Object {
        $_.Enabled -and $_.VoiceInfo.Culture.Name -eq 'en-US'
    } | Select-Object -First 1
    if (-not $voice) { throw 'No offline US English voice installed' }
    $synth.SelectVoice($voice.VoiceInfo.Name)
    $synth.Rate = -2
    $synth.SetOutputToWaveStream($memory)
    $synth.Speak($text)
    $synth.SetOutputToNull()
    $bytes = $memory.ToArray()
    $stdout = [Console]::OpenStandardOutput()
    try { $stdout.Write($bytes, 0, $bytes.Length); $stdout.Flush() }
    finally { $stdout.Dispose() }
} finally {
    $synth.Dispose()
    $memory.Dispose()
}
"""

def normalize_sample_text(text: str) -> str:
    if len(text) > MAX_TEXT:
        raise ValueError("Mẫu đọc tối đa 160 ký tự.")
    normalized = text.replace("’", "'")
    if not re.fullmatch(r"[A-Za-z' .,!?:;()\-]+", normalized):
        raise ValueError("Mẫu đọc chỉ hỗ trợ nội dung tiếng Anh.")
    words = re.sub(r"[.,!?;:()\-]+", " ", normalized).split()
    if not 1 <= len(words) <= MAX_WORDS or any(
        len(word) > 35 or not re.fullmatch(r"[A-Za-z]+(?:'[A-Za-z]+)?", word)
        for word in words
    ):
        raise ValueError("Mẫu đọc tối đa 12 từ tiếng Anh hợp lệ.")
    return " ".join(words).lower()

@functools.lru_cache(maxsize=12)
def _render(text: str) -> bytes:
    if os.name != "nt":
        raise RuntimeError("Chưa có giọng Anh-Mỹ ngoại tuyến trên máy.")
    shell = shutil.which("powershell.exe")
    if not shell:
        raise RuntimeError("Chưa có giọng Anh-Mỹ ngoại tuyến trên máy.")
    try:
        proc = subprocess.run(
            [shell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _SCRIPT],
            input=text.encode("ascii"), capture_output=True, check=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        data = proc.stdout
        if not data or len(data) > MAX_AUDIO:
            raise ValueError("Invalid audio length")
        with wave.open(io.BytesIO(data), "rb") as audio:
            seconds = audio.getnframes()/audio.getframerate()
            if (audio.getnchannels() != 1 or audio.getsampwidth() != 2
                    or not 0 < seconds <= 20):
                raise ValueError("Invalid sample format")
        return data
    except (OSError, ValueError, EOFError, wave.Error, subprocess.SubprocessError) as exc:
        raise RuntimeError("Chưa sẵn sàng giọng Anh-Mỹ ngoại tuyến.") from exc

def sample_wav(text: str) -> bytes:
    normalized = normalize_sample_text(text)
    if not _lock.acquire(timeout=20):
        raise RuntimeError("Đang tạo giọng mẫu. Hãy thử lại trong giây lát.")
    try:
        return _render(normalized)
    finally:
        _lock.release()
