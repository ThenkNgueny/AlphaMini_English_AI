"""Grade 9 Unit 9 Glossary continuation and native typed RAG provenance.

All checks are read-only: real KB Dataset and reviewed overlay, no Fuseki
publication, no PDF ingestion, no internet or cloud LLM.
"""
from __future__ import annotations

import json
from pathlib import Path

from src.question_answering.source_glossary_v3 import glossary_rows_for_term
from src.question_answering.unit_lexical_facets_v1 import (
    _wordlist_unit_assignments, unit_wordlist_terms,
)
from src.question_answering.unit_understanding_v1 import render_unit_profile_compact
from src.rag.pipeline_adapter import run_rag_from_kb


SHA = "481abaf85a3e039affa2a234c50ccd3d61e1e25dc9aadeee15b40844b2e67ab8"
GRAPH = "urn:alphamini:kb-v3:source:" + SHA


def _kb():
    return json.loads(
        (Path("data/datasets") / ("ds-" + SHA[:16]) / "dataset.json")
        .read_text(encoding="utf8")
    )


def _unit():
    return json.loads(
        (Path("data/working/unit_profiles_v1") / SHA / "unit-09.json")
        .read_text(encoding="utf8")
    )


def test_continuation_glossary_page_missing_header_is_recovered_safely():
    dataset = _kb()
    page138 = next(p for p in dataset["pages"] if p["page_number"] == 138)
    assert not any("glossary" in str(b.get("normalized_text", "")).casefold()
                   for b in page138["blocks"])
    rows = glossary_rows_for_term(dataset, None, grade=9, volume=1)
    assert sum(r.page == 138 for r in rows) >= 40
    assigned = _wordlist_unit_assignments(dataset, rows)
    grade9 = [
        r for r in rows if r.page == 138 and assigned.get((
            r.page, next((bid for kind, bid, _ in r.parts if kind == "headword"), "")
        )) == 9
    ]
    assert len(grade9) >= 16
    assert "mean" in {r.word.casefold().split(" (")[0] for r in grade9}
    assert all(r.source_sha256 == SHA for r in grade9)


def test_source_image_checked_wordlist_provenance_and_ipa():
    words = unit_wordlist_terms(_unit(), maximum=50)
    assert len(words) >= 18
    assert len([w for w in words if w.get("meaning_vi")]) >= 18
    assert len([w for w in words if w.get("ipa")]) >= 11
    by_word = {w["word"]: w for w in words}
    assert "ben ving" not in by_word
    for word, meaning, ipa in [
        ("bilingual", "sử dụng được hai ngôn ngữ", "/baɪˈlɪŋɡwəl/"),
        ("mean", "nghĩa là", "/miːn/"),
        ("fluent", "trôi chảy; thành thạo", "/ˈfluːənt/"),
        ("consist", "bao gồm", "/kənˈsɪst/"),
    ]:
        row = by_word[word]
        assert row["meaning_vi"] == meaning
        assert row["ipa"] == ipa
        assert row["source_status"] == "pdf_image_checked"
        assert row["source"]["graph"] == GRAPH
        assert row["wordlist_page"] == 138
        assert len(row["source_block_ids"]) >= 2
        assert row["source"]["block"] in row["source_block_ids"]
    assert by_word["exchange student"]["ipa"] is None


def test_unit_overview_has_meaning_ipa_and_source_grounded_syllabus():
    answer, evidence = render_unit_profile_compact(_unit(), use_model=False)
    assert "**Unit 9 – WORLD ENGLISHES**" in answer
    assert "**mean** — nghĩa là — /miːn/" in answer
    assert "**bilingual** — sử dụng được hai ngôn ngữ — /baɪˈlɪŋɡwəl/" in answer
    assert "Wordlist trang 138" in answer
    assert "**Các phần học theo sách:**" in answer
    assert "**Trọng tâm bài học:** Tìm hiểu và thực hành các nội dung về nghĩa là" not in answer
    assert "/miːn/" in answer
    assert evidence


def test_native_rag_vocabulary_bilingual_reads_typed_kb_glossary():
    result = run_rag_from_kb(
        "Unit 9 lớp 9 từ bilingual nghĩa là gì và phiên âm?", top_k=5
    )
    assert result.status == "answered" and result.intent == "vocabulary"
    assert result.retrieval_trace["route"] == "kb_typed_glossary_source_image_checked"
    assert result.retrieval_trace["embedding_executed"] is False
    assert "sử dụng được hai ngôn ngữ" in result.answer
    assert "/baɪˈlɪŋɡwəl/" in result.answer
    assert len(result.sources) == 1
    e = result.sources[0]
    assert e["english"] == "bilingual" and e["pdf_page"] == 138
    assert e["source_graph"] == GRAPH
    assert e["source_sha256"] == SHA
    assert len(e["source_block_ids"]) >= 2
    assert e["verification_status"] == "kb_canonical_text_not_teacher_approved"
    assert e["evidence_role"] == "glossary_image_checked_not_teacher_approved"


def test_native_rag_unit_vocab_and_fail_closed_for_unverified_term():
    result = run_rag_from_kb("Từ vựng Unit 9 lớp 9", top_k=8)
    assert result.status == "answered"
    assert result.intent == "unit_vocabulary"
    assert result.sources
    assert all(s["source_sha256"] == SHA
               and s["evidence_role"] == "glossary_image_checked_not_teacher_approved"
               and s["vietnamese"] for s in result.sources)
    missing = run_rag_from_kb(
        "Unit 9 lớp 9 từ language nghĩa là gì và phiên âm?", top_k=5
    )
    assert missing.status != "answered"
    assert not missing.sources


def test_image_checked_meaning_with_missing_ipa_still_searchable():
    result = run_rag_from_kb(
        "Unit 9 lớp 9 từ exchange student nghĩa là gì và phiên âm?"
    )
    assert result.status == "answered"
    assert len(result.sources) == 1
    src = result.sources[0]
    assert src["english"] == "exchange student"
    assert src["vietnamese"] == "học sinh trao đổi"
    assert src["ipa"] is None
    assert "IPA chưa đối chiếu" in result.answer
    assert src["pdf_page"] == 138


def test_glossary_continuation_does_not_borrow_grade9_wordlist_for_grade3():
    result = run_rag_from_kb(
        "Unit 3 lớp 3 từ bilingual nghĩa là gì và phiên âm?"
    )
    assert not any(s.get("source_sha256") == SHA for s in result.sources)
