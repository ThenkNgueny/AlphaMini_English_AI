"""Optional paid-cloud LLM transport for AlphaMini (local KB/RAG stay authoritative).

API keys and provider settings live in one Windows DPAPI-encrypted file tied to
the current Windows user. No key is returned from an API or stored in browser
storage. Cloud responses are untrusted suggestions validated against JSON
schemas; they must never become textbook facts or source citations.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
from threading import RLock
from urllib.parse import urlsplit

import httpx

ROOT = Path(__file__).resolve().parents[2]
STORE = ROOT / "config" / "llm" / "provider.dpapi"
_LOCK = RLock()
_PROVIDERS = {"openai", "gemini", "compatible"}
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}\Z")
_MAX_REPLY = 128 * 1024
_MAX_CONTEXT = 16000


class CloudError(ValueError):
    """Safe public error (never includes a key or a response body)."""


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _dpapi(raw: bytes, *, protect: bool) -> bytes:
    if os.name != "nt":
        raise CloudError("Windows DPAPI is required to save API credentials")
    buffer = ctypes.create_string_buffer(raw)
    source = _Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
    target = _Blob()
    crypt32 = ctypes.windll.crypt32
    operation = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    operation.restype = wintypes.BOOL
    # CRYPTPROTECT_UI_FORBIDDEN: no modal prompt in a web request.
    if not operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise CloudError("Unable to protect or access the API credentials for this Windows user")
    try:
        return ctypes.string_at(target.pbData, target.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(target.pbData, ctypes.c_void_p))


def _seal(raw: bytes) -> bytes:
    return _dpapi(raw, protect=True)


def _unseal(raw: bytes) -> bytes:
    return _dpapi(raw, protect=False)


def _read() -> dict:
    if not STORE.exists():
        return {"active": False, "provider": "local", "model": "", "robot_model": "",
                "base_url": "", "api_key": ""}
    try:
        obj = json.loads(_unseal(STORE.read_bytes()).decode("utf-8"))
    except (OSError, ValueError, UnicodeError) as exc:
        raise CloudError("Encrypted provider configuration cannot be opened") from exc
    if not isinstance(obj, dict):
        raise CloudError("Invalid encrypted provider configuration")
    return obj


def _write(obj: dict) -> None:
    blob = _seal(json.dumps(obj, ensure_ascii=False).encode("utf-8"))
    STORE.parent.mkdir(parents=True, exist_ok=True)
    temp = STORE.with_suffix(".new")
    try:
        with temp.open("xb") as fh:
            fh.write(blob)
        os.replace(temp, STORE)
    finally:
        temp.unlink(missing_ok=True)


def _check_base(url: str) -> str:
    url = url.strip().rstrip("/")
    try:
        part = urlsplit(url)
        host = part.hostname or ""
        port = part.port
    except ValueError as exc:
        raise CloudError("Invalid HTTPS provider URL") from exc
    if (part.scheme != "https" or not host or part.username or part.password
            or part.fragment or part.query or port not in (None, 443)
            or part.path.endswith("/chat/completions") or len(url) > 250):
        raise CloudError("A compatible provider must use a clean HTTPS API base URL")
    if host == "localhost" or host.endswith((".local", ".internal")):
        raise CloudError("Local or internal hosts are not allowed for cloud credentials")
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not addr.is_global:
            raise CloudError("Local or private IP addresses are not cloud providers")
        # Explicit IP literals are disallowed: require a named TLS endpoint.
        raise CloudError("Use a public HTTPS domain, not an IP address")
    if not re.fullmatch(r"[A-Za-z0-9.-]+", host) or "." not in host:
        raise CloudError("A public HTTPS domain is required")
    return url


def _validate(provider: str, model: str, base_url: str = "",
              robot_model: str = "") -> dict:
    if provider not in _PROVIDERS:
        raise CloudError("Unsupported provider")
    if not isinstance(model, str) or not _MODEL.fullmatch(model):
        raise CloudError("Enter a valid model identifier")
    if robot_model and (not isinstance(robot_model, str) or not _MODEL.fullmatch(robot_model)):
        raise CloudError("Invalid robot model")
    if provider == "gemini" and ("/" in model or "/" in robot_model):
        raise CloudError("Gemini model identifiers cannot contain a slash")
    if provider == "compatible":
        base_url = _check_base(base_url)
    else:
        base_url = ""
    return {"provider": provider, "model": model,
            "robot_model": robot_model, "base_url": base_url}


def _key(cfg: dict) -> str:
    env_name = {"openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY",
                "compatible": "ALPHAMINI_COMPAT_API_KEY"}.get(cfg["provider"], "")
    return str(cfg.get("api_key") or os.getenv(env_name, "")).strip()


def is_active() -> bool:
    with _LOCK:
        return bool(_read().get("active"))


def model_for(task: str = "qa") -> str:
    with _LOCK:
        cfg = _read()
        if not cfg.get("active"):
            raise CloudError("Cloud provider is not active")
        return cfg.get("robot_model") or cfg["model"] if task == "robot_response" else cfg["model"]


def status() -> dict:
    with _LOCK:
        cfg = _read()
        if not cfg.get("active"):
            return {"active": False, "provider": "local", "model": "",
                    "robot_model": "", "base_url": "", "key_configured": False}
        return {"active": True, "provider": cfg["provider"], "model": cfg["model"],
                "robot_model": cfg.get("robot_model", ""),
                "base_url": cfg.get("base_url", ""),
                "key_configured": bool(_key(cfg))}


def _validate_public_dns(base_url: str) -> None:
    """Conservative guard for custom endpoints; no redirects or ambient proxies."""
    part = urlsplit(base_url)
    if part.hostname is None:
        raise CloudError("Invalid endpoint")
    try:
        values = socket.getaddrinfo(part.hostname, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise CloudError("Provider domain cannot be resolved") from exc
    if not values or any(
        not ipaddress.ip_address(row[4][0]).is_global for row in values
    ):
        raise CloudError("Provider domain resolves to a local/private address")


def _validate_json_schema(value, schema: dict, *, depth=0) -> None:
    if depth > 12:
        raise CloudError("Model output is too deeply nested")
    t = schema.get("type")
    types = t if isinstance(t, list) else [t]
    validators = {
        "object": lambda x: isinstance(x, dict),
        "array": lambda x: isinstance(x, list),
        "string": lambda x: isinstance(x, str),
        "integer": lambda x: type(x) is int,
        "number": lambda x: type(x) in (int, float),
        "boolean": lambda x: type(x) is bool,
        "null": lambda x: x is None,
    }
    if t is not None and not any(validators.get(k, lambda _: False)(value) for k in types):
        raise CloudError("Model returned invalid JSON field types")
    if "enum" in schema and value not in schema["enum"]:
        raise CloudError("Model returned a value outside the allowed ontology choices")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        if not set(schema.get("required", [])) <= set(value):
            raise CloudError("Model omitted a required JSON field")
        if schema.get("additionalProperties") is False and not set(value) <= set(properties):
            raise CloudError("Model returned unauthorized JSON fields")
        for key, child in value.items():
            if key in properties:
                _validate_json_schema(child, properties[key], depth=depth + 1)
    if isinstance(value, list):
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            raise CloudError("Model returned too many items")
        if "minItems" in schema and len(value) < schema["minItems"]:
            raise CloudError("Model returned too few items")
        for child in value:
            _validate_json_schema(child, schema.get("items", {}), depth=depth + 1)


def _request_json(cfg: dict, messages: list[dict], *, model: str,
                  timeout: float, max_tokens: int) -> dict:
    provider = cfg["provider"]
    key = _key(cfg)
    if not key:
        raise CloudError("No API key is configured for the selected provider")
    if provider == "gemini":
        system = "\n".join(str(m.get("content") or "") for m in messages if m.get("role") == "system")
        parts = [{"text": str(m.get("content") or "")[:_MAX_CONTEXT]}
                 for m in messages if m.get("role") != "system"]
        url = "https://generativelanguage.googleapis.com/v1beta/models/" + model + ":generateContent"
        headers = {"x-goog-api-key": key}
        payload = {"contents": [{"role": "user", "parts": parts}],
                   "generationConfig": {"responseMimeType": "application/json",
                                        "maxOutputTokens": max_tokens}}
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system[:_MAX_CONTEXT]}]}
    else:
        base = ("https://api.openai.com/v1" if provider == "openai"
                else _check_base(cfg["base_url"]))
        if provider == "compatible":
            _validate_public_dns(base)
        url = base + "/chat/completions"
        headers = {"Authorization": "Bearer " + key}
        payload = {"model": model, "messages": messages,
                   "response_format": {"type": "json_object"}}
        payload["max_completion_tokens" if provider == "openai" else "max_tokens"] = max_tokens
    # Never follow a redirect carrying credentials; do not use system proxy settings.
    try:
        with httpx.Client(follow_redirects=False, trust_env=False,
                          timeout=httpx.Timeout(timeout, connect=min(timeout, 6.0))) as client:
            response = client.post(url, json=payload, headers=headers)
            if response.status_code != 200:
                raise CloudError("AI provider rejected the request (HTTP %d)" % response.status_code)
            if len(response.content) > _MAX_REPLY:
                raise CloudError("AI provider response was too large")
            value = response.json()
    except httpx.RequestError as exc:
        raise CloudError("Could not connect to the AI provider") from exc
    except CloudError:
        raise
    except (ValueError, KeyError, TypeError) as exc:
        raise CloudError("AI provider returned an invalid response") from exc
    try:
        if provider == "gemini":
            text = "".join(part.get("text", "") for part in
                           value["candidates"][0]["content"]["parts"])
        else:
            text = value["choices"][0]["message"]["content"]
        if not isinstance(text, str):
            raise TypeError("No text")
        if text.lstrip().startswith("```"):
            raise ValueError("Unexpected markdown")
        result = json.loads(text)
        if not isinstance(result, dict):
            raise ValueError("Expected object")
        return result
    except (KeyError, TypeError, IndexError, ValueError) as exc:
        raise CloudError("Model did not return the required JSON object") from exc


def generate_json(messages: list[dict], schema: dict, *, task: str = "qa",
                  timeout: float = 14, tokens: int = 320) -> dict:
    with _LOCK:
        cfg = _read()
        if not cfg.get("active"):
            raise CloudError("Cloud provider is disabled")
        cfg = dict(cfg)
    # Cloud requests are deliberately bounded: never forward entire books.
    msgs = [{"role": str(m.get("role") or "user"),
             "content": str(m.get("content") or "")[:_MAX_CONTEXT]}
            for m in messages[:8]]
    model = cfg.get("robot_model") or cfg["model"] if task == "robot_response" else cfg["model"]
    result = _request_json(cfg, msgs, model=model,
                           timeout=min(max(float(timeout), 3.0), 35.0),
                           max_tokens=min(max(int(tokens), 48), 1400))
    _validate_json_schema(result, schema)
    return result


def test_connection(provider: str, model: str, api_key: str = "",
                    base_url: str = "", robot_model: str = "") -> dict:
    clean = _validate(provider, model, base_url, robot_model)
    with _LOCK:
        previous = _read()
    if not api_key and previous.get("provider") == provider:
        api_key = str(previous.get("api_key") or "")
    cfg = {**clean, "api_key": str(api_key).strip()}
    if not _key(cfg):
        raise CloudError("Enter an API key (or set its server-side environment variable)")
    reply = _request_json(
        cfg, [{"role": "system", "content": "Reply only with a JSON object."},
              {"role": "user", "content": 'Return exactly {"ready":true}.'}],
        model=model, timeout=15, max_tokens=80)
    if reply != {"ready": True}:
        raise CloudError("Model failed the JSON compatibility check")
    return {"connected": True, "provider": provider, "model": model}


def activate(provider: str, model: str, api_key: str = "",
             base_url: str = "", robot_model: str = "") -> dict:
    clean = _validate(provider, model, base_url, robot_model)
    # Validate the candidate before replacing a working configuration.
    test_connection(provider, model, api_key, base_url, robot_model)
    with _LOCK:
        previous = _read()
        if not api_key and previous.get("provider") == provider:
            api_key = str(previous.get("api_key") or "")
        cfg = {**clean, "api_key": str(api_key).strip(), "active": True}
        _write(cfg)
    return status()


def deactivate() -> dict:
    with _LOCK:
        cfg = _read()
        cfg["active"] = False
        _write(cfg)
    return status()


def remove() -> dict:
    """Delete an encrypted local credential without deleting books or indexes."""
    with _LOCK:
        STORE.unlink(missing_ok=True)
    return status()
