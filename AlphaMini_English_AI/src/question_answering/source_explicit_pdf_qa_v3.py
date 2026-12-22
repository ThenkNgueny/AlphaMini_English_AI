"""Exact, source-checked PDF page bounds and Unit examples for v3 QA.

This answers *general explicit scopes*, not benchmark identifiers. The Book
SHA, Unit profile and RDF SourceBlock must all agree before quoting a sentence.
No publication, OCR, external LLM or mutation of production Fuseki.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re

from .entity_linker import link_entities
from .intent_classifier import IntentDecision
from .service import QAResult

_ROOT = Path(__file__).resolve().parents[2]
_GRAPH_PREFIX = "urn:alphamini:kb-v3:source:"

_GRADE = re.compile(r"(?:lớp|khối|grade)\s*(1[0-2]|[1-9])\b", re.I)
_VOLUME = re.compile(r"(?:tập|quyển|volume|vol\.?|book)\s*([12])\b", re.I)
_UNIT = re.compile(r"\bunit\s*(1[0-9]|20|[1-9])\b", re.I)
_PAGE = re.compile(
    r"(?:trang\s*(?:pdf\s*)?|pdf\s*page\s*|\bpage\s*)([0-9]{1,7})\b",
    re.I,
)
_EXAMPLE = re.compile(
    r"(?:\bcâu\s+ví\s+dụ\b|"
    r"\b(?:one|an|a|một|1)\s+(?:english\s+)?example\s+sentence\b|"
    r"\b(?:give|show)\s+(?:me\s+)?(?:one|an|a)\s+(?:english\s+)?example\b)",
    re.I,
)
_SENTENCE = re.compile(r"(?:câu|sentence|example)", re.I)


@dataclass(frozen=True)
class ExactRequest:
    kind: str
    grade: int
    volume: int
    unit: int | None = None
    page: int | None = None


def parse_exact_pdf_request(question: str) -> ExactRequest | None:
    """A page/Unit request must name one unambiguous physical source book."""
    text = " ".join((question or "").split())
    grade = _GRADE.search(text)
    volume = _VOLUME.search(text)
    if not grade or not volume:
        return None
    g, v = int(grade.group(1)), int(volume.group(1))
    p = _PAGE.search(text)
    if p:
        # Page identity is a scope, not the requested output. When the user
        # explicitly asks for vocabulary/grammar/sentence items ON a page,
        # let the source-typed listing run with both constraints instead of
        # hijacking it as a generic GET_PAGE_CONTENT lookup.
        from .semantic_facets_v3 import interpret
        facets = interpret(text)
        if facets is not None and any(
            name in facets.facets for name in ("vocabulary","grammar","sentence","exercise","activity","review","test")
        ):
            return None
        return ExactRequest("page", g, v, page=int(p.group(1)))
    unit = _UNIT.search(text)
    if unit and _EXAMPLE.search(text) and _SENTENCE.search(text):
        # A singular Unit example request differs from a corpus-level
        # multi-sentence request. A quantified "10 sentences" goes to the
        # existing batch implementation.
        if re.search(r"\b(?:[2-9]|[1-9]\d+)\s*(?:câu|sentences?)\b", text, re.I):
            return None
        return ExactRequest("unit_example", g, v, unit=int(unit.group(1)))
    return None


def _scope_source(service, grade: int, volume: int) -> tuple[dict, str] | None:
    from src.ingestion.grade_collections import build_collections

    catalogue = build_collections()
    selected = [
        source
        for entry in catalogue["collections"]
        if int(entry["grade"]) == grade
        for source in entry["children"]
        if int(source["volume"]) == volume
        and source.get("physical_dataset_present")
    ]
    if len(selected) != 1:
        return None
    source = selected[0]
    graph = _GRAPH_PREFIX + source["source_sha256"]
    # The v3 Web QA index only exposes graphs which are actually published.
    if graph not in service._graph_index().dataset_graphs:
        return None
    return source, graph


def _response(service, question: str, name: str, text: str, *,
              rows: list[dict] | None = None, graph: str | None = None,
              query: str | None = None, error: str | None = None) -> QAResult:
    intent = IntentDecision(
        name, .98, "strict_single_physical_pdf_source_evidence",
        action="lookup", content_type="sentence" if "SENTENCE" in name else "page",
    )
    return QAResult(
        question=question, intent=intent, entities=link_entities(question),
        planned=None, sparql_query=query, rows=rows or [], answer_text=text,
        error=error, graphs=[graph] if graph else [], context=service.context,
    )


def answer_exact_pdf_request(service, question: str,
                             request: ExactRequest) -> QAResult | None:
    """Return None when this is a normal in-bounds page for the old planner."""
    selected = _scope_source(service, request.grade, request.volume)
    if selected is None:
        return _response(
            service, question, "GET_PAGE_CONTENT" if request.kind == "page"
            else "GET_ENGLISH_SENTENCES",
            "Chưa xác minh được đúng sách lớp/tập trên RDF/Fuseki. "
            "Không thể trích câu hoặc xác nhận trang từ nguồn chưa công bố.",
            error="unverified_book_scope",
        )
    source, graph = selected
    if request.kind == "page":
        total_pages = int(source["pdf_total_pages"])
        page = request.page
        if page is not None and page > total_pages:
            return _response(
                service, question, "GET_PAGE_CONTENT",
                f"Trang PDF {page} không tồn tại trong sách Global Success "
                f"lớp {request.grade}, tập {request.volume}. "
                f"PDF gốc “{source['source_filename']}” có {total_pages} "
                "trang theo thông tin nguồn, nên không thể trích dẫn "
                "nội dung của trang này. Sách vẫn có dữ liệu trong KB.",
                graph=graph,
            )
        # Valid page numbers use the live RDF page planner so that it checks
        # the SourcePage, rather than asserting a locally cached page is live.
        return None

    if request.kind != "unit_example" or request.unit is None:
        return None
    unit = request.unit
    path = (_ROOT / "data/working/unit_profiles_v1" /
            source["source_sha256"] / f"unit-{unit:02d}.json")
    if not path.is_file():
        return _response(
            service, question, "GET_ENGLISH_SENTENCES",
            f"Unit {unit}, lớp {request.grade}, tập {request.volume} "
            "chưa có hồ sơ bài học nguồn để trích một câu ví dụ.",
            graph=graph, error="unit_source_profile_missing",
        )
    profile = json.loads(path.read_text("utf8"))
    if (profile.get("source_graph") != graph or
            int(profile.get("grade", -1)) != request.grade or
            int(profile.get("volume", -1)) != request.volume or
            int(profile.get("unit", -1)) != unit):
        raise ValueError("Unit profile scope/SHA mismatch")
    # Compare the sample to *live* RDF SourceBlock text, rather than
    # trusting only a local model-generated summary or OCR profile.
    for sample in profile.get("language_examples", []):
        utterance = str(sample.get("text") or "").strip()
        if not (12 <= len(utterance) <= 120):
            continue
        for ev in sample.get("evidence", []):
            block = str(ev.get("block") or "")
            page = ev.get("page")
            if (ev.get("graph") != graph or not block or
                    not isinstance(page, int) or page <= 0):
                continue
            literal = json.dumps(block)
            query = f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT ?label WHERE {{
 GRAPH <{graph}> {{
  ?b a ex:SourceBlock ;
     ex:sourceBlockId {literal} ;
     ex:partOfPage ?p ;
     ex:labelEn ?label .
  ?p a ex:SourcePage ; ex:pageNumber {page} .
 }}
}} LIMIT 1"""
            bindings = service.fuseki.query(query).get("results", {}).get("bindings", [])
            if not bindings:
                continue
            label = str(bindings[0].get("label", {}).get("value") or "")
            if utterance.casefold() not in label.casefold():
                continue
            row = {
                "kind": "source_pdf_unit_example",
                "label": utterance, "text": utterance,
                "graph": graph, "block": block, "page": str(page),
                "grade": str(request.grade), "volume": str(request.volume),
                "unit": str(unit), "source_type": "verified_source_block",
            }
            return _response(
                service, question, "GET_ENGLISH_SENTENCES",
                f"Một câu tiếng Anh trích nguyên văn từ Unit {unit} – "
                f"{profile.get('title', '')} (lớp {request.grade}, "
                f"tập {request.volume}):\n"
                f"“{utterance}”\n"
                f"Nguồn: {source['source_filename']}, trang PDF {page}, "
                f"SourceBlock {block}. "
                "Chưa có bản dịch được kiểm duyệt cho câu này.",
                rows=[row], graph=graph, query=query,
            )
    return _response(
        service, question, "GET_ENGLISH_SENTENCES",
        f"Chưa xác minh được câu ví dụ có SourceBlock thuộc Unit {unit}, "
        f"lớp {request.grade}, tập {request.volume}. "
        "Không sử dụng câu từ lớp/tập khác để thay thế.",
        graph=graph, error="verified_unit_examples_missing",
    )
