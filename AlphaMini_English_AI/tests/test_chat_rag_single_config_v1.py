"""Chat RAG obeys the one E5 runtime config even without shell activation."""
from pathlib import Path

from src.rag.embedding_config import active_embedder_name
from src.web import chat_rag_bridge as bridge


def test_chat_uses_runtime_e5_from_yaml_without_shell_activation(monkeypatch):
    monkeypatch.delenv("ALPHAMINI_RAG_EMBEDDER", raising=False)
    assert active_embedder_name() == "e5"
    requested = []

    class FakeService:
        def __init__(self, *, reader, embedder):
            self.embedder = embedder

        def search(self, question, *, grade, volume, unit, top_k):
            return []  # no passage: tests only which model would be used

    monkeypatch.setattr(bridge, "resolve_verified_unit", lambda *a, **kw: (3, 1, 9))
    monkeypatch.setattr(bridge, "KBBackedRagService", FakeService)
    monkeypatch.setattr(
        bridge, "configured_embedder",
        lambda name: requested.append(name) or object(),
    )
    result = bridge.fuse_chat_rag(
        "Unit 9 lớp 3 tập 1 có gì?",
        kb_answer="Đáp án có nguồn", kb_error=None,
        kb_intent="GET_VOCAB", analysis_mode="hybrid_auto",
        selected_graph=None, mode="auto", reader=object(),
    )
    assert requested == ["e5"]
    assert result.answer_text == "Đáp án có nguồn"
    assert result.telemetry["status"] == "no_matching_passage"


def test_no_hash_environment_fallback_in_chat_source():
    file = Path(bridge.__file__)
    src = file.read_text(encoding="utf8")
    assert src.count("configured_embedder(active_embedder_name())") == 2
    assert 'getenv("ALPHAMINI_RAG_EMBEDDER", "hash")' not in src
