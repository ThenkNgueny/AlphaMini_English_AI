"""Regression: extended context for normal web tutoring, no robot or source changes."""
from unittest.mock import patch
from src.web import chat_tutor_conversation_v1 as tutor


def _pair(i):
    return [
        {"role": "user", "content": f"I like topic {i} " + "x" * 300},
        {"role": "assistant", "content": f"Question {i}?" + "y" * 500,
         "meta": {"intent": "TUTOR_CONVERSATION",
                  "route": "local_tutor_conversation",
                  "coverage": {"tutor_mode": "practice"}}},
    ]


def test_sixty_four_pairs_preserved_and_ordered():
    messages = sum((_pair(i) for i in range(70)), [])
    active, recent = tutor.memory(messages)
    assert active and len(recent) == 128
    assert "topic 6" in recent[0]["content"]
    assert "topic 69" in recent[-2]["content"]
    assert len(recent[0]["content"]) > 250
    assert len(recent[1]["content"]) > 420


def test_source_boundary_stops_memory():
    messages = _pair(1) + [
        {"role": "user", "content": "Unit 1"},
        {"role": "assistant", "content": "Textbook answer",
         "meta": {"intent": "GET_UNIT", "route": "verified_source"}},
    ] + _pair(2)
    active, recent = tutor.memory(messages)
    assert active and len(recent) == 2
    assert "topic 2" in recent[0]["content"]


def test_ollama_uses_eight_k_context_for_web_tutor():
    captured = {}
    def fake(model, messages, schema, **kwargs):
        captured.update(kwargs)
        captured["messages"] = messages
        return {"reply_vi": "Chào bạn, mình cùng luyện tiếng Anh nhé."}
    with patch("src.llm.manager.generate_local_json", side_effect=fake):
        answer, telemetry = tutor.reply(
            "social", "Xin chào", [{"role": "user", "content": "Hello"}],
            enabled=True)
    assert telemetry["used"] and answer
    assert captured["context"] == 8192
    assert captured["timeout"] == 20
    assert len(captured["messages"]) == 3


def test_practice_uses_all_available_recent_learner_turns():
    captured = {}
    def fake(model, messages, schema, **kwargs):
        captured["payload"] = messages[-1]["content"]
        return {"practice_en": "What sport do you like?", "practice_vi": "Bạn thích môn thể thao nào?"}
    recent = [{"role": "user", "content": f"I like sport {i}"} for i in range(12)]
    with patch("src.llm.manager.generate_local_json", side_effect=fake):
        tutor.reply("practice", "I like sports", recent, enabled=True)
    import json
    payload = json.loads(captured["payload"])
    assert len(payload["recent_learner_turns"]) == 12
    assert payload["recent_learner_turns"][0] == "I like sport 0"

def test_dynamic_context_and_memory_budget(monkeypatch):
    monkeypatch.setenv("ALPHAMINI_TUTOR_MAX_CONTEXT","40960")
    ordinary=[{"role":"user","content":"Hello!"}]
    assert tutor._context_for(ordinary)==8192
    bigger=[{"role":"user","content":"a "*9000}]
    assert tutor._context_for(bigger)==16384
    huge=[{"role":"user","content":"b "*80000}]
    assert tutor._context_for(huge)==40960
    recent=[]
    for i in range(64):
        recent.extend([{"role":"user","content":("My name is Minh. " if i==0 else "")+("filler "*600)},
                       {"role":"assistant","content":"reply "*600}])
    selected=tutor.history_plan("What's my name?",recent)
    assert any("My name is Minh" in m["content"] for m in selected)
    assert selected[-1]==recent[-1]
    assert len(selected)%2==0
    assert tutor._context_for(selected)<=40960


def test_recall_context_raw_user_only_and_keeps_correction():
    recent=[{"role":"user","content":"I like football."},
            {"role":"assistant","content":"You like tennis."},
            {"role":"user","content":"Actually I prefer swimming."}]
    hint=tutor.recall_context("What do I like?",recent)
    assert "swimming" in hint["content"] and "football" not in hint["content"]
    assert "tennis" not in hint["content"]
