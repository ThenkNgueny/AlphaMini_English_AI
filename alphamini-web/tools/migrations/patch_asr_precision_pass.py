from pathlib import Path
import shutil

# -------- ASR service --------
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\multilingual_asr_service.py')
bak=p.with_name('multilingual_asr_service.pre-precision-pass.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')

anchor='VOICE_NOISE_GATE_FLOOR = float(os.getenv("ALPHA_ASR_NOISE_GATE_FLOOR", "0.0035"))\n'
if 'ASR_HOTWORDS_ENABLED' not in s:
    add='''ASR_HOTWORDS_ENABLED = os.getenv("ALPHA_ASR_HOTWORDS_ENABLED", "false").lower() == "true"\n'''
    if anchor not in s: raise SystemExit('ASR config anchor missing')
    s=s.replace(anchor,anchor+add,1)

# Canonicalize known proper nouns after recognition instead of biasing decoding.
marker='''def _pathological_repetition_reason(text: str) -> str:\n'''
if 'def _canonicalize_known_names(' not in s:
    helper=r'''def _canonicalize_known_names(text: str) -> str:
    value = str(text or "").strip()
    if not value:
        return value
    replacements = (
        (r"\bdong\s+nai\s+technology\s+university\b", "Đại học Công nghệ Đồng Nai"),
        (r"\bdai\s+hoc\s+cong\s+nghe\s+dong\s+nai\b", "Đại học Công nghệ Đồng Nai"),
        (r"\bdong\s+nai\s+city\b", "Đồng Nai City"),
        (r"\bdong\s+nai\b", "Đồng Nai"),
        (r"\bbien\s+hoa\b", "Biên Hòa"),
        (r"\bviet\s+nam\b", "Việt Nam"),
        (r"\btrang\s+bom\b", "Trảng Bom"),
        (r"\blong\s+khanh\b", "Long Khánh"),
    )
    for pattern, replacement in replacements:
        value = re.sub(pattern, replacement, value, flags=re.IGNORECASE)
    return value


def _transcript_quality_reason(text: str) -> str:
    value = str(text or "").strip()
    if not value:
        return ""
    alnum = re.findall(r"[^\W_]+", value, flags=re.UNICODE)
    if len(alnum) == 1 and len(alnum[0]) <= 1:
        return "single-character transcript"
    if len(value) <= 1:
        return "transcript too short"
    return ""


'''
    if marker not in s: raise SystemExit('pathology marker missing')
    s=s.replace(marker,helper+marker,1)

# Speech-only preprocessing: crop to VAD chunks before Whisper.
old='''    if not timestamps:\n        return audio, stats, "Silero VAD found no human speech"\n    if speech_ms < VOICE_MIN_SPEECH_MS:\n        return audio, stats, f"speech too short ({speech_ms:.0f} ms)"\n    if speech_ratio < VOICE_MIN_SPEECH_RATIO:\n        return audio, stats, f"speech ratio too low ({speech_ratio:.3f})"\n    return audio, stats, ""\n'''
new='''    if not timestamps:\n        return audio, stats, "Silero VAD found no human speech"\n    if speech_ms < VOICE_MIN_SPEECH_MS:\n        return audio, stats, f"speech too short ({speech_ms:.0f} ms)"\n    if speech_ratio < VOICE_MIN_SPEECH_RATIO:\n        return audio, stats, f"speech ratio too low ({speech_ratio:.3f})"\n\n    # Feed Whisper only the regions Silero classified as speech. This removes\n    # most room noise / robot motor tail from the 5 s recording window. Keep a\n    # short silence between separated speech chunks so words are not glued.\n    speech_chunks = []\n    separator = np.zeros(1280, dtype=np.float32)  # 80 ms at 16 kHz\n    for item in timestamps:\n        start = max(0, int(item.get("start", 0)))\n        end = min(audio.size, int(item.get("end", 0)))\n        if end > start:\n            if speech_chunks:\n                speech_chunks.append(separator)\n            speech_chunks.append(audio[start:end])\n    if not speech_chunks:\n        return audio, stats, "no usable VAD speech chunks"\n    speech_audio = np.concatenate(speech_chunks).astype(np.float32, copy=False)\n    stats["filtered_samples"] = int(speech_audio.size)\n    stats["filtered_seconds"] = round(float(speech_audio.size / 16000.0), 3)\n    return speech_audio, stats, ""\n'''
if old not in s: raise SystemExit('VAD return block missing')
s=s.replace(old,new,1)

