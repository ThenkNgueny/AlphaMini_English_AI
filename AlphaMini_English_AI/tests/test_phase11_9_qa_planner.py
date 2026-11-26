"""Test Phase 11.9: QA planner cho cac intent pho bien + page extraction.

Tập trung vào:
- entity_linker trích xuất page
- intent_classifier rule order (LIST_UNITS thắng LIST_GRADES)
- query_planner.plan() trả PlannedQuery cho GET_VOCAB / LIST_UNITS-no-grade
- QAService.ask() trả rows từ Fuseki (mock)
"""
from __future__ import annotations

from unittest.mock import MagicMock

from src.question_answering.entity_linker import EntityLinkingResult, link_entities
from src.question_answering.intent_classifier import IntentDecision, classify_intent
from src.question_answering.query_planner import PlannedQuery, plan
from src.question_answering.service import QAService
from src.kb.fuseki_client import FusekiClient


# ===========================================================
# entity_linker.page extraction
# ===========================================================

def test_page_extraction_vn() -> None:
    e = link_entities("Trang 7 co nhung tu vung nao?")
    assert e.pages == [7]


def test_page_extraction_en() -> None:
    e = link_entities("page 12 vocabulary")
    assert e.pages == [12]


def test_page_extraction_no_page() -> None:
    e = link_entities("Khoi 3 co bai hoc nao?")
    assert e.pages == []


def test_page_extraction_dedup() -> None:
    e = link_entities("trang 7 va trang 12")
    assert e.pages == [7, 12]


# ===========================================================
# intent_classifier rule order (LIST_UNITS > LIST_GRADES tie-break)
# ===========================================================

def test_intent_list_units_wins_over_list_grades_when_both_match() -> None:
    """Cau 'Khoi 3 bai hoc nao?' match ca LIST_GRADES va LIST_UNITS.
    Sau rule-order fix, LIST_UNITS thang do dat truoc."""
    d = classify_intent("Khoi 3 co nhung bai hoc nao?")
    assert d.intent == "LIST_UNITS"


def test_intent_get_vocab() -> None:
    d = classify_intent("Trang 7 co nhung tu vung nao?")
    assert d.intent == "GET_VOCAB"


def test_intent_count() -> None:
    d = classify_intent("Khoi 1 co bao nhieu bai?")
    assert d.intent == "COUNT"


def test_intent_list_grades_when_no_unit_keyword() -> None:
    d = classify_intent("Cac khoi la gi?")
    assert d.intent == "LIST_GRADES"


# ===========================================================
# query_planner.plan() branches
# ===========================================================

def test_plan_list_vocab_by_page() -> None:
    i = classify_intent("Trang 7 co nhung tu vung nao?")
    e = link_entities("Trang 7 co nhung tu vung nao?")
    p = plan(i, e)
    assert p is not None
    assert p.template_id == "LIST_VOCAB_BY_PAGE"
    assert p.params["page"] == 7
    assert "FILTER (?pn = 7)" in p.sparql


def test_plan_get_unit_by_number() -> None:
    """PHASE 20: "Unit 5 la gi?" la GET_UNIT_INFO, khong phai LIST_UNITS.

    Truoc PHASE 20 chu "Unit" trong "Unit 5" bi coi nhu hanh dong liet ke
    unit, nen cau nay sai template.  Template ``LIST_UNITS_BY_NUMBER``
    van con dung — cho cau hoi liet ke *mot* unit cu the.
    """
    i = classify_intent("Unit 5 la gi?")
    e = link_entities("Unit 5 la gi?")
    assert i.intent == "GET_UNIT_INFO"
    p = plan(i, e)
    assert p is not None
    assert p.template_id == "UNIT_SUMMARY"
    assert p.params["unit_number"] == 5


def test_plan_list_units_by_number_still_exists() -> None:
    """Template ``LIST_UNITS_BY_NUMBER`` van dung khi intent la LIST_UNITS."""
    from src.question_answering.intent_classifier import IntentDecision

    i = IntentDecision("LIST_UNITS", 0.9, "test")
    e = link_entities("unit 5")
    p = plan(i, e)
    assert p is not None
    assert p.template_id == "LIST_UNITS_BY_NUMBER"
    assert p.params["unit_number"] == 5


def test_plan_list_units_no_filter() -> None:
    i = classify_intent("Co cac unit nao?")
    e = link_entities("Co cac unit nao?")
    p = plan(i, e)
    assert p is not None
    assert p.template_id == "LIST_UNITS_NO_FILTER"


def test_plan_list_vocab_all() -> None:
    i = classify_intent("Tu vung la gi?")
    e = link_entities("Tu vung la gi?")
    p = plan(i, e)
    assert p is not None
    assert p.template_id == "LIST_VOCAB_ALL"


