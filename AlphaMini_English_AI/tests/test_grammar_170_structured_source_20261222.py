"""End-to-end structured Grammar staging coverage and real physical page proofs."""
from __future__ import annotations
from collections import Counter
import json
from pathlib import Path

from src.rag.kb_adapter import KBDataReader
from src.question_answering.source_grammar_structured_reader_v1 import (
    get_unit_grammar, render_verified_structured_grammar,
)
from src.question_answering.source_unit_core_learning_v4 import _verified_pages

ROOT = Path(__file__).resolve().parents[1]


def test_all_170_grammar_units_render_with_verified_sourceblocks():
    reader = KBDataReader()
    units = list((ROOT / "data/working/unit_profiles_v1").glob("*/unit-*.json"))
    assert len(units) == 170
    classes = Counter()
    topics = 0
    for path in units:
        p = json.loads(path.read_text("utf8"))
        grade, volume, unit = (p[k] for k in ("grade", "volume", "unit"))
        data = get_unit_grammar(grade, volume, unit)
        assert data, (grade, volume, unit)
        source_rows = [
            {
                "graph": data["source_graph"], "page": str(item["pdf_page"]),
                "block": item["source_block"], "label": item["source_text"],
                "grade": str(grade), "volume": str(volume),
                "unit_number": str(unit), "source_type": "verified_source_block",
            }
            for item in data["source_evidence"]
        ]
        pages = _verified_pages(p, source_rows, reader)
        result = render_verified_structured_grammar(
            p, pages, f"Ngữ pháp Unit {unit} lớp {grade} tập {volume}")
        assert result, (grade, volume, unit)
        rendered, cited = result
        assert rendered.startswith("**Ngữ pháp và công thức:**")
        assert cited
        if grade >= 6:
            assert "**Cấu trúc:**" in rendered
            assert "**Cách dùng:**" in rendered
            assert "Ví dụ" in rendered
        else:
            assert "Mẫu câu giao tiếp trong sách" in rendered
        classes[grade] += 1
        topics += len(data["grammar_items"])
    assert set(classes) == set(range(1, 13))
    assert topics == 447
    assert sum(classes.values()) == 170
    for path in units:
        profile = json.loads(path.read_text("utf8"))
        record = get_unit_grammar(profile["grade"], profile["volume"], profile["unit"])
        for item in record["grammar_items"]:
            refs = item.get("topic_source_evidence") or []
            assert refs
            assert all(ref in record["source_evidence"] for ref in refs)


def test_staging_rdf_shacl_passed_and_not_gold():
    from rdflib import Graph
    gate = json.loads((ROOT / "data/reports/qa/grammar_170_rdf_staging_shacl_gate.json").read_text("utf8"))
    assert gate["status"] == "STAGING_SHACL_PASS"
    assert gate["units"] == 170 and gate["topics"] == 447
    assert gate["source_evidence"] == 564
    assert gate["shacl_conforms"] and gate["shacl_validation_results"] == 0
    assert gate["human_gold_approved"] is False
    assert gate["fuseki_published"] is False
    graph = Graph().parse(ROOT / "data/derived/grammar_knowledge_staging_v1.ttl", format="turtle")
    assert len(graph) == gate["triples"]


def test_gold_production_release_cannot_be_self_approved():
    gate=json.loads((ROOT/"data/reports/qa/grammar_gold_release_gate_v1.json").read_text("utf8"))
    assert gate["status"]=="BLOCKED_RELEASE"
    assert gate["items"]==447
    assert gate["machine_source_anchored_items"]==447
    assert gate["independent_review_pending"]==447
    assert gate["independent_review_approved"]==0
    assert gate["grammar_source_and_shacl_pass"] is True
    assert gate["production_fuseki_updated"] is False
    assert gate["approval_signature_scheme"]=="Ed25519"
