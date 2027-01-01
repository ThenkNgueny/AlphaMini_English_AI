"""Web pronunciation sample validation without invoking the voice engine."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from src.web import pronunciation_sample as voice
from src.web import routes_pronunciation as routes

@pytest.mark.parametrize("text,expected", [
    ("making models.", "making models"),
    ("I’m here (now).", "i'm here now"),
    ("free-time", "free time"),
])
def test_normalize_sample(text,expected):
    assert voice.normalize_sample_text(text)==expected

@pytest.mark.parametrize("text", ["", "a "*13, "x"*36, "hello=world", "123", "你好", "https://a.test", "a"*161])
def test_sample_validation_rejects_unbounded_or_non_english(text):
    with pytest.raises(ValueError):
        voice.normalize_sample_text(text)

def _client():
    app=FastAPI()
    app.include_router(routes.router)
    return TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",55000))

def test_loopback_sample_response_and_guards(monkeypatch):
    calls=[]
    def render(word):
        calls.append(word)
        return b"RIFFsampleWAVE"
    monkeypatch.setattr(routes,"sample_wav",render)
    with _client() as client:
        response=client.get("/api/pronunciation/sample",params={"word":"think"})
        assert response.status_code==200
        assert response.headers["content-type"]=="audio/wav"
        assert response.headers["cache-control"]=="no-store"
        assert response.content==b"RIFFsampleWAVE"
        for headers in (
            {"host":"not-local"},
            {"origin":"https://untrusted.example"},
            {"sec-fetch-site":"cross-site"},
        ):
            assert client.get("/api/pronunciation/sample",params={"word":"think"},headers=headers).status_code==403
    assert calls==["think"]

def test_sample_rejects_invalid_input_without_synthesis(monkeypatch):
    monkeypatch.setattr(voice,"_render",lambda text: pytest.fail("Unexpected voice engine invocation"))
    with _client() as client:
        assert client.get("/api/pronunciation/sample",params={"word":"hello123"}).status_code==422

def test_sample_reports_offline_voice_unavailable(monkeypatch):
    def fail(word):raise RuntimeError("Chưa có giọng Anh-Mỹ ngoại tuyến")
    monkeypatch.setattr(routes,"sample_wav",fail)
    with _client() as client:
        assert client.get("/api/pronunciation/sample",params={"word":"think"}).status_code==503
