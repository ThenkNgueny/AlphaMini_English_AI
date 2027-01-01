"""Single runtime model registry. No automatic downloads or external providers."""
from __future__ import annotations
import json, os, re, threading
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ROOT / "config" / "llm.json"
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}\Z")
LOCK = threading.RLock()
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
OPENER = build_opener(ProxyHandler({}),NoRedirect())

def endpoint():
    from . import susu_bridge
    bridge = susu_bridge.endpoint()
    if bridge is not None:
        return bridge
    p=urlsplit(os.getenv("ALPHAMINI_NL2SPARQL_BASE_URL","http://127.0.0.1:11434/v1").strip())
    if p.scheme!="http" or p.hostname not in {"127.0.0.1","localhost","::1"} or p.username or p.password or p.query or p.fragment or p.path not in {"","/","/v1"}:
        raise ValueError("Ollama must be local")
    return p._replace(path="/api/chat",query="",fragment="").geturl()

def validate(settings):
    if not isinstance(settings,dict) or set(settings)!={"default_model","robot_model","speech_mode"}:raise ValueError("Invalid LLM configuration")
    for k in ("default_model","robot_model"):
        value=settings[k]
        if k=="robot_model" and value is None:continue
        if not isinstance(value,str) or not MODEL.fullmatch(value):raise ValueError("Invalid model identifier")
    if settings["speech_mode"] not in {"hybrid","rule"}:raise ValueError("Invalid speech mode")
    return dict(settings)

def settings():
    with LOCK:
        if SETTINGS.is_file():return validate(json.loads(SETTINGS.read_text(encoding="utf8")))
        return validate({"default_model":os.getenv("ALPHAMINI_NL2SPARQL_MODEL","qwen3:1.7b").strip(),"robot_model":None,"speech_mode":"hybrid"})

def model_for(task="qa"):
    from . import cloud_provider
    if cloud_provider.is_active():
        return cloud_provider.model_for(task)
    cfg=settings()
    if task=="robot_response":return cfg["robot_model"] or cfg["default_model"]
    # Legacy overrides work until a user saves a centralized configuration.
    legacy={"translation":"ALPHAMINI_TRANSLATION_MODEL","unit_language":"ALPHAMINI_UNIT_LANGUAGE_MODEL"}
    if not SETTINGS.is_file() and task in legacy:
        name=os.getenv(legacy[task],"").strip()
        if name:
            if not MODEL.fullmatch(name):raise ValueError("Invalid legacy model identifier")
            return name
    return cfg["default_model"]

def config(task="qa"):
    # Preserve established inference parameter contracts.
    def number(key,default,low,high):
        value=int(os.getenv(key,str(default)))
        if not low<=value<=high:raise ValueError("Out of range: "+key)
        return value
    return (model_for(task),endpoint(),number("ALPHAMINI_LLM_CONTEXT",4096,1024,8192),
            number("ALPHAMINI_LLM_MAX_TOKENS",480,120,1024),
            number("ALPHAMINI_LLM_TIMEOUT",95,10,180))

def _json(url,body=None,timeout=3,limit=128*1024):
    req=Request(url,data=None if body is None else json.dumps(body,ensure_ascii=False).encode("utf8"),headers={"Content-Type":"application/json"})
    with OPENER.open(req,timeout=timeout) as response:raw=response.read(limit+1)
    if len(raw)>limit:raise ValueError("Model response too large")
    value=json.loads(raw)
    if not isinstance(value,dict):raise ValueError("Invalid model response")
    return value

def installed():
    rows=_json(endpoint().rsplit("/",1)[0]+"/tags")["models"]
    out=[]
    for row in rows:
        name=row.get("name") or row.get("model")
        if isinstance(name,str) and MODEL.fullmatch(name):
            out.append({"name":name,"size":row.get("size"),"digest":row.get("digest")})
    return out

def generate_json(model, messages, schema, *, timeout=12, context=2048, tokens=128):
    from . import cloud_provider
    if cloud_provider.is_active():
        task = ("robot_response" if model == cloud_provider.model_for("robot_response")
                and model != cloud_provider.model_for("qa") else "qa")
        return cloud_provider.generate_json(messages, schema, task=task,
                                            timeout=timeout, tokens=tokens)
    return generate_local_json(model, messages, schema, timeout=timeout, context=context, tokens=tokens)


def generate_local_json(model, messages, schema, *, timeout=12, context=2048, tokens=128):
    """Use loopback Ollama even if the workspace selected a cloud provider."""
    if not MODEL.fullmatch(model):raise ValueError("Invalid model")
    body={"model":model,"stream":False,"think":False,"format":schema,
          "options":{"temperature":0,"num_ctx":context,"num_predict":tokens},"messages":messages}
    value=_json(endpoint(),body,timeout=timeout)
    result=json.loads(value["message"]["content"])
    if not isinstance(result,dict):raise ValueError("Invalid JSON generation")
    return result

def probe(model):
    schema={"type":"object","properties":{"ready":{"type":"boolean"}},"required":["ready"],"additionalProperties":False}
    value=generate_json(model,[{"role":"user","content":"Return JSON with ready true. /no_think"}],schema,timeout=20,tokens=48)
    if value!={"ready":True}:raise ValueError("Model failed JSON test")

def activate(new):
    new=validate(new)
    names={r["name"] for r in installed()}
    requested={new["default_model"],new["robot_model"] or new["default_model"]}
    if not requested<=names:raise ValueError("Model not installed")
    for model in sorted(requested):probe(model)
    with LOCK:
        SETTINGS.parent.mkdir(parents=True,exist_ok=True)
        tmp=SETTINGS.with_suffix(".tmp")
        tmp.write_text(json.dumps(new,indent=2)+"\n",encoding="utf8")
        os.replace(tmp,SETTINGS)
    return new

def status():
    from . import cloud_provider
    remote=cloud_provider.status()
    if remote["active"]:
        # Cloud mode must not depend on a healthy legacy Ollama configuration.
        try:
            speech_mode=settings()["speech_mode"]
        except (OSError,ValueError,KeyError,TypeError):
            speech_mode="hybrid"
        return {"provider":remote["provider"], "endpoint":remote["base_url"] or "Cloud API",
                "settings":{"default_model":remote["model"],
                            "robot_model":remote["robot_model"] or None,
                            "speech_mode":speech_mode},
                "models":[], "connected":remote["key_configured"],
                "error":None if remote["key_configured"] else "API key unavailable",
                "cloud":remote}
    cfg=settings()
    try:
        models=installed();error=None
    except (OSError,ValueError,KeyError,TypeError):
        models=[];error="Ollama unavailable"
    from . import susu_bridge
    node = "susu" if cfg["default_model"] == susu_bridge.MODEL and susu_bridge._config() else "local"
    return {"provider":"ollama","inference_node":node,"endpoint":endpoint(),"settings":cfg,"models":models,
            "connected":cfg["default_model"] in {r["name"] for r in models},"error":error,
            "cloud":remote}
