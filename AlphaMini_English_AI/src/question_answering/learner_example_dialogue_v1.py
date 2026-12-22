"""Source-bound question/translation and explicitly learner-authored examples.

Original example text is never used as a textbook source. Follow-ups can
only refer to data explicitly saved by a previous scoped assistant answer.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from .entity_linker import link_entities
from .source_sentence_quality_v3 import is_complete_english_sentence


@dataclass(frozen=True)
class SourceQuestion:
    grade: int
    volume: int | None
    unit: int


def parse_source_question(question, grade=None, unit=None):
    """Handle explicit standalone requests for one complete interrogative and translation."""
    q=question.casefold()
    if (not re.search(r"\b(?:trích|lấy|cho|tìm)\b.{0,45}\bcâu hỏi\s+tiếng anh\b",q)
            or not re.search(r"\b(?:dịch|bản dịch)\b",q)
            or re.search(r"\b(?:tên\s+(?:là\s+)?gì|tên\s+unit|nêu\s+tên)\b",q)):
        return None
    e=link_entities(question)
    if len(e.grades)>1 or len(e.volumes)>1 or len(e.units)>1 or e.pages or e.lessons:
        return None
    wanted_grade=e.grades[0] if e.grades else grade
    wanted_unit=e.units[0] if e.units else unit
    if (not wanted_grade or not wanted_unit
            or (grade and wanted_grade!=grade) or (unit and wanted_unit!=unit)):
        return None
    return SourceQuestion(wanted_grade,e.volumes[0] if e.volumes else None,wanted_unit)


# A conservative, local translation subset. If the grammar or a lexical
# component is unsupported, try a different physical interrogative; never guess.
_OBJECTS={
    "picture":"bức tranh","pictures":"các bức tranh",
    "photo":"bức ảnh","photos":"các bức ảnh",
    "classroom":"lớp học","room":"căn phòng",
}
_ACTIONS={
    "doing":"làm","reading":"đọc","writing":"viết","drawing":"vẽ",
    "watching":"xem","playing":"chơi","eating":"ăn","drinking":"uống",
}
_SUBJECTS={"they":"Họ","you":"Bạn","we":"Chúng ta","he":"Anh ấy","she":"Cô ấy"}


def translate_source_question(line):
    text=line.strip()
    visibility=re.fullmatch(r"(Who|What) can you see in the ([a-z]+)\?",text,re.I)
    if visibility and (location:=_OBJECTS.get(visibility[2].lower())):
        wh="ai" if visibility[1].lower()=="who" else "gì"
        return f"Bạn có thể nhìn thấy {wh} trong {location}?"
    doing=re.fullmatch(r"What (?:are|is) (they|you|we|he|she) ([a-z]+)\?",text,re.I)
    if doing and (verb:=_ACTIONS.get(doing[2].lower())):
        return f"{_SUBJECTS[doing[1].lower()]} đang {verb} gì?"
    return None


def _source_answer(line, vi, page):
    return (f"**Câu hỏi trong sách (trang PDF {page}):** {line}\n"
            f"**Bản dịch tiếng Việt (diễn giải):** {vi}")


def answer_source_question(req,reader,graph=None):
    candidates=[]
    for v in ((req.volume,) if req.volume else (1,2)):
        try:
            src=reader.registered_source(req.grade,v)
            gph="urn:alphamini:kb-v3:source:"+src.source_sha256
            if graph and gph!=graph:
                continue
            path=reader.profiles_root/src.source_sha256/f"unit-{req.unit:02d}.json"
            profile=json.loads(path.read_text("utf8"))
            if (profile.get("grade"),profile.get("volume"),profile.get("unit"),profile.get("source_graph"))!=(req.grade,v,req.unit,gph):
                continue
            pages=profile["pdf_pages"]
            start,end=int(pages["start"]),min(int(pages["exclusive_end"]),1+int(pages["last_with_text"]))
            if 0<start<end:
                candidates.append((src,gph,start,end))
        except (OSError,KeyError,ValueError,TypeError,LookupError):
            continue
    if len(candidates)!=1:
        return "Chưa xác minh được Unit trong đúng lớp và tập đã chọn.", [], "unit_not_verified", None
    src,gph,start,end=candidates[0]
    for page in reader._dataset(src).get("pages",[]):
        number=int(page["page_number"])
        if not start<=number<end:
            continue
        for block in page.get("blocks",[]):
            if not block.get("block_id"):
                continue
            text=re.sub(r"^\s*\d{1,2}[.)]\s*","",str(block.get("normalized_text") or "").strip())
            vi=translate_source_question(text)
            if not (vi and is_complete_english_sentence(text)):
                continue
            row=dict(graph=gph,grade=str(req.grade),volume=str(src.volume),
                     unit_number=str(req.unit),page=str(number),
                     block=block["block_id"],kind="source_question",label=text)
            memory=dict(kind="source_question",english=text,vietnamese=vi,page=number)
            return _source_answer(text,vi,number),[row],None,memory
    return "Chưa tìm được câu hỏi hoàn chỉnh có bản dịch đã kiểm tra trong Unit này.", [], "question_translation_unverified", None


@dataclass(frozen=True)
class TeachingExample:
    english: str
    vietnamese: str
    reason: str


_MANAGE_EFFORT=TeachingExample(
    "I manage to finish my homework even when I am tired.",
    "Tôi vẫn xoay xở làm xong bài tập về nhà, ngay cả khi mệt.",
    "Ở đây là cấu trúc **manage to + động từ**, nghĩa là xoay xở làm được việc gì.",
)
_MANAGE_CONTROL=TeachingExample(
    "I manage the school club's budget.",
    "Tôi quản lí ngân sách của câu lạc bộ trường.",
    "Ở đây là cấu trúc **manage + danh từ**: *the school club's budget* là thứ người nói chịu trách nhiệm quản lí. "
    "Nghĩa ‘cố gắng làm được việc gì’ phù hợp với **manage to + động từ**, không phải với việc quản lí ngân sách trong câu này.",
)


def _example(word, gloss):
    """Use locally curated bilingual patterns only when the verified gloss agrees."""
    if word.casefold()!="manage":
        return None
    if re.search(r"\b(?:cố gắng|xoay xở)\b",gloss,re.I):
        return _MANAGE_EFFORT
    if re.search(r"\bquản l[íý]\b",gloss,re.I):
        return _MANAGE_CONTROL
    return None


def append_sense_examples(question,answer,rows):
    q=question.casefold()
    if not re.search(r"\b(?:ví dụ tự đặt|tự đặt (?:một|1|hai|2)?\s*(?:câu|ví dụ)|tự viết (?:câu|ví dụ))\b",q):
        return answer,None,None
    wanted=[]
    seen=set()
    for row in rows:
        if (row.get("kind")!="vocabulary" or not row.get("word") or not row.get("meaning")
                or not row.get("unit_number") or not row.get("graph") or not row.get("block")):
            continue
        status=str(row.get("meaning_status") or "")
        if not status or any(x in status for x in ("unchecked","missing","ai_draft","unverified","printed_wordlist_ocr")):
            continue
        key=(row["word"].casefold(),str(row["unit_number"]),row["meaning"],row["graph"])
        if key in seen:
            continue
        seen.add(key)
        wanted.append((row,_example(row["word"],row["meaning"])))
    if not wanted:
        return answer+"\n\nChưa đủ nghĩa được xác minh để đặt ví dụ theo từng nghĩa.",None,"example_meaning_unverified"
    lines=[answer,"","**Ví dụ tự đặt (không trích từ sách):**"]
    examples=[]
    for index,(row,example) in enumerate(wanted,1):
        scope=f"Unit {row['unit_number']} · {row['meaning']}"
        if example is None:
            lines.append(f"{index}. **{scope}:** Chưa có ví dụ song ngữ đã kiểm tra cho nghĩa này.")
            examples.append(None)
            continue
        examples.append(dict(word=row["word"],scope=scope,english=example.english,
                             vietnamese=example.vietnamese,reason=example.reason))
        lines.append(f"{index}. **{scope}:** {example.english}\n   **Dịch:** {example.vietnamese}")
    return "\n".join(lines),dict(kind="sense_examples",examples=examples),(
        "example_translation_unverified" if any(x is None for x in examples) else None)


def answer_followup(question,memory):
    """Deterministic interpretation of a scoped follow-up; never retrieves a replacement quote."""
    if not isinstance(memory,dict):
        return None
    q=question.casefold()
    if memory.get("kind")=="sense_examples":
        ordinal=re.search(r"\bví dụ\s+(?:thứ\s+)?(nhất|một|hai|ba|tư|[1-4])\b",q)
        if not ordinal or not re.search(r"\b(?:tại sao|vì sao|giải thích)\b",q):
            return None
        index={"nhất":1,"một":1,"hai":2,"ba":3,"tư":4}.get(ordinal[1],int(ordinal[1]) if ordinal[1].isdigit() else 0)
        examples=memory.get("examples") or []
        if not 1<=index<=len(examples) or not isinstance(examples[index-1],dict):
            return f"Ví dụ số {index} chưa có lời giải thích đã kiểm tra."
        example=examples[index-1]
        return (f"Ở **ví dụ tự đặt số {index}**: “{example['english']}”\n"
                f"**Dịch:** {example['vietnamese']}\n\n{example['reason']}")
    if memory.get("kind")!="source_question":
        return None
    if not (re.search(r"\bgiải thích\b",q) and re.search(r"\b(?:trong câu|bản dịch đó|đừng lấy câu khác)\b",q)):
        return None
    term=re.search(r"""["“‘']([a-z][a-z'-]{0,39})["”’']""",q)
    line,vi,page=(memory.get("english"),memory.get("vietnamese"),memory.get("page"))
    if not (isinstance(line,str) and isinstance(vi,str) and isinstance(page,int)):
        return None
    base=_source_answer(line,vi,page)
    word=term[1] if term else None
    if not word and "từ để hỏi" in q:
        wh=re.match(r"(who|what|where|when|why|how)\b",line,re.I)
        word=wh[1].lower() if wh else None
    if not word or not re.search(r"(?<![a-z])"+re.escape(word)+r"(?![a-z])",line,re.I):
        return base+"\n\nBạn muốn mình giải thích từ nào có trong câu trên?"
    explanation={
        "can":"**can** là động từ khuyết thiếu, nghĩa là ‘có thể’. Trong **can you see**, *can* đứng trước chủ ngữ *you* và đi với động từ nguyên mẫu *see*.",
        "who":"**who** hỏi về người, nên ở đây được dịch là ‘ai’.",
        "what":"**what** hỏi về sự vật hoặc hành động, nên ở đây được dịch là ‘gì’.",
        "see":"**see** nghĩa là ‘nhìn thấy’; đứng ở dạng nguyên mẫu sau *can*.",
        "doing":"**doing** là dạng *-ing* của *do*; trong câu này nói về hành động đang diễn ra.",
        "pictures":"**pictures** là số nhiều của *picture*, nghĩa là ‘các bức tranh’.",
    }.get(word)
    if not explanation:
        return base+f"\n\nChưa có giải thích đã kiểm tra cho từ **{word}** trong câu này."
    return base+f"\n\n**Giải thích thêm:** {explanation}"
