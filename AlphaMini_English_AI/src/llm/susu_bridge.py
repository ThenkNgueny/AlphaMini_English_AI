"""Private LAN inference adapter for the owner-operated susu node.
Only a pinned TLS endpoint is accepted. The bearer is DPAPI encrypted.
Existing callers retain their Ollama loopback contract and source checks.
"""
from __future__ import annotations
import ipaddress
import json
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPSHandler, HTTPRedirectHandler
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "config" / "llm"
CONFIG = DIR / "susu.json"
MODEL = "qwen3:4b-instruct"
LOCAL = "http://127.0.0.1:11434"
MAX_BODY = 256 * 1024
MAX_REPLY = 256 * 1024
_lock = threading.RLock()
_server = None

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def _config():
    if not CONFIG.is_file():
        return None
    cfg = json.loads(CONFIG.read_text(encoding="utf8"))
    if cfg.get("enabled") is not True:
        return None
    if set(cfg) != {"enabled", "endpoint", "model", "context"} or cfg["model"] != MODEL:
        raise ValueError("Invalid susu model configuration")
    parsed = urlsplit(cfg["endpoint"])
    if (parsed.scheme != "https" or parsed.port != 18080 or parsed.path not in ("", "/")
            or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise ValueError("Invalid susu endpoint")
    ip = ipaddress.IPv4Address(parsed.hostname)
    if not any(ip in net for net in (ipaddress.IPv4Network("10.0.0.0/8"), ipaddress.IPv4Network("172.16.0.0/12"), ipaddress.IPv4Network("192.168.0.0/16"))):
        raise ValueError("susu endpoint must be private IPv4")
    if cfg["context"] not in (2048, 4096):
        raise ValueError("Invalid susu context")
    return cfg

def _transport(cfg):
    from .cloud_provider import _unseal
    token = _unseal((DIR / "susu-key.dpapi").read_bytes()).decode("ascii")
    if len(token) != 64 or any(c not in "0123456789abcdef" for c in token):
        raise ValueError("Invalid susu authentication")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_verify_locations(cafile=str(DIR / "susu-cert.pem"))
    return build_opener(ProxyHandler({}), _NoRedirect(), HTTPSHandler(context=context)), token

def _request(opener, url, *, data=None, token=None, timeout=2):
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = Request(url, data=None if data is None else json.dumps(data,ensure_ascii=False).encode("utf8"), headers=headers)
    with opener.open(req, timeout=timeout) as response:
        raw = response.read(MAX_REPLY+1)
    if len(raw) > MAX_REPLY:
        raise ValueError("Inference reply too large")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Invalid inference response")
    return value

def _remote(cfg, path, body=None, timeout=2):
    opener, token = _transport(cfg)
    return _request(opener, cfg["endpoint"].rstrip("/") + path, data=body, token=token, timeout=timeout)

def _local(path, body=None, timeout=2):
    return _request(build_opener(ProxyHandler({}), _NoRedirect()), LOCAL + path, data=body, timeout=timeout)

def _translate_chat(body):
    if body.get("model") != MODEL or body.get("stream") not in (False, None):
        raise ValueError("Only non-streamed selected model requests are supported")
    messages = body.get("messages")
    if not isinstance(messages,list) or not messages or len(messages)>64:
        raise ValueError("Invalid messages")
    if any(not isinstance(m,dict) or m.get("role") not in ("system","user","assistant")
           or not isinstance(m.get("content"),str) for m in messages):
        raise ValueError("Only text messages are supported")
    options = body.get("options") or {}
    if not isinstance(options,dict):
        raise ValueError("Invalid options")
    max_tokens = options.get("num_predict", 128)
    temp = options.get("temperature", 0.2)
    if not isinstance(max_tokens,int) or not isinstance(temp,(int,float)):
        raise ValueError("Invalid generation parameters")
    result={"model":MODEL,"messages":[{"role":m["role"],"content":m["content"]} for m in messages],
            "stream":False,"max_tokens":max(1,min(480,max_tokens)),"temperature":max(0.0,min(1.0,float(temp)))}
    fmt=body.get("format")
    if fmt=="json":
        result["response_format"]={"type":"json_object"}
    elif isinstance(fmt,dict):
        result["response_format"]={"type":"json_schema","json_schema":{"name":"alpmini","schema":fmt,"strict":True}}
    elif fmt not in (None,""):
        raise ValueError("Unsupported response format")
    return result

def _chat(cfg, body):
    result = _remote(cfg,"/v1/chat/completions",_translate_chat(body),timeout=75)
    item=result["choices"][0]
    content=item["message"]["content"]
    if not isinstance(content,str):
        raise ValueError("Invalid inference content")
    usage=result.get("usage") or {}
    return {"model":MODEL,"message":{"role":"assistant","content":content},"done":True,
            "done_reason":item.get("finish_reason","stop"),"prompt_eval_count":usage.get("prompt_tokens",0),
            "eval_count":usage.get("completion_tokens",0),"provider":"susu"}

def _tags(cfg):
    models=[]
    try:
        local=_local("/api/tags",timeout=0.65)
        models=[m for m in local.get("models",[]) if isinstance(m,dict) and m.get("name")!=MODEL]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        remote=_remote(cfg,"/v1/models",timeout=2)
        if MODEL in {m.get("id") for m in remote.get("data",[]) if isinstance(m,dict)}:
            models.append({"name":MODEL,"model":MODEL,"size":2497281120,
                           "digest":"3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597",
                           "provider":"susu"})
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {"models":models}

class _Server(ThreadingHTTPServer):
    daemon_threads=True
    request_queue_size=4
    def __init__(self):
        super().__init__(("127.0.0.1",0),_Handler)
        self.inference=threading.BoundedSemaphore(1)

class _Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def setup(self):
        super().setup()
        self.connection.settimeout(5)
    def _send(self,status,value):
        data=json.dumps(value,ensure_ascii=False).encode("utf8")
        self.send_response(status)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        try:self.wfile.write(data)
        except OSError:pass
    def _safe(self):
        return self.headers.get("Host")==f"127.0.0.1:{self.server.server_port}"
    def do_GET(self):
        if not self._safe() or self.path!="/api/tags":
            return self._send(404,{"error":"not_found"})
        try:
            cfg=_config()
            if not cfg:return self._send(503,{"error":"susu_disabled"})
            return self._send(200,_tags(cfg))
        except (OSError, ValueError, KeyError, TypeError):
            return self._send(503,{"error":"model_unavailable"})
    def do_POST(self):
        if not self._safe() or self.path!="/api/chat":
            return self._send(404,{"error":"not_found"})
        try:
            length=int(self.headers.get("Content-Length","0"))
            if not 0<length<=MAX_BODY: return self._send(413,{"error":"request_size"})
            body=json.loads(self.rfile.read(length))
            if not isinstance(body,dict):raise ValueError("bad request")
            cfg=_config()
            if not cfg:return self._send(503,{"error":"susu_disabled"})
            if body.get("model")!=MODEL:
                return self._send(200,_local("/api/chat",body,timeout=75))
            if not self.server.inference.acquire(blocking=False):
                return self._send(429,{"error":"susu_busy"})
            try:return self._send(200,_chat(cfg,body))
            finally:self.server.inference.release()
        except HTTPError as exc:
            return self._send(503 if exc.code>=500 else 400,{"error":"inference_rejected"})
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            return self._send(503,{"error":"model_unavailable_or_invalid_response"})

def endpoint():
    global _server
    cfg=_config()
    if not cfg:return None
    with _lock:
        if _server is None:
            _server=_Server()
            threading.Thread(target=_server.serve_forever,name="alpmini-susu-loopback",daemon=True).start()
        return f"http://127.0.0.1:{_server.server_port}/api/chat"

