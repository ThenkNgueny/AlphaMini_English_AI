from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-fuzzy-wake.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
if 'from difflib import SequenceMatcher' not in s:
    marker='import unicodedata\n'
    if marker not in s: raise SystemExit('import marker not found')
    s=s.replace(marker,marker+'from difflib import SequenceMatcher\n',1)
start=s.index('def _assistant_extract_after_wake(')
end=s.index('\n\ndef _assistant_asr(', start)
new=r'''def _assistant_extract_after_wake(text: str, wake_word: str) -> str | None:
    """Match the wake phrase robustly against common on-robot ASR errors."""
    text = str(text or "").strip()
    wake_word = str(wake_word or "hello mini").strip()
    words = [w for w in re.split(r"\s+", wake_word) if w]
    if not text or not words:
        return None

    pattern = r"\b" + r"[\s,._\-]+".join(re.escape(word) for word in words) + r"\b"
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if match:
        return text[match.end():].strip(" \t\r\n,.;:!?-")

    def norm(value: str) -> str:
        value = "".join(
            ch for ch in unicodedata.normalize("NFD", value.lower())
            if unicodedata.category(ch) != "Mn"
        )
        return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", value)).strip()

    heard_norm = norm(text)
    wake_norm = norm(wake_word)
    if not heard_norm or not wake_norm:
        return None

    wake_aliases = {
        wake_norm,
        "helo mini", "halo mini", "yellow mini", "hello minnie",
        "hello minni", "hello mini", "hello me", "hello mimi",
        "hey mini", "hi mini",
    }
    heard_tokens = heard_norm.split()
    target_len = max(1, len(wake_norm.split()))
    candidates: list[str] = []
    for size in {target_len, target_len + 1}:
        if len(heard_tokens) < size:
            continue
        for i in range(len(heard_tokens) - size + 1):
            candidates.append(" ".join(heard_tokens[i:i + size]))

    for candidate in candidates:
        if candidate in wake_aliases:
            return ""
        if SequenceMatcher(None, candidate, wake_norm).ratio() >= 0.76:
            return ""

    if len(heard_tokens) >= 2 and len(words) >= 2:
        target0, target1 = norm(words[0]), norm(words[1])
        for i in range(len(heard_tokens) - 1):
            a, b = heard_tokens[i], heard_tokens[i + 1]
            if (
                SequenceMatcher(None, a, target0).ratio() >= 0.68
                and SequenceMatcher(None, b, target1).ratio() >= 0.62
            ):
                return ""
    return None
'''
s=s[:start]+new+s[end:]
needle='''            if stop_event.is_set():\n                break\n            if not heard:\n                continue\n            wake_source = _assistant_wake_source_from_heard(heard, wake_word, wake_mode)\n'''
if needle not in s:
    raise SystemExit('wake loop marker not found')
repl='''            if stop_event.is_set():\n                break\n            if not heard:\n                continue\n            wake_source = _assistant_wake_source_from_heard(heard, wake_word, wake_mode)\n            log.info(\n                "Assistant wake ASR robot=%s heard=%r wake=%r accepted=%s",\n                robot_id, heard, wake_word, bool(wake_source),\n            )\n'''
s=s.replace(needle,repl,1)
p.write_text(s,encoding='utf-8')
print('PATCHED')
print('BACKUP',bak)
