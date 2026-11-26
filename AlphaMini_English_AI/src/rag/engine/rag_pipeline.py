"""Single student pipeline: Query Analyzer -> embedding -> SQLite hybrid -> grounded answer.

The authoritative deterministic routes remain in place for exact Wordlist,
curriculum metadata, audio assets and page locators. Semantic retrieval can add
relevant *source evidence*, not invent Unit/Lesson associations. Only the
student-facing web/text endpoints invoke the LLM composer.
"""
from __future__ import annotations

import json
import re

from .query_analyzer import analyze

_AUDIO = frozenset(("audio_activity","audio_playback"))
_DETAILED_LESSON = re.compile(
    r"(?:các|những)\s+(?:phần|lesson|hoạt\s+động|bài\s+tập)\b|"
    r"gồm\s+(?:những|các)\s+(?:phần|lesson|hoạt\s+động|bài\s+tập)|"
    r"nội\s+dung\s+(?:chi\s+tiết|từng\s+(?:lesson|bài|phần)|đoạn\s+văn|bài\s+đọc)",
    re.I,
)
_LEXICON_TOPIC = re.compile(
    r"\b(?:từ\s+vựng|từ\s+ngữ|wordlist|glossary|những\s+từ|"
    r"các\s+từ|từ\s+nào)\b", re.I,
)


def _with_missing_lesson(base, a):
    # A Unit-wide Glossary or Book Map cannot be silently re-labelled as
    # "Lesson 2". Only verified lesson-level source rows can support it.
    return {**base,
        "status":"insufficient_evidence",
        "answer":(
            f"Đã nhận diện lớp {a.grade}, Unit {a.unit_number}, "
            f"{'Lesson '+str(a.lesson_number) if a.lesson_number is not None else a.section}. "
            "Tuy nhiên kho dữ liệu chưa có nguồn bài học đã gắn nhãn và được xác minh "
            "cho Lesson/Section này. Không thể dùng Glossary hoặc khoảng trang Unit "
            "để suy ra nội dung cụ thể của Lesson."
        ),
        "sources":[], "matches":[],
        "warnings":sorted(set([*base.get("warnings",[]),"lesson_evidence_missing"])),
    }


def _topic_fallback(base,a,semantic):
    if (base.get("status") != "insufficient_evidence"
            or a.intent in ("grammar","vocabulary_occurrence","page")
            or a.requires_lesson_evidence
            or a.grade is None
            or not _LEXICON_TOPIC.search(semantic["query"])):
        return base
    topic_match=re.search(
        r"(?:về|liên\s+quan\s+đến|chủ\s+đề)\s+(.+?)"
        r"(?:\s+(?:lớp|grade)\s*\d+|[?.!]?$)",
        semantic["query"],re.I
    )
    if topic_match is None:
        return base
    topic=re.sub(r"\s+"," ",topic_match.group(1)).strip().casefold()
    if len(topic)<3:
        return base
    # A high E5 similarity alone does NOT prove "fine" relates to an
    # environmental topic. For term-list questions require the actual topic
    # phrase in an approved meaning/headword before showing a suggestion.
    hitlist = [
        h for h in semantic["hits"]
        if h["source_type"]=="vocabulary_glossary"
           and h["verification_status"]=="approved"
           and (h.get("semantic_score") or 0)>=.78
           and (topic in (h["metadata"].get("vietnamese") or "").casefold()
                or topic in (h["metadata"].get("english") or "").casefold())
    ]
    if not hitlist:
        return base
    sources=[]
    for idx,hit in enumerate(hitlist[:8],1):
        values=hit["metadata"]
        sources.append({
            "citation":f"S{idx}",
            "source_type":"vocabulary_glossary",
            "verification_status":"approved",
            "document_id":hit["document_id"],
            "grade":hit["grade"],"volume":hit["volume"],
            "unit_number":hit["unit_number"],"unit_title":hit["unit_title"],
            "english":values.get("english") or hit.get("english"),
            "vietnamese":values.get("vietnamese"),
            "ipa":values.get("ipa"),
            "pdf_page":hit["pdf_page"],"printed_page":hit["printed_page"],
        })
    lines=[
        "Các mục từ có liên quan về mặt ngữ nghĩa trong Glossary đã duyệt "
        "(không phải danh sách từ được SGK xác định cho chủ đề này):"
    ]
    for src in sources:
        lines.append(f"- {src['english']} — {src['vietnamese']} "
                     f"(lớp {src['grade']}, Unit {src['unit_number']}, "
                     f"Glossary PDF {src['pdf_page']}) [{src['citation']}]")
    return {**base,"status":"answered","answer":"\n".join(lines),
            "sources":sources,"matches":[],
            "warnings":["semantic_related_words_not_exhaustive"],
            "answer_mode":"source_grounded_hybrid_retrieval"}


