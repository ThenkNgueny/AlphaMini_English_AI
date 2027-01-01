import json
import pytest
from src.llm import susu_bridge as b

def test_schema_and_inference_caps():
    schema={"type":"object","properties":{"answer":{"type":"string"}},"required":["answer"]}
    r=b._translate_chat({"model":b.MODEL,"stream":False,"format":schema,"options":{"num_predict":999,"temperature":2},"messages":[{"role":"user","content":"Hello"}]})
    assert r["model"]==b.MODEL and r["max_tokens"]==480 and r["temperature"]==1
    assert r["response_format"]["json_schema"]["schema"]==schema

def test_rejects_streaming_and_nontext():
    for body in ({"model":b.MODEL,"stream":True,"messages":[{"role":"user","content":"Hello"}]},
                 {"model":b.MODEL,"messages":[{"role":"user","content":[{"type":"image"}]}]}):
        with pytest.raises(ValueError):b._translate_chat(body)

@pytest.mark.parametrize("url",["https://1.1.1.1:18080","http://192.168.1.210:18080","https://192.168.1.210:18080/path","https://user@192.168.1.210:18080"])
def test_remote_endpoint_closed(monkeypatch,tmp_path,url):
    cfg=tmp_path/"susu.json"; cfg.write_text(json.dumps({"enabled":True,"endpoint":url,"model":b.MODEL,"context":4096}))
    monkeypatch.setattr(b,"CONFIG",cfg)
    with pytest.raises(ValueError):b._config()

def test_optional_provider_is_inactive(monkeypatch,tmp_path):
    monkeypatch.setattr(b,"CONFIG",tmp_path/"missing.json")
    assert b.endpoint() is None

def test_tags_keep_local_and_require_live_remote(monkeypatch):
    monkeypatch.setattr(b,"_local",lambda *a,**k:{"models":[{"name":"qwen3:1.7b"}]})
    monkeypatch.setattr(b,"_remote",lambda *a,**k:{"data":[{"id":b.MODEL}]})
    assert [m["name"] for m in b._tags({})["models"]]==["qwen3:1.7b",b.MODEL]
    def offline(*a,**k):raise OSError("offline")
    monkeypatch.setattr(b,"_remote",offline)
    assert [m["name"] for m in b._tags({})["models"]]==["qwen3:1.7b"]

def test_response_adapts_without_inventing_content(monkeypatch):
    monkeypatch.setattr(b,"_remote",lambda *a,**k:{"choices":[{"message":{"content":"Hello!"},"finish_reason":"stop"}],"usage":{"completion_tokens":2}})
    result=b._chat({},{"model":b.MODEL,"messages":[{"role":"user","content":"Hi"}]})
    assert result["message"]["content"]=="Hello!" and result["provider"]=="susu"

