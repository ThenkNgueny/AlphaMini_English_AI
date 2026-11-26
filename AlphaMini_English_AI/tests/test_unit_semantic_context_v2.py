"""Semantic main-context tests: sourced teacher-facing context for any Unit."""
from pathlib import Path

import pytest

from src.question_answering.unit_understanding_v1 import build_unit_profile, persist_unit_profile
from src.question_answering.unit_semantic_context_v2 import (
    CONTEXT_SCHEMA, _example_candidates, _verify_proposal, enrich_main_context,
)
from tests.test_unit_understanding_v1 import _chosen, _rows, _row


def _profile():
    return build_unit_profile(_chosen(), _rows())


def test_default_topic_context_is_not_only_unit_title():
    p = _profile()
    ctx = p["main_context"]
    assert ctx["schema"] == CONTEXT_SCHEMA
    assert ctx["topic_en"] == p["title"]
    assert ctx["topic_vi"] == "Lớp học của chúng em"
    assert ctx["topic_translation_status"] == "generic_lexicon_composition_needs_review"
    assert "học sinh luyện" in ctx["summary_vi"]
    assert "Hỏi người khác có" in ctx["summary_vi"].capitalize() or "hỏi người khác có" in ctx["summary_vi"]
    assert "book" in ctx["summary_vi"] or "chair" in ctx["summary_vi"]
    assert len(ctx["evidence"]) >= 2
    assert all(x["graph"] == p["source_graph"] for x in ctx["evidence"])
    assert len(ctx["lesson_contexts"]) == 3
    assert all(lesson["overview_vi"] and lesson["evidence"]
               for lesson in ctx["lesson_contexts"])


def _model_answer(profile):
    return {
        "topic_vi": "Đồ dùng trong lớp học",
        "summary_vi": (
            "Học sinh học cách hỏi người khác có những quyển sách nào "
            "và hỏi về số lượng sách qua các mẫu câu trong bài."
        ),
        "evidence_ids": [1, 2],
        "focus_codes": ["ask_possession", "ask_quantity"],
    }


def test_typed_semantic_proposal_uses_only_sourced_ids_and_known_goals():
    p = _profile()
    candidates = _example_candidates(p)
    assert len(candidates) >= 2
    valid = _verify_proposal(p, candidates, _model_answer(p))
    assert valid["topic_vi"] == "Lớp học của chúng em"
    assert valid["status"] == "model_candidate_with_verified_references"
    assert valid["review_status"] == "needs_educator_review"
    assert all(e in [r for c in candidates for r in c["evidence"]]
               for e in valid["evidence"])
    assert all(x["function_code"] in ("ask_possession", "ask_quantity")
               for x in valid["focus"])
    assert valid["lesson_contexts"] == p["main_context"]["lesson_contexts"]


@pytest.mark.parametrize("patch", [
    {"topic_vi": "nội dung học sinh được học NỘI DUNG GÌ của chủ đề đó"},
    {"topic_vi": "Unit Our classroom"},
    {"topic_vi": "My classroom"},
    {"evidence_ids": [1, 999]},
    {"evidence_ids": [1, 1]},
    {"evidence_ids": [1]},
    {"focus_codes": ["invented_goal"]},
    {"focus_codes": []},
    {"summary_vi": "Không có đủ từ ngữ"},
])
def test_bad_semantic_proposals_never_replace_grounded_fallback(patch):
    p = _profile()
    candidate = _model_answer(p)
    candidate.update(patch)
    with pytest.raises(ValueError):
        _verify_proposal(p, _example_candidates(p), candidate)


def test_llm_failure_falls_back_without_hallucinations(monkeypatch, tmp_path):
    p = _profile()
    def offline(*args, **kwargs):
        raise TimeoutError("Model offline")
    monkeypatch.setattr(
        "src.question_answering.unit_semantic_context_v2._model_proposal",
        offline,
    )
    enriched = enrich_main_context(p, use_model=True, cache_root=tmp_path)
    ctx = enriched["main_context"]
    assert ctx["status"] == "source_pattern_inference_model_unavailable"
    assert ctx["model_attempted"] is True
    assert ctx["topic_vi"] == "Lớp học của chúng em"
    assert ctx["focus"]
    assert all(p["source_graph"] == e["graph"] for e in ctx["evidence"])


def test_cached_context_reused_only_with_same_source_hash(monkeypatch, tmp_path):
    calls = []
    def local_model(profile, candidates):
        calls.append(profile["content_sha256"])
        return _model_answer(profile)
    monkeypatch.setattr(
        "src.question_answering.unit_semantic_context_v2._model_proposal",
        local_model,
    )
    p = enrich_main_context(_profile(), cache_root=tmp_path)
    assert p["main_context"]["topic_vi"] == "Lớp học của chúng em"
    persist_unit_profile(p, tmp_path)
    again = enrich_main_context(_profile(), cache_root=tmp_path)
    assert again["main_context"] == p["main_context"]
    assert len(calls) == 1

    altered = _rows()
    altered.append(_row(35, 11, "Do you have any pens?", "dialogue"))
    modified = build_unit_profile(_chosen(), altered)
    assert modified["content_sha256"] != p["content_sha256"]
    result = enrich_main_context(modified, cache_root=tmp_path)
    assert len(calls) == 2
    assert result["main_context"]["topic_vi"] == "Lớp học của chúng em"


def test_local_only_model_endpoint(monkeypatch):
    from src.question_answering.unit_semantic_context_v2 import _local_endpoint
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_BASE_URL", "https://example.org/v1")
    with pytest.raises(ValueError):
        _local_endpoint()
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_BASE_URL", "http://127.0.0.1:11435/v1")
    assert _local_endpoint() == "http://127.0.0.1:11435/api/chat"