def test_plan_list_units_by_grade_unchanged() -> None:
    """Backward compat: Khoi 3 + bai hoc -> LIST_UNITS_BY_GRADE."""
    i = classify_intent("Khoi 3 co nhung bai hoc nao?")
    e = link_entities("Khoi 3 co nhung bai hoc nao?")
    p = plan(i, e)
    assert p is not None
    assert p.template_id == "LIST_UNITS_BY_GRADE"
    assert p.params["grade"] == 3


def test_plan_count_units_by_grade_unchanged() -> None:
    i = classify_intent("Khoi 1 co bao nhieu bai?")
    e = link_entities("Khoi 1 co bao nhieu bai?")
    p = plan(i, e)
    assert p is not None
    assert p.template_id == "COUNT_UNITS_BY_GRADE"


def test_plan_unknown_returns_none() -> None:
    """Cau khong co keyword nao -> UNKNOWN -> None plan."""
    i = classify_intent("Xin chao ban")
    e = link_entities("Xin chao ban")
    p = plan(i, e)
    assert p is None


def test_page_scope_is_not_unknown_anymore() -> None:
    """PHASE 20: "Trang 12 co gi?" la mot cau hoi ve **noi dung trang**.

    Truoc PHASE 20 cau nay khong match rule nao -> UNKNOWN -> khong co
    query -> nguoi dung khong bao gio duoc noi dung trang 12.
    """
    i = classify_intent("Trang 12 co gi?")
    e = link_entities("Trang 12 co gi?")
    assert i.intent == "GET_PAGE_CONTENT"
    p = plan(i, e)
    assert p is not None
    assert p.template_id == "PAGE_CONTENT"
    assert p.params["page"] == 12


# ===========================================================
# QAService end-to-end (mock Fuseki to avoid network)
# ===========================================================

def _mock_fuseki_with_rows(rows: list[dict[str, str]]) -> MagicMock:
    fc = MagicMock()
    fc.query.return_value = {"results": {"bindings": [
        # Fuseki binding shape: {var: {value: "..."}}
        {k: {"value": v} for k, v in r.items()} for r in rows
    ]}}
    return fc


def test_qa_service_vocab_by_page_no_error() -> None:
    """Khi Fuseki co data, query LIST_VOCAB_BY_PAGE phai tra rows + error=None."""
    fc = _mock_fuseki_with_rows([
        {"vocab": "GS-VOC-1", "label": "apple"},
        {"vocab": "GS-VOC-2", "label": "banana"},
    ])
    qa = QAService(fuseki_client=fc)
    r = qa.ask("Trang 7 co nhung tu vung nao?")
    assert r.error is None
    assert r.sparql_query is not None
    assert len(r.rows) == 2
    assert "apple" in r.answer_text


def test_qa_service_list_units_no_filter_no_error() -> None:
    fc = _mock_fuseki_with_rows([
        {"unit": "GS-UNIT-1", "label": "Unit 1: Hello"},
        {"unit": "GS-UNIT-2", "label": "Unit 2: Family"},
    ])
    qa = QAService(fuseki_client=fc)
    r = qa.ask("Co cac unit nao?")
    assert r.error is None
    assert len(r.rows) == 2
    assert "Unit 1" in r.answer_text


def test_qa_service_empty_fuseki_returns_zero_rows() -> None:
    """Khi Fuseki khong co data, van sinh SPARQL nhung rows=0."""
    fc = _mock_fuseki_with_rows([])
    qa = QAService(fuseki_client=fc)
    r = qa.ask("Trang 7 co nhung tu vung nao?")
    assert r.error is None
    assert r.sparql_query is not None
    assert r.rows == []


# ============================================================
# Phase 11.9 B - SPARQL prefix + TongHop data model
# ============================================================

def test_sparql_uses_ex_prefix_not_edu() -> None:
    """Phase 11.9 B: SPARQL phai dung prefix ex: (dung ontology#), KHONG dung edu: (sai)."""
    i = classify_intent("Cac khoi la gi?")
    e = link_entities("Cac khoi la gi?")
    p = plan(i, e)
    assert p is not None
    assert "PREFIX ex: <https://alphamini.edu.vn/ontology#>" in p.sparql
    assert "ontology/education#" not in p.sparql  # sai path cu


def test_sparql_list_grades_uses_gradeNumber() -> None:
    """LIST_GRADES query dung ex:gradeNumber predicate (TongHop data model)."""
    i = classify_intent("Cac khoi la gi?")
    e = link_entities("Cac khoi la gi?")
    p = plan(i, e)
    assert p is not None
    assert "ex:Grade" in p.sparql
    assert "ex:gradeNumber" in p.sparql


