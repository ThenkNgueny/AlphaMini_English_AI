"""Compose a named Unit and a sourced English sentence from the same PDF.

No invented text, no fixture-specific labels: use existing Unit understanding
and source sentence retrieval, then verify a shared physical source graph.
"""
from __future__ import annotations
from src.data_source import source_dataset_path, dataset_path as resolve_dataset_path, datasets_root
from dataclasses import dataclass
from pathlib import Path
from dataclasses import replace
import json
import re
import unicodedata

from .entity_linker import link_entities
from .intent_classifier import IntentDecision
from .service import QAResult
from .source_unit_title_v3 import UnitTitleRequest, answer_unit_by_title
from .source_sentence_batch_v3 import SentenceRequest, answer_sentence_request

_UNIT = re.compile(r"(?i)\bunit\s*([1-9][0-9]?)\b")
_GRADE = re.compile(r"(?i)\b(?:lớp|grade|class)\s*(1[0-2]|[1-9])\b")
_VOLUME = re.compile(r"(?i)\b(?:tập|quyển|volume|vol)\s*([12])\b")
_SENTENCE = re.compile(r"(?i)(?:câu\s+tiếng\s+anh|english\s+sentence)")
_TITLE = re.compile(r"(?i)(?:nêu\s+tên|tên\s+unit|name\s+unit|unit\s+name|unit\s+title)")

@dataclass(frozen=True)
class UnitMultiFact:
    grade:int
    volume:int
    unit:int


def parse_unit_title_plus_sentence(question:str)->UnitMultiFact|None:
    if not question or not 16<=len(question)<=420:
        return None
    if not _SENTENCE.search(question) or not _TITLE.search(question):
        return None
    unit=_UNIT.findall(question)
    grade=_GRADE.findall(question)
    volume=_VOLUME.findall(question)
    if len(unit)!=1 or len(grade)!=1 or len(volume)!=1:
        return None
    return UnitMultiFact(int(grade[0]),int(volume[0]),int(unit[0]))


def _fold(value:str)->str:
    value=unicodedata.normalize("NFD",value.casefold())
    return "".join(c for c in value if unicodedata.category(c)!="Mn").replace("đ","d")


def _unit_title_anchors(row:dict)->list[dict]:
    """Select exact, same-page printed heading/title fragments from Dataset."""
    sha=row["graph"].rsplit(":",1)[-1]
    if not re.fullmatch("[0-9a-f]{64}",sha):
        return []
    root=Path(__file__).resolve().parents[2]
    inventory=json.loads((root/"data/collections/official_sources.json").read_text("utf8"))
    match=next((x for x in inventory["sources"] if x["source_sha256"]==sha),None)
    if not match:
        return []
    doc=json.loads((resolve_dataset_path(match["dataset_id"],project_root=root)).read_text("utf8"))
    if doc.get("source_sha256")!=sha:
        return []
    title=str(row["unit_title"])
    title_words={x for x in re.findall(r"[a-z]{3,}",_fold(title))}
    if not title_words:
        return []
    # Unit lookups can include catalogue/table-of-contents rows before the
    # actual opener. A TOC title is NOT the same physical proof as the printed
    # heading on the Unit's first page. Resolve the pinned source Unit profile.
    unit_number=int(row["unit_number"])
    profile_path=(root/"data/working/unit_profiles_v1"/sha
                  /f"unit-{unit_number:02d}.json")
    if not profile_path.is_file():
        return []
    profile=json.loads(profile_path.read_text("utf8"))
    bounds=profile.get("pdf_pages") or {}
    page=int(bounds.get("start") or 0)
    if (profile.get("source_graph")!=row["graph"]
            or int(profile.get("unit") or 0)!=unit_number
            or int(profile.get("grade") or 0)!=int(row["grade"])
            or int(profile.get("volume") or 0)!=int(row["volume"])
            or not 1<=page<int(bounds.get("exclusive_end") or 0)):
        return []
    for source_page in doc.get("pages",[]):
        if source_page["page_number"]!=page:
            continue
        matches=[]
        for b in source_page.get("blocks",[]):
            text=str(b.get("normalized_text") or b.get("text") or "")
            words=set(re.findall(r"[a-z]{3,}",_fold(text)))
            # The header/title is a short group of complete title tokens,
            # not a running footer or an unrelated sentence mentioning it.
            # Short printed headings such as "Hello" and "My family" are
            # also valid exact physical title anchors for the same source page.
            # A physically verified opener can have whitespace fused by OCR.
            # Only accept spacing equivalence, not a different title token.
            exact_title = (_fold(text).strip() == _fold(title).strip()
                           or re.sub(r"\s+", "", _fold(text)) == re.sub(r"\s+", "", _fold(title)))
            title_fragment = (
                2 <= len(words) <= max(len(title_words) + 2, 4)
                and words.issubset(title_words)
                and len(words & title_words) >= 2
            )
            # PDF OCR sometimes labels the opener title as running_head.
            # Accept an EXACT title on this verified opener page, not a
            # running header from a later page or a loose text fragment.
            if (0 < len(text) <= 100
                    and (exact_title or
                         (b.get("content_subtype") != "running_head"
                          and title_fragment))):
                matches.append({
                    "graph":row["graph"],"block":b["block_id"],"page":str(page),
                    "grade":row["grade"],"volume":row["volume"],
                    "unit_number":row["unit_number"],"unit_title":title,
                    "label":text,"kind":"unit_title_source",
                    "source_type":"verified_source_block",
                })
        return matches[:8]
    return []


