from pathlib import Path
import shutil
p=Path(r'D:\KB\english-robot-rag\alphamini-web\backend\bridge.py')
bak=p.with_name('bridge.pre-gemini-stream.py')
if not bak.exists(): shutil.copy2(p,bak)
s=p.read_text(encoding='utf-8-sig')
if 'def _assistant_http_openai_stream' not in s:
    marker='def _assistant_chat_messages(user_text: str, history: list[dict[str, str]], instructions: str) -> list[dict[str, str]]:\n'
    helper=r'''def _assistant_http_openai_stream(provider_label: str, url: str, payload: dict[str, Any], headers: dict[str, str]) -> tuple[str, str | None, str | None]:
    """Read an OpenAI-compatible SSE response and return text, response id and model."""
    request_payload = dict(payload)
    request_payload["stream"] = True
    request = Request(
        url,
        data=json.dumps(request_payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "text/event-stream", **headers},
    )
    pieces: list[str] = []
    response_id = None
    response_model = None
    try:
        with urlopen(request, timeout=ALPHA_AI_TIMEOUT_SECONDS) as response:
            for raw_line in response:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line or not line.startswith("data:"):
                    continue
                value = line[5:].strip()
                if value == "[DONE]":
                    break
                try:
                    event = json.loads(value)
                except json.JSONDecodeError:
                    continue
                response_id = response_id or event.get("id")
                response_model = response_model or event.get("model")
                choices = event.get("choices") or []
                if not choices:
                    continue
                choice = choices[0] if isinstance(choices[0], dict) else {}
                delta = choice.get("delta") if isinstance(choice.get("delta"), dict) else {}
                content = delta.get("content")
                if content:
                    pieces.append(str(content))
    except HTTPError as exc:
        raise RuntimeError(f"{provider_label} HTTP {exc.code}") from exc
    except (URLError, TimeoutError) as exc:
        reason = getattr(exc, "reason", exc)
        raise RuntimeError(f"Khong ket noi duoc {provider_label}: {reason}") from exc
    text = "".join(pieces).strip()
    if not text:
        raise RuntimeError(f"{provider_label} streaming response did not contain text")
    return text, response_id, response_model


'''
    if marker not in s: raise SystemExit('chat messages marker not found')
    s=s.replace(marker,helper+marker,1)
old=r'''        data = _assistant_http_json(
            preset["label"],
            f"{base_url}/chat/completions",
            {"model": model, "messages": _assistant_chat_messages(user_text, history, instructions), "stream": False},
            headers,
        )
        choice = (data.get("choices") or [{}])[0]
        content = (choice.get("message") or {}).get("content")
        if isinstance(content, list):
            text = "\n".join(
                str(part.get("text") or "").strip()
                for part in content
                if isinstance(part, dict) and str(part.get("text") or "").strip()
            ).strip()
        else:
            text = str(content or "").strip()
        response_id = data.get("id")
        response_model = data.get("model") or model
'''
new=r'''        chat_url = f"{base_url}/chat/completions"
        chat_payload = {"model": model, "messages": _assistant_chat_messages(user_text, history, instructions)}
        if provider == "custom" and ("127.0.0.1:8083" in base_url or "localhost:8083" in base_url):
            text, response_id, response_model = _assistant_http_openai_stream(
                preset["label"], chat_url, chat_payload, headers
            )
            response_model = response_model or model
        else:
            data = _assistant_http_json(
                preset["label"],
                chat_url,
                {**chat_payload, "stream": False},
                headers,
            )
            choice = (data.get("choices") or [{}])[0]
            content = (choice.get("message") or {}).get("content")
            if isinstance(content, list):
                text = "\n".join(
                    str(part.get("text") or "").strip()
                    for part in content
                    if isinstance(part, dict) and str(part.get("text") or "").strip()
                ).strip()
            else:
                text = str(content or "").strip()
            response_id = data.get("id")
            response_model = data.get("model") or model
'''
if old not in s: raise SystemExit('openai chat block exact marker not found')
s=s.replace(old,new,1)
p.write_text(s,encoding='utf-8')
print('PATCHED')
print('BACKUP',bak)