def test_sparql_list_units_by_grade_uses_partOfGrade() -> None:
    """LIST_UNITS_BY_GRADE query dung partOfGrade + gradeNumber (TongHop)."""
    i = classify_intent("Khoi 3 co nhung bai hoc nao?")
    e = link_entities("Khoi 3 co nhung bai hoc nao?")
    p = plan(i, e)
    assert p is not None
    assert "ex:partOfGrade" in p.sparql
    assert "FILTER (?gn = 3)" in p.sparql


def test_sparql_list_vocab_all() -> None:
    """LIST_VOCAB_ALL dung labelEn (TongHop vocab co labelEn)."""
    i = classify_intent("Tu vung la gi?")
    e = link_entities("Tu vung la gi?")
    p = plan(i, e)
    assert p is not None
    assert "ex:VocabularyItem" in p.sparql
    assert "ex:labelEn" in p.sparql


def test_sparql_list_vocab_by_page() -> None:
    """LIST_VOCAB_BY_PAGE dung sourceBlock + partOfPage (KB co SourcePage)."""
    i = classify_intent("Trang 7 co nhung tu vung nao?")
    e = link_entities("Trang 7 co nhung tu vung nao?")
    p = plan(i, e)
    assert p is not None
    assert "ex:sourceBlock" in p.sparql
    assert "ex:partOfPage" in p.sparql
    assert "FILTER (?pn = 7)" in p.sparql


def test_sparql_wraps_with_tonghop_graph() -> None:
    """Phase 11.9 B: SPARQL phai wrap vao GRAPH <urn:alphamini:tonghop:global-success>
    de truy cap 511 vocab + 76 unit da populate san."""
    for q in [
        "Cac khoi la gi?",
        "Khoi 3 co nhung bai hoc nao?",
        "Tu vung la gi?",
        "Trang 7 co nhung tu vung nao?",
    ]:
        i = classify_intent(q)
        e = link_entities(q)
        p = plan(i, e)
        assert p is not None, f"No plan for: {q}"
        assert "GRAPH <urn:alphamini:tonghop:global-success>" in p.sparql, (
            f"Missing GRAPH wrapper in: {q}\n{p.sparql}"
        )


# ============================================================
# Phase 11.9 B - Real Fuseki integration (TongHop graph)
# ============================================================

def _real_fuseki_client() -> FusekiClient:
    fc = FusekiClient(endpoint="http://localhost:3030", dataset="AlphaminiEnglishAi")
    fc.auth = ("admin", "AIresearch01@2026")
    return fc


def test_real_fuseki_list_grades_returns_data() -> None:
    """LIST_GRADES query chay that tren TongHop graph phai tra rows."""
    fc = _real_fuseki_client()
    qa = QAService(fuseki_client=fc)
    r = qa.ask("Cac khoi la gi?")
    if r.error is not None:
        # Skip neu Fuseki khong available (CI environment)
        import pytest
        pytest.skip(f"Fuseki unavailable: {r.error}")
    assert r.sparql_query is not None
    assert r.rows  # it nhat 1 row tu TongHop (4 Grade)


# ============================================================
# Phase 12 - multi-graph: query upload graphs + TongHop
# ============================================================

def test_plan_multi_graph_wraps_with_filter_in() -> None:
    """plan() nhận graphs list → SPARQL wrap ``GRAPH ?__kg { ... } FILTER(... IN ...)``.

    Dùng ``?__kg`` thay vì ``?g`` để tránh shadowing biến ``?g`` (Grade)
    trong template LIST_UNITS_BY_GRADE.
    """
    e = link_entities("Cac khoi la gi?")
    i = classify_intent("Cac khoi la gi?")
    p = plan(i, e, graphs=["urn:web:upload1", "urn:web:upload2"])
    assert p is not None
    sparql = p.sparql or ""
    assert "GRAPH ?__kg" in sparql
    assert "FILTER (?__kg IN (<urn:web:upload1>, <urn:web:upload2>))" in sparql
    assert sparql.count("}") == sparql.count("{"), (
        f"Brace mismatch in SPARQL:\n{sparql}"
    )
    assert p.params.get("graphs") == ["urn:web:upload1", "urn:web:upload2"]