def answer_unit_title_plus_sentence(service,question:str,req:UnitMultiFact)->QAResult:
    # Reuse existing source-checked Unit profile and scoped sentence finder.
    scoped=f"Unit {req.unit} lớp {req.grade} tập {req.volume} dạy về gì?"
    unit=answer_unit_by_title(service,scoped,UnitTitleRequest(req.unit,True))
    if unit.error or not unit.rows or len(unit.graphs)!=1:
        return replace(unit,question=question)
    # Derived teaching-note proof rows may carry exact source identities
    # without repeating the catalogue title. Do not mistake a missing label
    # on those rows for a conflicting Unit title. Reject any foreign scope.
    def scoped_row(x):
        try:
            return (x.get("graph")==unit.graphs[0]
                    and int(x.get("grade") or 0)==req.grade
                    and int(x.get("volume") or 0)==req.volume
                    and int(x.get("unit_number") or 0)==req.unit)
        except (TypeError,ValueError):return False
    if any(not scoped_row(x) for x in unit.rows):
        return replace(unit,question=question,error="unit_title_unverified")
    title_rows=[x for x in unit.rows if str(x.get("unit_title") or "").strip()]
    titles={str(x["unit_title"]).strip() for x in title_rows}
    if len(titles)!=1:
        return replace(unit,question=question,error="unit_title_unverified")
    title=next(iter(titles))
    sources=answer_sentence_request(
        service,
        f"Cho một câu tiếng Anh có nguồn trong Unit {req.unit} lớp {req.grade} tập {req.volume}.",
        SentenceRequest("corpus",1,grade=req.grade,volume=req.volume,unit=req.unit),
    )
    # Source-sentence API may omit unit_number on exact paragraph rows.
    # Resolve page ownership and exact SourceBlock before attaching it.
    from src.rag.kb_adapter import KBDataReader
    reader=KBDataReader();book=reader.registered_source(req.grade,req.volume)
    owner=reader._unit_pages(book)
    blocks={(int(pg["page_number"]),str(b["block_id"])):b.get("normalized_text","")
            for pg in reader._dataset(book)["pages"] if owner.get(int(pg["page_number"]))==req.unit
            for b in pg.get("blocks",[]) if b.get("block_id")}
    from .source_sentence_fallback_v3 import verified_sentence_spans
    from .source_reviewed_pattern_v1 import verified_row as verified_pattern_row
    cited=[]
    for x in sources.rows:
        try:
            raw=blocks.get((int(x["page"]),str(x["block"])))
            if (x.get("graph")==unit.graphs[0]=="urn:alphamini:kb-v3:source:"+book.source_sha256
                    and int(x.get("grade") or 0)==req.grade and int(x.get("volume") or 0)==req.volume
                    and (not x.get("unit_number") or int(x["unit_number"])==req.unit)
                    and raw and str(x.get("label") or "")==raw
                    and x.get("sentence_origin")=="source_pdf"
                    and (x.get("display_label") in verified_sentence_spans(raw, re.compile(r".+",re.S))
                         or verified_pattern_row(reader,book,req.unit,x))):
                cited.append(dict(x,unit_number=str(req.unit)))
        except (KeyError,TypeError,ValueError):continue
    if sources.error or not cited:
        return replace(unit,question=question,error="same_unit_sentence_not_verified",
                       answer_text="Đã nhận diện được Unit nhưng chưa xác minh được câu nguồn trong chính Unit đó.")
    # Assert each printed title fragment belongs to the very same Book/Unit.
    first=min(title_rows,key=lambda x:int(x.get("page") or 9999))
    title_anchors=_unit_title_anchors(first)
    seen=set()
    combined=[]
    # Retain exact opener title evidence (including the registered profile's
    # physical title anchor when OCR split or fused its heading). A Unit
    # overview may contain Wordlist appendices outside the Unit boundaries;
    # they are unrelated to a title + one-sentence task, and must not be
    # attached or used as proof for a locked-Unit response.
    profile_path=reader.profiles_root/book.source_sha256/f"unit-{req.unit:02d}.json"
    try:
        profile=json.loads(profile_path.read_text("utf8"))
        if (profile.get("source_graph")==unit.graphs[0] and int(profile.get("unit",0))==req.unit
                and int(profile.get("grade",0))==req.grade and int(profile.get("volume",0))==req.volume
                and str(profile.get("title","")).strip()==title):
            opener=int(profile["pdf_pages"]["start"])
            topic_keys={(int(ref["page"]),str(ref["block"])) for ref in profile.get("topic",{}).get("evidence",[])
                        if ref.get("graph")==unit.graphs[0] and int(ref["page"])==opener}
            for row in title_rows:
                key=(int(row.get("page",0)),str(row.get("block","")))
                if key in topic_keys and blocks.get(key)==row.get("label") and row.get("source_type")=="verified_source_block":
                    title_anchors.append(dict(row,kind="unit_title_source"))
    except (OSError,ValueError,KeyError,TypeError):
        pass
    title_anchors=[x for x in title_anchors if scoped_row(x) and blocks.get((int(x["page"]),str(x["block"])))==x.get("label")]
    if not title_anchors:
        return replace(unit,question=question,error="unit_title_unverified")
    for x in [*title_anchors,cited[0]]:
        key=(x.get("graph"),x.get("page"),x.get("block"))
        if key not in seen:
            combined.append(x)
            seen.add(key)
    example=cited[0]
    response=(
        f"**Unit {req.unit} – {title}** (Lớp {req.grade}, tập {req.volume}).\n"
        f"**Câu tiếng Anh có nguồn:** {example['display_label']}\n"
        f"Trích dẫn: trang PDF {example['page']}, SourceBlock {example['block']}."
    )
    return QAResult(
        question=question,
        intent=IntentDecision("UNIT_MULTI_FACT",.99,"same_pdf_title_sentence_proofs"),
        entities=link_entities(question),planned=None,
        sparql_query="\n".join(filter(None,[unit.sparql_query,sources.sparql_query])),
        rows=combined,graphs=unit.graphs,answer_text=response,
        error=None,context=service.context,
    )