def _lesson_result(base, a, hits, *, top_k):
    """Use only actual, Section/Lesson-scoped page content, never BookMap."""
    chosen=sorted(hits,key=lambda h:h["verification_status"]!="verified")[:min(8,max(1,top_k))]
    sources=[]
    for i,h in enumerate(chosen,1):
        sources.append({
            "citation":f"S{i}",
            "source_type":h["source_type"],
            "verification_status":h["verification_status"],
            "document_id":h["document_id"],
            "grade":h["grade"],"volume":h["volume"],
            "unit_number":h["unit_number"],"unit_title":h["unit_title"],
            "lesson_number":h["lesson_number"],"section":h["section"],
            "pdf_page":h["pdf_page"],"printed_page":h["printed_page"],
            "excerpt":h["content"][:850],"chunk_id":h["chunk_id"],
        })
    draft=any(s["verification_status"]=="ocr_unverified" for s in sources)
    prefix=("Các trích đoạn OCR của trang bài học (chưa duyệt) cho " if draft
            else "Các trích đoạn trang bài học đã được xác minh cho ")
    scope=f"lớp {a.grade}, Unit {a.unit_number}, "
    scope+=f"Lesson {a.lesson_number}" if a.lesson_number is not None else str(a.section)
    lines=[prefix+scope+":"]
    for src in sources:
        label=("OCR chưa duyệt" if src["verification_status"]=="ocr_unverified"
               else "đã xác minh")
        lines.append(f"- PDF trang {src['pdf_page']} ({label}): "
                     f"{src['excerpt']} [{src['citation']}]")
    if draft:
        lines.append("Đây là nội dung OCR chưa duyệt, có thể nhận dạng sai; "
                     "không dùng làm đáp án chính thức.")
    return {**base,"status":"answered","answer":"\n".join(lines),
            "sources":sources,"matches":[],
            "warnings":["ocr_pending_human_review"] if draft else [],
            "answer_mode":"lesson_page_evidence"}


