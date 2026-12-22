"""Resolve final native QA intent/error from the actually published answer.

Fail closed: only a successful *typed curated Fuseki grammar* composition may
supersede a failed KB/NLU intent. A generic plausible RAG answer is insufficient.
This is an API metadata fix; SourceGraph/SourceBlock evidence is never forged.
"""
from __future__ import annotations

def published_qa_contract(outcome, *, kb_intent: str, kb_error: str | None):
    composition=(getattr(outcome,"status",{}) or {}).get("composition") or {}
    rag=getattr(outcome,"rag",None)
    if (composition.get("status") == "curated_fuseki_grammar_reference"
            and composition.get("source") == "fuseki_curated_grammar_tenses_v1"
            and composition.get("textbook_verified") is False
            and rag is not None
            and rag.status == "answered"
            and rag.intent == "CURATED_TENSE_FORMULAS"
            and rag.retrieval_trace.get("route") ==
                  "fuseki_curated_grammar_tenses_v1"
            and rag.generation_trace.get("textbook_evidence") is False
            and not rag.sources
            and "tham khảo đã chuẩn hóa" in
                  str(getattr(outcome,"answer_text","")).casefold()):
        return "CURATED_TENSE_FORMULAS",None,"curated_fuseki_grammar_reference"
    return kb_intent,kb_error,None
