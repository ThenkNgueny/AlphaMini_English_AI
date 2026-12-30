"""Concise, original-PDF-grounded Unit-title lookup (not a Unit overview)."""
from __future__ import annotations
import re
from .entity_linker import link_entities
from .source_unit_study_summary_v2 import _fold
from .source_grade_study_summary_v1 import GradeStudyIntent, registered_grade_study
from src.ingestion.grade_collections import ALL_VOLUMES


def is_title_only(question:str)->bool:
    q=_fold(str(question or ""))
    if not 5<=len(q)<=300:
        return False
    if not re.search(r"\b(?:unit|lesson|bai(?: hoc)?)\b",q):
        return False
    # Title/name queries alone are concise; any request for other content or
    # comparison must preserve all facets on the existing full-answer path.
    if re.search(r"\b(?:grammar|vocabulary|words?|sentences?|examples?|exercises?|activities|dialogue|"
                 r"what.+about|what.+teach|what.+learn|overview|summary|theme|topic|"
                 r"tu vung|ngu phap|mau cau|cau (?:tieng anh|co nguon|trich)|vi du|bai tap|noi dung|chu de|trong tam|"
                 r"compare|difference|so sanh|giong nhau|khac nhau|and explain|va giai thich|"
                 r"how many|bao nhieu|all units|cac unit)\b",q):
        return False
    # A second request must not disappear merely because it shares a Unit.
    # Only source qualifiers after a conjunction are still title-only.
    for tail in re.split(r"\b(?:and|va|then|roi|sau do|plus|dong thoi)\b",q)[1:]:
        if not re.fullmatch(r"(?:(?:the|in|cua)\s+)?(?:grade|class|volume|book|lop|tap)\s+\d+(?:\s+(?:volume|tap)\s+\d+)?[.!?]?", tail.strip()):
            return False
    en=bool(re.search(
        r"\b(?:what(?:'s| is)? (?:the )?(?:title|name) (?:of )?|"
        r"(?:what|which) (?:is )?(?:this |the )?(?:(?:grade|class|lop)\s+\d+\s+)?(?:unit|lesson)(?:\s+(?:\d+|[a-z]+))? (?:called|named)|"
        r"(?:tell|show|give) (?:me |us )?(?:only |just )?(?:the )?(?:title|name)(?: of)?|"
        r"(?:title|name) (?:of )?(?:unit|lesson))\b",q))
    vi=bool(re.search(
        r"\b(?:ten(?: cua)? (?:unit|bai(?: hoc)?)|"
        r"(?:(?:co )?ten|tieu de) (?:la )?(?:gi|nao)|"
        r"(?:ten|tieu de) (?:cua )?(?:unit|bai hoc)|"
        r"(?:goi|dat) ten (?:la )?gi)\b",q))
    return en or vi


def lookup(question:str, *, grade=None,unit=None,graph=None,reader=None):
    if not is_title_only(question):
        return None
    entities=link_entities(question)
    if len(entities.grades)>1 or len(entities.volumes)>1 or len(entities.units)>1 or entities.lessons or entities.pages:
        return None
    if grade is not None and entities.grades and int(grade)!=entities.grades[0]:
        return None
    if unit is not None and entities.units and int(unit)!=entities.units[0]:
        return None
    wanted=entities.units[0] if entities.units else unit
    selected_grade=entities.grades[0] if entities.grades else grade
    selected_volume=entities.volumes[0] if entities.volumes else None
    if not wanted:
        return None
    q=_fold(question)
    english=bool(re.search(r"\b(?:what|which|title|called|named|tell|show|give|name)\b",q)
                 and not re.search(r"\b(?:ten|tieu de|la gi|lop|giup|cho em)\b",q))
    # A numbered Unit is not globally unique. Don't scan every book or
    # silently select one grade when no source is pinned.
    if selected_grade is None and not graph:
        return {"answer":f"Which grade do you mean for Unit {wanted}?" if english else
                f"Em muốn hỏi tên Unit {wanted} của lớp nào?",
                "error":"ambiguous_unit_title","proofs":[],"graphs":[],
                "grade":None,"unit":wanted}
    grades=[int(selected_grade)] if selected_grade else sorted(ALL_VOLUMES)
    if reader is None:
        from src.rag.kb_adapter import KBDataReader
        reader=KBDataReader()
    matches=[]
    for g in grades:
        if g not in ALL_VOLUMES:
            continue
        try:
            rows,_=registered_grade_study(
                GradeStudyIntent(g,selected_volume,question),reader=reader,graph_filter=graph,
            )
        except (OSError,ValueError,TypeError,KeyError):
            continue
        matches.extend(r for r in rows if r["unit"]==int(wanted))
    if len(matches)!=1:
        if len(matches)>1:
            answer=(f"Which grade and volume do you mean for Unit {wanted}?" if english else
                    f"Em muốn hỏi tên Unit {wanted} của lớp và tập nào?")
            issue="ambiguous_unit_title"
        else:
            answer=("I couldn't verify that Unit title in the selected textbook." if english else
                    "Mình chưa xác minh được tên Unit trong sách em đã chọn.")
            issue="unit_title_not_found"
        return {"answer":answer,"error":issue,"proofs":[],"graphs":[],
                "grade":selected_grade,"unit":wanted}
    item=matches[0]
    g,v,u=item["grade"],item["volume"],item["unit"]
    title=item["title"]
    page=item["pdf_page"]
    proof=[dict(graph=item["source_graph"],block=b["block_id"],grade=str(g),volume=str(v),
                unit_number=str(u),unit_title=title,page=str(page),label=b["normalized_text"],
                kind=b.get("content_type","other"),source_type="verified_source_block",
                evidence_role="unit_title_anchor") for b in item["blocks"]]
    if english:
        message=f'Unit {u} is titled **{title}**. Source: Global Success, Grade {g}, Volume {v}, PDF page {page}.'
    else:
        message=f'**Unit {u} – {title}**. Nguồn: Global Success lớp {g}, tập {v}, trang PDF {page}.'
    return {"answer":message,"error":None,"proofs":proof,"graphs":[item["source_graph"]],
            "grade":g,"unit":u,"volume":v}
