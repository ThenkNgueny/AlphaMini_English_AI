from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-asr-repetition-guard.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')

marker='''def _assistant_command_needs_continuation(text: str) -> bool:\n'''
if 'def _assistant_pathological_asr_reason(' not in s:
    helper=r'''def _assistant_pathological_asr_reason(text: str) -> str:
    """Detect repeated-token ASR hallucinations before they enter chat history."""
    normalized_tokens = re.findall(r"[^\W_]+", str(text or "").casefold(), flags=re.UNICODE)
    count = len(normalized_tokens)
    if count < 10:
        return ""
    from collections import Counter
    counts = Counter(normalized_tokens)
    unique_ratio = len(counts) / max(1, count)
    top_two_ratio = sum(v for _, v in counts.most_common(2)) / max(1, count)
    dominant_ratio = counts.most_common(1)[0][1] / max(1, count)
    if unique_ratio <= 0.25 and top_two_ratio >= 0.82:
        return f"low-diversity repetition unique_ratio={unique_ratio:.3f} top2={top_two_ratio:.3f}"
    if count >= 16 and dominant_ratio >= 0.55:
        return f"dominant-token repetition dominant={dominant_ratio:.3f}"
    for n in (2, 3):
        if count < n * 4:
            continue
        grams = [tuple(normalized_tokens[i:i+n]) for i in range(count - n + 1)]
        gram_counts = Counter(grams)
        most = gram_counts.most_common(1)[0][1]
        if most >= 4 and (most * n) / count >= 0.65:
            return f"repeated-{n}gram count={most}"
    return ""


'''
    if marker not in s: raise SystemExit('continuation marker missing')
    s=s.replace(marker,helper+marker,1)

# Reject after optional continuation, before any session/history update.
needle='''            if not command or stop_event.is_set():\n                _assistant_update(robot_id, phase="waiting_wake")\n                continue\n\n            with _assistant_sessions_lock:\n'''
repl='''            if not command or stop_event.is_set():\n                _assistant_update(robot_id, phase="waiting_wake")\n                continue\n            repetition_reason = _assistant_pathological_asr_reason(command)\n            if repetition_reason:\n                log.warning(\n                    "Rejected pathological command ASR robot=%s reason=%s text=%r",\n                    robot_id, repetition_reason, command[:300],\n                )\n                _assistant_update(\n                    robot_id,\n                    phase="waiting_wake",\n                    last_heard="",\n                    last_user_text="",\n                    last_error=None,\n                )\n                continue\n\n            with _assistant_sessions_lock:\n'''
if needle not in s: raise SystemExit('command history marker missing')
s=s.replace(needle,repl,1)
p.write_text(s,encoding='utf-8',newline='\n')
print('PATCHED',p)
print('BACKUP',bak)
