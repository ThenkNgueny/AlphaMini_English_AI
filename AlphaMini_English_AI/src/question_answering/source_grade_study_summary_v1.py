"""Grade-wide English curriculum synopsis from registered unit headings only.

Never infer a grade syllabus from one Unit. All titles and source anchors come
from the SHA-registered physical Dataset, verified against the original
SourceBlock text and approved Unit profile identities. LLM can optionally
write a small non-authoritative theme overview from the *locked* unit roster.
"""
from __future__ import annotations
from dataclasses import dataclass
import json
import re
from pathlib import Path

from .source_unit_study_summary_v2 import _fold, _topic_vi

@dataclass(frozen=True)
class GradeStudyIntent:
    grade:int
    volume:int|None
    original:str


def parse_grade_study_intent(question:str)->GradeStudyIntent|None:
    q=str(question or "").strip()
    # Short, natural Vietnamese questions are valid grade-wide requests too:
    # "Lớp 9 học gì?" must not require the words "chương trình" or "Unit".
    if not 8<=len(q)<=7000:return None
    n=_fold(q)
    # A named Unit followed by "lớp N học gì" is not a syllabus request.
    # The question-frame check is generic; the source title is resolved and
    # validated separately against registered physical Unit headings.
    from .source_named_unit_study_v1 import _named_title
    if _named_title(q) is not None:
        return None
    if re.search(r"\b(?:unit|lesson|bai\\s+hoc|trang|page)\\s*\\d",n):
        return None
    from .entity_linker import link_entities
    entities=link_entities(q)
    if len(entities.grades)!=1 or len(entities.volumes)>1 or entities.pages or entities.units or entities.lessons:
        return None
    # Distinguish 'the English curriculum of this grade' from vocabulary
    # counts, standalone word meaning/IPA or textbook availability requests.
    if re.search(r"\b(?:bao nhieu|so luong|dem|may tu|ipa|phien am|"
                 r"so sanh|xuat hien|nghia cua|can bao nhieu)\b",n):
        return None
    whole=bool(re.search(
        r"\b(?:chuong trinh|sach giao khoa|global success|"
        r"tat ca cac unit|cac unit|cac bai|toan bo|tong quan|"
        r"tom tat|noi dung hoc|hoc nhung gi|hoc ve nhung gi|"
        r"hoc ve chu de gi|cac chu de|day nhung gi)\b",n))
    if not whole:
        # Match short, natural ways to ask about the WHOLE grade instead of
        # requiring the words "curriculum" or "Unit". Keep narrow requests
        # (grammar, wordlist, IPA, exercises) on their existing routes.
        general_question=bool(re.search(
            r"\b(?:hoc|day)(?:\s+hoc)?(?:\s+ve)?\s+"
            r"(?:(?:cai|nhung)\s+)?gi\b",n))
        specific_facet=bool(re.search(
            r"\b(?:tu vung|ngu phap|phat am|mau cau|bai tap|"
            r"hoi thoai|doc hieu|viet doan|ipa)\b",n))
        whole=general_question and not specific_facet
    if not whole:
        return None
    if not re.search(r"\b(?:hoc|day|unit|chu de|noi dung|tong quan|tom tat)\b",n):
        return None
    grade=entities.grades[0]
    return GradeStudyIntent(grade,entities.volumes[0] if entities.volumes else None,q)


def _compact(x:str)->str:
    return re.sub(r"[^a-z0-9]","",_fold(x))


def _heading_anchors(source,profile,dataset)->list[dict]:
    from src.rag.kb_adapter import unit_count_heading_blocks
    start=int(profile["pdf_pages"]["start"])
    pages=[p for p in dataset["pages"] if int(p["page_number"])==start]
    if len(pages)!=1:return []
    blocks=pages[0]["blocks"]
    if not blocks or not unit_count_heading_blocks(profile,blocks):return []
    target=_compact(profile["title"])
    # The Unit title may span two OCR blocks split by the printed Unit
    # number; accept only a heading present in this PDF opener.
    opener=[b for b in blocks[:12] if b.get("normalized_text")]
    candidates=[]
    for i,b in enumerate(opener):
        raw=str(b["normalized_text"])
        if not raw or _compact(raw) in {"unit",str(profile["unit"])}:
            continue
        if target==_compact(raw):
            return [b]
        candidates.append(b)
    from itertools import combinations
    # Some scanned books have a "Unit 10" badge interposed between two
    # title fragments (e.g. "OUR HOUSES" and "IN THE FUTURE"). An exact
    # registered title may be reconstructed by SKIPPING the badge OCR,
    # but NEVER inserting or changing any title characters.
    for count in (2,3,4):
        for parts in combinations(candidates[:10],count):
            joined=_compact("".join(x["normalized_text"] for x in parts))
            if joined==target:
                # Physical text spans must overlap in horizontal position,
                # excluding a title assembled from unrelated page columns.
                boxes=[x.get("bbox") for x in parts]
                if all(isinstance(b,list) and len(b)>=6 for b in boxes):
                    left=max(float(b[0]) for b in boxes)
                    right=min(float(b[2]) for b in boxes)
                    if right<left:
                        continue
                return list(parts)
    return []


