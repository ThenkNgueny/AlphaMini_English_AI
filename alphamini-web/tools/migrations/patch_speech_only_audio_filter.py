from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\multilingual_asr_service.py')
bak=p.with_name('multilingual_asr_service.pre-speech-only-filter.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')

# Import direct Silero VAD helpers from faster-whisper.
s=s.replace('from faster_whisper import WhisperModel\n','from faster_whisper import WhisperModel\nfrom faster_whisper.vad import VadOptions, get_speech_timestamps\n',1)

# Configurable speech-only filter thresholds.
anchor='SAMPLE_RATE = int(os.getenv("ALPHA_ASR_SAMPLE_RATE", "32000"))\n'
if 'VOICE_FILTER_ENABLED' not in s:
    add='''VOICE_FILTER_ENABLED = os.getenv("ALPHA_ASR_VOICE_FILTER", "true").lower() == "true"\nVOICE_VAD_THRESHOLD = float(os.getenv("ALPHA_ASR_VAD_THRESHOLD", "0.62"))\nVOICE_VAD_NEG_THRESHOLD = float(os.getenv("ALPHA_ASR_VAD_NEG_THRESHOLD", "0.40"))\nVOICE_MIN_SPEECH_MS = int(os.getenv("ALPHA_ASR_MIN_SPEECH_MS", "220"))\nVOICE_MIN_SPEECH_RATIO = float(os.getenv("ALPHA_ASR_MIN_SPEECH_RATIO", "0.045"))\nVOICE_NOISE_GATE_MULT = float(os.getenv("ALPHA_ASR_NOISE_GATE_MULT", "1.8"))\nVOICE_NOISE_GATE_FLOOR = float(os.getenv("ALPHA_ASR_NOISE_GATE_FLOOR", "0.0035"))\n'''
    if anchor not in s: raise SystemExit('sample rate anchor missing')
    s=s.replace(anchor,anchor+add,1)