def retrieve(question: str, *, grade=None, volume=None, unit_number=None,
             document_id=None, top_k=8, include_unverified_ocr=False,
             kb_provider=None):
    if kb_provider is None:
        raise ValueError("RAG phải nhận nguồn chuẩn từ KB Adapter")
    a=analyze(question,grade=grade,volume=volume,unit_number=unit_number,
              document_id=document_id)
    base=kb_provider.source_answer(question, a, top_k=top_k)
    if base["intent"] in _AUDIO or (
            base["intent"]=="unsupported" and base.get("warnings")==["audio_not_linked"]):
        return {**base,
                "query_analysis":a.as_dict(),
                "retrieval_trace":{"route":"kb_audio_not_verified",
                  "embedding_executed":False,"reason":"Direct audio needs verified media path"},
                "retrieved_chunks":[]}
    # Mixed Wordlist + Unit-audio question is an exact multi-source join;
    # do not let E5/LLM recast downloaded tracks as verified activities.
    if base["intent"]=="unit_resources":
        return {**base,"query_analysis":a.as_dict(),
                "retrieval_trace":{"route":"kb_unit_resources_not_verified",
                                   "embedding_executed":False,
                                   "reason":"Exact book/Unit/Wordlist/local-audio join"},
                "retrieved_chunks":[]}
    if (base["status"] == "answered"
            and base.get("answer_mode") == "kb_typed_glossary"
            and base["intent"] in {"vocabulary", "unit_vocabulary"}):
        return {
            **base, "query_analysis": a.as_dict(),
            "retrieval_trace": {
                "route": "kb_typed_glossary_source_image_checked",
                "embedding_executed": False,
                "source_policy": "image_checked_glossary_not_teacher_approved",
                "reason": "Exact verified KB Wordlist row; do not infer sense from vectors",
            },
            "retrieved_chunks": [],
        }
    if a.conflicts or base["status"]=="ambiguous":
        return {**base,"query_analysis":a.as_dict(),
                "retrieval_trace":{"route":"conflict_or_ambiguity",
                    "embedding_executed":False},"retrieved_chunks":[]}

    # A Unit overview is an exact textbook metadata + page-source join.
    # Do not execute semantic search: unrelated chunks cannot establish
    # a Unit's official "This Unit Includes" contents or page provenance.
    if base["intent"] == "unit_overview":
        if a.requires_lesson_evidence:
            base = _with_missing_lesson(base, a)
        return {**base,
                "query_analysis": a.as_dict(),
                "retrieval_trace": {
                    "route": "kb_unit_profile_source_blocks",
                    "embedding_executed": False,
                    "source_policy": "kb_canonical_source_blocks_not_teacher_approved",
                    "reason": "Direct Unit overview needs exact source page, not embedding similarity",
                },
                "retrieved_chunks": []}

    search=kb_provider.semantic_search
    semantic=search(
        a.retrieval_query,grade=a.grade,volume=a.volume,
        unit_number=a.unit_number,document_id=a.document_id,
        lesson_number=a.lesson_number,section=a.section,
        term=a.term,include_unverified_ocr=include_unverified_ocr,
        top_k=min(max(top_k,3),12)
    )
    # Very important: returned evidence is NOT identical to a complete
    # lesson-level index. A unit title does not prove detailed lesson content.
    if a.requires_lesson_evidence:
        lesson_hits=[
            h for h in semantic["hits"]
            if (h["lesson_number"]==a.lesson_number if a.lesson_number is not None
                else h["section"]==a.section)
            and (h["verification_status"]=="verified" and
                 h["source_type"]=="textbook_page_verified"
                 or (include_unverified_ocr
                     and h["verification_status"]=="ocr_unverified"
                     and h["source_type"]=="textbook_page_ocr_draft"))
        ]
        if not lesson_hits:
            base=_with_missing_lesson(base,a)
        else:
            base=_lesson_result(base,a,lesson_hits,top_k=top_k)
    elif base["intent"]=="curriculum" and _DETAILED_LESSON.search(question):
        # It is not correct to say that a Unit has *these lessons* merely from
        # a BookMap title/page-range record.
        base={**base,"status":"insufficient_evidence",
              "answer":"Metadata hiện chỉ có tên Unit và khoảng trang. "
                       "Chưa có đủ dữ liệu bài học đã đối chiếu để liệt kê "
                       "các phần, hoạt động hoặc nội dung chi tiết.",
              "sources":[],"matches":[],
              "warnings":["lesson_evidence_missing"]}
    else:
        base=_topic_fallback(base,a,semantic)

    return {**base,
        "query_analysis":a.as_dict(),
        "retrieved_chunks":semantic["hits"],
        "retrieval_trace":{
            "route":"query_analysis->kb_source_adapter->kb_hybrid_index",
            "embedding_executed":True,
            "embedding_model":semantic["model"],
            "vector_dimension":semantic.get("vector_dimension"),
            "storage":semantic["storage"],
            "indexed_chunks":semantic["index_documents"],
            "candidate_count":semantic["count"],
            "metadata_filters":semantic["filters"],
            "source_policy":"kb_canonical_source_blocks_not_teacher_approved",
            "full_text_coverage":False,
        },
    }


def public_retrieval(result, *, max_chars=460):
    """Make SQL source evidence safe/compact for a web JSON response."""
    clean=[]
    for h in result.get("retrieved_chunks",[]):
        clean.append({k:h.get(k) for k in (
            "chunk_id","document_id","grade","volume","unit_number",
            "lesson_number","section","pdf_page","printed_page",
            "source_type","verification_status","english","unit_title",
            "semantic_score","lexical_match"
        )}|{"excerpt":h.get("content","")[:max_chars]})
    return clean
