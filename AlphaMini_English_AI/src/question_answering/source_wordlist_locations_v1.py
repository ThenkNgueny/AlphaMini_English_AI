"""Locate a word's grades/Units from registered Wordlist, never Unit titles.

KB uses the existing Fuseki Wordlist index; RAG-only uses the registered
physical Dataset/Unit-profile Wordlist without requiring Fuseki. Citations
must lead to an original SourceBlock on the correct page containing the word.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import re
import unicodedata

from src.rag.kb_adapter import KBDataReader

_GRAPH = "urn:alphamini:kb-v3:source:"
_WORD = r"[a-z][a-z'-]{1,39}"
_FRAME = re.compile(
    r"^(?:(?:tu vung|tu moi|tu|word)\s+[\"']?)?"
    r"(?P<word>"+_WORD+r")['\"]?\s+"
    r"(?:nam\s+(?:o|trong)|thuoc|co\s+(?:o|trong)|"
    r"duoc\s+(?:day|hoc)\s+(?:o|trong)|hoc\s+o|"
    r"xuat\s+hien\s+(?:o|trong))\s+"
    r"(?:(?:nhung|cac)\s+)?(?P<scope>lop|khoi|grade|class|unit|bai)\s+"
    r"(?:nao|may|gi)(?:\s+trong\s+(?:sach|chuong trinh)\s+global\s+success)?[?.!]*$"
)
_FRONT = re.compile(
    r"^(?:(?:nhung|cac)\s+)?(?P<scope>lop|khoi|grade|class|unit|bai)\s+"
    r"(?:nao|may)\s+(?:co|day|hoc|chua)\s+"
    r"(?:tu|tu vung|word)\s+[\"']?(?P<word>"+_WORD+r")['\"]?[?.!]*$"
)


def _fold(text):
    s=unicodedata.normalize("NFD",str(text or "").casefold())
    return "".join(c for c in s if unicodedata.category(c)!="Mn").replace("đ","d")


@dataclass(frozen=True)
class WordLocationRequest:
    word: str
    target: str


@dataclass(frozen=True)
class WordLocation:
    word: str
    grade: int
    volume: int
    unit: int
    title: str
    source: object
    page: int
    block: str
    excerpt: str
    graph: str


def parse_wordlist_location(question):
    q=" ".join(_fold(question).split())
    if not 5<=len(q)<=145:
        return None
    m=_FRAME.fullmatch(q) or _FRONT.fullmatch(q)
    if not m:
        return None
    # The apostrophe in a quoted headword must not become part of the word.
    # Keep apostrophes *inside* genuine contractions; trim quote boundaries.
    word=m["word"].strip("\'\"")
    if not word or not re.fullmatch(_WORD,word):
        return None
    return WordLocationRequest(word,
        "unit" if m["scope"] in ("unit","bai") else "grade")


def _contains(text,word):
    return bool(re.search(r"(?<![a-z])"+re.escape(word.casefold())+
        r"(?![a-z])",str(text or "").casefold()))


def _read_source_block(reader,source,word,page,primary,additional):
    """Original on-page source text containing the exact printed token."""
    physical=next((x for x in reader._dataset(source).get("pages") or []
                   if int(x.get("page_number") or 0)==int(page)),None)
    if physical is None:
        return None
    blocks={str(x.get("block_id")):x for x in physical.get("blocks") or []}
    if str(primary) not in blocks:
        return None
    for block_id in dict.fromkeys([str(primary),*(additional or [])]):
        block=blocks.get(block_id)
        if block and _contains(block.get("normalized_text"),word):
            return block_id,str(block["normalized_text"]).strip()
    return None


def _registered_profile(reader,source,unit):
    path=reader.profiles_root/source.source_sha256/("unit-%02d.json"%unit)
    try:
        p=json.loads(path.read_text(encoding="utf8"))
    except (OSError,ValueError,TypeError):
        return None
    if any(p.get(key)!=value for key,value in (
        ("source_graph",_GRAPH+source.source_sha256),
        ("grade",source.grade),("volume",source.volume),("unit",unit))):
        return None
    return p


def _verified_entry(reader,source,word,unit,page,primary):
    from .unit_lexical_facets_v1 import unit_wordlist_terms
    profile=_registered_profile(reader,source,unit)
    if not profile:
        return None
    for entry in unit_wordlist_terms(profile,maximum=120):
        if str(entry.get("word") or "").casefold()!=word.casefold():
            continue
        anchor=entry.get("source") or {}
        if (anchor.get("graph")!=_GRAPH+source.source_sha256
            or str(anchor.get("page"))!=str(page)
            or str(anchor.get("block"))!=str(primary)):
            continue
        result=_read_source_block(reader,source,word,page,primary,
                                  entry.get("source_block_ids") or [])
        if result:
            return result
    return None


def _kb_locations(service,word):
    from .source_wordlist_phrase_v1 import find_source_wordlist_entry
    reader=KBDataReader()
    allowed=set(service._graph_index().dataset_graphs)
    found=[]
    for hit in find_source_wordlist_entry(word,reader=reader,client=service.fuseki):
        if hit.graph not in allowed:
            continue
        source=_verified_entry(reader,hit.source,hit.word,hit.unit,
                               hit.page,hit.block)
        if source is None:
            continue
        bid,label=source
        found.append(WordLocation(hit.word,hit.grade,hit.volume,
            hit.unit,hit.title,hit.source,hit.page,bid,label,hit.graph))
    return found


def _rag_locations(reader,word,grade=None,volume=None,unit=None,selected_graph=None):
    from src.ingestion.grade_collections import ALL_VOLUMES
    from .unit_lexical_facets_v1 import unit_wordlist_terms
    found=[]
    for g in sorted(ALL_VOLUMES):
        if grade is not None and grade!=g:
            continue
        for v in ALL_VOLUMES[g]:
            if volume is not None and volume!=v:
                continue
            try:
                source=reader.registered_source(g,v)
            except (OSError,ValueError,KeyError,TypeError):
                continue
            graph=_GRAPH+source.source_sha256
            if selected_graph is not None and selected_graph!=graph:
                continue
            folder=reader.profiles_root/source.source_sha256
            for path in sorted(folder.glob("unit-[0-9][0-9].json")):
                try:
                    if unit is not None and int(path.stem[-2:])!=unit:
                        continue
                    raw=path.read_text(encoding="utf8")
                    if not _contains(raw,word):
                        continue
                    profile=json.loads(raw)
                except (ValueError,OSError,TypeError):
                    continue
                n=profile.get("unit")
                if (type(n) is not int or not 1<=n<=30 or
                    profile.get("source_graph")!=graph or
                    profile.get("grade")!=g or profile.get("volume")!=v):
                    continue
                for entry in unit_wordlist_terms(profile,maximum=120):
                    if str(entry.get("word") or "").casefold()!=word.casefold():
                        continue
                    anchor=entry.get("source") or {}
                    if anchor.get("graph")!=graph:
                        continue
                    try:
                        page=int(anchor["page"])
                        primary=str(anchor["block"])
                    except (KeyError,ValueError,TypeError):
                        continue
                    proof=_read_source_block(reader,source,word,page,primary,
                        entry.get("source_block_ids") or [])
                    if proof:
                        bid,label=proof
                        found.append(WordLocation(
                            word,g,v,n,str(profile.get("title") or ""),
                            source,page,bid,label,graph))
    return found


def _unique(items):
    return sorted({(x.graph,x.unit,x.word.casefold()):x for x in items}.values(),
                  key=lambda x:(x.grade,x.volume,x.unit,x.page))


def _answer(word,target,items):
    if not items:
        return ("Chưa tìm được mục từ "+word+
                " có SourceBlock xác minh trong Wordlist của phạm vi đã chọn. "
                "Không suy đoán lớp hay Unit.")
    grades=sorted({item.grade for item in items})
    lines=["**Từ vựng "+word+" có trong Wordlist Global Success:**"]
    if target=="grade":
        lines.append("**Lớp tìm được:** "+", ".join("lớp "+str(g) for g in grades)+".")
    for x in items:
        lines.append("- **Lớp %s, tập %s, Unit %s – %s.** "
                     "Nguồn: trang PDF %s, SourceBlock %s."%
                     (x.grade,x.volume,x.unit,x.title,x.page,x.block))
    lines.append("*Chỉ xác nhận vị trí học từ trong Wordlist/Book map của sách; "
                 "không suy đoán Word Sense hoặc mọi lần xuất hiện trong toàn văn.*")
    return "\n".join(lines)


def answer_wordlist_location(service,question,request):
    from .intent_classifier import IntentDecision
    from .entity_linker import link_entities
    from .service import QAResult
    found=_unique(_kb_locations(service,request.word))
    rows=[dict(word=x.word,grade=str(x.grade),volume=str(x.volume),
               unit_number=str(x.unit),unit_title=x.title,
               graph=x.graph,page=str(x.page),block=x.block,
               kind="registered_wordlist_location",label=x.excerpt,
               source_type="verified_source_block") for x in found]
    return QAResult(question=question,entities=link_entities(question),
        intent=IntentDecision("FIND_WORDLIST_LOCATIONS",0.99,
            "wordlist_headword_grade_unit",action="lookup",content_type="vocabulary"),
        planned=None,sparql_query=None,rows=rows,
        answer_text=_answer(request.word,request.target,found),
        error=None if found else "wordlist_location_not_found",
        graphs=sorted({x.graph for x in found}),context=service.context)


def rag_wordlist_location(question,request,*,reader=None,
                          grade=None,volume=None,unit=None,selected_graph=None):
    from src.rag.pipeline_adapter import KBRagResult
    from src.rag.word_multifacet import _citation
    reader=reader or KBDataReader()
    found=_unique(_rag_locations(
        reader,request.word,grade=grade,volume=volume,
        unit=unit,selected_graph=selected_graph))
    sources=[]
    for x in found:
        cite=_citation(x.source,x.page,x.block,x.excerpt,unit=x.unit,
            role="registered_wordlist_location",number=len(sources)+1)
        cite["word"]=x.word
        cite["unit_title"]=x.title
        sources.append(cite)
    return KBRagResult(
        question=question,status="answered" if found else "insufficient_evidence",
        intent="FIND_WORDLIST_LOCATIONS",
        answer=_answer(request.word,request.target,found),sources=sources,
        retrieved_chunks=[],query_analysis={"word":request.word,
            "target":request.target,"grade":grade,"volume":volume},
        retrieval_trace={"route":"registered_wordlist_location_offline",
            "embedding_executed":False},warnings=[],
        speech_text="",format_mode="rag_exact_source",
        generation_trace={"validation_status":"physical_wordlist_readback",
            "remote_api_used":False})