# Disable hotwords unless explicitly enabled.
old='''            initial_prompt=None,\n            hotwords=prompt or None,\n'''
new='''            initial_prompt=None,\n            hotwords=(prompt or None) if ASR_HOTWORDS_ENABLED else None,\n'''
if old not in s: raise SystemExit('hotword block missing')
s=s.replace(old,new,1)

# Canonicalize + quality check before pathology check.
old='''        text = " ".join(\n            segment.text.strip()\n            for segment in segments\n            if str(segment.text or "").strip()\n        ).strip()\n        repetition_reason = _pathological_repetition_reason(text)\n'''
new='''        text = " ".join(\n            segment.text.strip()\n            for segment in segments\n            if str(segment.text or "").strip()\n        ).strip()\n        text = _canonicalize_known_names(text)\n        quality_reason = _transcript_quality_reason(text)\n        if quality_reason:\n            log.info("Rejected low-quality ASR transcript reason=%s text=%r", quality_reason, text)\n            text = ""\n            reject_reason = quality_reason\n        repetition_reason = _pathological_repetition_reason(text)\n'''
if old not in s: raise SystemExit('ASR text block missing')
s=s.replace(old,new,1)

# Health flag.
old='''                    "min_speech_ms": VOICE_MIN_SPEECH_MS,\n'''
new='''                    "min_speech_ms": VOICE_MIN_SPEECH_MS,\n                    "hotwords_enabled": ASR_HOTWORDS_ENABLED,\n'''
if old not in s: raise SystemExit('health flag marker missing')
s=s.replace(old,new,1)
p.write_text(s,encoding='utf-8',newline='\n')
print('ASR_PATCHED',p)
print('ASR_BACKUP',bak)

# -------- bridge --------
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-precision-asr-pass.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')

# Complete punctuation must win over the trailing-preposition heuristic.
start=s.index('def _assistant_command_needs_continuation(')
end=s.index('\n\ndef _assistant_collect_command',start)
old_block=s[start:end]
new_block=r'''def _assistant_command_needs_continuation(text: str) -> bool:
    raw = str(text or "").strip().lower()
    value = re.sub(r"[?.!,;:]+$", "", raw).strip()
    if not value:
        return False
    exact_incomplete = {
        "do you know", "do you know about", "do you know where", "do you know who", "do you know what",
        "what is", "what's", "who is", "where is", "when is", "why is",
        "tell me about", "can you tell me", "can you tell me about",
        "have you heard of", "what do you know about",
    }
    if value in exact_incomplete:
        return True
    # A recognizer-finalized sentence/question is complete. Do not open another
    # microphone window merely because its final lexical word is "from"/"in".
    if raw.endswith(("?", ".", "!")):
        return False
    words = value.split()
    if len(words) <= 5 and words[-1] in {
        "about", "of", "in", "at", "from", "with", "for", "to", "the", "a", "an"
    }:
        return True
    return False
'''
s=s[:start]+new_block+s[end:]

# Bridge-side low-quality guard for any future ASR provider.
marker='''def _assistant_pathological_asr_reason(text: str) -> str:\n'''
if 'def _assistant_low_quality_asr_reason(' not in s:
    helper=r'''def _assistant_low_quality_asr_reason(text: str) -> str:
    value = str(text or "").strip()
    if not value:
        return ""
    tokens = re.findall(r"[^\W_]+", value, flags=re.UNICODE)
    if len(tokens) == 1 and len(tokens[0]) <= 1:
        return "single-character transcript"
    return ""


'''
    if marker not in s: raise SystemExit('bridge pathology marker missing')
    s=s.replace(marker,helper+marker,1)

needle='''            repetition_reason = _assistant_pathological_asr_reason(command)\n            if repetition_reason:\n'''
repl='''            quality_reason = _assistant_low_quality_asr_reason(command)\n            repetition_reason = _assistant_pathological_asr_reason(command)\n            if quality_reason or repetition_reason:\n                reject_reason = quality_reason or repetition_reason\n'''
if needle not in s: raise SystemExit('bridge command rejection marker missing')
s=s.replace(needle,repl,1)
s=s.replace('''                    robot_id, repetition_reason, command[:300],\n''','''                    robot_id, reject_reason, command[:300],\n''',1)

# Stop passing broad proper-noun hotwords. Canonicalization now happens post-ASR.
old='''                    "initial_prompt": ALPHA_MINI_COMMAND_ASR_HINTS,\n'''
new='''                    "initial_prompt": "",\n'''
if old not in s: raise SystemExit('bridge prompt payload marker missing')
s=s.replace(old,new,1)

p.write_text(s,encoding='utf-8',newline='\n')
print('BRIDGE_PATCHED',p)
print('BRIDGE_BACKUP',bak)
