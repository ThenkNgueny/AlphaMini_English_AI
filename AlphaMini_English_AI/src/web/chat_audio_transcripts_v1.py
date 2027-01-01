"""Narrow Audio TXT route shared by Web and the physical-robot Chat API.

No file contents are embedded in RDF or source metadata. The response itself
opens the SHA-checked local TXT only after explicit track selection.
"""
from __future__ import annotations

import time
import uuid

from fastapi import HTTPException



def try_audio_transcript_chat(body, ChatOut):
    # A named printed section (e.g. "Skills 2 Unit 1") must be resolved
    # against the actual PDF curriculum headings, not guessed from the 9
    # unrelated transcript TXT tracks available for that Unit. Explicit
    # Track/TXT requests retain the original SHA-verified transcript route.
    from src.question_answering.curriculum_sections_v1 import parse_section
    from src.question_answering.semantic_facets_v3 import fold
    import re
    section = parse_section(body.question)
    normalized = fold(body.question)
    explicit_transcript = bool(re.search(
        r"\b(?:track\s*\d+|transcript|\btxt\b|tep txt|ban txt)\b", normalized
    ))
    from src.question_answering.coursework_enrichment_v1 import wants_text_only
    from src.question_answering.coursework_rag_v1 import coursework_request
    # "No listening" is an exclusion, never an audio-catalog request.
    from src.question_answering.source_unit_full_dossier_v1 import is_full_dossier
    if (is_full_dossier(body.question) or
            (wants_text_only(body.question) and coursework_request(body.question))) and not explicit_transcript:
        return None
    if (section is not None and not explicit_transcript
            and any(k in section["kinds"] for k in
                    ("skills1", "skills2", "language", "communication",
                     "closer1", "closer2", "getting_started", "project"))):
        return None
    try:
        from src.audio_transcripts.library import parse_request,answer_request,evidence
    except ModuleNotFoundError as exc:
        if exc.name not in {"src.audio_transcripts", "src.audio_transcripts.library"}:
            raise
        # Do not substitute PDF or LLM text for an unavailable audio source.
        if explicit_transcript or re.search(r"\b(?:bai nghe|doan nghe|noi dung nghe|listening|audio)\b", normalized):
            raise HTTPException(503, "Audio TXT source library unavailable; restore the verified transcript library.") from exc
        return None
    # Hard Unit scope and chosen graph are resolved by the caller's direct
    # choices, never from accidental LLM rewriting of the user's request.
    req=parse_request(body.question,grade_scope=body.grade_scope,
                      unit_scope=body.unit_scope)
    if req is None:
        return None
    from src.kb.publication_guard import PRODUCTION_DATASET
    if body.dataset not in (None,PRODUCTION_DATASET) or body.graph:
        raise HTTPException(400, "Audio TXT là danh mục riêng; không thuộc Graph PDF được chọn.")
    if body.kb_enabled is False and body.rag_enabled is False:
        raise HTTPException(400, "Bật ít nhất một chế độ nguồn KB hoặc RAG để tra cứu bản TXT.")
    from src.audio_transcripts.library import matching,verify_fuseki_reference,Answer
    candidates=matching(req) if req.grade is not None else []
    kb_checked=False
    kb_reference_ok=None
    if body.kb_enabled is not False and len(candidates)==1:
        kb_checked=True
        kb_reference_ok=verify_fuseki_reference(candidates[0])
    from . import db as webdb
    started=time.monotonic()
    sid=body.session_id or uuid.uuid4().hex
    webdb.ensure_chat_session(sid)
    webdb.append_chat_message(sid,role="user",content=body.question)
    if kb_checked and not kb_reference_ok and body.rag_enabled is False:
        found=Answer(
            "AUDIO_TRANSCRIPT_KB_REFERENCE_UNAVAILABLE",
            "Chưa xác minh được tên tệp Track trong graph metadata Fuseki. "
            "Không tự lấy TXT từ nguồn khác khi chỉ bật KB.",
            "audio_transcript_kb_reference_missing",(),
        )
    else:
        # RAG-only uses SHA-verified local references. Hybrid can fall back to
        # local RAG when Fuseki cannot validate its isolated metadata graph.
        found=answer_request(req)
    proofs=[evidence(item) for item in found.sources]
    rows=[{key:item[key] for key in ("id","grade","section_kind",
                                   "section_number","track_number",
                                   "relative_path","sha256","source_commit")}
          for item in found.sources]
    response=ChatOut(
        session_id=sid,answer_text=found.answer,intent=found.intent,
        entities={"grades":[req.grade] if req.grade is not None else [],
                  "units":[req.section_number] if req.section_kind=="unit" else [],
                  "section_kind":req.section_kind,"track_number":req.track},
        sparql_query=None,rows=rows,evidence=proofs,
        error=found.error,route="audio_transcript_catalog_sha256",
        duration_ms=int((time.monotonic()-started)*1000),
        graphs=[],qa_backend="audio_transcript_file_reference",
        dataset=body.dataset or PRODUCTION_DATASET,graph=None,
        grade_scope=body.grade_scope,unit_scope=body.unit_scope,
        source_mode="audio_transcript_metadata",
        kb_enabled=body.kb_enabled is not False,
        rag_enabled=body.rag_enabled is not False,
        ollama_enabled=False,
        kb_telemetry={"status":("metadata_graph_verified" if kb_reference_ok is True
                          else "metadata_graph_unavailable" if kb_checked
                          else "not_queried"),
                      "source":"git_commit_transcript_metadata",
                      "metadata_graph_checked":kb_checked,
                      "pdf_verified":False,"source_commit":"21236b0bfaaf620bd5e0d97a404c2c9b29bc5ff3"},
        rag_telemetry={"status":"local_exact_reference","embedding_executed":False,
                       "source_file_loaded":found.intent=="GET_AUDIO_TRANSCRIPT"},
    )
    meta=response.model_dump(exclude={"session_id","answer_text","rows"})
    response.message_id=webdb.append_chat_message(
        sid,role="assistant",content=found.answer,meta=meta,
    )
    return response