def test_plan_multi_graph_no_shadow_with_grade_var() -> None:
    """LIST_UNITS_BY_GRADE template dùng ``?g`` cho Grade - multi-graph wrap
    dùng ``?__kg`` để tránh shadowing và giữ query đúng semantics."""
    from src.question_answering.intent_classifier import IntentDecision

    e = link_entities("Khoi 3 co nhung bai hoc nao?")
    i = IntentDecision("LIST_UNITS", 0.9, "test")
    p = plan(i, e, graphs=["urn:web:upload1", "urn:web:upload2"])
    assert p is not None
    sparql = p.sparql or ""
    # Bien ?g (Grade) van con trong template - phai khong bi shadow.
    assert "?g ex:gradeNumber ?gn" in sparql
    assert "FILTER (?gn = 3)" in sparql


def test_plan_index_queries_read_the_catalogue_only() -> None:
    """PHASE 20: mot cau hoi "index" doc **catalogue** (index cua ca series).

    Catalogue giu mot entry cho moi Unit / tu vung cua ca bo sach.  Dataset
    graph chi giu phai da nap — tron hai nguon se list trung mot Unit (mot
    ban co ten, mot ban khong) va lan OCR noise vao tu vung.
    """
    from src.question_answering.intent_classifier import IntentDecision

    for intent, question in (
        ("LIST_UNITS", "Khoi 3 co nhung bai hoc nao?"),
        ("GET_VOCAB", "Tu vung lop 3 la gi?"),
    ):
        e = link_entities(question)
        p = plan(IntentDecision(intent, 0.9, "test"), e, graphs=[
            "urn:alphamini:tonghop:global-success",
            "urn:alphamini:kb:ds-test",
        ])
        assert p is not None
        assert "GRAPH <urn:alphamini:tonghop:global-success>" in p.sparql
        assert "urn:alphamini:kb:ds-test" not in p.sparql, (
            f"{intent} phai doc catalogue only:\n{p.sparql}"
        )


def test_plan_page_queries_read_the_dataset_graphs() -> None:
    """PHASE 20: cau hoi ve **trang** doc Dataset graph (noi dung trang)."""
    e = link_entities("Trang 12 co gi?")
    i = classify_intent("Trang 12 co gi?")
    p = plan(i, e, graphs=[
        "urn:alphamini:tonghop:global-success",
        "urn:alphamini:kb:ds-test",
    ])
    assert p is not None
    assert "urn:alphamini:kb:ds-test" in p.sparql
    assert "GRAPH ?__kg" in p.sparql


def test_plan_single_graph_wraps_with_named_graph() -> None:
    """plan() với 1 graph (default TongHop) vẫn wrap kiểu cũ ``GRAPH <g> { ... }``."""
    e = link_entities("Cac khoi la gi?")
    i = classify_intent("Cac khoi la gi?")
    p = plan(i, e, graphs=["urn:alphamini:tonghop:global-success"])
    sparql = p.sparql or ""
    assert "GRAPH <urn:alphamini:tonghop:global-success>" in sparql
    assert "GRAPH ?g" not in sparql  # khong dung filter variant khi chi 1 graph


def test_plan_default_uses_tonghop_graph() -> None:
    """plan() không truyền graphs → vẫn dùng TongHop default."""
    e = link_entities("Cac khoi la gi?")
    i = classify_intent("Cac khoi la gi?")
    p = plan(i, e)
    sparql = p.sparql or ""
    assert "GRAPH <urn:alphamini:tonghop:global-success>" in sparql


def test_plan_list_vocab_by_page_has_real_query() -> None:
    """Phase 13 PAGE PROVENANCE: LIST_VOCAB_BY_PAGE sinh SPARQL có SourcePage.

    Câu user thật: 'Trang 7 có những từ vựng nào?' → kỳ vọng:
      - template_id = LIST_VOCAB_BY_PAGE
      - SPARQL có ex:sourcePage + ex:pageNumber
      - FILTER (?pn = 7)
      - ?__kg wrap multi-graph (Phase 12)
    """
    e = link_entities("Trang 7 co nhung tu vung nao?")
    i = classify_intent("Trang 7 co nhung tu vung nao?")
    assert e.pages == [7], f"entity linker phai trich page=7, got {e.pages}"
    p = plan(i, e, graphs=["urn:alphamini:tonghop:global-success"])
    assert p is not None, "plan() phai tra PlannedQuery, khong phai None"
    assert p.template_id == "LIST_VOCAB_BY_PAGE"
    assert p.params == {"page": 7, "graphs": ["urn:alphamini:tonghop:global-success"]}, \
        f"params phai co page=7, got {p.params}"

    sparql = p.sparql or ""
    # VocabularyItem + SourcePage + pageNumber (chain trực tiếp).
    assert "ex:VocabularyItem" in sparql
    assert "ex:sourcePage" in sparql
    assert "ex:pageNumber" in sparql
    assert "FILTER (?pn = 7)" in sparql
    # Single-graph wrap dùng URI literal (TongHop), KHONG dung ?__kg.
    assert "GRAPH <urn:alphamini:tonghop:global-success>" in sparql
    # Có fallback chain SourceBlock -> partOfPage (cho data cũ).
    assert "ex:partOfPage" in sparql


