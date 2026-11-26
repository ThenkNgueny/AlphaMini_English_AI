"""Regression for Chat NLP combining KB answer and KB-backed RAG evidence.

No PDF re-ingestion, no writes to Fuseki, no invented meaning/IPA.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from src.web.chat_rag_bridge import resolve_verified_unit, fuse_chat_rag
from src.rag.kb_service import KBBackedRagService
from src.rag.e5_embedder import configured_embedder


def _service(tmp_path: Path):
    service = KBBackedRagService(rag_root=tmp_path / "rag")
    service.sync_from_kb(6, 2, unit=11)
    return service


def test_verified_scope_infers_unique_volume_from_kb_not_from_guess():
    assert resolve_verified_unit("Lớp 6 Unit 11 có các chủ đề gì?") == (6, 2, 11)
    assert resolve_verified_unit("Global Success lớp 3 Unit 1") == (3, 1, 1)
    assert resolve_verified_unit("Lớp 6 tập 2 Unit 11") == (6, 2, 11)
    assert resolve_verified_unit("Lớp 6 tập 1 Unit 11") is None
    assert resolve_verified_unit("Lớp 6 Unit 11 và lớp 7 Unit 11") is None
    assert resolve_verified_unit("Unit 11 không rõ lớp") is None
    sha = "eaaaf74bc013a0c46be4b1705b4a5c10da98447e68b639a32e1934ed12e762d3"
    assert resolve_verified_unit("Lớp 6 Unit 11", selected_graph="urn:alphamini:kb-v3:source:"+sha) == (6, 2, 11)
    assert resolve_verified_unit("Lớp 6 Unit 11", selected_graph="urn:alphamini:kb-v3:source:"+"0"*64) is None


def test_chat_augments_unit_content_with_direct_cited_rag_text(tmp_path):
    service = _service(tmp_path)
    original = "KB: Unit 11 là Our Greener World."
    report = fuse_chat_rag(
        "Unit 11 lớp 6 tập 2: The three Rs stand for Reduce Reuse Recycle?",
        kb_answer=original, kb_error=None, kb_intent="GET_UNIT_INFO",
        analysis_mode="hybrid_auto", selected_graph=None,
        rag_service=service,
    )
    assert report.telemetry["status"] == "retrieved", report.telemetry
    assert report.telemetry["hits"] >= 1
    assert report.telemetry["added_to_answer"] is True
    assert report.answer_text.startswith(original)
    assert "Đoạn sách liên quan" in report.answer_text
    assert "trang PDF" in report.answer_text
    assert report.evidence
    for ev in report.evidence:
        raw = ev["raw"]
        assert raw["source"] == "rag_kb_verified_scope"
        assert raw["source_sha256"] == "eaaaf74bc013a0c46be4b1705b4a5c10da98447e68b639a32e1934ed12e762d3"
        assert (raw["grade"],raw["volume"],raw["unit"]) == (6,2,11)
        assert raw["source_block_ids"]
        assert 50 <= raw["page"] <= 59
        assert raw["lexical_match"] is True


def test_chat_keeps_kb_meaning_and_ipa_without_rag_claims(tmp_path):
    service = _service(tmp_path)
    original = "KB đã xác minh: recycle có nghĩa là tái chế."
    result = fuse_chat_rag(
        "Unit 11 lớp 6 tập 2: recycle nghĩa là gì?",
        kb_answer=original, kb_error=None, kb_intent="GET_VOCAB_MEANING",
        analysis_mode="hybrid_auto", selected_graph=None,
        rag_service=service,
    )
    assert result.answer_text == original
    assert result.telemetry["added_to_answer"] is False
    assert all(h["raw"]["unit"] == 11 for h in result.evidence)


def test_kb_only_optout_and_ambiguous_scope_never_append(tmp_path):
    service = _service(tmp_path)
    kwargs = dict(
        kb_answer="Câu trả lời đã được KB kiểm chứng",
        kb_error=None, kb_intent="GET_UNIT_INFO",
        analysis_mode="hybrid_auto", selected_graph=None,
        rag_service=service,
    )
    q = "Unit 11 lớp 6: Reduce Reuse Recycle"
    for changes in (
        dict(mode="off"),
        dict(analysis_mode="kb_only"),
        dict(kb_error="KB not ready"),
        dict(selected_graph="urn:alphamini:kb-v3:source:"+"c"*64),
    ):
        result = fuse_chat_rag(q, **(kwargs | changes))
        assert result.answer_text == kwargs["kb_answer"]
        assert not result.evidence
    ambiguous = fuse_chat_rag(
        "Unit 11 nói về những gì?", **kwargs,
    )
    assert ambiguous.telemetry["status"] == "unresolved_kb_scope"
    assert not ambiguous.evidence


def test_no_semantic_e5_claim_or_fallback_without_weights(monkeypatch, tmp_path):
    monkeypatch.setenv("ALPHAMINI_E5_MODEL_PATH", str(tmp_path / "missing-e5"))
    with pytest.raises(RuntimeError, match="Thiếu model E5 cục bộ"):
        configured_embedder("e5")
    assert configured_embedder("hash").dim == 256


def test_vietnamese_unit_question_uses_only_verified_kb_title(tmp_path):
    service = _service(tmp_path)
    result = fuse_chat_rag(
        "Unit 11 lớp 6 dạy về gì?",
        kb_answer="KB: Our Greener World.", kb_error=None,
        kb_intent="GET_UNIT_INFO", analysis_mode="hybrid_auto",
        selected_graph=None, rag_service=service,
    )
    assert result.telemetry["status"] == "retrieved", result.telemetry
    assert result.telemetry.get("expanded_with_kb_title") is True
    assert result.evidence
    assert result.telemetry["added_to_answer"] is True
    assert all(ev["raw"]["unit"] == 11 for ev in result.evidence)


def test_a_changed_embedding_signature_invalidates_reused_index(tmp_path):
    from src.rag.embedder import HashBagEmbedder

    class SignedEmbedder(HashBagEmbedder):
        def __init__(self, signature):
            super().__init__()
            self.model_signature = signature

    root = tmp_path / "rag"
    initial = KBBackedRagService(rag_root=root,embedder=SignedEmbedder("rev-one"))
    first = initial.sync_from_kb(6, 2, unit=11)
    assert first.embedded > 0
    same = initial.sync_from_kb(6, 2, unit=11)
    assert same.embedded == 0
    changed = KBBackedRagService(rag_root=root,embedder=SignedEmbedder("rev-two"))
    with pytest.raises(ValueError, match="không tương thích"):
        changed.search("recycle",grade=6,volume=2,unit=11)
    rebuilt = changed.sync_from_kb(6, 2, unit=11)
    assert rebuilt.embedded == first.chunks


def test_ontology_missing_record_does_not_hide_existing_kb_source(tmp_path):
    service = _service(tmp_path)
    report = fuse_chat_rag(
        "Unit 11 lớp 6 tập 2: The three Rs stand for Reduce Reuse Recycle?",
        kb_answer="Unit 11: KB chưa có dữ liệu cho Unit này.",
        kb_error=None, kb_intent="GET_UNIT_INFO",
        analysis_mode="hybrid_auto", selected_graph=None,
        rag_service=service,
    )
    assert report.telemetry["status"] == "retrieved"
    assert report.telemetry["kb_ontology_gap"] is True
    assert "Đã tìm thấy văn bản nguồn KB" in report.answer_text
    assert "Truy vấn ontology/Fuseki hiện chưa xác nhận" in report.answer_text
    assert "chưa có dữ liệu cho Unit này" not in report.answer_text
    assert "our greener world" in report.answer_text.casefold()
    assert report.evidence and report.telemetry["added_to_answer"]
