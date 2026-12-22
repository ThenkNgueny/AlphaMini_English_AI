"""RAG representation of the shared, exact registered Wordlist phrase facts."""
from __future__ import annotations

from src.question_answering.source_wordlist_phrase_v1 import (
    find_source_wordlist_entry, phrase_answer_lines,
    is_phrase_headword, is_registered_wordlist_headword,
)


def rag_wordlist_phrase(
    question: str, term: str, intent: str, *,
    reader=None, grade=None, volume=None, unit=None, selected_graph=None,
):
    if not is_phrase_headword(term):
        return None
    return rag_wordlist_entry(
        question,term,intent,reader=reader,grade=grade,volume=volume,
        unit=unit,selected_graph=selected_graph,
    )


def rag_wordlist_entry(
    question: str, term: str, intent: str, *,
    reader=None, grade=None, volume=None, unit=None, selected_graph=None,
):
    if not is_registered_wordlist_headword(term):
        return None
    hits = find_source_wordlist_entry(
        term, reader=reader, grade=grade, volume=volume, unit=unit,
        selected_graph=selected_graph,
    )
    if not hits:
        return None
    # Preserve the independent, already-tested original RAG Glossary route
    # when an ordinary single word needs no recovered PDF/source overlay.
    # Any field actually repaired by the shared Unit Wordlist enters here.
    if not is_phrase_headword(term) and not any(
        hit.recovered_from_display or hit.glossary_proof for hit in hits
    ):
        return None
    from .pipeline_adapter import KBRagResult
    from .word_multifacet import _citation
    answer = "\n".join(phrase_answer_lines(term,hits,ask_ipa=True))
    citations=[]
    for i,h in enumerate(hits,1):
        item=_citation(h.source,h.page,h.block,h.label,unit=h.unit,
                       role="verified_wordlist_phrase",number=i)
        item["word"]=h.word
        citations.append(item)
        # Link PDF-image-checked IPA and Vietnamese gloss to the ACTUAL
        # headword/IPA/meaning SourceBlocks in this exact registered book.
        # KB and RAG therefore expose identical provenance without copying
        # unrelated sense/IPA from a dictionary or a different grade.
        proof=h.glossary_proof
        if proof:
            for field in ("headword","pronunciation","meaning"):
                block=proof.get(field)
                if not block:
                    continue
                cell = _citation(
                    h.source,proof["page"],block,proof["raw_fields"][field],
                    unit=h.unit,role="verified_samebook_glossary_"+field,
                    number=len(citations)+1,
                )
                cell["word"] = h.word
                citations.append(cell)
    return KBRagResult(
        question=question,status="answered",intent=intent,answer=answer,
        sources=citations,retrieved_chunks=[],
        query_analysis={"phrase":term,"grade":grade,"volume":volume,"unit":unit},
        retrieval_trace={"route":"registered_source_wordlist_phrase",
                         "embedding_executed":False,"source_count":len(hits)},
        warnings=(["visual_pdf_transcription_not_teacher_gold"]
                  if any(h.provenance for h in hits) else []),
        speech_text=answer,format_mode="rag_exact_wordlist",
        generation_trace={"validation_status":"source_block_bound_no_generation",
                          "remote_api_used":False},
    )
