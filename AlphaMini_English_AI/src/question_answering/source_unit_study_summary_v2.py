"""Whole-Unit, source-grounded pedagogical summaries for Vietnamese queries.

The original textbook, RDF and OCR remain authoritative and immutable.
Unlike the former opener-only 'topic' route, this reader checks actual
registered SourceBlocks, extracts the complete printed course outline, and
samples evidence from pages throughout the Unit. The local LLM is optional,
uses a bounded larger context, and can suggest *wording* only; it cannot
select a Unit, add a syllabus item or create a citation.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import json
import os
import re
import unicodedata
from urllib.request import Request, urlopen

from .source_block_stitch_v1 import clean_ocr_presentation

_SOURCE = "urn:alphamini:kb-v3:source:"
_CATEGORIES = (
    "pronunciation", "vocabulary", "grammar",
    "reading", "speaking", "listening", "writing",
    "everyday english", "culture", "project",
)
_VI = {
    "pronunciation": "Phát âm",
    "vocabulary": "Từ vựng",
    "grammar": "Ngữ pháp",
    "reading": "Đọc hiểu",
    "speaking": "Nói",
    "listening": "Nghe",
    "writing": "Viết",
    "everyday english": "Giao tiếp",
    "culture": "Văn hóa",
    "project": "Dự án",
}
# General skills grammar lexicon. Source-verified English headings remain visible.
_GRAMMAR = (
    (r"\bcompound\s+sentences?\b", "câu ghép"),
    (r"\bto[- ]infinitives?\b", "động từ nguyên mẫu có *to*"),
    (r"\bbare\s+infinitives?\b", "động từ nguyên mẫu không *to*"),
    (r"\bpresent\s+simple\b", "thì hiện tại đơn"),
    (r"\badverbs?\s+of\s+frequency\b", "trạng từ chỉ tần suất"),
    (r"\bpast\s+simple\b", "thì quá khứ đơn"),
    (r"\bpresent\s+perfect\b", "thì hiện tại hoàn thành"),
    (r"\bpresent\s+continuous\b", "thì hiện tại tiếp diễn"),
    (r"\bgerunds?\b", "danh động từ"),
    (r"\bphrasal\s*verbs?\b", "cụm động từ"),
    (r"\bpassive\s+voice\b", "câu bị động"),
    (r"\brelative\s+clauses?\b", "mệnh đề quan hệ"),
    (r"\bcomparatives?\b", "cấu trúc so sánh"),
    (r"\bmodal\s+verbs?\b", "động từ khuyết thiếu"),
    (r"\bconditional\s+sentences?\b", "câu điều kiện"),
)

@dataclass(frozen=True)
class StudyIntent:
    unit_number: int
    facets: tuple[str, ...]
    requested_all: bool
    question: str


def _fold(text: str) -> str:
    x = unicodedata.normalize("NFKD", str(text).casefold().replace("đ", "d"))
    return " ".join("".join(c for c in x if not unicodedata.combining(c)).split())


def parse_study_intent(question: str) -> StudyIntent | None:
    """Capture a compositional overview; don't steal narrow lookup/quiz intents.

    Any recognized facet is an *additional* requested outcome. The entire
    original question is carried into summary generation, never truncated to
    its first clause or first matched keyword.
    """
    raw = str(question or "").strip()
    if not 10 <= len(raw) <= 7000:
        return None
    numbered = re.findall(r"(?i)\bunit\s*(\d{1,2})\b", raw)
    if len(numbered) != 1:
        return None
    normalized = _fold(raw)
    # Route verified Unit pattern questions before grade-wide sentence samplers.
    asks_unit_patterns = bool(re.search(r"\b(?:mau cau|cau truc|sentence patterns?|grammar patterns?)\b", normalized))
    from .entity_linker import link_entities
    slots = link_entities(raw)
    if len(slots.grades)>1 or len(slots.volumes)>1 or slots.pages:
        return None
    # Explicit numbered Lesson requests need their own verified Lesson
    # boundaries; never respond with the whole Unit as if it were Lesson N.
    if slots.lessons or re.search(r"\blesson\s*\d+",normalized):
        return None
    # Named textbook sections are narrower than "Unit ... học gì".
    # Keep them on the curriculum route. Only an explicit section request
    # takes priority, never a whole-Unit list mentioning Project or Skills.
    from .curriculum_sections_v1 import parse_section
    section=parse_section(raw)
    if section and len(section["kinds"])==1:
        kind=section["kinds"][0]
        explicit_section=bool(re.search(r"\b(?:phan|muc|section|part)\s+(?:getting started|a closer look|skills?|language|communication|looking back|project|culture|clil)\b",normalized)
            or re.search(r"\b(?:skills\s*[12]|a closer look\s*[12])\b",normalized)
            or re.match(r"^(?:(?:noi dung|bai tap|giai thich|what is|explain|content of)\s+)?(?:getting started|a closer look|skills?|language|communication|looking back|project|culture|clil)\b",normalized))
        whole_unit=bool(re.search(r"\b(?:toan bo|day du|tat ca|tron bo|entire|whole|full|all)\s+(?:unit|the unit|noi dung unit|cac phan|sections|all aspects)\b",normalized))
        if explicit_section and not whole_unit and kind in {"getting_started","closer1","closer2","skills","skills1","skills2","language","communication","looking_back","project","culture","clil"}:
            return None
    # "Lấy 10 câu ví dụ", "liệt kê 20 từ" and quiz tasks must continue
    # using their dedicated count-sensitive source retrieval routes.
    if not asks_unit_patterns and re.search(
        r"\b(?:lay|cho|dat|tao|viet|tim|liet ke)\s+\d+\s+"
        r"(?:cau|tu|vi du|bai tap)\b", normalized,
    ):
        return None
    # An explicit request for an EXHAUSTIVE vocabulary/Wordlist catalogue
    # needs the validated Wordlist route (and its requested count), not a
    # narrative overview. Keep the legacy source-backed exact intent.
    if (re.search(r"\b(?:liet ke|danh sach|trich xuat)\b",normalized)
            and re.search(r"\b(?:tu vung|tu moi|wordlist|vocabulary)\b",normalized)):
        return None
    if not asks_unit_patterns and not re.search(
        r"\b(?:day\s+(?:hoc\s+)?(?:ve|nhung|gi|cai)|"
        r"hoc\s+(?:ve|nhung|duoc|gi|cai)|"
        r"tom\s+tat|tong\s+quan|noi\s+dung|chu\s+de|giai\s+thich|"
        r"trong\s+tam|kien\s+thuc|what\s+.*(?:teach|learn|about)|"
        r"explain|summari[sz]e|overview|(?:full|entire|whole|all)\s+(?:the\s+)?(?:unit|content|sections)|(?:toan bo|tron bo|day du)\s+unit)\b", normalized,
    ):
        return None
    facets = ["grammar"] if asks_unit_patterns else []
    for facet, pattern in (
        ("pronunciation",r"\b(?:phat am|trong am|pronunciation|stress|ipa)\b"),
        ("vocabulary",r"\b(?:tu vung|tu moi|vocabulary|words)\b"),
        ("grammar",r"\b(?:ngu phap|grammar|cau truc)\b"),
        ("reading",r"\b(?:doc hieu|ky nang doc|reading|luyen doc|doan doc|bai doc)\b"),
        ("speaking",r"\b(?:noi|giao tiep|speaking)\b"),
        ("listening",r"\b(?:nghe|listening)\b"),
        ("writing",r"\b(?:viet|writing)\b"),
        ("culture",r"\b(?:van hoa|culture|clil)\b"),
        ("project",r"\b(?:du an|project)\b"),
    ):
        if re.search(pattern,normalized):
            facets.append(facet)
    # An overview asks about ALL areas; explicitly named facets are NEVER
    # omitted by a single-label intent classifier.
    # "Giải thích ngữ pháp" means explain that facet, not all Unit data.
    # Quantifiers or detail words also apply to the named facet unless the
    # learner explicitly asks for the entire Unit/all areas.
    general_overview=bool(re.search(r"\b(?:day (?:hoc )?ve cai gi|hoc ve cai gi|unit\s*\d+[^?.]{0,60}hoc gi|what does (?:the )?unit\s*\d+ (?:teach|cover))\b", normalized))
    requested_all=not facets or general_overview or bool(re.search(
        r"\b(?:toan bo|day du|tat ca|tron bo|entire|whole|full|all)\s+"
        r"(?:noi dung|cac phan|cac ky nang|all aspects|unit(?:\s*\d+)?|the unit|sections|skills|content)\b",
        normalized,
    ))
    return StudyIntent(int(numbered[0]),tuple(facets),requested_all,raw)


def _topic_vi(title: str) -> str:
    from .unit_topic_translator_v1 import translate_topic_title
    translated=translate_topic_title(title)
    if translated and translated.get("text"):
        return str(translated["text"]).lower()
    return title


def _clean(text: str) -> str:
    text=clean_ocr_presentation(str(text or "")).strip()
    text=re.sub(r"\s+"," ",text)
    return text


def extract_printed_outline(
    profile: dict, source_rows: list[dict], *, reader=None,
) -> tuple[dict[str,dict], list[dict]]:
    """Extract only physically authenticated SOURCE units within opener panel.

    Interleaved two-column OCR rows cannot become fake syllabus content.
    Neither OCR corrections nor document title is asserted as publisher Gold.
    """
    from src.rag.kb_adapter import KBDataReader
    reader=reader or KBDataReader()
    grade,volume,unit=(int(profile[x]) for x in ("grade","volume","unit"))
    graph=str(profile.get("source_graph") or "")
    first=int(profile["pdf_pages"]["start"])
    src=reader.registered_source(grade,volume)
    if graph!=_SOURCE+src.source_sha256:
        return {},[]
    physical=next(
        (p for p in reader._dataset(src)["pages"]
         if int(p["page_number"])==first),None,
    )
    if not physical:
        return {},[]
    original={
        str(b["block_id"]):b for b in physical.get("blocks",[])
        if b.get("block_id") and b.get("normalized_text")
    }
    originals={
        (int(r["page"]),str(r["block"])):r for r in source_rows
        if r.get("graph")==graph
        and r.get("source_type")=="verified_source_block"
        and str(r.get("grade"))==str(grade)
        and str(r.get("volume"))==str(volume)
        and str(r.get("unit_number"))==str(unit)
    }
    legit=[]
    for (p,b),row in originals.items():
        src_block=original.get(b)
        if p!=first or src_block is None or (
            str(src_block.get("normalized_text") or "") != row.get("label")
        ):
            continue
        box=src_block.get("bbox") or (
            src_block.get("layout") or {}).get("bbox")
        if not isinstance(box,list) or len(box)<4:
            continue
        legit.append((float(box[1]),float(box[0]),float(box[2]),row))
    legit.sort(key=lambda item:(item[0],item[1]))
    marker=next((p for p in legit if _fold(p[3]["label"])
                  .replace(" ","").startswith("thisunitincludes")),None)
    if marker is None:
        return {},[]
    y_min,x_min,x_max,_=marker
    # Two textbook layouts are in use. Grades 6-9 typically have the
    # syllabus in TWO side-by-side columns ABOVE 'GETTING STARTED'; grades
    # 10-12 have the full syllabus in the LEFT column and dialogue on the
    # RIGHT, with 'GETTING STARTED' above the syllabus marker.
    # We determine the layout from the actual printed geometry, not grade.
    max_right=x_max+max(110.,.4*(x_max-x_min))
    min_left=max(0.,x_min-75.)
    getting_after=[
        y for y,x,right,row in legit
        if y>y_min+70 and min_left<=x<=max_right
        and _fold(row["label"]).replace(" ","")
           .startswith("gettingstarted")
    ]
    y_stop=min(getting_after) if getting_after else None
    if y_stop is not None:
        # Read the actual two-column heading positions from the registered
        # PDF page. The syllabus marker's own text width cannot establish
        # the boundary between Vocabulary and Skills columns.
        vocab_anchors=[
            x for y,x,right,row in legit
            if y_min<y<y_min+125 and _fold(row["label"])=="vocabulary"
        ]
        skills_anchors=[
            x for y,x,right,row in legit
            if y_min<y<y_min+125 and _fold(row["label"])=="skills"
        ]
        column_cut=max_right
        if vocab_anchors and skills_anchors:
            left_x=min(vocab_anchors)
            right_x=min(skills_anchors)
            if right_x-left_x>=120.:
                column_cut=(left_x+right_x)/2.
        candidate_rows=[
            (y,x,row) for y,x,right,row in legit
            if y_min<y<y_stop and x>=min_left
        ]
        bands=[
            [item for item in candidate_rows if item[1]<column_cut],
            [item for item in candidate_rows if item[1]>=column_cut],
        ]
    else:
        bands=[[
            (y,x,row) for y,x,right,row in legit
            if y>y_min and min_left<=x<=max_right
            and right<=max_right+75.
        ]]
    outline:dict[str,dict]={}
    used:list[dict]=[marker[3]]
    for band in bands:
        current=None
        for y,x,row in sorted(band[:125],key=lambda a:(a[0],a[1])):
            txt=_clean(row["label"])
            # Leading bullets/punctuation are artifacts of the printed
            # syllabus layout. Preserve the remainder verbatim as evidence.
            txt=re.sub(r"^\s*[.·•:]\s*", "", txt)
            folded=_fold(txt)
            compact=folded.replace(" ","")
            if not txt:
                continue
            if (compact in ("language","skills","thisunitincludes")
                    or re.match(r"(?i)^communication\s+and\b",txt)):
                current=None
                continue
            name=None; remainder=""
            if compact in ("clil","culture/clil","cultureandclil"):
                name="culture"
            for cat in _CATEGORIES:
                if name is not None:
                    break
                pattern=r"^"+re.escape(cat)+r"(?:\s*[:：]\s*|\s+)(.*)$"
                match=re.match(pattern,folded)
                if folded==cat or compact==cat.replace(" ","") or match:
                    name=cat
                    # Preserve the exact source wording for citation and
                    # models; remove only a generic curriculum heading.
                    m=re.match(pattern,txt,re.I)
                    remainder=m.group(1) if m else ""
                    break
            if (name is None and
                    current not in ("everyday english","culture","project")
                    and re.match(r"(?i)^\s*talking\s+about\b",txt)):
                # Under Skills, Talking about... means Speaking; under
                # Everyday English it stays a communicative function.
                name="speaking"
                remainder=txt.strip(" .·•")
            if name is None and current in ("reading","speaking","listening","writing"):
                # The same printed Skills panel may use task verbs instead
                # of literal category names; OCR can join Writing+a.
                if re.match(r"(?i)^writing(?:\s+|a\s+)",txt):
                    name="writing"
                    remainder=re.sub(r"(?i)^writing(?=a\s+)", "Writing ",txt)
                elif re.match(r"(?i)^(?:giving|making)\s+(?:a\s+)?(?:short\s+)?presentation\b",txt):
                    name="speaking"
                    remainder=txt
            if name:
                current=name
                outline.setdefault(name,{"fragments":[],"source":[]})
                used.append(row)
                outline[name]["source"].append(row)
                if remainder:
                    outline[name]["fragments"].append(remainder)
                continue
            if current is not None:
                if re.fullmatch(r"\d{1,3}",txt):
                    break
                if re.fullmatch(r"[A-Z]{2,8}",txt) and folded not in ("tv",):
                    continue
                if re.match(r"(?i)^(?:getting\s*started|listen\s*and\s*read|"
                            r"(?:Mai|Ann|Nam|Lan):)",txt):
                    continue
                if len(txt)<=180 and len(outline[current]["fragments"])<=8:
                    outline[current]["fragments"].append(txt)
                    outline[current]["source"].append(row)
                    used.append(row)
    return outline,used


def _section_vi(code: str, fragments: list[str], *, title: str) -> str:
    text=" ".join(_clean(x).strip("•· ") for x in fragments)
    folded=_fold(text)
    # OCR can join printed grammar terminology even when the neighbouring
    # printed words in the source are intact (e.g. PresentSimple).
    folded=re.sub(
        r"\b(present|past|future)(simple|continuous|perfect)\b",
        r"\1 \2",folded,
    )
    compact=re.sub(r"\s+","",folded)
    if not text:
        return "Có nội dung trong đề cương Unit, nhưng bản OCR chưa đọc rõ chi tiết."
    if code=="pronunciation":
        # The scanned textbook may have wrong IPA glyphs in OCR. Mention
        # source-backed sound work but never teach corrupted /.../ symbols.
        if folded.startswith("sounds") or folded.startswith("vowel revision"):
            count=len(re.findall(r"/[^/\s]{1,9}/",text))
            amount={2:"hai",3:"ba",4:"bốn"}.get(count)
            return (f"Luyện phát âm và phân biệt {amount} âm theo đề cương bài học."
                    if amount else "Luyện phát âm các âm được giới thiệu trong bài.")
        if "two-syllable" in folded or "twosyllable" in compact:
            return "Luyện xác định trọng âm ở các từ có hai âm tiết."
        return "Luyện phát âm và trọng âm theo đề mục “"+text+"”."
    if code=="vocabulary":
        # The topic comes from the registered printed Unit title; the
        # additional sub-area comes only from its same-panel source lines.
        if re.search(r"verbs?\s+of\s+liking\s+and\s+disliking",folded):
            return (f"Học từ vựng về {_topic_vi(title)} và động từ "
                    "diễn đạt sự thích hoặc không thích.")
        if ("expressions about likes and dislikes" in folded
                or "expressions about likesanddislikes" in compact):
            return (f"Học từ/cụm từ về {_topic_vi(title)} và cách "
                    "diễn đạt điều mình thích, không thích.")
        if "wordsandphrases" in compact or "words and phrases" in folded:
            return f"Học các từ và cụm từ liên quan tới chủ đề { _topic_vi(title) }."
        return "Học từ và cụm từ theo nội dung “"+text+"”."
    if code=="grammar":
        items=[phrase for pat,phrase in _GRAMMAR if re.search(pat,folded)]
        if items:
            return "Chủ điểm ngữ pháp ghi trong sách: "+ "; ".join(dict.fromkeys(items))+"."
        return "Thực hành các cấu trúc được ghi trong sách: “"+text+"”."
    topic=_topic_vi(title)
    # Generic, conservative activity patterns: recognized task words plus
    # source-visible concepts. These are educational language rules,
    # independent of Unit number or textbook edition.
    mentions_topic=any(w in compact for w in re.findall(
        r"[a-z]{4,}",_fold(title)
    ))
    tv_show=("tv" in compact and "show" in compact)
    festival=("festival" in compact)
    event=("event" in compact)
    if code=="reading":
        if folded.startswith("about") or folded.startswith("reading about"):
            return f"Luyện đọc hiểu bài đọc về {_topic_vi(title)}."
        intent=("đọc và tìm thông tin cụ thể" if
                "specificinformation" in compact
                else "đọc hiểu văn bản")
        if tv_show:
            subject=("chương trình "+topic+" trên truyền hình" if mentions_topic
                     else "chương trình trên truyền hình")
            return f"Luyện {intent} trong bài đọc về {subject}."
        return f"Luyện {intent} theo nội dung được sách giới thiệu."
    if code=="speaking":
        if re.search(r"\bbenefits\s+of\b",folded):
            return (f"Thảo luận và trình bày về lợi ích của "
                    f"các hoạt động trong chủ đề {_topic_vi(title)}.")
        if re.search(r"\b(?:giving|making)\s+(?:a\s+)?(?:short\s+)?presentation\b",folded):
            return f"Luyện trình bày ngắn về nội dung thuộc chủ đề {_topic_vi(title)}."
        if tv_show:
            subject=("chương trình "+topic+" trên truyền hình" if mentions_topic
                     else "chương trình truyền hình")
            return f"Thảo luận và trình bày về một {subject}."
        return "Luyện trao đổi và trình bày theo đề tài “"+text+"”."
    if code=="listening":
        if folded.startswith("about") or folded.startswith("listening about"):
            return f"Luyện nghe hiểu nội dung về {_topic_vi(title)}."
        focus=("nắm ý chính và tìm thông tin cụ thể" if
               "gist" in compact and "specific" in compact
               else "hiểu ý chính của bài nghe")
        if festival and mentions_topic:
            return f"Luyện nghe {focus} trong cuộc phỏng vấn về lễ hội {topic}."
        if "interview" in compact:
            return f"Luyện nghe {focus} qua một cuộc phỏng vấn."
        return f"Luyện nghe {focus} theo đề tài trong sách."
    if code=="writing":
        if re.search(r"\b(?:a\s+)?paragraph\s+about\b",folded):
            return f"Viết đoạn văn về {_topic_vi(title)}."
        if re.search(r"\bshort\s+message\b",folded):
            return "Luyện viết một tin nhắn ngắn."
        if "blog" in compact and event and mentions_topic:
            return f"Viết bài blog kể lại trải nghiệm tại một sự kiện {topic}."
        if "blog" in compact:
            return "Luyện viết bài blog về nội dung trong sách."
        return "Luyện kỹ năng viết theo đề tài “"+text+"”."
    if code=="everyday english":
        if ("likes and dislikes" in folded or "liking and disliking" in folded):
            return "Luyện nói về những điều mình thích và không thích."
        if "suggestion" in folded:
            return "Luyện cách đưa ra và đáp lại lời gợi ý, đề xuất."
        return "Thực hành giao tiếp với nội dung: “"+text+"”."
    if code=="culture":
        if ("chau" in compact or "chauvan" in compact) and "singing" in compact:
            return "Tìm hiểu hát chầu văn, một hình thức nghệ thuật truyền thống."
        return "Tìm hiểu một nội dung văn hóa được sách giới thiệu: “"+text+"”."
    if code=="project":
        if "research" in compact and "traditional" in compact and mentions_topic:
            if "vietnam" in compact or "viet" in compact:
                return f"Tìm hiểu và nghiên cứu về {topic} truyền thống ở Việt Nam hoặc một quốc gia khác."
            return f"Thực hiện dự án nghiên cứu về {topic} truyền thống."
        if "research" in compact:
            return "Thực hiện dự án nghiên cứu theo đề tài: “"+text+"”."
        return "Thực hiện dự án theo đề tài: “"+text+"”."
    return text


def _source_samples(profile:dict,source_rows:list[dict],
                    used:list[dict], *, char_budget:int) -> list[dict]:
    """Spread evidence beyond opener, not a first-500-block truncation."""
    graph=profile["source_graph"]
    start=int(profile["pdf_pages"]["start"])
    stop=int(profile["pdf_pages"]["exclusive_end"])
    chosen=[]
    seen=set()
    for row in used:
        key=(row["page"],row["block"])
        if key not in seen:
            chosen.append(row);seen.add(key)
    by_page=defaultdict(list)
    # Relevance adapts to the actual verified Unit title, not a hardcoded
    # syllabus/title word. Grammar/skill section terms are generic.
    title_terms=[
        token for token in re.findall(r"[A-Za-z]{4,}",profile["title"])
        if token.casefold() not in ("about","with","from","what","this","that")
    ]
    topic_terms=set(x.casefold() for x in title_terms)
    topic_terms.update(("reading","speaking","listening","writing",
                        "culture","project","research","grammar"))
    keyword_pattern=re.compile(
        r"(?<![A-Za-z])(?:"+"|".join(re.escape(x) for x in sorted(topic_terms))
        +r")(?![A-Za-z])",re.I,
    )
    for row in source_rows:
        if (row.get("graph")!=graph or not start<=int(row.get("page") or 0)<stop
                or len(str(row.get("label") or ""))<22):
            continue
        if row.get("kind") in ("wordlist","pronunciation"):
            continue
        by_page[int(row["page"])].append(row)
    for page in sorted(by_page):
        items=by_page[page]
        # Prefer readable activity headings, exact sentences, and excerpts
        # from a range of pages (rather than only p.1 and one grammar block).
        ranked=sorted(items,key=lambda r:(
            -int(bool(keyword_pattern.search(str(r["label"])))),
            -int(str(r.get("kind")) in (
                "instruction","example_sentence","sentence_pattern",
            )),
            len(str(r["label"]))>240,
            r["block"],
        ))
        for row in ranked[:5]:
            key=(row["page"],row["block"])
            if key not in seen:
                chosen.append(row);seen.add(key)
    # Hard token-budget guard without silently truncating one SourceBlock:
    # the final model context is a bounded record list with page distribution.
    output=[]
    current=0
    for row in chosen:
        value=_clean(row.get("label") or "")
        cost=len(value)+95
        if cost+current>char_budget:
            continue
        current+=cost
        output.append({
            "id":len(output)+1,
            "page":int(row["page"]),
            "block":row["block"],
            "type":row.get("kind"),
            "text":value[:450],
        })
    return output


def _model_overview(
    *, question:str,profile:dict, outline:dict, passages:list[dict],
) -> str | None:
    """One bounded AI provider call; never add unsupported curriculum items."""
    if len(passages)<10 or len(outline)<3:
        return None
    from src.llm import cloud_provider
    use_cloud=cloud_provider.is_active()
    if use_cloud:
        model,url=cloud_provider.model_for("unit_language"),""
    else:
        from src.llm.manager import config
        model,url,*_=config("unit_language")
    if not use_cloud and not url.startswith("http://127.0.0.1:") and not url.startswith("http://localhost:"):
        return None
    max_ctx=max(4096,min(16384,int(os.getenv("ALPHAMINI_STUDY_NUM_CTX","8192"))))
    # Give very long multi-clause prompts enough room *alongside* retrieved
    # evidence. 8k is sufficient for ordinary Unit questions; do not
    # truncate source/late question clauses to force them into 8k.
    if len(question)>5000:
        max_ctx=max(max_ctx,16384)
    elif len(question)>3000:
        max_ctx=max(max_ctx,12288)
    source={
        "question_original_untruncated":question[:7000],
        "title":profile["title"],
        "grade":profile["grade"],
        "volume":profile["volume"],
        "unit":profile["unit"],
        "unit_pdf_page_range":profile["pdf_pages"],
        "printed_syllabus":{
            code:[_clean(x) for x in d["fragments"]]
            for code,d in outline.items()
        },
        "verified_source_blocks":passages,
    }
    body={
        "model":model,"stream":False,"think":False,"format":"json",
        "options":{"temperature":0,"num_ctx":max_ctx,"num_predict":320},
        "messages":[
            {"role":"system","content":(
                "Chọn 2-4 mã mục KIẾN THỨC TRỌNG TÂM trong printed_syllabus "
                "được xác minh bởi verified_source_blocks. "
                "Chỉ được chọn khóa có mặt trong printed_syllabus và có "
                "nội dung không rỗng. Không diễn đạt tự do, không tạo "
                "mới câu, từ, kiến thức, bản dịch, IPA hoặc chứng cứ. "
                "Trả JSON duy nhất: {'used_categories':[...]}."
            )},
            {"role":"user","content":json.dumps(source,ensure_ascii=False)},
        ],
    }
    try:
        timeout=max(5,min(35,float(os.getenv("ALPHAMINI_STUDY_LLM_TIMEOUT","18"))))
        profile["_study_llm_called"]=True
        if use_cloud:
            # Only category IDs are accepted, and are verified against the
            # printed syllabus below. No provider text becomes an answer.
            output=cloud_provider.generate_json(body["messages"],{
                "type":"object","additionalProperties":False,
                "properties":{"used_categories":{"type":"array","items":{"type":"string"},"minItems":2,"maxItems":4}},
                "required":["used_categories"]},task="unit_language",timeout=timeout,tokens=320)
        else:
            req=Request(url,data=json.dumps(body,ensure_ascii=False).encode("utf8"),
                        headers={"Content-Type":"application/json"},method="POST")
            with urlopen(req,timeout=timeout) as response:
                raw=response.read(20_001)
            if len(raw)>20_000:
                return None
            output=json.loads(json.loads(raw)["message"]["content"])
        cats=output.get("used_categories")
        allowed={
            cat for cat,section in outline.items()
            if section.get("fragments") and section.get("source")
        }
        if (not isinstance(cats,list) or not 2<=len(cats)<=4
                or len(set(cats))!=len(cats) or not set(cats)<=allowed):
            return None
        # LLM only selects already verified syllabus keys. Compose every
        # visible word from the deterministic, source-bound heading labels.
        profile["_study_llm_used"]=True
        return (f"Học sinh tìm hiểu chủ đề {_topic_vi(profile['title'])}. "
                "Các phần trọng tâm gồm "
                +", ".join(_VI[cat].lower() for cat in cats)+".")
    except (OSError,TimeoutError,ValueError,TypeError,KeyError,
            json.JSONDecodeError):
        return None


def render_unit_study_summary(
    profile:dict,source_rows:list[dict],question:str,*,
    use_model:bool=False,reader=None,
) -> tuple[str,list[dict]] | None:
    """Return a learning-focused, always-source-bound Unit answer."""
    grade,volume,unit=(int(profile[x]) for x in ("grade","volume","unit"))
    graph=str(profile.get("source_graph") or "")
    if not graph.startswith(_SOURCE):
        return None
    outline,source=extract_printed_outline(profile,source_rows,reader=reader)
    if not outline:
        return None
    # Unit overview is about distinctive LEARNING CONTENT, not a universal
    # reading/listening/speaking/writing checklist. The core renderer checks
    # exact same-Unit SourceBlocks before it returns any teachable fact.
    study_request=parse_study_intent(question)
    # Generic overview: content and examples, not the eight generic skills.
    # An explicit request for five or more separate facets remains a full
    # syllabus request and is not reduced to an overview.
    wants_full_syllabus=bool(
        study_request and study_request.requested_all
        and len(study_request.facets)>=5
    )
    if study_request is not None and not wants_full_syllabus:
        from .source_unit_core_learning_v4 import render_core_learning
        return render_core_learning(
            profile,source_rows,outline,question,reader=reader,
        )
    topic=_topic_vi(profile["title"])
    section_items=[]
    for code in _CATEGORIES:
        row=outline.get(code)
        if row is None or not row["fragments"]:
            continue
        section_items.append((code,_section_vi(
            code,row["fragments"],title=profile["title"])))
    if not section_items:
        return None
    request=parse_study_intent(question)
    requested=request.facets if request else ()
    # This one answer keeps every explicitly requested facet. An overview
    # also includes the full book syllabus rather than one lucky fragment.
    lines=[f"**Unit {unit} – {profile['title']}** (Lớp {grade}, tập {volume})"]
    lines.append(
        f"**Bài học nói về gì?** Học sinh tìm hiểu chủ đề **{topic}** "
        "và luyện sử dụng tiếng Anh qua các nội dung, kỹ năng ghi trong sách."
    )
    # Maximum usable curriculum context = entire printed syllabus plus a
    # variety of exact excerpted SourceBlocks from the WHOLE Unit span.
    max_chars=max(6000,min(26000,int(os.getenv("ALPHAMINI_STUDY_SOURCE_CHARS","19000"))))
    context=_source_samples(profile,source_rows,source,char_budget=max_chars)
    llm_summary=_model_overview(
        question=question,profile=profile,outline=outline,passages=context,
    ) if use_model else None
    if llm_summary:
        lines[-1]=f"**Bài học nói về gì?** {llm_summary}"
    lines.append("**Các kiến thức và hoạt động học:**")
    for code,detail in section_items:
        lines.append(f"- **{_VI[code]}:** {detail}")
    from .unit_wordlist_shared_source_v1 import visible_unit_wordlist
    # Both the focused overview and the full syllabus use the exact same
    # source-verified Wordlist; no duplicate OCR/display pipeline.
    vocab_section=visible_unit_wordlist(
        profile,reader=reader,maximum=250
    )
    if vocab_section is not None:
        lines.append(vocab_section[0])
    remaining=[x for x in requested if x not in outline]
    if remaining:
        lines.append(
            "**Các mục được hỏi nhưng chưa thấy đề mục rõ trong nguồn:** "
            + ", ".join(_VI.get(x,x) for x in remaining)+"."
        )
    # Cite the source blocks for all ten syllabus sections. Supplementary
    # source pages make context wider but cannot become fabricated citations.
    evidence={}
    if vocab_section is not None:
        for row in vocab_section[1]:
            evidence[(int(row["page"]),str(row["block"]))]=row
    for row in source:
        identity=(int(row["page"]),str(row["block"]))
        evidence[identity]=row
    context_pages=sorted({int(r["page"]) for r in source})
    for row in context:
        identity=(row["page"],row["block"])
        ref=next((r for r in source_rows
                  if int(r.get("page") or 0)==identity[0]
                  and r.get("block")==identity[1]
                  and r.get("graph")==graph),None)
        if ref is not None:
            evidence[identity]=ref
            context_pages.append(identity[0])
    pages=sorted(set(context_pages))
    lines.append(
        "**Nguồn:** Global Success, các trang PDF "
        +", ".join(map(str,pages[:18]))+
        f" (Unit trang {int(profile['pdf_pages']['start'])}–"
        f"{int(profile['pdf_pages']['exclusive_end'])-1})."
    )

    # Keep full teaching content while keeping physical citations bounded and
    # geographically diverse across the Unit. Early Wordlist rows often all
    # share one page; a raw [:44] would discard reading/grammar evidence.
    all_evidence=list(evidence.values())
    selected=[]
    pages_seen=set()
    for ref in all_evidence:
        page=int(ref.get('page') or 0)
        if page not in pages_seen:
            pages_seen.add(page)
            selected.append(ref)
    for ref in all_evidence:
        if len(selected)>=44:break
        if ref not in selected:
            selected.append(ref)
    return "\n".join(lines),selected[:44]