def test_plan_list_vocab_by_page_single_graph() -> None:
    """LIST_VOCAB_BY_PAGE với 1 graph (TongHop) → wrap GRAPH <uri>."""
    e = link_entities("Trang 9 co nhung tu vung nao?")
    i = classify_intent("Trang 9 co nhung tu vung nao?")
    p = plan(i, e, graphs=["urn:alphamini:tonghop:global-success"])
    assert p is not None and p.template_id == "LIST_VOCAB_BY_PAGE"
    sparql = p.sparql or ""
    assert "GRAPH <urn:alphamini:tonghop:global-success>" in sparql
    assert "FILTER (?pn = 9)" in sparql


def test_plan_list_vocab_by_page_multi_graph_kg_var() -> None:
    """Multi-graph (≥2) dùng ?__kg filter variant, NO SHADOW with ?page."""
    e = link_entities("Trang 10 co nhung tu vung nao?")
    i = classify_intent("Trang 10 co nhung tu vung nao?")
    p = plan(
        i, e,
        graphs=["urn:alphamini:tonghop:global-success",
                "urn:alphamini:web:16c56ba9"],
    )
    assert p is not None and p.template_id == "LIST_VOCAB_BY_PAGE"
    sparql = p.sparql or ""
    # Phase 12 T4: variable ?__kg, không dùng ?g (tránh shadow).
    assert "GRAPH ?__kg" in sparql
    assert "FILTER (?__kg IN (" in sparql
    assert "?page" in sparql and "?pn" in sparql


def test_plan_list_vocab_by_page_brace_balance() -> None:
    """LIST_VOCAB_BY_PAGE SPARQL phải cân bằng ngoặc nhọn (Phase 12 T4 invariant)."""
    e = link_entities("Trang 7 co nhung tu vung nao?")
    i = classify_intent("Trang 7 co nhung tu vung nao?")
    for graphs in (
        ["urn:alphamini:tonghop:global-success"],
        ["urn:alphamini:tonghop:global-success", "urn:alphamini:web:16c56ba9"],
    ):
        p = plan(i, e, graphs=graphs)
        assert p is not None and p.template_id == "LIST_VOCAB_BY_PAGE"
        sparql = p.sparql or ""
        assert sparql.count("{") == sparql.count("}"), \
            f"Brace imbalance in: {sparql!r}"


def test_plan_list_units_by_number_puts_the_filter_inside_the_where_block() -> None:
    """``LIST_UNITS_BY_NUMBER`` phải parse được — FILTER nằm trong ``WHERE {}``.

    A ``FILTER`` placed *after* the closing brace is not part of the group
    graph pattern: Jena answers ``400 Parse error: Encountered "filter"``
    and the question never returns a row.  The filter therefore has to
    live inside the braces.
    """
    from src.question_answering.intent_classifier import IntentDecision

    e = link_entities("unit 10")
    i = IntentDecision("LIST_UNITS", 0.9, "test")
    p = plan(i, e, graphs=["urn:alphamini:kb:ds-test"])
    assert p is not None and p.template_id == "LIST_UNITS_BY_NUMBER"

    sparql = p.sparql or ""
    # The FILTER must be inside the group graph pattern it constrains.
    # A FILTER after the closing brace of that group is a parse error.
    where_at = sparql.index("WHERE {")
    depth = 0
    close_at = None
    for index in range(where_at + len("WHERE {") - 1, len(sparql)):
        char = sparql[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                close_at = index
                break
    assert close_at is not None, f"unbalanced WHERE block:\n{sparql}"
    filter_at = sparql.index("FILTER")
    assert where_at < filter_at < close_at, (
        "the FILTER must sit inside the WHERE block:\n" + sparql
    )

    # The query must actually be valid SPARQL.
    from rdflib.plugins.sparql import prepareQuery

    prepareQuery(sparql)


def test_plan_list_units_by_number_keeps_the_unit_number() -> None:
    from src.question_answering.intent_classifier import IntentDecision

    e = link_entities("unit 10")
    i = IntentDecision("LIST_UNITS", 0.9, "test")
    p = plan(i, e, graphs=["urn:alphamini:kb:ds-test"])
    assert p is not None
    assert "FILTER (?num = 10)" in (p.sparql or "")
    assert "{unit_number}" not in (p.sparql or "")
