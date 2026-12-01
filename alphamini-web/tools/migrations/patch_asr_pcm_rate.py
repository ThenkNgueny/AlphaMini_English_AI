from pathlib import Path
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\multilingual_asr_service.py')
s=p.read_text(encoding='utf-8-sig')
s=s.replace('SAMPLE_RATE = int(os.getenv("ALPHA_ASR_SAMPLE_RATE", "16000"))','SAMPLE_RATE = int(os.getenv("ALPHA_ASR_SAMPLE_RATE", "32000"))')
old='''    audio = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0\n    if audio.size == 0 or float(np.max(np.abs(audio))) < 0.0015:\n        return "", "", 0.0, 0.0\n'''
new='''    audio = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0\n    if audio.size == 0 or float(np.max(np.abs(audio))) < 0.0015:\n        return "", "", 0.0, 0.0\n    # Alpha Mini RobotAudioStartRecord produces 32 kHz mono s16le PCM.\n    # faster-whisper expects a 16 kHz waveform. Pair-average before decimation\n    # to reduce high-frequency aliasing without adding scipy/ffmpeg.\n    if SAMPLE_RATE == 32000 and audio.size >= 2:\n        if audio.size % 2:\n            audio = audio[:-1]\n        audio = (audio[0::2] + audio[1::2]) * 0.5\n    elif SAMPLE_RATE != 16000:\n        ratio = SAMPLE_RATE / 16000.0\n        target_len = max(1, int(audio.size / ratio))\n        positions = np.linspace(0, audio.size - 1, target_len)\n        audio = np.interp(positions, np.arange(audio.size), audio).astype(np.float32)\n'''
if old not in s: raise SystemExit('audio conversion marker not found')
s=s.replace(old,new,1)
p.write_text(s,encoding='utf-8')
print('PCM_32K_RESAMPLE_PATCHED')
