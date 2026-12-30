"""Source-bound question/translation and explicitly learner-authored examples.

Original example text is never used as a textbook source. Follow-ups can
only refer to data explicitly saved by a previous scoped assistant answer.
"""
from __future__ import annotations

import json
import re
from typing import Iterator
from dataclasses import dataclass

from .entity_linker import link_entities
from .source_sentence_quality_v3 import is_complete_english_sentence


@dataclass(frozen=True)
class SourceQuestion:
    grade: int
    volume: int | None
    unit: int
    translation: bool = True
    grammar: bool = False
    pages: tuple[int, ...] = ()


_GRAMMAR_REQUEST = re.compile(r"\b(?:ngữ pháp|cấu trúc (?:của câu|câu)|chỉ ra (?:thì|trợ động từ))\b",re.I)
_NO_TRANSLATION = re.compile(r"\b(?:đừng|không(?: cần| được| yêu cầu)?)\s+(?:dịch|kèm bản dịch)\b",re.I)
_NO_GRAMMAR = re.compile(r"\b(?:đừng|không cần|không được|không yêu cầu)\s+(?:giải thích|phân tích|nêu)\s+(?:phần\s+)?ngữ pháp\b",re.I)


def requested_question_facets(q):
    return (bool(re.search(r"\b(?:dịch|bản dịch)\b",q,re.I) and not _NO_TRANSLATION.search(q)),
            bool(_GRAMMAR_REQUEST.search(q) and not _NO_GRAMMAR.search(q)))


def parse_source_question(question, grade=None, unit=None):
    """Handle explicit standalone requests for one complete interrogative and translation."""
    q=question.casefold()
    if (not re.search(r"\b(?:trích|lấy|cho|tìm)\b.{0,45}\bcâu hỏi\s+tiếng anh\b",q)
            or re.search(r"\b(?:tên\s+(?:là\s+)?gì|tên\s+unit|nêu\s+tên)\b",q)):
        return None
    e=link_entities(question)
    if len(e.grades)>1 or len(e.volumes)>1 or len(e.units)>1 or e.lessons:
        return None
    translation,grammar=requested_question_facets(q)
    if (re.search(r"\b(?:tự đặt|tự viết|soạn|sáng tác)\b",q)
            or re.search(r"\b(?:[2-9]|[1-9]\d|hai|ba|bốn|năm|các|danh sách)\s+câu hỏi\b",q)
            or (not (translation or grammar or e.pages)
                and not re.search(r"\b(?:trích|trích nguyên văn|từ unit|trong sách|trang pdf|ghi nguồn)\b",q))):
        return None
    wanted_grade=e.grades[0] if e.grades else grade
    wanted_unit=e.units[0] if e.units else unit
    if (not wanted_grade or not wanted_unit
            or (grade and wanted_grade!=grade) or (unit and wanted_unit!=unit)):
        return None
    return SourceQuestion(wanted_grade,e.volumes[0] if e.volumes else None,wanted_unit,translation,grammar,tuple(e.pages))


# Conservative rule primitives. The quote selector is independent of
# translation: unsupported grammar or vocabulary never erases the quote.
_OBJECTS={
    "picture":"bức tranh","pictures":"các bức tranh",
    "photo":"bức ảnh","photos":"các bức ảnh","classroom":"lớp học","room":"căn phòng",
}
_ACTIONS={
    "doing":"làm","reading":"đọc","writing":"viết","drawing":"vẽ",
    "watching":"xem","playing":"chơi","eating":"ăn","drinking":"uống",
}
_SUBJECTS={"they":"Họ","you":"Bạn","we":"Chúng ta","he":"Anh ấy","she":"Cô ấy","it":"Nó"}
_VERBS={
    "stay":"ở","live":"sống","work":"làm việc","study":"học","go":"đi",
    "come":"đến","start":"bắt đầu","finish":"kết thúc","leave":"rời đi",
    "meet":"gặp","do":"làm","read":"đọc","watch":"xem","eat":"ăn",
}
_ADJECTIVES={"friendly":"thân thiện","happy":"vui","busy":"bận","late":"muộn","ready":"sẵn sàng","tired":"mệt"}
_WH={"what":"gì","who":"ai","where":"ở đâu","when":"khi nào","why":"tại sao","how":"thế nào"}
_AUX=r"do|does|did|am|is|are|was|were|can|could|should|will|would|may|might|must|have|has|had"
_QUESTION_START=re.compile(rf"^(?:{'|'.join(_WH)}|which|whose|{_AUX})\b",re.I)
_NUM_PREFIX=re.compile(r"^\s*\d{1,2}[.)]\s*")
_SPEAKER=re.compile(r"^(?:[A-Z]|[A-Z][a-z]{1,14}):\s*")