def registered_grade_study(req:GradeStudyIntent, *,reader=None,graph_filter:str|None=None):
    from src.rag.kb_adapter import KBDataReader
    from src.ingestion.grade_collections import ALL_VOLUMES
    reader=reader or KBDataReader()
    registered=[]
    graphs=set()
    for volume in ALL_VOLUMES.get(req.grade,()):
        if req.volume is not None and volume!=req.volume:continue
        source=reader.registered_source(req.grade,volume)
        graph="urn:alphamini:kb-v3:source:"+source.source_sha256
        if graph_filter is not None and graph_filter!=graph:continue
        dataset=reader._dataset(source)
        owner=reader._unit_pages(source)
        paths=sorted((reader.profiles_root/source.source_sha256).glob("unit-*.json"))
        for path in paths:
            try:
                profile=json.loads(path.read_text("utf8"))
                unit=int(profile["unit"])
                pages=[int(pg) for pg,u in owner.items() if u==unit]
                if (not pages or not 1<=unit<=30
                        or profile.get("source_graph")!=graph
                        or profile.get("grade")!=req.grade
                        or profile.get("volume")!=volume
                        or int(profile["pdf_pages"]["start"])!=min(pages)):
                    continue
                anchor=_heading_anchors(source,profile,dataset)
                if not anchor:continue
                registered.append({
                    "grade":req.grade,"volume":volume,"unit":unit,
                    "title":profile["title"],"topic_vi":_topic_vi(profile["title"]),
                    "pdf_page":min(pages),"source_sha256":source.source_sha256,
                    "source_graph":graph,"source":source,
                    "blocks":anchor,"profile":profile,
                })
                graphs.add(graph)
            except (OSError,ValueError,TypeError,KeyError,AttributeError):
                continue
    registered.sort(key=lambda x:(x["volume"],x["unit"]))
    return registered,sorted(graphs)


def render_grade_study(req:GradeStudyIntent,registered:list[dict]):
    """Summary from all authentic registered units, not a guessed grade plan."""
    if not registered:
        return "Không tìm thấy đủ Unit có tiêu đề đã xác minh trong phạm vi lớp/tập này."
    unique_units={(x["volume"],x["unit"]) for x in registered}
    vols=sorted({x["volume"] for x in registered})
    lines=[
        f"**Tổng quan Tiếng Anh lớp {req.grade} – Global Success**",
        f"Đã đối chiếu **{len(unique_units)} Unit** trong "
        +", ".join(f"tập {v}" for v in vols)+".",
        "",
        "**Các chủ đề học theo từng Unit:**",
    ]
    for item in registered:
        title=item["title"]
        vi=item["topic_vi"]
        suffix=f" — {vi}" if vi and _fold(vi)!=_fold(title) else ""
        lines.append(
            f"- **Tập {item['volume']}, Unit {item['unit']} – {title}**"
            f"{suffix} (trang PDF {item['pdf_page']})."
        )
    if req.grade<=5:
        lines.append(
            "Các mục học được sách thể hiện theo từng Lesson; "
            "cần mở Unit cụ thể để xem câu mẫu, từ vựng và hoạt động."
        )
    else:
        # A grade-wide statement about language skills follows the printed
        # syllabus categories only; never claim every Unit has every skill.
        skills=set()
        for item in registered:
            for row in (item["profile"].get("printed_learning_outline") or {}).get("fields",[]):
                if row.get("evidence"):
                    label=row.get("label_vi")
                    if label:skills.add(str(label))
        if skills:
            lines.append("**Những nhóm nội dung được sách giới thiệu:** "
                         +", ".join(sorted(skills))+".")
    lines.append(
        "**Nguồn:** các trang mở đầu Unit trong PDF Global Success "
        "đúng lớp/tập đã đăng ký. Để học kỹ, hãy hỏi một Unit cụ thể."
    )
    return "\n".join(lines)


def answer_grade_study(service,question:str,req:GradeStudyIntent):
    from .service import QAResult
    from .intent_classifier import IntentDecision
    from .entity_linker import link_entities
    items,graphs=registered_grade_study(req)
    rows=[]
    for item in items:
        for b in item["blocks"][:2]:
            rows.append(dict(
                source_type="verified_source_block",
                graph=item["source_graph"],block=b["block_id"],
                grade=str(item["grade"]),volume=str(item["volume"]),
                unit_number=str(item["unit"]),unit_title=item["title"],
                page=str(item["pdf_page"]),kind=b.get("content_type","other"),
                label=b["normalized_text"],
            ))
    return QAResult(
        question=question,intent=IntentDecision(
            "GET_GRADE_STUDY",.99,"source_verified_grade_unit_roster"),
        entities=link_entities(question),
        planned=None,sparql_query=None,
        rows=rows,graphs=graphs,
        answer_text=render_grade_study(req,items),
        error=None if items else "grade_study_sources_missing",
        context=service.context,
    )
