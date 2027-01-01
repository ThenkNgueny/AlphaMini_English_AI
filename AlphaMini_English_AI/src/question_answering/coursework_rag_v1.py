"""Exact registered coursework retrieval for RAG-only mode, no Fuseki calls."""
from __future__ import annotations
import re
from .semantic_facets_v3 import interpret
from .entity_linker import link_entities
from .intent_classifier import IntentDecision
from .coursework_index_v1 import GRAPH

def coursework_request(question):
    s=interpret(question)
    if s is None:return None
    facets=set(s.facets)
    if not facets or not facets <= {"exercise","activity","review","test"}:return None
    if "review" in facets:return "GET_REVIEW"
    if "test" in facets:return "GET_TEST"
    if "exercise" in facets:return "GET_EXERCISE"
    if "activity" in facets:return "GET_ACTIVITY"
    return None

def answer_coursework_rag(question,reader,selected_graph=None,*,study_grade=None,study_volume=None,study_unit=None):
    from .coursework_answer_v1 import answer_indexed
    from src.rag.pipeline_adapter import KBRagResult
    from src.rag.word_multifacet import _citation
    intent=coursework_request(question)
    if not intent:return None
    e=link_entities(question)
    explicit_scope=bool(e.grades or e.volumes or e.pages)
    if not e.grades and study_grade:e.grades=[study_grade]
    if not e.volumes and not explicit_scope and study_volume:e.volumes=[study_volume]
    if not e.units and not explicit_scope and study_unit:e.units=[study_unit]
    physical={}
    books={}
    for grade in (e.grades or range(1,13)):
        for vol in (e.volumes or (1,2)):
            try:
                book=reader.registered_source(grade,vol)
                graph=GRAPH+book.source_sha256
                if selected_graph and selected_graph!=graph:continue
                d=reader._dataset(book)
                physical[graph]={int(p["page_number"]):{b["block_id"]:str(b.get("normalized_text") or "").strip() for b in p.get("blocks",[]) if b.get("block_id")} for p in d["pages"]}
                books[graph]=book
            except (OSError,ValueError,KeyError):continue
    res=answer_indexed(None,question,e,IntentDecision(intent,.96,"source_coursework",action="list",content_type="exercise"),sorted(physical),physical=physical)
    sources=[];seen=set()
    for row in res.rows:
        book=books.get(row["graph"])
        if book is None:continue
        anchors=[*row.get("instruction_blocks",[]),*row.get("content_blocks",[])]
        anchors.extend(row.get("exercise_reference_blocks",[]))
        anchors.extend(row.get("exercise_continuation_blocks",[]))
        anchors.extend(row.get("source_answer_key",{}).get("evidence",[]))
        for b in anchors:
            bid=b.get("block");m=re.search(r"-p(\d+)-b\d+$",str(bid))
            if not m or (row["graph"],bid) in seen:continue
            page=int(m[1])
            if physical[row["graph"]].get(page,{}).get(bid)!=b["text"]:continue
            seen.add((row["graph"],bid))
            sources.append(_citation(book,page,bid,b["text"],unit=row.get("unit"),role="pdf_page_text",number=len(sources)+1))
    answer=res.answer_text
    return KBRagResult(question,"answered" if sources else "insufficient_evidence",intent,answer,sources,[],{},{"route":"coursework_exact_source","embedding_executed":False},[],answer,"rag_exact_source",{"validation_status":"source_bound_no_generation"})
