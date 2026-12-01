from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\multilingual_asr_service.py')
bak=p.with_name('multilingual_asr_service.pre-hotwords-repetition-filter.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')

if 'import re\n' not in s:
    s=s.replace('import os\n','import os\nimport re\n',1)

# Add transcript pathology detector before _transcribe_pcm.
marker='''def _transcribe_pcm(data: bytes, prompt: str) -> tuple[str, str, float, float]:\n'''
if 'def _pathological_repetition_reason(' not in s:
    helper=r'''def _pathological_repetition_reason(text: str) -> str:
    """Reject Whisper prompt/noise hallucinations without blocking normal speech."""
    tokens = re.findall(r"[^\W_]+", str(text or "").casefold(), flags=re.UNICODE)
    count = len(tokens)
    if count < 10:
        return ""
    from collections import Counter
    counts = Counter(tokens)
    unique_ratio = len(counts) / max(1, count)
    top_two = sum(value for _, value in counts.most_common(2)) / max(1, count)
    dominant = counts.most_common(1)[0][1] / max(1, count)
    # Typical failure: "Đồng Đồng, Đồng Đồng..." or "Đồng Nai" repeated
    # across nearly the whole command window.
    if unique_ratio <= 0.25 and top_two >= 0.82:
        return f"low-diversity repetition unique_ratio={unique_ratio:.3f} top2={top_two:.3f}"
    if count >= 16 and dominant >= 0.55:
        return f"dominant-token repetition dominant={dominant:.3f}"
    # Repeated 2/3-token phrase over most of a long transcript.
    for n in (2, 3):
        if count < n * 4:
            continue
        grams = [tuple(tokens[i:i+n]) for i in range(count - n + 1)]
        gram_counts = Counter(grams)
        most = gram_counts.most_common(1)[0][1]
        if most >= 4 and (most * n) / count >= 0.65:
            return f"repeated-{n}gram count={most}"
    return ""


'''
    if marker not in s: raise SystemExit('transcribe marker missing')
    s=s.replace(marker,helper+marker,1)

# Switch prompt conditioning to hotwords + decoding repetition guards.
old='''            condition_on_previous_text=False,\n            initial_prompt=prompt or None,\n            word_timestamps=False,\n'''
new='''            condition_on_previous_text=False,\n            initial_prompt=None,\n            hotwords=prompt or None,\n            repetition_penalty=1.12,\n            no_repeat_ngram_size=3,\n            hallucination_silence_threshold=1.0,\n            word_timestamps=False,\n'''
if old not in s: raise SystemExit('transcribe prompt block missing')
s=s.replace(old,new,1)

# Reject pathological output before returning it upstream.
old='''        text = " ".join(\n            segment.text.strip()\n            for segment in segments\n            if str(segment.text or "").strip()\n        ).strip()\n    return (\n        text,\n'''
new='''        text = " ".join(\n            segment.text.strip()\n            for segment in segments\n            if str(segment.text or "").strip()\n        ).strip()\n        repetition_reason = _pathological_repetition_reason(text)\n        if repetition_reason:\n            log.warning("Rejected pathological ASR transcript reason=%s text=%r", repetition_reason, text[:300])\n            text = ""\n    return (\n        text,\n'''
if old not in s: raise SystemExit('transcribe text block missing')
s=s.replace(old,new,1)

p.write_text(s,encoding='utf-8',newline='\n')
print('PATCHED',p)
print('BACKUP',bak)
