"""Native RAG adapter: canonical KB is the only factual data source.

Only the native
KB-backed implementation in src/rag/engine is imported here: query analysis,
retrieval, grounded validation, response formatting and robot speech.
The KB source adapter replaces all independent Wordlist, BookMap,
PostgreSQL, OCR and PDF ingestion from the external reference.

KB source claims are never upgraded to teacher-approved glossary, verified
lesson, printed page or IPA merely because their text was indexed.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
from typing import Any

from .kb_adapter import KBDataReader, KBSource
from .kb_service import KBBackedRagService, KBHit
from .e5_embedder import configured_embedder
from .embedding_config import active_embedder_name
from .engine.query_analyzer import analyze
from .engine.rag_pipeline import retrieve
from .engine.grounded_generation import _safe_fallback
from .engine.robot_speech import add_speech_text


@dataclass(frozen=True)
class KBRagResult:
    question: str
    status: str
    intent: str
    answer: str
    sources: list[dict[str, Any]]
    retrieved_chunks: list[dict[str, Any]]
    query_analysis: dict[str, Any]
    retrieval_trace: dict[str, Any]
    warnings: list[str]
    speech_text: str
    format_mode: str
    generation_trace: dict[str, Any]
    lexical_coverage: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class KBRagProvider:
    """Provider injecting verified KB text into the single RAG pipeline."""

    def __init__(
        self,
        *,
        reader: KBDataReader | None = None,
        rag_service: KBBackedRagService | None = None,
        selected_graph: str | None = None,
    ) -> None:
        self.reader = reader or KBDataReader()
        self.service = rag_service or KBBackedRagService(
            reader=self.reader,
            embedder=configured_embedder(active_embedder_name()),
        )
        self.selected_graph = selected_graph
        self._resolved: tuple[int, int, int, KBSource] | None = None
        self._last_error = "unresolved_kb_scope"

    def _scope(self, analysis) -> tuple[int, int, int, KBSource] | None:
        if analysis.conflicts or analysis.grade is None or analysis.unit_number is None:
            return None
        if not 1 <= int(analysis.grade) <= 12 or not 1 <= int(analysis.unit_number) <= 30:
            return None
        matched: list[tuple[int, int, int, KBSource]] = []
        for volume in ([analysis.volume] if analysis.volume is not None else [1, 2]):
            if volume not in (1, 2):
                continue
            try:
                source = self.reader.registered_source(int(analysis.grade), int(volume))
                graph = "urn:alphamini:kb-v3:source:" + source.source_sha256
                if self.selected_graph is not None and graph != self.selected_graph:
                    continue
                if (analysis.document_id is not None
                        and analysis.document_id != source.dataset_id):
                    continue
                if int(analysis.unit_number) in self.reader._unit_pages(source).values():
                    matched.append((int(analysis.grade), int(volume),
                                    int(analysis.unit_number), source))
            except (ValueError, KeyError, OSError, TypeError):
                continue
        if len(matched) != 1:
            self._last_error = "ambiguous_or_missing_kb_unit"
            return None
        self._resolved = matched[0]
        return matched[0]

    def _title(self, source: KBSource, unit: int) -> str | None:
        folder = self.reader.profiles_root / source.source_sha256
        for file in (folder / f"unit-{unit:02d}.json",
                     folder / f"unit-{unit}.json"):
            if not file.is_file():
                continue
            data = json.loads(file.read_text(encoding="utf8"))
            if (data.get("grade") == source.grade and data.get("volume") == source.volume
                    and data.get("unit") == unit and data.get("source_graph")
                    == "urn:alphamini:kb-v3:source:" + source.source_sha256):
                return str(data.get("title") or "").strip() or None
        return None

    @staticmethod
    def _source(hit: KBHit, number: int, title: str | None) -> dict[str, Any]:
        return {
            "citation": f"S{number}",
            "source_type": "kb_canonical_source_block",
            "verification_status": ("ai_reconstruction_unverified" if hit.text.startswith("[AI reconstruction unverified]") else "ocr_correction_not_human_verified" if hit.text.startswith("[OCR correction corroborated, not human verified]") else "kb_canonical_text_not_teacher_approved"),
            "source_graph": hit.source_graph,
            "source_sha256": hit.source_sha256,
            "source_block_ids": list(hit.source_block_ids),
            "document_id": hit.dataset_id,
            "grade": hit.grade, "volume": hit.volume,
            "unit_number": hit.unit, "unit_title": title,
            "pdf_page": hit.page,
            "printed_page": None,
            "excerpt": hit.text[:720],
            "content": hit.text[:720],
            "evidence_role": "retrieved_text_not_approved_definition",
        }

    def _kb_matches(self, question: str, grade: int, volume: int, unit: int,
                    top_k: int) -> list[KBHit]:
        try:
            return self.service.search(
                question, grade=grade, volume=volume, unit=unit, top_k=top_k,
            )
        except (FileNotFoundError, ValueError):
            # search() prefers an existing all-units index; on stale manifest,
            # rebuilding a separate Unit index would never repair the retry.
            source = self.reader.registered_source(grade, volume)
            shared = self.service._index_dir(source, None)
            rebuild_unit = None if (shared / "manifest.json").is_file() else unit
            self.service.sync_from_kb(grade, volume, unit=rebuild_unit)
            return self.service.search(
                question, grade=grade, volume=volume, unit=unit, top_k=top_k,
            )

    def source_answer(self, question: str, analysis, *, top_k: int = 8) -> dict:
        """Source provider for the native KB RAG pipeline."""
        base = {
            "status": "insufficient_evidence",
            "intent": analysis.intent,
            "answer": "KB chưa xác minh được đúng nguồn sách/Unit cho câu hỏi.",
            "sources": [], "matches": [],
            "warnings": ["kb_scope_not_verified"],
            "filters": {
                "grade": analysis.grade, "volume": analysis.volume,
                "unit_number": analysis.unit_number,
                "document_id": analysis.document_id,
            },
            "answer_mode": "rag_kb_grounded",
        }
        scope = self._scope(analysis)
        if scope is None:
            return base
        grade, volume, unit, source = scope
        base["filters"] = {
            "grade": grade, "volume": volume, "unit_number": unit,
            "document_id": source.dataset_id,
        }
        title = self._title(source, unit)
        # Never reinterpret a few Unit-wide OCR blocks as a verified Lesson,
        # a Glossary-approved word sense, an audio recording or a grammar rule.
        unsupported = {
            "vocabulary", "vocabulary_reverse", "vocabulary_occurrence",
            "unit_vocabulary", "grammar", "unit_resources", "audio_playback",
            "audio_activity",
        }
        if analysis.requires_lesson_evidence:
            base["answer"] = (
                f"Đã xác định lớp {grade}, tập {volume}, Unit {unit}, "
                "nhưng chưa có SourceBlock xác minh theo Lesson/Section cụ thể."
            )
            base["warnings"] = ["lesson_evidence_missing"]
            return base
        if analysis.intent in {"vocabulary", "unit_vocabulary"}:
            # Typed Glossary rows originate in the same KB Dataset and have
            # individually image-checked meaning/IPA; there is no guessed
            # lexical sense or a second RAG corpus.
            from .kb_glossary_adapter import checked_glossary_answer
            typed = checked_glossary_answer(
                source=source, unit=unit, title=title,
                intent=analysis.intent, term=analysis.term,
                top_k=top_k, profiles_root=self.reader.profiles_root,
            )
            if typed is not None:
                return {**base, **typed}
        if analysis.intent in unsupported:
            base["answer"] = (
                "Đã xác định được sách và Unit trong KB, nhưng chưa có "
                "bằng chứng đã phê duyệt để khẳng định nghĩa từ, IPA, "
                "ngữ pháp hoặc hoạt động âm thanh được hỏi."
            )
            base["warnings"] = ["kb_approved_claim_missing"]
            return base
        if analysis.intent not in {"curriculum", "unit_overview", "page", "book"}:
            return base
        query = question + (" " + title if title else "")
        matches = self._kb_matches(query, grade, volume, unit, max(2,min(top_k,8)))
        # Hash similarity without an FTS match is not evidence.
        selected = [h for h in matches if h.lexical_match]
        if not selected:
            base["warnings"] = ["no_source_text_match"]
            base["answer"] = "Đã xác định đúng Unit nhưng chưa tìm thấy đoạn văn bản khớp câu hỏi."
            return base
        selected = selected[:3]
        sources = [self._source(h,i,title) for i,h in enumerate(selected,1)]
        lines = [
            f"Dữ liệu KB lớp {grade}, tập {volume}, Unit {unit}"
            + (f" — {title}" if title else "") + ":",
            "Các trích dẫn dưới đây là văn bản Dataset KB, "
            "không phải từ vựng/IPA đã được giáo viên duyệt.",
        ]
        for src in sources:
            excerpt = " ".join(src["excerpt"].split())[:360]
            lines.append(
                f"- Trang PDF {src['pdf_page']}: “{excerpt}” [{src['citation']}]"
            )
        base.update({
            "status": "answered",
            "answer": "\n".join(lines),
            "sources": sources,
            "warnings": ["kb_source_text_not_teacher_approved"],
        })
        return base

    def semantic_search(self, question: str, *, grade=None, volume=None,
                        unit_number=None, document_id=None,lesson_number=None,
                        section=None, term=None,include_unverified_ocr=False,
                        top_k=8) -> dict:
        """SQL/embedding hits from validated KB, never original standalone DB."""
        found = self._resolved
        results = []
        if found is not None and lesson_number is None and section is None:
            g,v,u,source = found
            if ((grade is None or int(grade)==g)
                    and (volume is None or int(volume)==v)
                    and (unit_number is None or int(unit_number)==u)
                    and (document_id is None or document_id==source.dataset_id)):
                title = self._title(source, u)
                for hit in self._kb_matches(question,g,v,u,min(max(1,top_k),12)):
                    results.append({
                        "chunk_id":hit.chunk_id,
                        "document_id":hit.dataset_id,
                        "grade":hit.grade,"volume":hit.volume,
                        "unit_number":hit.unit,
                        "lesson_number":None,"section":None,
                        "pdf_page":hit.page,"printed_page":None,
                        "source_type":"kb_canonical_source_block",
                        "verification_status":("ai_reconstruction_unverified" if hit.text.startswith("[AI reconstruction unverified]") else "ocr_correction_not_human_verified" if hit.text.startswith("[OCR correction corroborated, not human verified]") else "kb_canonical_text_not_teacher_approved"),
                        "english":None,"unit_title":title,
                        "content":hit.text,
                        "metadata":{
                            "source_graph":hit.source_graph,
                            "source_sha256":hit.source_sha256,
                            "source_block_ids":list(hit.source_block_ids),
                        },
                        "semantic_score":hit.dense_score,
                        "lexical_match":hit.lexical_match,
                        "rank_score":hit.score,
                    })
        return {
            "query":question,
            "model":type(self.service.embedder).__name__,
            "vector_dimension":self.service.embedder.dim,
            "storage":"kb_derived_sqlite_fts5_plus_vectors",
            "index_documents":1 if found else 0,
            "filters":{
                "grade":grade,"volume":volume,"unit_number":unit_number,
                "document_id":document_id,"lesson_number":lesson_number,
                "section":section,
            },
            "hits":results,"count":len(results),
        }



def _exact_request(question: str):
    """Only explicit structural questions; no fixture-specific words/titles."""
    import re
    from src.question_answering.source_unit_multifact_v1 import parse_unit_title_plus_sentence
    from src.question_answering.cross_grade_query_v1 import parse_cross_grade_request, _fold
    multi = parse_unit_title_plus_sentence(question)
    if multi is not None:
        return ("unit_title_sentence", multi)
    q = _fold(question)
    quotes = re.findall(r"""['"“‘]([^'"”’]{2,110})['"”’]""", question)
    # Explicit page queries must never infer a Unit or a printed page number.
    a = analyze(question)
    if a.pdf_page is not None and a.page_kind == "pdf" and a.grade is not None and not quotes and not a.requires_lesson_evidence:
        return ("pdf_page", a.pdf_page)
    if (a.grade is not None and a.unit_number is None
            and re.search(r"\b(?:bao nhieu|how many|so luong|dem(?: so)?|count(?: the)?)\s+units?\b",q)):
        return ("unit_count", a.grade)
    if (len(quotes)==1 and re.search(r"\bunits?\b",q)
            and a.grade is None and re.search(r"\b(?:clarification|lam ro|muon hoc|want)\b",q)
            and not re.search(r"\b(?:meaning|nghia|grammar|ngu phap|ipa)\b",q)):
        return ("unit_title_clarification",quotes[0])
    if (len(quotes)==1 and re.search(r"\b(?:sourceblock|source block|khoi nguon)\b",q)
            and re.search(r"\b(?:pdf|trang)\b",q)):
        return ("exact_provenance",quotes[0])
    if (a.grade is not None and len(quotes)==1
            and re.search(r"\b(?:appear|appears|xuat hien|o dau|where)\b",q)
            and not re.search(r"\b(?:meaning|nghia|ipa|pronunciation|phat am|translate|dich)\b",q)):
        return ("exact_text_locations",quotes[0])
    if (a.grade is not None and a.unit_number is not None
            and not quotes and not a.requires_lesson_evidence
            and not re.search(r"\b(?:translate|translation|dich|nghia|meaning|grammar|ngu phap|ipa|pronunciation)\b",q)
            and re.search(r"\b(?:mot cau tieng anh co nguon|one sourced english sentence)\b",q)):
        return ("unit_sentence",a.unit_number)
    # Named title must precede quoted-word occurrence routing.
    if (len(quotes) == 1 and re.search(r"\bunits?\b", q)
            and re.search(r"\b(?:ten|tua de|title|titled|named|called)\b", q)
            and re.search(r"\b(?:lop|grades?|classes?|books?|tap|volumes?)\b", q)
            and re.search(r"(?:\b(?:which|what)\s+(?:registered\s+)?(?:grades?|classes?|books?|volumes?)\b|\b(?:lop|tap|khoi|sach)\s+(?:va\s+tap\s+)?(?:nao|may)\b|\b(?:nam|thuoc)\s+(?:o|trong)\b)", q)
            and not re.search(r"\b(?:grammar|ngu phap|vocabulary|tu vung|examples?|vi du|dich|translate|meaning|nghia|pronunciation|ipa)\b", q)):
        return ("unit_title_locations", quotes[0])
    cross = parse_cross_grade_request(question)
    if cross and cross.kind == "WORD_ACROSS_GRADES" and not re.search(r"\b(?:units?|nghia|meaning|ipa|pronunciation|phat am|translate|dich|examples?|vi du)\b", q):
        if re.fullmatch(r"[A-Za-z][A-Za-z -]{0,74}", cross.value):
            return ("exact_word_locations", cross.value)
    return None


def _exact_dataset_answer(question, request, *, reader=None, selected_graph=None,
                          grade=None, volume=None, unit_number=None):
    """Exact retrieval from the existing RAG corpus, not SPARQL or generation.

    Rebind each excerpt to an actual Dataset SourceBlock. Unit scope comes
    from the same registered book's existing profiles, never vector scores.
    """
    import re
    import unicodedata
    from src.ingestion.grade_collections import ALL_VOLUMES
    from .word_multifacet import _citation
    reader = reader or KBDataReader()
    kind, target = request
    analysis = analyze(question, grade=grade, volume=volume, unit_number=unit_number)
    a = analysis.as_dict()
    def norm(value):
        return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", str(value or "")).casefold()))
    def lexical_norm(value):
        return " ".join(unicodedata.normalize("NFKC", str(value or "")).casefold().split())
    found, warnings, lines = [], [], []
    scanned = 0
    intent = {"unit_title_sentence":"UNIT_MULTI_FACT",
              "unit_title_locations":"UNIT_TITLE_LOCATIONS",
              "exact_word_locations":"WORD_ACROSS_GRADES",
              "exact_text_locations":"SOURCE_OCCURRENCE",
              "exact_provenance":"EXACT_PROVENANCE",
              "pdf_page":"GET_PAGE_CONTENT",
              "unit_count":"COUNT_UNITS",
              "unit_sentence":"GET_ENGLISH_SENTENCES",
              "unit_title_clarification":"CLARIFICATION_NEEDED"}[kind]
    def result(status, answer):
        return KBRagResult(question=question,status=status,intent=intent,
            answer=answer,sources=found,retrieved_chunks=[],query_analysis=a,
            retrieval_trace={"route":"registered_dataset_exact_"+kind,
                "embedding_executed":False,"books_scanned":scanned,
                "source_policy":"physical_dataset_anchors_not_teacher_approved"},
            warnings=warnings,speech_text=answer,format_mode="rag_exact_source",
            generation_trace={"validation_status":"source_bound_no_generation"})
    if analysis.conflicts:
        return result("insufficient_evidence","Phạm vi sách trong câu hỏi chưa thống nhất.")
    if kind == "unit_title_sentence":
        if any(x is not None and x != y for x,y in
               ((grade,target.grade),(volume,target.volume),(unit_number,target.unit))):
            return result("insufficient_evidence","Phạm vi được chọn không khớp câu hỏi.")
        slots=[(target.grade,target.volume)]
    else:
        slots=[(g,v) for g,vs in ALL_VOLUMES.items() for v in vs
               if (analysis.grade is None or analysis.grade==g)
               and (analysis.volume is None or analysis.volume==v)]
    if kind in ("pdf_page","unit_sentence") and len(slots)!=1 and selected_graph is None:
        return result("ambiguous","Vui lòng chọn lớp và tập sách cụ thể.")
    counted = set()
    count_books = set()
    def cite(source,page,block,unit,title,role,word=None):
        text=str(block.get("normalized_text") or block.get("text") or "").strip()
        item=_citation(source,page,block["block_id"],text,unit=unit,
                       role=role,number=len(found)+1)
        item["unit_title"]=title
        if word is not None:item["word"]=word
        item["ocr_review_pending"]=bool(block.get("needs_review") or
                                      (block.get("quality") or {}).get("needs_review"))
        found.append(item)
        return item
    for g,v in slots:
        try:
            source=reader.registered_source(g,v)
            graph="urn:alphamini:kb-v3:source:"+source.source_sha256
            if selected_graph is not None and selected_graph!=graph:continue
            profiles=[]
            for path in sorted((reader.profiles_root/source.source_sha256).glob("unit-*.json")):
                p=json.loads(path.read_text("utf8"))
                if (p.get("source_graph")==graph and p.get("grade")==g
                        and p.get("volume")==v and type(p.get("unit")) is int):
                    profiles.append(p)
            if kind=="unit_title_sentence":
                profiles=[p for p in profiles if p["unit"]==target.unit]
            elif kind in ("unit_title_locations","unit_title_clarification"):
                profiles=[p for p in profiles if norm(p.get("title")).replace(" ","")==norm(target).replace(" ","")]
            elif kind=="unit_sentence":
                profiles=[p for p in profiles if p["unit"]==target]
            if kind in ("unit_title_sentence","unit_title_locations","unit_title_clarification","unit_sentence") and not profiles:
                scanned+=1
                continue
            doc=reader._dataset(source)
            page_map=reader._unit_pages(source)
            scanned+=1
            pages={int(p["page_number"]):p.get("blocks",[]) for p in doc["pages"]}
            if kind=="pdf_page":
                last=doc.get("total_pages")
                if type(last) is not int or last<1:raise ValueError("invalid PDF extent")
                if not 1<=target<=last:
                    return result("insufficient_evidence",f"Trang PDF {target} không tồn tại trong sách lớp {g}, tập {v}; PDF có {last} trang (ngoài phạm vi).")
                for b in pages.get(target,[]):
                    if not b.get("block_id") or not str(b.get("normalized_text") or b.get("text") or "").strip():continue
                    u=page_map.get(target)
                    if analysis.unit_number is not None and u!=analysis.unit_number:continue
                    hit=cite(source,target,b,u,None,"pdf_page_text")
                    lines.append(f"- {hit['excerpt']} [{hit['citation']}]")
                    if len(found)>=200:
                        warnings.append("bounded_result_not_exhaustive");break
                if lines:lines.insert(0,f"Văn bản OCR trang PDF {target}, lớp {g}, tập {v}:")
                continue
            if kind in ("exact_word_locations","exact_text_locations","exact_provenance"):
                for page,blocks in pages.items():
                    for b in blocks:
                        text=str(b.get("normalized_text") or "").strip()
                        if ((kind!="exact_word_locations" or b.get("content_type")=="vocabulary") and lexical_norm(text)==lexical_norm(target)
                                and b.get("block_id")):
                            u=page_map.get(page)
                            if analysis.unit_number is not None and u!=analysis.unit_number:continue
                            title=next((p.get("title") for p in profiles if p["unit"]==u),None)
                            hit=cite(source,page,b,u,title,
                                     "exact_vocabulary_occurrence" if kind=="exact_word_locations" else "exact_text_occurrence",text if kind=="exact_word_locations" else None)
                            lines.append(f"- Lớp {g}, tập {v}"+(f", Unit {u}" if u else "")+
                                         f", trang PDF {page}: {hit['excerpt']} (SourceBlock {b['block_id']}) [{hit['citation']}]")
                            if len(found)>=100:
                                warnings.append("bounded_result_not_exhaustive")
                                break
                    if len(found)>=100:break
                if len(found)>=100:break
                continue
            for p in profiles:
                u=p["unit"];title=str(p.get("title") or "").strip()
                start=int((p.get("pdf_pages") or {}).get("start") or 0)
                if not title or page_map.get(start)!=u:continue
                title_norm=norm(title)
                # Prefer full title; permit contiguous heading fragments on
                # the first page, never a running head or later mention.
                header=[b for b in pages.get(start,[])[:14] if b.get("block_id")
                        and b.get("content_subtype")!="running_head"]
                if analysis.unit_number is not None and u!=analysis.unit_number:continue
                if kind=="unit_sentence":
                    from src.question_answering.source_sentence_quality_v3 import is_complete_english_sentence
                    for ex in p.get("language_examples",[]):
                        if ex.get("status")!="source_verbatim" or not is_complete_english_sentence(str(ex.get("text") or "")):continue
                        for ref in ex.get("evidence",[]):
                            page=ref.get("page")
                            if ref.get("graph")!=graph or page_map.get(page)!=u:continue
                            b=next((b for b in pages.get(page,[]) if b.get("block_id")==ref.get("block")),None)
                            if not b or lexical_norm(b.get("normalized_text"))!=lexical_norm(ex.get("text")):continue
                            hit=cite(source,page,b,u,title,"source_sentence")
                            lines.append(f"Câu tiếng Anh từ Unit {u}, lớp {g}, tập {v}: {hit['excerpt']} (trang PDF {page}, SourceBlock {b['block_id']}) [{hit['citation']}]")
                            break
                        if lines:break
                    continue
                exact=[b for b in header if norm(b.get("normalized_text")).replace(" ","")==title_norm.replace(" ","")]
                fragments=exact or [b for b in header if norm(b.get("normalized_text"))
                    and len(norm(b.get("normalized_text")).split())>=2
                    and (" "+norm(b.get("normalized_text"))+" ") in (" "+title_norm+" ")]
                if kind=="unit_count":
                    # Count distinct Unit profiles with a matching page boundary
                    # and actual printed Unit marker, not title similarity.
                    from .kb_adapter import unit_count_heading_blocks
                    markers=unit_count_heading_blocks(p,pages.get(start,[]))
                    if not markers:continue
                    for marker in markers:
                        cite(source,start,marker,u,title,"unit_count_anchor")
                    counted.add((graph,u))
                    continue
                if not fragments:continue
                if not exact:
                    covered=set(" ".join(norm(b.get("normalized_text")) for b in fragments).split())
                    if not set(title_norm.split()).issubset(covered):
                        # OCR sometimes joins title words. Require ordered contiguous
                        # fragments matching the complete profile title after spacing.
                        compact=title_norm.replace(" ","")
                        parts=[b for b in header if norm(b.get("normalized_text")).replace(" ","")
                               and norm(b.get("normalized_text")).replace(" ","") in compact
                               and len(norm(b.get("normalized_text")).replace(" ",""))>=3]
                        if "".join(norm(b.get("normalized_text")).replace(" ","") for b in parts)!=compact:continue
                        fragments=parts
                if kind=="unit_title_sentence":
                    example=None
                    for ex in p.get("language_examples",[]):
                        if ex.get("status")!="source_verbatim":continue
                        for ref in ex.get("evidence",[]):
                            page=ref.get("page")
                            if ref.get("graph")!=graph or page_map.get(page)!=u:continue
                            b=next((b for b in pages.get(page,[]) if b.get("block_id")==ref.get("block")),None)
                            if b and norm(b.get("normalized_text"))==norm(ex.get("text")) and norm(ex.get("text")):
                                example=(page,b);break
                        if example:break
                    if not example:continue
                citations=[cite(source,start,b,u,title,"unit_title_anchor") for b in fragments]
                label=f"Unit {u} – {title} (lớp {g}, tập {v}), trang PDF {start}"
                lines.append(label+" "+"".join("["+x["citation"]+"]" for x in citations))
                if kind=="unit_title_sentence":
                    page,b=example
                    hit=cite(source,page,b,u,title,"source_sentence")
                    lines.append(f"Câu tiếng Anh: {hit['excerpt']} (trang PDF {page}) [{hit['citation']}]")
            if kind=="unit_count":
                expected_units={p["unit"] for p in profiles}
                actual_units={u for gr,u in counted if gr==graph}
                if expected_units and actual_units==expected_units and actual_units==set(page_map.values()):
                    count_books.add((g,v))
                else:warnings.append(f"incomplete_unit_count_{g}_{v}")
        except (OSError, ValueError, KeyError, TypeError):
            warnings.append(f"source_unavailable_{g}_{v}")
    if kind=="unit_count":
        if not counted or warnings or (selected_graph is None and count_books!=set(slots)):
            found.clear()
            return result("insufficient_evidence","Chưa đủ phạm vi nguồn đã đăng ký để xác định tổng số Unit.")
        found[0]["unit_count"]=len(counted)
        found[0]["count_scope_grade"]=analysis.grade
        found[0]["count_scope_volume"]=analysis.volume
        found[0]["count_scope_graph"]=selected_graph
        lines=[f"Theo danh mục Unit có nguồn trong Dataset, lớp {analysis.grade}"+
               (f", tập {analysis.volume}" if analysis.volume else "")+
               f" có {len(counted)} Unit. Số lượng theo hồ sơ nguồn, chưa nghiệm thu mục lục độc lập."]
    if kind=="unit_title_clarification":
        if len({(s["source_graph"],s["unit_number"]) for s in found})>1:
            lines.insert(0,"Có nhiều Unit trùng tên hoặc khác cách viết OCR. Bạn muốn học lớp nào, tập nào?")
        elif not found:
            return result("ambiguous","Bạn muốn học lớp nào, tập nào? Chưa xác định được Unit từ tên đã nêu.")
        else:
            lines.insert(0,"Bạn muốn xác nhận lớp nào, tập nào trước khi học Unit này?")
    if not found:
        return result("insufficient_evidence","Chưa tìm được bằng chứng phù hợp trong phạm vi Dataset đã đăng ký.")
    if kind=="exact_word_locations":
        lines.insert(0,f"Các khối từ vựng khớp chính xác “{target}” trong Dataset (không phải toàn bộ lần xuất hiện trong văn bản):")
    if warnings:lines.append("Một phần nguồn chưa truy xuất đầy đủ; không kết luận danh sách đầy đủ.")
    if any(x.get("ocr_review_pending") for x in found):
        lines.append("Có bằng chứng OCR còn chờ đối chiếu.")
    lines.append("Nguồn: Dataset sách; chưa được giáo viên thẩm định độc lập.")
    return result("answered","\n".join(lines))


def _registered_unit_overview(question, *, reader=None, selected_graph=None,
                              grade=None, volume=None, unit_number=None):
    """Resolve numbered Unit by registry, not by embedding or fixed answers."""
    import re
    from src.ingestion.grade_collections import ALL_VOLUMES
    from src.question_answering.source_unit_title_v3 import (
        _numbered_title_tail, _numbered_title_matches_tail,
    )
    from src.question_answering.source_sentence_quality_v3 import is_complete_english_sentence
    from .kb_adapter import unit_count_heading_blocks
    from .word_multifacet import _citation
    a = analyze(question,grade=grade,volume=volume,unit_number=unit_number)
    reader = reader or KBDataReader()
    found, warnings = [], []
    def result(status, answer):
        return KBRagResult(question=question,status=status,intent="unit_overview",
            answer=answer,sources=found,retrieved_chunks=[],query_analysis=a.as_dict(),
            retrieval_trace={"route":"registered_unit_profile_sourceblocks",
                             "embedding_executed":False},
            warnings=warnings,speech_text=answer,format_mode="rag_exact_source",
            generation_trace={"validation_status":"source_bound_no_generation"})
    if a.conflicts or a.unit_number is None or not 1<=a.unit_number<=30:
        return result("insufficient_evidence","Phạm vi lớp, tập hoặc Unit không hợp lệ.")
    candidates=[]
    for g,vs in ALL_VOLUMES.items():
        if a.grade is not None and g!=a.grade:continue
        for v in vs:
            if a.volume is not None and v!=a.volume:continue
            try:
                source=reader.registered_source(g,v)
                graph="urn:alphamini:kb-v3:source:"+source.source_sha256
                if selected_graph is not None and graph!=selected_graph:continue
                owner=reader._unit_pages(source)
                u=a.unit_number
                pages=[n for n,x in owner.items() if x==u]
                if not pages:continue
                profile=json.loads((reader.profiles_root/source.source_sha256/f"unit-{u:02d}.json").read_text("utf8"))
                if (profile.get("source_graph")!=graph or profile.get("unit")!=u or
                    profile.get("grade")!=g or profile.get("volume")!=v or
                    profile.get("pdf_pages",{}).get("start")!=min(pages)):
                    raise ValueError("profile_identity")
                candidates.append((source,graph,owner,profile))
            except (OSError,ValueError,KeyError,TypeError):
                warnings.append(f"source_profile_unavailable_{g}_{v}")
    tail=_numbered_title_tail(question)
    if tail and tail[0]:
        matching=[x for x in candidates if _numbered_title_matches_tail(tail[0],x[3].get("title",""))]
        if matching:candidates=matching
        elif tail[1] and not re.match(r"^(?:day|hoc|noi dung|what|which|how|tom tat|giai thich)\b",tail[0]):
            return result("insufficient_evidence","Số Unit và tên bài không khớp với hồ sơ nguồn.")
    if warnings:
        return result("insufficient_evidence","Không thể kiểm tra đầy đủ phạm vi sách đã đăng ký.")
    if not candidates:
        return result("insufficient_evidence","Không tìm thấy Unit trong lớp/tập sách đã đăng ký.")
    if len(candidates)>1:
        choices=[f"- Unit {p['unit']} – {p['title']}: lớp {b.grade}, tập {b.volume}."
                 for b,_,_,p in candidates[:25]]
        return result("ambiguous","Bạn muốn tra Unit của lớp/tập nào?\n"+"\n".join(choices))
    source,graph,owner,profile=candidates[0]
    u=profile["unit"];title=profile.get("title","");start=profile["pdf_pages"]["start"]
    doc=reader._dataset(source)
    pages={int(p["page_number"]):p.get("blocks",[]) for p in doc["pages"]}
    by_block={(n,b["block_id"]):b for n,bs in pages.items()
              if owner.get(n)==u for b in bs if b.get("block_id")}
    def text(b):return str(b.get("normalized_text") or b.get("text") or "").strip()
    def compact(t):return "".join(re.findall(r"\w",str(t).casefold()))
    def cite(n,b,role="pdf_page_text"):
        item=_citation(source,n,b["block_id"],text(b),unit=u,role=role,number=len(found)+1)
        item["unit_title"]=title;found.append(item)
        return f"[{item['citation']}]"
    # A named/numbered Unit topic question can reuse the same visually
    # compared Vietnamese brief as KB, while RAG still independently binds
    # every source anchor to the physical registered Dataset SourceBlock.
    # Detailed vocabulary/grammar requests keep the existing source formatter.
    from src.question_answering.source_unit_title_v3 import parse_unit_title_request
    from src.question_answering.unit_topic_brief_v1 import (
        unit_topic_overview, requests_detail,
    )
    from src.question_answering.source_unit_study_summary_v2 import (
        parse_study_intent, render_unit_study_summary,
    )
    from src.question_answering.unit_topic_brief_v1 import reviewed_unit_topic_brief
    topic_request = parse_unit_title_request(question)
    study_request = parse_study_intent(question)
    if (study_request is not None or
            topic_request is not None and topic_request.topic_question
            and not requests_detail(question)):
        source_rows = [
            {
                "source_type": "verified_source_block", "graph": graph,
                "grade": str(source.grade), "volume": str(source.volume),
                "unit_number": str(u), "page": str(page), "block": block_id,
                "label": text(block),
                "kind": block.get("content_type") or "other",
            }
            for (page, block_id), block in by_block.items()
        ]
        from src.question_answering.unit_learning_explainer_v1 import (
            render_unit_learning,
        )
        primary=(
            render_unit_learning(
                profile,source_rows,question,reader=reader,
            ) if topic_request and topic_request.topic_question
                 and (int(source.grade)<=5 or (
                     study_request is None
                     and topic_request.unit_number is not None
                 )) else None
        )
        reviewed=(
            reviewed_unit_topic_brief(profile,source_rows)
            if study_request is None or not study_request.facets
            else None
        )
        detailed=(
            render_unit_study_summary(
                profile,source_rows,question,use_model=False,reader=reader,
            ) if study_request is not None else None
        )
        brief=(primary or reviewed or detailed or
               unit_topic_overview(profile,source_rows))
        if brief is not None:
            summary, proofs = brief
            # A compact, page-diverse citation set. All cited rows are
            # checked against the original registered Dataset first.
            by_page_proofs = {}
            for anchor in proofs:
                page = int(anchor["page"])
                bid = str(anchor["block"])
                if (page,bid) not in by_block:
                    continue
                if text(by_block[(page,bid)])!=anchor["label"]:
                    continue
                by_page_proofs.setdefault(page,[])
                # Preserve the full trusted PDF-image-reviewed citation
                # bundle (legacy Family life regression expects 10+ distinct
                # proof cells). New broad syllabus sampling is capped to
                # four rows per page to prevent evidence overload.
                if reviewed is not None and primary is None or len(by_page_proofs[page])<4:
                    by_page_proofs[page].append((page,bid))
            selected=[
                pair for pg in sorted(by_page_proofs)
                for pair in by_page_proofs[pg]
            ][:44]
            if reviewed is not None and primary is None and len(selected)<10:
                # Reviewed short briefs can have only 7 directly associated
                # crop anchors. Keep the visually checked prose, but add
                # independent same-Unit textbook example blocks as supporting
                # citations so the user's provenance panel is not weaker
                # than the established RAG unit-title route.
                seen=set(selected)
                for example in profile.get("language_examples") or []:
                    for proof in example.get("evidence") or []:
                        if proof.get("graph")!=graph:
                            continue
                        key=(proof.get("page"),proof.get("block"))
                        if key in seen or key not in by_block:
                            continue
                        if len(text(by_block[key]))<10:
                            continue
                        selected.append(key)
                        seen.add(key)
                        if len(selected)>=10:
                            break
                    if len(selected)>=10:
                        break
            # A Unit summary states the lesson title. Preserve its real
            # printed PDF opener, not merely downstream Wordlist evidence.
            # Do not invent an anchor: only cite the immutable registered
            # Dataset block used by the existing typed title verifier.
            if not any(pg == start for pg, _ in selected):
                openers = unit_count_heading_blocks(profile, pages.get(start, []))
                if openers:
                    opener = openers[0]
                    opener_key = (start, opener.get("block_id"))
                    if opener_key in by_block:
                        selected = [opener_key, *selected[:43]]
            refs=[
                cite(pg,by_block[(pg,bid)],"unit_topic_brief_anchor")
                for pg,bid in selected
            ]
            # A printed Unit's Wordlist can be hundreds of PDF pages after
            # its lessons. It is still in the SAME registered PDF and each
            # exact SourceBlock is authenticated in render_unit_study_summary.
            # Keep those words as factual citations instead of silently
            # discarding their proofs just because they are outside the
            # instructional page range.
            for extra in (primary,detailed):
              if extra is not None:
                for proof in extra[1]:
                    pg=int(proof["page"])
                    bid=str(proof["block"])
                    if (pg,bid) in by_block or pg not in pages:
                        continue
                    block=next((b for b in pages[pg]
                                if b.get("block_id")==bid),None)
                    if block is None or text(block)!=proof.get("label"):
                        continue
                    refs.append(cite(pg,block,"unit_wordlist_headword"))
            # Source citations are already returned in structured RAGResult
            # metadata. Do not append internal SourceBlock inventory to the
            # child-facing explanation; it already includes book/PDF pages.
            return result("answered", summary)

    heading=unit_count_heading_blocks(profile,pages.get(start,[]))
    if not heading:
        return result("insufficient_evidence","Chưa xác minh được tiêu đề hoặc mốc trang mở đầu Unit.")
    # In addition to the Unit marker, look for the actual complete title.
    # If OCR damaged the title, keep the distinction between profile name
    # and verbatim text rather than claiming an exact printed transcription.
    header=pages.get(start,[])[:14]
    title_blocks=[]
    for i in range(len(header)):
        for j in range(i+1,min(len(header),i+4)+1):
            if compact(" ".join(text(b) for b in header[i:j]))==compact(title):
                title_blocks=header[i:j];break
        if title_blocks:break
    chosen={b["block_id"]:b for b in heading+title_blocks}
    refs=" ".join(cite(start,b,"unit_title_anchor") for b in chosen.values())
    lines=[f"**Unit {u} – {title}** (Lớp {source.grade}, tập {source.volume}) {refs}"]
    if not title_blocks:
        lines.append("Tên bài theo hồ sơ Unit; chữ OCR trên trang mở đầu có thể chưa đầy đủ.")
    def bound(item,key):
        value=str(item.get(key) or "").strip()
        for ref in item.get("evidence",[]):
            if ref.get("graph")!=graph:continue
            n=ref.get("page");b=by_block.get((n,ref.get("block")))
            if b and value and " ".join(text(b).casefold().split())==" ".join(value.casefold().split()):
                return n,b,value
        return None
    from src.question_answering.unit_lexical_facets_v1 import unit_wordlist_terms, _STOPWORDS
    # A raw OCR vocabulary tag alone is not sufficient to teach a headword.
    # Reuse the existing printed Wordlist-to-Unit assignment and rebind the
    # headword to the physical block (Wordlist may lie outside lesson pages).
    word_rows=[]
    all_blocks={(n,b["block_id"]):b for n,bs in pages.items()
                for b in bs if b.get("block_id")}
    for item in unit_wordlist_terms(profile, root=reader.datasets_root, maximum=9):
        word=str(item.get("word") or "").strip()
        ref=item.get("source") or {}
        n=ref.get("page");b=all_blocks.get((n,ref.get("block")))
        if (ref.get("graph")!=graph or not b or not word or
                not re.fullmatch(r"[A-Za-z][A-Za-z -]{1,55}",word) or
                word.casefold() in _STOPWORDS):
            continue
        raw=re.sub(r"\s*\([a-z]{1,5}\)\s*$","",text(b),flags=re.I).strip()
        if raw.casefold()!=word.casefold():
            continue  # do not silently substitute image corrections
        word_rows.append(f"- {word} — Wordlist trang PDF {n}. {cite(n,b)}")
    if word_rows:
        lines.extend(["**Từ vựng theo Wordlist của Unit:**",*word_rows])
    for section,items,key,limit in (
        ("Các mục học theo sách",profile.get("printed_learning_outline",{}).get("fields",[]),"label_en",6),
        ("Câu mẫu trong Unit",profile.get("language_examples",[]),"text",3),
    ):
        rows=[];seen=set()
        for item in items:
            match=bound(item,key)
            if not match:continue
            n,b,value=match
            if key=="text" and (item.get("status")!="source_verbatim" or not is_complete_english_sentence(value)):continue
            if value.casefold() in seen:continue
            seen.add(value.casefold())
            rows.append(f"- {value} — trang PDF {n}. {cite(n,b)}")
            if len(rows)>=limit:break
        if rows:lines.extend([f"**{section}:**",*rows])
    if len(found)==len(chosen):
        lines.append("Chưa có mục nội dung chi tiết khớp nguyên văn để trình bày.")
    lines.append(f"Nguồn: PDF trang {min(n for n,x in owner.items() if x==u)}–{max(n for n,x in owner.items() if x==u)}. Nội dung OCR có thể cần đối chiếu.")
    return result("answered","\n".join(lines))


def _registered_unit_set(question, request, *, reader=None, selected_graph=None,
                         grade=None, volume=None, unit_number=None):
    """RAG-only set lookup via verified physical titles, no Fuseki fallback."""
    import re
    from src.ingestion.grade_collections import ALL_VOLUMES
    from src.question_answering.source_multigrade_unit_titles_v3 import resolve_unit_set_grades,format_unit_set
    from .word_multifacet import _citation
    reader=reader or KBDataReader()
    grades,error=resolve_unit_set_grades(request)
    sources,rows,warnings=[],[],[]
    def result(status,answer):
        return KBRagResult(question=question,status=status,intent="LIST_UNITS",
            answer=answer,sources=sources,retrieved_chunks=[],query_analysis={},
            retrieval_trace={"route":"registered_unit_set_sourceblocks","embedding_executed":False},
            warnings=warnings,speech_text=answer,format_mode="rag_exact_source",
            generation_trace={"validation_status":"source_bound_no_generation"})
    if error:
        return result("ambiguous","Hãy nêu rõ phạm vi lớp/tập/Unit hoặc toàn bộ chương trình.")
    if (grade is not None and set(grades)!={grade}
            or volume is not None and request.volume not in (None,volume)
            or unit_number is not None and set(request.ordinals)!={unit_number}):
        return result("insufficient_evidence","Phạm vi được chọn mâu thuẫn với yêu cầu nhiều lớp/Unit.")
    def compact(value):
        return "".join(re.findall(r"\w",str(value or "").casefold()))
    for g in grades:
        for v in ALL_VOLUMES.get(g,()):
            if request.volume is not None and v!=request.volume:continue
            if volume is not None and v!=volume:continue
            try:
                b=reader.registered_source(g,v)
                graph="urn:alphamini:kb-v3:source:"+b.source_sha256
                if selected_graph is not None and selected_graph!=graph:
                    warnings.append("selected_graph_restricts_scope");continue
                owner=reader._unit_pages(b)
                doc=reader._dataset(b)
                pages={int(p["page_number"]):p.get("blocks",[]) for p in doc["pages"]}
                for u in request.ordinals:
                    unit_pages=[n for n,k in owner.items() if k==u]
                    if not unit_pages:continue
                    start=min(unit_pages)
                    profile=json.loads((reader.profiles_root/b.source_sha256/f"unit-{u:02d}.json").read_text("utf8"))
                    title=profile.get("title")
                    if (profile.get("source_graph")!=graph or profile.get("grade")!=g
                            or profile.get("volume")!=v or profile.get("unit")!=u
                            or profile.get("pdf_pages",{}).get("start")!=start or not title):
                        warnings.append(f"profile_identity_{g}_{v}_{u}");continue
                    header=pages.get(start,[])[:14]
                    match=None
                    for i in range(len(header)):
                        for j in range(i+1,min(len(header),i+4)+1):
                            fragment=header[i:j]
                            if (all(x.get("block_id") and x.get("content_subtype")!="running_head" for x in fragment)
                                    and compact(" ".join(str(x.get("normalized_text") or x.get("text") or "") for x in fragment))==compact(title)):
                                match=fragment;break
                        if match:break
                    if not match:
                        warnings.append(f"title_anchor_missing_{g}_{v}_{u}");continue
                    for block in match:
                        raw=str(block.get("normalized_text") or block.get("text") or "").strip()
                        item=_citation(b,start,block["block_id"],raw,unit=u,
                                       role="unit_title_anchor",number=len(sources)+1)
                        item["unit_title"]=title;sources.append(item)
                    rows.append({"grade":g,"volume":v,"unit_number":u,"unit_title":title,"page":start})
            except (OSError,ValueError,TypeError,KeyError):
                warnings.append(f"source_unavailable_{g}_{v}")
    if not rows:
        return result("insufficient_evidence","Chưa xác minh được Unit trong phạm vi nguồn đã chọn.")
    return result("answered",format_unit_set(rows,request,grades,incomplete=bool(warnings)))


def _registered_named_title_overview(
    question, *, reader=None, selected_graph=None, grade=None, volume=None,
) -> KBRagResult | None:
    """Resolve a quoted/named Unit title from the ONE registered KB Dataset.

    An ordinary title/topic query must not be misrouted as a WordSense
    lookup just because the title contains a vocabulary headword.
    Resolution is exact and case/diacritic normalized; no title mapping
    or grade-specific source content is hardcoded.
    """
    import json
    import re
    from src.ingestion.grade_collections import ALL_VOLUMES
    from src.question_answering.source_unit_title_v3 import (
        parse_unit_title_request, _fold,
    )
    from src.question_answering.entity_linker import link_entities

    # A bare but exact registered title (e.g. "Family life dạy về gì")
    # is a Unit request too. Never require the English token "Unit".
    requested = parse_unit_title_request(question)
    if requested is None or requested.unit_number is not None or not requested.topic_question:
        return None
    scope = link_entities(question)
    if (len(scope.grades) > 1 or len(scope.volumes) > 1
            or scope.pages or scope.lessons):
        return None
    if grade is not None and scope.grades and grade not in scope.grades:
        return None
    if volume is not None and scope.volumes and volume not in scope.volumes:
        return None
    reader = reader or KBDataReader()
    query = " " + _fold(question) + " "
    matches = []
    for g, volumes in ALL_VOLUMES.items():
        if grade is not None and g != grade: continue
        if scope.grades and g not in scope.grades: continue
        for v in volumes:
            if volume is not None and v != volume: continue
            if scope.volumes and v not in scope.volumes: continue
            try:
                source = reader.registered_source(g, v)
                graph = "urn:alphamini:kb-v3:source:" + source.source_sha256
                if selected_graph and selected_graph != graph:
                    continue
                profile_root = reader.profiles_root / source.source_sha256
                for path in sorted(profile_root.glob("unit-*.json")):
                    profile = json.loads(path.read_text(encoding="utf8"))
                    title = _fold(str(profile.get("title") or ""))
                    if len(title) < 4 or " " + title + " " not in query:
                        continue
                    if (profile.get("source_graph") != graph
                            or profile.get("grade") != g
                            or profile.get("volume") != v):
                        continue
                    unit = profile.get("unit")
                    if type(unit) is not int or not 1 <= unit <= 30:
                        continue
                    owner = reader._unit_pages(source)
                    pages = [p for p, u in owner.items() if u == unit]
                    if (not pages or
                            profile.get("pdf_pages", {}).get("start") != min(pages)):
                        continue
                    matches.append((g, v, unit, graph))
            except (OSError, ValueError, KeyError, TypeError):
                continue
    if len(matches) != 1:
        # Never invent a grade/Unit when no unique source title is registered.
        return None
    g, v, u, graph = matches[0]
    return _registered_unit_overview(
        question, reader=reader, selected_graph=graph,
        grade=g, volume=v, unit_number=u,
    )


def run_rag_from_kb(
    question: str, *, grade: int | None = None, volume: int | None = None,
    unit_number: int | None = None, selected_graph: str | None = None,
    reader: KBDataReader | None = None,
    rag_service: KBBackedRagService | None = None,
    top_k: int = 5,
    generation_mode: str = "deterministic",
) -> KBRagResult:
    """Execute KB-native QueryAnalyzer → RAG → evidence formatter → speech.

    Only physical KB Dataset/Unit-profile evidence is used. No external
    source folder is imported and no secondary PDF ingestion is triggered.
    Local Qwen generation is optional and preserves RAG citation validation.
    """
    if generation_mode not in ("deterministic", "local_ollama"):
        raise ValueError("generation_mode chỉ hỗ trợ deterministic hoặc local_ollama")
    # Standalone tense formulas live in a separate, explicitly NON-textbook
    # curated RDF graph. Never route source-constrained Unit/grade questions
    # through this supplemental knowledge or claim PDF citations for it.
    from src.question_answering.tense_formula_qa_v1 import (
        requested_tense_slugs, render_curated_tense_answer,
    )
    tense_slugs=requested_tense_slugs(
        question,grade=grade,volume=volume,unit_number=unit_number,
        selected_graph=selected_graph,
    )
    if tense_slugs is not None:
        curated=render_curated_tense_answer(question)
        if curated is not None:
            return KBRagResult(
                question=question,status="answered",
                intent="CURATED_TENSE_FORMULAS",answer=curated,
                sources=[],retrieved_chunks=[],
                query_analysis={"curated_tenses":tense_slugs,"scope":"global_reference"},
                retrieval_trace={"route":"fuseki_curated_grammar_tenses_v1",
                                 "embedding_executed":False},
                warnings=["user_supplied_ai_reviewed_not_textbook_gold"],
                speech_text="",format_mode="curated_reference_not_pdf",
                generation_trace={"validation_status":"user_curated_reference",
                                  "textbook_evidence":False},
            )
    # Resolve a single Wordlist headword's grade/Unit without mistaking it
    # for a Unit title. RAG-only reads physical Dataset/Wordlist locally:
    # no Fuseki dependency or invented cross-grade answer.
    from src.question_answering.source_wordlist_locations_v1 import (
        parse_wordlist_location, rag_wordlist_location,
    )
    location_request=parse_wordlist_location(question)
    if location_request is not None:
        return rag_wordlist_location(
            question,location_request,reader=reader or KBDataReader(),
            grade=grade,volume=volume,unit=unit_number,
            selected_graph=selected_graph,
        )
    # A compound "summarize Unit N + grammar + vocabulary + skills" request
    # is ONE pedagogical overview with multiple independent outcomes. Handle
    # it before a generic lexical/semantic retriever can drop later clauses.
    from src.question_answering.source_unit_study_summary_v2 import (
        parse_study_intent,
    )
    if parse_study_intent(question) is not None:
        return _registered_unit_overview(
            question,reader=reader,selected_graph=selected_graph,
            grade=grade,volume=volume,unit_number=unit_number,
        )
    from src.question_answering.source_grade_study_summary_v1 import (
        parse_grade_study_intent,registered_grade_study,render_grade_study,
    )
    grade_study=parse_grade_study_intent(question)
    if grade_study is not None:
        from .word_multifacet import _citation
        grade_reader=reader or KBDataReader()
        sources, _graphs=registered_grade_study(
            grade_study,reader=grade_reader,graph_filter=selected_graph,
        )
        verified=[]
        for item in sources:
            for block in item["blocks"][:2]:
                src=_citation(
                    item["source"],item["pdf_page"],block["block_id"],
                    block["normalized_text"],unit=item["unit"],
                    role="unit_title_anchor",number=len(verified)+1,
                )
                src["unit_title"]=item["title"]
                verified.append(src)
        answer=render_grade_study(grade_study,sources)
        return KBRagResult(
            question=question,
            status="answered" if sources else "insufficient_evidence",
            intent="GRADE_STUDY_OVERVIEW",
            answer=answer,sources=verified,retrieved_chunks=[],
            query_analysis={"grade":grade_study.grade,
                            "volume":grade_study.volume},
            retrieval_trace={"route":"source_registered_grade_roster",
                             "embedding_executed":False},
            warnings=[],
            speech_text=answer,format_mode="rag_exact_source",
            generation_trace={"validation_status":"source_bound_no_generation"},
        )
    # Resolve explicit named-Unit topic questions before lexical intent:
    # titles such as "For a better community" contain dictionary headwords,
    # but the user is asking about the registered Unit, not a word definition.
    named_unit = _registered_named_title_overview(
        question, reader=reader, selected_graph=selected_graph,
        grade=grade, volume=volume,
    )
    if named_unit is not None:
        return named_unit
    # A named headword with separate meaning/IPA + N sentence facets is a
    # grade-scoped text query, not a single-Unit retrieval. Handle it from
    # the registered KB Dataset without fabricating a Unit or WordSense.
    from src.question_answering.source_word_multifacet_v1 import parse_word_multifacet
    requested_word = parse_word_multifacet(question)
    if requested_word is not None:
        from .word_multifacet import run_dataset_word_multifacet
        return run_dataset_word_multifacet(
            question, requested_word, reader=reader,
            selected_graph=selected_graph,
        )
    from src.question_answering.lexical_intent_v3 import parse_lexical_question
    from src.question_answering.entity_linker import link_entities
    lexical=parse_lexical_question(question)
    if lexical is not None and lexical.intent in (
        "GET_WORD_ENTRY","GET_WORD_PRONUNCIATION","GET_WORD_MEANING"
    ):
        lexical_scope=link_entities(question)
        if len(lexical_scope.units)==1 and len(lexical_scope.grades)==1:
            from .exact_unit_word import exact_unit_word_rag
            matched=exact_unit_word_rag(
                question,lexical.term,lexical.intent,
                grade=lexical_scope.grades[0],
                volume=(lexical_scope.volumes[0] if len(lexical_scope.volumes)==1 else None),
                unit=lexical_scope.units[0],reader=reader or KBDataReader(),
                selected_graph=selected_graph)
            if matched is not None:
                return matched
    if lexical is not None and lexical.intent in (
        "GET_WORD_ENTRY", "GET_WORD_PRONUNCIATION", "GET_WORD_MEANING"
    ):
        from src.question_answering.source_wordlist_phrase_v1 import is_registered_wordlist_headword
        if is_registered_wordlist_headword(lexical.term):
            scope=link_entities(question)
            if (len(scope.grades)<=1 and len(scope.volumes)<=1
                    and len(scope.units)<=1 and not scope.pages and not scope.lessons):
                from .source_wordlist_phrase_v1 import rag_wordlist_entry
                requested_grade=(scope.grades[0] if scope.grades else grade)
                requested_volume=(scope.volumes[0] if scope.volumes else volume)
                requested_unit=(scope.units[0] if scope.units else unit_number)
                if ((grade is None or requested_grade==grade)
                        and (volume is None or requested_volume==volume)
                        and (unit_number is None or requested_unit==unit_number)):
                    exact_phrase=rag_wordlist_entry(
                        question,lexical.term,lexical.intent,reader=reader or KBDataReader(),
                        grade=requested_grade,volume=requested_volume,
                        unit=requested_unit,selected_graph=selected_graph,
                    )
                    if exact_phrase is not None:
                        return exact_phrase
    if lexical is not None and lexical.intent in (
        "GET_WORD_ENTRY", "GET_WORD_PRONUNCIATION", "GET_WORD_MEANING"
    ):
        scope=link_entities(question)
        if (len(scope.grades)<=1 and len(scope.volumes)<=1
                and not (scope.units or scope.pages or scope.lessons
                         or unit_number is not None)):
            from .word_multifacet import run_dataset_lexical_entry
            requested_grade=scope.grades[0] if scope.grades else grade
            requested_volume=scope.volumes[0] if scope.volumes else volume
            if ((grade is None or requested_grade==grade)
                    and (volume is None or requested_volume==volume)):
                return run_dataset_lexical_entry(
                    question, lexical.term, lexical.intent,
                    grade=requested_grade, volume=requested_volume,
                    reader=reader, selected_graph=selected_graph,
                )
    from src.question_answering.source_sentence_batch_v3 import parse_sentence_request
    sentence_request = parse_sentence_request(question, None)
    if sentence_request and (sentence_request.mode in ("named", "missing_term") or (sentence_request.mode == "invalid" and sentence_request.target_word)):
        from .word_multifacet import run_dataset_named_sentences
        return run_dataset_named_sentences(question,sentence_request,reader=reader,
            selected_graph=selected_graph,grade=grade,volume=volume,unit_number=unit_number)
    exact = _exact_request(question)
    if exact is not None:
        return _exact_dataset_answer(question, exact, reader=reader,
            selected_graph=selected_graph, grade=grade, volume=volume,
            unit_number=unit_number)
    from src.question_answering.source_multigrade_unit_titles_v3 import parse_multigrade_unit_titles
    unit_set=parse_multigrade_unit_titles(question)
    if unit_set is not None:
        return _registered_unit_set(question,unit_set,reader=reader,selected_graph=selected_graph,
                                    grade=grade,volume=volume,unit_number=unit_number)
    from src.question_answering.source_unit_title_v3 import is_numbered_unit_overview
    if is_numbered_unit_overview(question):
        return _registered_unit_overview(question,reader=reader,selected_graph=selected_graph,
            grade=grade,volume=volume,unit_number=unit_number)
    provider = KBRagProvider(
        reader=reader, rag_service=rag_service, selected_graph=selected_graph,
    )
    result = retrieve(
        question,grade=grade,volume=volume,unit_number=unit_number,
        top_k=top_k,kb_provider=provider,
    )
    # The original formatter fallback is deterministic and doesn't request
    # external OpenAI APIs; preserve its answer when source proof is missing.
    formatted = _safe_fallback(result, question)
    generated_status = "not_requested"
    format_mode = "kb_rag_source_grounded"
    if generation_mode == "local_ollama":
        # No factual generation in the RAG engine. Ollama is handled by a
        # separate language-only layer at the API/presentation boundary.
        generated_status = "language_layer_only"
    result["answer"] = formatted
    result = add_speech_text(result)
    return KBRagResult(
        question=question,
        status=result.get("status","insufficient_evidence"),
        intent=result.get("intent","unsupported"),
        answer=result.get("answer",""),
        sources=result.get("sources") or [],
        retrieved_chunks=result.get("retrieved_chunks") or [],
        query_analysis=result.get("query_analysis") or {},
        retrieval_trace=result.get("retrieval_trace") or {},
        warnings=result.get("warnings") or [],
        speech_text=result.get("speech_text") or "",
        format_mode=format_mode,
        generation_trace={
            "requested_mode": generation_mode,
            "validation_status": generated_status,
            "remote_api_used": False,
        },
        lexical_coverage=result.get("coverage") or {},
    )
