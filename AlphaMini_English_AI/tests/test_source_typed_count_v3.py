"""Counts must match RDF SourceBlock content type and unit/page scope.

A COUNT vocabulary question must never return COUNT Units.
Only QA source graphs are used, not primary Fuseki.
"""
from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from src.question_answering.question_understanding_v3 import analyze_question
from src.question_answering.graph_scope import BookIndex, GraphIndex
from src.question_answering.service import ConversationContext
from src.question_answering.semantic_qa_v3 import SourceBackedV3QA
from src.question_answering.source_typed_count_v3 import source_typed_count

G3="urn:alphamini:kb-v3:source:"+"a"*64
G4="urn:alphamini:kb-v3:source:"+"b"*64


class FakeCountFuseki:
    def __init__(self): self.queries=[]
    def query(self,query):
        self.queries.append(query)
        if "SELECT DISTINCT ?g ?unitNum" in query:
            rows=[]
            for g in (G3,G4):
                if f"<{g}>" not in query: continue
                for u,page in [(1,10),(2,20)]:
                    rows.append({
                        "g":{"value":g},"unitNum":{"value":str(u)},
                        "unitPage":{"value":str(page)}
                    })
            return {"results":{"bindings":rows}}
        if "COUNT(DISTINCT ?b)" in query:
            # Exercise only typed source-count query semantics.
            assert 'ex:sourceContentType "' in query
            kind=re.search(r'ex:sourceContentType "([^"]+)"',query).group(1)
            assert kind in ("vocabulary","grammar","sentence_pattern")
            blocks,labels=(
                (12,8) if kind=="vocabulary" else
                (7,5) if kind=="grammar" else (9,6)
            )
            return {"results":{"bindings":[{
                "sourceBlocks":{"value":str(blocks)},
                "ocrLabels":{"value":str(labels)}
            }]}}
        raise AssertionError("Unexpected SPARQL query: "+query[:160])


def _service():
    client=FakeCountFuseki()
    service=SourceBackedV3QA(fuseki_client=client, context=ConversationContext())
    service._index=GraphIndex(
        dataset_graphs=[G3,G4],
        dataset_books={
            G3:[BookIndex(uri="urn:book:g3",grade=3,volume=1)],
            G4:[BookIndex(uri="urn:book:g4",grade=4,volume=1)]
        }
    )
    return service,client


@pytest.mark.parametrize("question,kind",[
    ("Bao nhiêu từ vựng lớp 3?","vocabulary"),
    ("Từ vựng lớp 3 có bao nhiêu từ?","vocabulary"),
    ("Có bao nhiêu cấu trúc ngữ pháp lớp 4?","grammar"),
    ("Bao nhiêu mẫu câu Unit 2 lớp 3?","sentence_pattern"),
])
def test_count_uses_correct_rdf_source_kind(question,kind):
    analysis=analyze_question(question)
    assert analysis.route=="source_typed_count"
    svc,client=_service()
    result=svc.ask(question)
    assert result.error is None
    assert result.intent.intent=="COUNT"
    assert f'ex:sourceContentType "{kind}"' in result.sparql_query
    assert "được phân loại" in result.answer_text
    assert "Unit" not in result.answer_text or "Unit 2" in result.answer_text
    assert "KHÔNG phải" in result.answer_text
    assert len(result.rows)==1
    assert result.rows[0]["kind"]==f"source_type_count_{kind}"
    assert result.rows[0]["sourceBlocks"] in ("7","9","12")
    assert all(graph in (G3,G4) for graph in result.graphs)
    assert len([q for q in client.queries if "COUNT(DISTINCT ?b)" in q])==1


def test_exercise_count_uses_typed_owl_evidence_not_unit_count():
    # The new lesson evidence graph contains typed exercise/instruction
    # SourceBlocks. Count their identities, never Unit count or solved tasks.
    from src.question_answering.semantic_facets_v3 import interpret
    from src.question_answering.semantic_query_planner_v3 import compile_query
    analysis=analyze_question("Đếm số bài tập lớp 3")
    assert analysis.issue is None
    assert analysis.route=="semantic_evidence"
    request=interpret("Đếm số bài tập lớp 3")
    assert request.operation=="count"
    graph="urn:alphamini:kb-v3:source:"+"a"*64
    query=compile_query(request,[(graph,7,78)]).sparql
    assert "COUNT(DISTINCT ?item)" in query
    assert "SourceExerciseEvidence" in query
    assert "Unit" not in query


def test_missing_grade_keeps_qa_source_scope_empty():
    svc,_=_service()
    result=svc.ask("Bao nhiêu từ vựng lớp 6?")
    assert result.error=="source_scope_not_found"
    assert not result.rows


def test_unit_and_page_count_guard():
    svc,_=_service()
    result=svc.ask("Có bao nhiêu từ vựng Unit 2 trang 21 lớp 3?")
    assert result.error is None
    assert "?pageNum>=21" in result.sparql_query
    assert "?pageNum<22" in result.sparql_query
    assert G3 in result.sparql_query and G4 not in result.sparql_query