def _legacy_translation(line):
    """Prefer the previously validated translations when a Unit supplies one."""
    visibility=re.fullmatch(r"(Who|What) can you see in the ([a-z]+)\?",line,re.I)
    if visibility and (location:=_OBJECTS.get(visibility[2].lower())):
        return f"Bạn có thể nhìn thấy {_WH[visibility[1].lower()]} trong {location}?"
    doing=re.fullmatch(r"What (?:are|is) (they|you|we|he|she) ([a-z]+)\?",line,re.I)
    if doing and (verb:=_ACTIONS.get(doing[2].lower())):
        return f"{_SUBJECTS[doing[1].lower()]} đang {verb} gì?"
    return None


def translate_source_question(line):
    text=line.strip()
    if previous:=_legacy_translation(text):
        return previous
    simple=re.fullmatch(r"(Where|When|Why) (do|does|did|will) (you|they|we|he|she) ([a-z]+)\?",text,re.I)
    if simple:
        wh,aux,subject,base=(s.lower() for s in simple.groups())
        if (verb:=_VERBS.get(base)) and not (wh=="where" and base in {"leave","finish","start"}):
            marker={"did":" đã","will":" sẽ"}.get(aux,"")
            if wh=="why":
                return f"Tại sao {_SUBJECTS[subject].casefold()}{marker} {verb}?"
            location="đâu" if wh=="where" and base in {"go","come","stay"} else _WH[wh]
            return f"{_SUBJECTS[subject]}{marker} {verb} {location}?"
    adjective=re.fullmatch(r"(is|are|was|were) (they|you|we|he|she|it) ([a-z]+)\?",text,re.I)
    if adjective and (value:=_ADJECTIVES.get(adjective[3].lower())):
        subject=_SUBJECTS[adjective[2].lower()]
        if adjective[1].lower() in {"was","were"}:
            return f"Lúc đó {subject.casefold()} có {value} không?"
        return f"{subject} có {value} không?"
    doing_there=re.fullmatch(r"What (do|does|did|will) (they|you|we|he|she) do there\?",text,re.I)
    if doing_there:
        marker={"did":" đã","will":" sẽ"}.get(doing_there[1].lower(),"")
        return f"{_SUBJECTS[doing_there[2].lower()]}{marker} làm gì ở đó?"
    return None


def explain_question_grammar(line):
    m=re.match(rf"^(?:(?P<wh>what time|what day|what subject[s]?|how many|how much|who|what|where|when|why|how|which|whose)\s+)?"
               rf"(?P<aux>{_AUX})\s+(?P<subject>you|they|we|he|she|it|I)\b(?P<rest>[^?]*)\?$",
               line.strip(),re.I)
    if not m:
        return None
    wh,aux,subject,rest=(m["wh"],m["aux"].lower(),m["subject"],m["rest"].strip())
    if not rest and aux not in {"am","is","are","was","were"}:
        return None
    prefix=f"**{wh}** là từ để hỏi. " if wh else ""
    if aux in {"am","is","are","was","were"}:
        predicate="Chủ ngữ đứng sau động từ **to be**."
        if re.match(r"[a-z]+ing\b",rest,re.I): predicate+=" Động từ đuôi **-ing** diễn tả hành động đang diễn ra."
    elif aux in {"do","does","did"}:
        tense={"do":"hiện tại đơn","does":"hiện tại đơn","did":"quá khứ đơn"}[aux]
        predicate=f"**{aux}** là trợ động từ ở {tense}, đứng trước chủ ngữ **{subject}**. Động từ chính sau chủ ngữ ở dạng nguyên mẫu."
    elif aux in {"have","has","had"}:
        predicate=f"Câu hỏi đảo **{aux}** lên trước chủ ngữ **{subject}**."
    else:
        predicate=(f"**{aux}** là động từ khuyết thiếu, đứng trước chủ ngữ **{subject}** "
                   "và đi với động từ nguyên mẫu.")
        if aux=="can" and wh and re.match(r"(?:see|hear)\b",rest,re.I):
            predicate+=" Trong câu này, **can** hỏi về khả năng."
    return prefix+predicate


