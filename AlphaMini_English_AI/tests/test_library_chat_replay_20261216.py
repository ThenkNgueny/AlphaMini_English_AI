"""Library replay must stay inside the same active source and session."""
import pytest

from fastapi.testclient import TestClient
from src.ontology import learning_library_v1 as library
from src.web import db
from src.web.app import app

BOOK = "a" * 64
OTHER = "b" * 64
REPEAT = "Nhắc lại câu trả lời vừa rồi"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", tmp_path / "chat.sqlite")
    release = {"id": "release-1"}
    calls = []
    def ask(sha, question, *, kb, rag):
        calls.append((sha, question, kb, rag))
        assert question != REPEAT, "Replay must never invoke retrieval"
        row = {"text": "Feedback improves learning.", "page": 3, "block": "block-3",
               "source_sha256": sha, "release_id": release["id"],
               "needs_review": False, "kb_match": kb,
               "rag_match": rag}
        return {"domain_name": "Pedagogy", "filename": "book.pdf",
                "processed_pages": [3], "total_pages": 4, "rows": [row],
                "release_id": release["id"], "kb_count": int(kb),
                "rag_count": int(rag), "sparql_query": "SPARQL" if kb else None}
    monkeypatch.setattr(library, "ask", ask)
    monkeypatch.setattr(library, "active_release_id", lambda sha: release["id"])
    with TestClient(app) as c:
        yield c, release, calls


def post(c, question, *, sid="test-library-1", book=BOOK, rag=True):
    return c.post("/api/chat", json={"question": question, "session_id": sid,
                  "library_source": book, "kb_enabled": True, "rag_enabled": rag})


def test_replay_is_verbatim_with_same_citations_and_no_retrieval(client):
    c, _, calls = client
    first = post(c, "Tìm feedback").json()
    assert first["route"] == "isolated_library"
    replay = post(c, REPEAT).json()
    assert replay["route"] == "isolated_library_replay"
    assert replay["answer_text"] == first["answer_text"]
    assert replay["evidence"] == first["evidence"]
    assert replay["sparql_query"] is None
    assert len(calls) == 1


@pytest.mark.parametrize("change", ["session","book","mode","release","unavailable"])
def test_replay_fails_closed_on_scope_or_release_change(client, monkeypatch, change):
    c, release, calls = client
    assert post(c, "Tìm feedback").json()["evidence"]
    kwargs = {}
    if change == "session": kwargs["sid"] = "test-library-2"
    if change == "book": kwargs["book"] = OTHER
    if change == "mode": kwargs["rag"] = False
    if change == "release": release["id"] = "release-2"
    if change == "unavailable":
        def unavailable(sha):
            raise ValueError("Release unavailable")
        monkeypatch.setattr(library, "active_release_id", unavailable)
    result = post(c, REPEAT, **kwargs)
    assert len(calls) == 1
    if change == "unavailable":
        assert result.status_code == 409
    else:
        assert result.status_code == 200
        assert result.json()["route"] == "replay_without_verified_answer"
        assert not result.json()["evidence"]
        assert "Feedback improves learning." not in result.json()["answer_text"]