marker='''def _pathological_repetition_reason(text: str) -> str:\n'''
if 'def _speech_only_preprocess(' not in s:
    helper=r'''def _speech_only_preprocess(audio: np.ndarray) -> tuple[np.ndarray, dict, str]:
    """Light speech-preserving cleanup plus an explicit Silero voice gate.

    This intentionally avoids aggressive spectral denoise: Vietnamese proper
    nouns and short English commands contain quiet consonants that are easy to
    destroy. The gate attenuates steady background noise, while Silero decides
    whether enough human speech exists to justify running Whisper.
    """
    audio = np.asarray(audio, dtype=np.float32).copy()
    stats: dict[str, float | int | bool] = {"voice_filter": bool(VOICE_FILTER_ENABLED)}
    if audio.size == 0:
        return audio, stats, "empty audio"

    # Remove DC offset, then a gentle first-order high-pass around 75 Hz to
    # suppress desk vibration, fan rumble and robot motor low-frequency noise.
    audio -= float(np.mean(audio))
    if audio.size > 1:
        cutoff_hz = 75.0
        dt = 1.0 / 16000.0
        rc = 1.0 / (2.0 * np.pi * cutoff_hz)
        alpha = rc / (rc + dt)
        hp = np.empty_like(audio)
        hp[0] = audio[0]
        prev_x = float(audio[0])
        prev_y = float(hp[0])
        for i in range(1, audio.size):
            x = float(audio[i])
            y = alpha * (prev_y + x - prev_x)
            hp[i] = y
            prev_x, prev_y = x, y
        audio = hp

    # 20 ms frame RMS. The lower-energy quartile is a robust estimate of the
    # current room/robot noise floor for this one command window.
    frame = 320
    usable = (audio.size // frame) * frame
    if usable >= frame * 4:
        framed = audio[:usable].reshape(-1, frame)
        rms = np.sqrt(np.mean(framed * framed, axis=1) + 1e-12)
        noise_floor = float(np.percentile(rms, 25))
        gate = max(VOICE_NOISE_GATE_FLOOR, noise_floor * VOICE_NOISE_GATE_MULT)
        stats["noise_floor"] = round(noise_floor, 6)
        stats["noise_gate"] = round(gate, 6)

        # Soft gate instead of zeroing frames. Quiet frames are attenuated to
        # 18%; speech around/above the threshold fades smoothly to full gain.
        gains = np.clip((rms - gate * 0.65) / max(gate * 0.85, 1e-6), 0.0, 1.0)
        gains = 0.18 + 0.82 * gains
        gated = framed * gains[:, None]
        audio[:usable] = gated.reshape(-1)

    # Conservative normalization: raise genuinely quiet speech, never hard-clip.
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    rms_all = float(np.sqrt(np.mean(audio * audio) + 1e-12)) if audio.size else 0.0
    stats["peak"] = round(peak, 6)
    stats["rms"] = round(rms_all, 6)
    if peak < 0.0015 or rms_all < 0.0008:
        return audio, stats, "audio below voice energy floor"
    if 0.01 < peak < 0.55:
        gain = min(3.0, 0.72 / peak)
        audio = np.clip(audio * gain, -0.98, 0.98).astype(np.float32)
        stats["normalization_gain"] = round(float(gain), 3)

    if not VOICE_FILTER_ENABLED:
        return audio, stats, ""

    vad_options = VadOptions(
        threshold=VOICE_VAD_THRESHOLD,
        neg_threshold=VOICE_VAD_NEG_THRESHOLD,
        min_speech_duration_ms=VOICE_MIN_SPEECH_MS,
        max_speech_duration_s=8.0,
        min_silence_duration_ms=320,
        speech_pad_ms=100,
    )
    timestamps = get_speech_timestamps(audio, vad_options=vad_options, sampling_rate=16000)
    speech_samples = sum(max(0, int(item.get("end", 0)) - int(item.get("start", 0))) for item in timestamps)
    speech_ms = speech_samples * 1000.0 / 16000.0
    speech_ratio = speech_samples / max(1, audio.size)
    stats["speech_segments"] = len(timestamps)
    stats["speech_ms"] = round(speech_ms, 1)
    stats["speech_ratio"] = round(float(speech_ratio), 4)
    stats["vad_threshold"] = VOICE_VAD_THRESHOLD

    if not timestamps:
        return audio, stats, "Silero VAD found no human speech"
    if speech_ms < VOICE_MIN_SPEECH_MS:
        return audio, stats, f"speech too short ({speech_ms:.0f} ms)"
    if speech_ratio < VOICE_MIN_SPEECH_RATIO:
        return audio, stats, f"speech ratio too low ({speech_ratio:.3f})"
    return audio, stats, ""


'''
    if marker not in s: raise SystemExit('pathology marker missing')
    s=s.replace(marker,helper+marker,1)

# Change transcribe return to carry quality metadata/rejection reason.
old='''def _transcribe_pcm(data: bytes, prompt: str) -> tuple[str, str, float, float]:\n    if len(data) < 3200:\n        return "", "", 0.0, 0.0\n'''
new='''def _transcribe_pcm(data: bytes, prompt: str) -> tuple[str, str, float, float, dict, str]:\n    if len(data) < 3200:\n        return "", "", 0.0, 0.0, {}, "audio too short"\n'''
if old not in s: raise SystemExit('transcribe signature missing')
s=s.replace(old,new,1)
s=s.replace('''    if audio.size == 0 or float(np.max(np.abs(audio))) < 0.0015:\n        return "", "", 0.0, 0.0\n''','''    if audio.size == 0 or float(np.max(np.abs(audio))) < 0.0015:\n        return "", "", 0.0, 0.0, {}, "audio below raw energy floor"\n''',1)

