"""Qwen3-0.6B local planner: KB-only, loopback, JSON, source-backed fallback."""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.question_answering import local_llm_v3 as local
from src.question_answering.ontology_dynamic_qa import OntologyRegistry
from src.question_answering.service import ConversationContext
from src.question_answering.semantic_qa_v3 import SourceBackedV3QA


def test_ontology_schema_compaction_is_data_driven():
    schema = OntologyRegistry()
    compact = local.compact_ontology_schema(schema)
    verbose = schema.description()
    assert len(compact["classes"]) == len(verbose["classes"])
    assert len(compact["relations"]) == len(verbose["object_properties"])
    assert len(compact["attributes"]) == len(verbose["value_properties"])
    assert "SourceBlock" in compact["classes"]
    assert len(json.dumps(compact)) < len(json.dumps(verbose))


@pytest.mark.parametrize("root", [
    "http://127.0.0.1:11434", "http://localhost:11434/v1",
])
def test_local_endpoint_only_accepts_loopback(root):
    assert local._local_endpoint(root).endswith("/api/chat")


@pytest.mark.parametrize("bad", [
    "http://example.com:11434",
    "https://example.com",
    "http://localhost:11434/any/other/path",
    "http://user:password@localhost:11434",
    "http://127.0.0.1:11434/v1?x=1",
    "file:///etc/passwd",
])
def test_local_endpoint_rejects_untrusted_remote_or_url(bad):
    with pytest.raises(ValueError):
        local._local_endpoint(bad)


def test_local_ollama_json_request_never_returns_model_answer_as_facts(monkeypatch):
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_MODEL", "qwen3:0.6b")
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_BASE_URL",
                       "http://127.0.0.1:11434/v1")
    calls = []

    class StubResponse:
        def __enter__(self):return self
        def __exit__(self, *_):pass
        def read(self, n):
            return json.dumps({"message": {"content": json.dumps({
                "route":"vocabulary", "status":"query","inherit":False,
                "updates":{"mode":"sample","count":5,"initial":"g"}
            })}}).encode()

    def fake_open(req, timeout):
        calls.append((req, timeout))
        return StubResponse()

    monkeypatch.setattr(local, "urlopen", fake_open)
    result=local.query_local_planner("Cho tôi năm từ vựng từ G",
                                     OntologyRegistry(), ConversationContext())
    assert result["route"]=="vocabulary"
    assert len(calls)==1
    body=json.loads(calls[0][0].data)
    assert body["model"]=="qwen3:0.6b"
    assert body["think"] is False
    assert body["stream"] is False
    assert body["format"]=="json"
    assert body["options"]["num_ctx"] <= 8192
    assert "vocabulary" in body["messages"][0]["content"].lower()
    assert calls[0][0].full_url=="http://127.0.0.1:11434/api/chat"
    assert "sparql" not in str(result).lower()


def test_local_model_does_not_confuse_stray_code_with_source_facts(monkeypatch):
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_MODEL", "qwen3:0.6b")
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_BASE_URL",
                       "http://127.0.0.1:11434/v1")

    class Response:
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def read(self,n):
            return json.dumps({"message": {"content":
                         "<think>fabricated reasoning</think>\n{}"}}).encode()
    monkeypatch.setattr(local, "urlopen", lambda *_args,**_kwargs: Response())
    with pytest.raises(ValueError):
        local.query_local_planner("any query", OntologyRegistry(), None)


def test_known_source_vocabulary_query_bypasses_tiny_model(monkeypatch):
    from src.question_answering import ontology_dynamic_qa
    from src.question_answering import semantic_turn_v3

    monkeypatch.setattr(ontology_dynamic_qa, "semantic_model_enabled",
                        lambda: True)
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_ENGINE", "ollama")
    monkeypatch.setattr(semantic_turn_v3, "answer_semantic_turn",
                        lambda *args: (_ for _ in ()).throw(
                            AssertionError("Known KB query should not call tiny model")
                        ))
    # Dynamic source-backed route is exercised with a fake source executor,
    # never with production Fuseki in unit tests.
    from src.question_answering import vocabulary_sequence_v3
    marker=object()
    monkeypatch.setattr(vocabulary_sequence_v3,"answer_vocabulary_sequence",
                        lambda *_args: marker)
    service = SourceBackedV3QA(fuseki_client=MagicMock(),
                                context=ConversationContext())
    assert service.ask("Lấy 5 từ bắt đầu bằng chữ G") is marker


def test_ui_status_probes_model_not_merely_env(monkeypatch):
    from src.web import routes_chat
    from src.question_answering import ontology_dynamic_qa
    monkeypatch.setattr(ontology_dynamic_qa,"semantic_model_enabled",
                        lambda: True)
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_ENGINE","ollama")
    monkeypatch.setattr(local,"local_model_status",lambda: {
        "model":"qwen3:0.6b", "model_connected":True,"provider":"ollama"
    })
    status=routes_chat.api_chat_understanding_status()
    assert status["engine"] == "kb_hybrid_local"
    assert status["model_connected"] is True
    assert status["model"]=="qwen3:0.6b"
    assert status["provider"]=="ollama"
    assert status["read_only"] is True
