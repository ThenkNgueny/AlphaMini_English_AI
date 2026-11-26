"""Regression: KB source scope wins over RAG retrieval order across all books/units."""
from __future__ import annotations

from types import SimpleNamespace

from src.web.grounded_composer import select_rag_examples, compose_answer


def _rag_source(sha, grade, unit, text, page, volume=1):
    graph="urn:alphamini:kb-v3:source:"+sha
    return {
        "source_type":"kb_canonical_source_block",
        "verification_status":"kb_canonical_text_not_teacher_approved",
        "source_sha256":sha,"source_graph":graph,
        "document_id":"ds-"+sha[:16],
        "source_block_ids":[f"d{sha[:24]}-p{page:04d}-b0001"],
        "grade":grade,"volume":volume,"unit_number":unit,"pdf_page":page,
        "excerpt":text,"citation":f"PDF-p{page}",
    }


def _evidence(sha,grade,unit,volume=1):
    return [{"raw":{
        "graph":"urn:alphamini:kb-v3:source:"+sha,
        "source_type":"verified_source_block",
        "grade":str(grade),"volume":str(volume),"unit_number":str(unit),
    }}]


def test_earlier_wrong_book_hit_cannot_lock_out_later_correct_book_evidence():
    wrong_sha="a"*64
    right_sha="b"*64
    rag=SimpleNamespace(status="answered",intent="curriculum",sources=[
        _rag_source(wrong_sha,7,4,"He lives in the countryside.",42),
        _rag_source(right_sha,2,3,"This is my bag.",15),
    ])
    evidence,reason=select_rag_examples(
        rag,kb_answer="**Unit 3 – At the market**",
        kb_evidence=_evidence(right_sha,2,3),
    )
    assert reason=="added"
    assert len(evidence)==1
    assert evidence[0]["source_graph"].endswith(right_sha)
    assert evidence[0]["quote"]=="This is my bag."


def test_wrong_unit_inside_same_book_cannot_contaminate_correct_unit():
    sha="c"*64
    rag=SimpleNamespace(status="answered",intent="curriculum",sources=[
        _rag_source(sha,5,6,"My friend is good at English.",47),
        _rag_source(sha,5,2,"She goes to school every day.",17),
    ])
    evidence,reason=select_rag_examples(
        rag,kb_answer="**Unit 2 – My school**",
        kb_evidence=_evidence(sha,5,2),
    )
    assert reason=="added"
    assert [item["quote"] for item in evidence]==["She goes to school every day."]
    assert all(item["source_block_ids"] for item in evidence)


def test_all_wrong_units_fail_closed_without_unrelated_examples():
    sha="d"*64
    rag=SimpleNamespace(status="answered",intent="curriculum",sources=[
        _rag_source(sha,4,4,"What does he like?",29),
        _rag_source(sha,4,8,"She lives in London.",65),
    ])
    samples,reason=select_rag_examples(
        rag,kb_answer="**Unit 7 – School**",
        kb_evidence=_evidence(sha,4,7),
    )
    assert samples==[]
    assert reason=="no_new_clean_examples"


def test_legacy_kb_graph_only_keeps_safe_same_graph_behavior():
    sha="e"*64
    rag=SimpleNamespace(status="answered",intent="curriculum",sources=[
        _rag_source(sha,2,1,"This is my hat.",7),
    ])
    source=[{"raw":{"graph":"urn:alphamini:kb-v3:source:"+sha,
                    "source_type":"verified_source_block"}}]
    evidence,status=select_rag_examples(
        rag,kb_answer="**Unit 1**",kb_evidence=source,
    )
    assert status=="added" and len(evidence)==1


def test_kb_absent_source_graph_prevents_any_rag_promotion():
    sha="f"*64
    rag=SimpleNamespace(status="answered",intent="curriculum",sources=[
        _rag_source(sha,2,1,"This is my hat.",7),
    ])
    evidence,status=select_rag_examples(
        rag,kb_answer="**Unit 1**",kb_evidence=[],
    )
    assert evidence==[] and status=="no_matching_kb_source"
