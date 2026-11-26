"""General count/compound-output and presentation-state regression for KB Chat.

Never uses production Fuseki in the unit suite.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.question_answering.service import ConversationContext, QAResult
from src.question_answering.semantic_qa_v3 import SourceBackedV3QA
from src.question_answering.source_sentence_batch_v3 import (
    SentenceRequest, answer_sentence_request, answer_sentence_preference,
    parse_sentence_request, parse_sentence_preference,
)
from src.web.chat_context_v3 import context_to_metadata, restore_chat_context

GRAPH = "urn:alphamini:kb-v3:source:" + "a" * 64


def _word(n: int):
    return {
        "word": f"word{n}", "graph": GRAPH, "block": f"daaaaaaaa-p0045-b{n:04d}",
        "grade":"5", "volume":"1","page":"45", "kind":"vocabulary",
        "source_type":"verified_glossary_row",
    }


def _sentence(n: int):
    return {
        "kind": "usage_example", "word": f"word{n}",
        "label": f"I like word{n}.", "display_label": f"I like word{n}.",
        "graph": GRAPH, "block": f"daaaaaaaa-p0045-b{n:04d}",
        "grade":"5", "volume":"1","page":"45",
        "sentence_origin": "source_pdf",
        "source_type":"verified_source_block",
        "translation_vi":"Tôi thích nó.",
    }


@pytest.mark.parametrize("text,expected", [
    ("Lấy 5 từ và câu có dùng từ đó",5),
    ("lấy 7 từ và câu có từ đó",7),
    ("Lấy 3 từ vựng kèm câu ví dụ",3),
    ("Give 5 words with example sentences",5),
    ("Cho 12 từ vựng và 12 câu có chứa những từ đó",12),
    ("Lấy 5 từ và câu có dùng từ đó, chưa cần dịch",5),
])
def test_extract_compound_word_count_instead_of_default_ten(text, expected):
    req = parse_sentence_request(text, ConversationContext())
    assert req == SentenceRequest("combined", expected)


def test_compound_mismatch_is_explicit_not_silent():
    req=parse_sentence_request("Lấy 5 từ và 7 câu có từ đó", ConversationContext())
    assert req == SentenceRequest("conflicting",5)


def test_referent_sentence_request_is_not_resampled():
    ctx=ConversationContext(lexical_batch=[_word(i) for i in range(1,11)])
    req=parse_sentence_request("Lấy 10 câu có 10 từ vựng này đâu",ctx)
    assert req == SentenceRequest("previous",10)


def test_count_correction_is_contextual_and_changes_requested_amount():
    ctx=ConversationContext(
        sentence_last_mode="combined",
        lexical_batch=[_word(i) for i in range(1,11)],
        lexical_count=10, sentence_last_rows=[_sentence(i) for i in range(1,11)])
    assert parse_sentence_request("Lấy 5 từ không phải 10 từ",ctx) == SentenceRequest("correct",5)
    assert parse_sentence_request("Không phải 10 từ mà 7 từ",ctx) == SentenceRequest("correct",7)
    assert parse_sentence_request("Lấy 5 từ không phải 10 từ",ConversationContext()) is None
    service=SimpleNamespace(context=ctx)
    out=answer_sentence_request(service,"Lấy 5 từ không phải 10 từ",SentenceRequest("correct",5))
    assert out.error is None
    assert out.intent.intent=="GET_VOCAB_AND_SENTENCES"
    assert len(out.rows)==10
    assert [x["word"] for x in out.rows[5:]] == [f"word{i}" for i in range(1,6)]
    assert len(ctx.lexical_batch)==5 and ctx.lexical_count==5
    assert len(ctx.sentence_last_rows)==5
    assert "5/5 câu" in out.answer_text


@pytest.mark.parametrize("text,enabled", [
    ("Chưa cần dịch",False),
    ("không cần bản dịch",False),
    ("Bỏ phần dịch",False),
    ("Dịch các câu trên luôn",True),
])
def test_presentation_preference_recognized_separately(text,enabled):
    assert parse_sentence_preference(text) is enabled


@pytest.mark.parametrize("text",[
    "Dịch từ school sang tiếng Việt",
    "Lấy 7 từ và câu có từ đó",
    "Dịch đoạn văn trang 20",
])
def test_presentation_preference_never_steals_full_queries(text):
    assert parse_sentence_preference(text) is None


def test_no_translation_rerenders_same_verifiable_source_without_query():
    ctx=ConversationContext(
        sentence_last_mode="combined",lexical_batch=[_word(i) for i in range(1,4)],
        sentence_last_rows=[_sentence(i) for i in range(1,4)])
    service=SimpleNamespace(context=ctx)
    response=answer_sentence_preference(service,"Chưa cần dịch",False)
    assert response.error is None
    assert response.intent.intent=="SET_SENTENCE_PRESENTATION"
    assert len(response.rows)==3
    assert [r["word"] for r in response.rows]==["word1","word2","word3"]
    assert "Dịch:" not in response.answer_text
    assert "Nguồn: Lớp 5" in response.answer_text
    assert ctx.lexical_batch[0]["word"]=="word1"
    assert ctx.sentence_include_translation is False
    assert ctx.sentence_last_mode=="combined"


def test_context_round_trip_saves_presentation_and_verified_sentence_pointer():
    state=ConversationContext(
        lexical_batch=[dict(_word(1), word="apple")],lexical_count=1,
        sentence_last_mode="combined",
        sentence_last_rows=[dict(_sentence(1), word="apple")],
        sentence_include_translation=False)
    meta={"qa_context_v3":context_to_metadata(state)}
    restored=restore_chat_context([{"role":"assistant","meta":meta}])
    assert restored.sentence_include_translation is False
    assert restored.sentence_last_mode=="combined"
    assert len(restored.sentence_last_rows)==1
    assert restored.sentence_last_rows[0]["display_label"]=="I like word1."
    assert len(restored.lexical_batch)==1


def test_untrusted_history_source_pointer_is_dropped():
    state=ConversationContext(sentence_last_mode="corpus",
          sentence_last_rows=[dict(_sentence(1),graph="https://evil.example/graph")],
          sentence_include_translation=False)
    restored=restore_chat_context([{"role":"assistant",
                                   "meta":{"qa_context_v3":context_to_metadata(state)}}])
    assert restored.sentence_last_rows==[]
    assert restored.sentence_include_translation is False


@pytest.mark.parametrize("use_qwen3",[True,False])
def test_preference_intercept_never_calls_llm_or_source_fuseki(monkeypatch,use_qwen3):
    from src.question_answering import ontology_dynamic_qa, semantic_turn_v3
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_ENGINE","ollama")
    monkeypatch.setattr(ontology_dynamic_qa,"semantic_model_enabled",lambda: True)
    monkeypatch.setattr(semantic_turn_v3,"answer_semantic_turn",
                        lambda *a: (_ for _ in ()).throw(AssertionError("LLM invoked")))
    ctx=ConversationContext(
        sentence_last_mode="corpus",sentence_last_rows=[_sentence(1)])
    qa=SourceBackedV3QA(fuseki_client=MagicMock(),context=ctx)
    qa.qwen3_enabled=use_qwen3
    response=qa.ask("Chưa cần dịch")
    assert response.intent.intent=="SET_SENTENCE_PRESENTATION"
    assert "Dịch:" not in response.answer_text
    assert ctx.sentence_include_translation is False
    assert getattr(qa,"qwen3_called",False) is False
    qa.fuseki.query.assert_not_called()


def test_out_of_range_and_missing_source_are_not_turned_into_ten():
    assert parse_sentence_request("Lấy 21 từ và câu có từ đó",ConversationContext()) == SentenceRequest("invalid",21)
    assert parse_sentence_request("Lấy 5 câu có các từ đó",ConversationContext()) == SentenceRequest("missing",5)