def _physical_questions(value) -> Iterator[str]:
    """Yield intact source substrings; remove only OCR numbering/speaker prefixes."""
    normalized=str(value or "").strip().replace("\r","")
    for part in re.split(r"(?<=[.!?])\s+|\n+",normalized):
        text=_SPEAKER.sub("",_NUM_PREFIX.sub("",part.strip()))
        if (text.endswith("?") and _QUESTION_START.match(text)
                and (is_complete_english_sentence(text) or explain_question_grammar(text))):
            yield text


def _source_answer(line, vi, page, grammar=None, *, translation=True, analysis=False):
    lines=[f"**Câu hỏi trong sách (trang PDF {page}):** {line}"]
    if translation:
        lines.append(f"**Bản dịch tiếng Việt (diễn giải):** {vi or 'Chưa có bản dịch đã kiểm tra cho câu này.'}")
    if analysis:
        lines.append(f"**Giải thích ngữ pháp:** {grammar or 'Chưa xác minh được cấu trúc ngữ pháp trọn vẹn của câu này.'}")
    return "\n".join(lines)


def pick_source_question(req,reader,src,gph,start,end):
    fallback=None
    general=None
    for page in reader._dataset(src).get("pages",[]):
        number=int(page["page_number"])
        if not start<=number<end or (req.pages and number not in req.pages):
            continue
        for block in page.get("blocks",[]):
            if not block.get("block_id"):
                continue
            for text in _physical_questions(block.get("normalized_text")):
                vi=translate_source_question(text) if req.translation else None
                grammar=explain_question_grammar(text) if req.grammar else None
                full=(not req.translation or vi) and (not req.grammar or grammar)
                row=dict(graph=gph,grade=str(req.grade),volume=str(src.volume),
                         unit_number=str(req.unit),page=str(number),
                         block=block["block_id"],kind="source_question",label=text)
                item=(text,number,vi,grammar,row)
                if full:
                    if not req.translation or _legacy_translation(text):
                        return item
                    if general is None: general=item
                if fallback is None or (bool(vi)+bool(grammar) > bool(fallback[2])+bool(fallback[3])):
                    fallback=item
    return general or fallback


def render_source_question(req,item):
    if item is None:
        return "Chưa tìm được câu hỏi tiếng Anh hoàn chỉnh trong phạm vi đã chọn.",[],"question_quote_unverified",None
    line,page,vi,grammar,row=item
    missing=(req.translation and not vi) or (req.grammar and not grammar)
    answer=_source_answer(line,vi,page,grammar,translation=req.translation,analysis=req.grammar)
    memory=dict(kind="source_question",english=line,vietnamese=vi,page=page,translation=req.translation)
    return answer,[row],"question_facets_partial" if missing else None,memory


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
    return render_source_question(req,pick_source_question(req,reader,src,gph,start,end))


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
    if not re.search(r"\b(?:ví dụ tự đặt|tự đặt (?:một|1|hai|2)?\s*(?:câu|ví dụ)|tự viết (?:câu|ví dụ)|(?:hai|two|2) (?:ví dụ anh[–-]việt|bilingual examples))\b",q):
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
    if not (isinstance(line,str) and (vi is None or isinstance(vi,str)) and isinstance(page,int)):
        return None
    base=_source_answer(line,vi,page,translation=memory.get("translation",True))
    word=term[1].lower() if term else None
    if not word and _GRAMMAR_REQUEST.search(q):
        explanation=explain_question_grammar(line)
        if explanation:
            return base+f"\n\n**Giải thích ngữ pháp:** {explanation}"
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