# Run the explicit speech filter after 32k->16k conversion and before Whisper.
needle='''    elif SAMPLE_RATE != 16000:\n        ratio = SAMPLE_RATE / 16000.0\n        target_len = max(1, int(audio.size / ratio))\n        positions = np.linspace(0, audio.size - 1, target_len)\n        audio = np.interp(positions, np.arange(audio.size), audio).astype(np.float32)\n    started = time.time()\n'''
repl='''    elif SAMPLE_RATE != 16000:\n        ratio = SAMPLE_RATE / 16000.0\n        target_len = max(1, int(audio.size / ratio))\n        positions = np.linspace(0, audio.size - 1, target_len)\n        audio = np.interp(positions, np.arange(audio.size), audio).astype(np.float32)\n\n    audio, voice_stats, reject_reason = _speech_only_preprocess(audio)\n    if reject_reason:\n        log.info("Speech-only gate rejected audio reason=%s stats=%s", reject_reason, voice_stats)\n        return "", "", 0.0, 0.0, voice_stats, reject_reason\n    started = time.time()\n'''
if needle not in s: raise SystemExit('preprocess insertion marker missing')
s=s.replace(needle,repl,1)

# Tighten Whisper's internal VAD too.
old='''            vad_parameters={\n                "min_silence_duration_ms": 250,\n                "speech_pad_ms": 120,\n            },\n'''
new='''            vad_parameters={\n                "threshold": VOICE_VAD_THRESHOLD,\n                "neg_threshold": VOICE_VAD_NEG_THRESHOLD,\n                "min_speech_duration_ms": VOICE_MIN_SPEECH_MS,\n                "min_silence_duration_ms": 320,\n                "speech_pad_ms": 100,\n            },\n'''
if old not in s: raise SystemExit('whisper vad block missing')
s=s.replace(old,new,1)

# Return stats/reason; pathology is also a rejection reason.
old='''        repetition_reason = _pathological_repetition_reason(text)\n        if repetition_reason:\n            log.warning("Rejected pathological ASR transcript reason=%s text=%r", repetition_reason, text[:300])\n            text = ""\n    return (\n        text,\n        str(getattr(info, "language", "") or ""),\n        float(getattr(info, "language_probability", 0.0) or 0.0),\n        time.time() - started,\n    )\n'''
new='''        repetition_reason = _pathological_repetition_reason(text)\n        if repetition_reason:\n            log.warning("Rejected pathological ASR transcript reason=%s text=%r", repetition_reason, text[:300])\n            text = ""\n            reject_reason = repetition_reason\n    return (\n        text,\n        str(getattr(info, "language", "") or ""),\n        float(getattr(info, "language_probability", 0.0) or 0.0),\n        time.time() - started,\n        voice_stats,\n        reject_reason,\n    )\n'''
if old not in s: raise SystemExit('return metadata block missing')
s=s.replace(old,new,1)

# Store voice quality/rejection metadata in job result.
old='''                text, language, probability, elapsed = _transcribe_pcm(data, prompt)\n'''
new='''                text, language, probability, elapsed, voice_stats, rejected_reason = _transcribe_pcm(data, prompt)\n'''
if old not in s: raise SystemExit('handler tuple assignment missing')
s=s.replace(old,new,1)
old='''                                "audio_bytes": len(data),\n                                "error": None,\n'''
new='''                                "audio_bytes": len(data),\n                                "voice_stats": voice_stats,\n                                "rejected_reason": rejected_reason or None,\n                                "error": None,\n'''
if old not in s: raise SystemExit('job metadata marker missing')
s=s.replace(old,new,1)

# Expose quality metadata to localhost result polling for diagnostics.
old='''                "audio_bytes": job.get("audio_bytes", 0),\n                "error": job.get("error"),\n'''
new='''                "audio_bytes": job.get("audio_bytes", 0),\n                "voice_stats": job.get("voice_stats") or {},\n                "rejected_reason": job.get("rejected_reason"),\n                "error": job.get("error"),\n'''
if old not in s: raise SystemExit('safe result marker missing')
s=s.replace(old,new,1)

# Health reports active speech-only filter.
old='''                    "sample_rate": SAMPLE_RATE,\n'''
new='''                    "sample_rate": SAMPLE_RATE,\n                    "voice_filter": VOICE_FILTER_ENABLED,\n                    "vad_threshold": VOICE_VAD_THRESHOLD,\n                    "min_speech_ms": VOICE_MIN_SPEECH_MS,\n'''
if old not in s: raise SystemExit('health marker missing')
s=s.replace(old,new,1)

p.write_text(s,encoding='utf-8',newline='\n')
print('PATCHED',p)
print('BACKUP',bak)
