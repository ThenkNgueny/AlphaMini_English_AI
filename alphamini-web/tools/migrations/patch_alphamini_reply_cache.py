from pathlib import Path
import shutil,re
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-reply-cache.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
# Add cache globals next to assistant session globals.
marker='_assistant_stop_events: dict[str, threading.Event] = {}\n'
insert='''_assistant_stop_events: dict[str, threading.Event] = {}\n_assistant_reply_cache_lock = threading.RLock()\n_assistant_reply_cache: dict[str, str] = {}\nASSISTANT_REPLY_CACHE_PATH = APP_ROOT / "runtime" / "assistant_reply_cache.json"\n\n'''
if '_assistant_reply_cache_lock' not in s:
    if marker not in s: raise SystemExit('cache globals marker not found')
    s=s.replace(marker,insert,1)
# Add cache helpers before builtin reply.
marker2='def _assistant_builtin_reply(user_text: str) -> dict[str, str] | None:\n'
helper=r'''def _assistant_cache_key(user_text: str) -> str:
    raw = str(user_text or "").lower().strip()
    ascii_text = "".join(
        ch for ch in unicodedata.normalize("NFD", raw)
        if unicodedata.category(ch) != "Mn"
    )
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", ascii_text)).strip()


def _assistant_cacheable(user_text: str) -> bool:
    key = _assistant_cache_key(user_text)
    if len(key) < 4 or len(key) > 160:
        return False
    contextual = (
        " it ", " that ", " this ", " these ", " those ", " he ", " she ", " they ",
        " previous ", " before ", " again ", " cai do ", " no ", " vay ", " hoi nay ", " truoc "
    )
    padded = f" {key} "
    return not any(token in padded for token in contextual)


def _assistant_cache_get(user_text: str) -> str | None:
    if not _assistant_cacheable(user_text):
        return None
    key = _assistant_cache_key(user_text)
    with _assistant_reply_cache_lock:
        if not _assistant_reply_cache and ASSISTANT_REPLY_CACHE_PATH.is_file():
            try:
                saved = json.loads(ASSISTANT_REPLY_CACHE_PATH.read_text(encoding="utf-8"))
                if isinstance(saved, dict):
                    _assistant_reply_cache.update({str(k): str(v) for k, v in saved.items()})
            except Exception:
                pass
        return _assistant_reply_cache.get(key)


def _assistant_cache_put(user_text: str, reply: str) -> None:
    if not _assistant_cacheable(user_text) or not reply:
        return
    key = _assistant_cache_key(user_text)
    with _assistant_reply_cache_lock:
        _assistant_reply_cache[key] = str(reply)
        if len(_assistant_reply_cache) > 128:
            for old_key in list(_assistant_reply_cache)[:-128]:
                _assistant_reply_cache.pop(old_key, None)
        try:
            ASSISTANT_REPLY_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            ASSISTANT_REPLY_CACHE_PATH.write_text(
                json.dumps(_assistant_reply_cache, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except Exception:
            pass


'''
if 'def _assistant_cache_key' not in s:
    if marker2 not in s: raise SystemExit('builtin marker not found')
    s=s.replace(marker2,helper+marker2,1)
# Read cache in _assistant_generate before upstream.
needle='''    if not model:\n        raise RuntimeError(f"Ch'''
idx=s.find('    if not model:\n', s.find('def _assistant_generate'))
if idx<0: raise SystemExit('model check not found')
insert_at=s.find('\n\n', idx)
cache_read='''\n    cached_reply = _assistant_cache_get(user_text)\n    if cached_reply:\n        return cached_reply, {"response_id": None, "model": model, "provider": "cache", "provider_label": "Local reply cache"}\n'''
if 'provider_label": "Local reply cache"' not in s:
    s=s[:insert_at]+cache_read+s[insert_at:]
# Store successful generated response before return.
ret='''    return text, {"response_id": response_id, "model": response_model, "provider": provider, "provider_label": preset["label"]}\n'''
if '_assistant_cache_put(user_text, text)' not in s:
    if ret not in s: raise SystemExit('generate return marker not found')
    s=s.replace(ret,'    _assistant_cache_put(user_text, text)\n'+ret,1)
p.write_text(s,encoding='utf-8')
print('CACHE_PATCHED')
print('BACKUP',bak)

# Silence expected client aborts caused by first-sentence early stop.
gp=Path(r'D:\KB\tools\gemini-web2api\gemini_web2api.py')
gbak=gp.with_suffix(gp.suffix+'.pre-abort-cleanup.bak')
if not gbak.exists(): shutil.copy2(gp,gbak)
g=gp.read_text(encoding='utf-8-sig')
g=g.replace('except (BrokenPipeError, ConnectionResetError):','except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):')
gp.write_text(g,encoding='utf-8')
print('ABORT_LOG_PATCHED')
