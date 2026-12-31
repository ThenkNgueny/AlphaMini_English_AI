"""Vietnamese speech projection of the Core's source-grounded answer.

The original Core answer, evidence and teacher warnings stay on screen.
Speech must be shorter, accurate and free of citation/diagnostic boilerplate.
No web access, independent translation, LLM or additional retrieval.
"""
from __future__ import annotations

import re
import unicodedata
import hashlib
import json
from .source_speech_v1 import MAX_SOURCE_SPOKEN_CHARS, latin_only

MAX_SPOKEN_CHARS = 235
MAX_TUTOR_SPOKEN_CHARS = 320
TUTOR_SPEECH_MODES = frozenset({"social", "practice", "coach", "close"})
NO_ANSWER = "Mình chưa tìm được câu trả lời đáng tin cậy trong tài liệu đang chọn. Bạn hỏi rõ hơn nhé."
ON_SCREEN = "Mình đã tìm được nội dung liên quan. Bạn xem lời giải thích trong khung trò chuyện nhé."

_UNSAFE = re.compile(
    r"(?i)(?:\bsource\s*block\b|\bsourceblock\b|\bSPARQL\b|"
    r"\bOCR\b|\bRAG\b|\bLLM\b|\bFuseki\b|https?://|"
    r"chưa xác minh|chưa kiểm định|chưa kiểm chứng|chưa qua giáo viên|"
    r"chưa có nguồn đối chiếu|chưa có dữ liệu|chưa tìm được|"
    r"trang PDF|đối chiếu bằng ảnh|đối chiếu ảnh|"
    r"nghĩa gợi ý AI|nghĩa đối chiếu ảnh|"
    r"phiên âm tham khảo|không phải phiên âm Gold|"
    r"\bGold\b|trạng thái KB|nguồn sách|trích đoạn)"
)
_SOURCE_LINE = re.compile(
    r"(?i)^\s*(?:(?:nguồn|source|nguồn tham khảo)\s*:|"
    r"(?:[-•]|\d+[.)])\s*(?:global success|lớp\s+\d+\s*[,·])|"
    r"global success\s*[—–:-]|"
    r"phạm vi tra cứu\b|"
    r"trường hợp\s+\d+\s*:)"
)
_HEADWORD = re.compile(
    r"""(?mi)^\s*(?:Từ|Cụm từ)\s+[“"']([A-Za-z][A-Za-z '\-]{0,80})[”"']\s*:?\s*$"""
)
_VERIFIED_GLOSS = re.compile(
    r"(?mi)^\s*Nghĩa tiếng Việt\s*:\s*([^\r\n]+)"
)
_PRONUNCIATION = re.compile(
    r"(?mi)^\s*Phiên âm IPA\s*:\s*(/[^\n/]{1,90}/)"
)


def _has_vietnamese_explanation(text: str) -> bool:
    letters = "".join(ch for ch in text if ch.isalpha())
    if not letters:
        return False
    if any(unicodedata.normalize("NFD", ch) != ch or ch in "đĐ" for ch in letters):
        return True
    folded = " ".join(re.findall(r"[a-z]+", text.casefold()))
    return bool(re.search(
        r"\b(?:tieng viet|tu vung|ngu phap|theo tai lieu|bai hoc|"
        r"ban co the|nghia la|tim thay|hoc ve|co nghia)\b", folded
    ))


def _shorten_complete_words(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value.strip()
    part = value[:limit]
    last_stop = max(part.rfind(". "), part.rfind("! "), part.rfind("? "))
    if last_stop >= 45:
        part = part[:last_stop + 1]
    else:
        part = part.rsplit(" ", 1)[0] if " " in part else ""
    return part.rstrip(" ,;:-")


def _headword(display: str) -> str:
    match = _HEADWORD.search(display)
    return match.group(1).strip() if match else ""


def _verified_vietnamese_meaning(display: str) -> str:
    """Read ONLY the already-displayed, source-backed Vietnamese glosses.

    Both old "Từ 'book':" and current "Từ 'employ'" headings are supported.
    Source lines, OCR drafts, external suggestions and missing values are excluded.
    """
    word = _headword(display)
    if not word:
        return ""
    meanings = []
    for match in _VERIFIED_GLOSS.finditer(display):
        value = match.group(1).strip(" \t.;")
        if not value or _UNSAFE.search(value) or value in meanings:
            continue
        meanings.append(value)
    if not meanings:
        return ""
    if len(meanings) == 1:
        return f"Từ {word} có nghĩa là {meanings[0]}."
    return f"Trong tài liệu, từ {word} có các nghĩa: {'; '.join(meanings[:3])}."


_SIMPLE_GLOSS_LINE = re.compile(
    r"(?mi)^\s*(?:Từ\s+)?([A-Za-z][A-Za-z '\-]{0,80})\s+"
    r"(?:có nghĩa là|là)\s+([^\r\n.]{2,180})\.\s*$"
)


def _verified_evidence_gloss(display: str, evidence: list[dict]) -> str:
    """Legacy single-line glossary forms must agree with the Core predicate."""
    match = _SIMPLE_GLOSS_LINE.search(display)
    if not match:
        return ""
    word, meaning = match.group(1).strip(), match.group(2).strip()
    if not meaning or _UNSAFE.search(meaning):
        return ""
    for fact in evidence:
        if (isinstance(fact, dict)
            and str(fact.get("predicate") or "") in {"meaning_vi", "meaning", ""}
            and str(fact.get("subject") or "").rstrip("/").rsplit("/",1)[-1].casefold() == word.casefold()
            and str(fact.get("object") or "").strip(" .;") == meaning):
            return f"Từ {word} có nghĩa là {meaning}."
    return ""


def _pronunciation_message(display: str) -> str:
    word = _headword(display)
    if not word or not _PRONUNCIATION.search(display):
        return ""
    # Vietnamese firmware does not have a verified IPA phoneme reader.
    # Never vocalize IPA symbols as a guessed pronunciation.
    return f"Phiên âm của từ {word} đã có trong câu trả lời. Bạn xem ký hiệu IPA trên màn hình nhé."


def _plain_line(raw: str) -> str:
    return re.sub(r"\s+", " ", raw.strip(" \t*-•")).strip()


def _is_spoken_content(raw: str) -> bool:
    line = _plain_line(raw)
    if not line or _UNSAFE.search(line) or _SOURCE_LINE.match(line) or _HEADWORD.fullmatch(line):
        return False
    # Bibliography and verification warnings never become spoken facts,
    # even if the source label is a separate line from its citation entry.
    if line.startswith(("Một số giá trị", "Các giá trị", "Đã đối chiếu", "Lưu ý nguồn")):
        return False
    return _has_vietnamese_explanation(line)


def _display_body(display: str) -> str:
    """Remove bibliography at its first heading; original UI text is untouched."""
    lines = []
    for raw in display.splitlines():
        if re.match(r"(?i)^\s*(?:Nguồn|Source|Nguồn tham khảo)\s*:", raw):
            break
        lines.append(raw)
    return "\n".join(lines)


def _signed(
    result: dict, display: str, spoken: str, telemetry: dict, *,
    speech_policy: str = "vocabulary_only",
) -> tuple[str, dict]:
    """Deterministic SHA-256 content contract across Chat, preview and SDK."""
    spoken = " ".join(str(spoken or "").split())
    digest = lambda value: hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()
    return spoken, {
        **telemetry,
        "speech_contract_version": 2,
        "core_answer_sha256": digest(result.get("answer_text")),
        "display_sha256": digest(display),
        "spoken_sha256": digest(spoken),
        "speech_available": bool(spoken),
        "speech_policy": speech_policy,
    }


def _signed_parts(result, display, parts, *, method, source, policy, source_count=0):
    """Sign the exact ordered bilingual segments as well as their joined text."""
    locales = {x["language"] for x in parts}
    locale = next(iter(locales)) if len(locales)==1 else "mixed"
    payload = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",",":"))
    return _signed(result, display, " ".join(x["text"] for x in parts), {
        "method": method, "source": source, "language": locale,
        "speech_segments": parts, "source_count": source_count,
        "speech_segments_sha256": hashlib.sha256(payload.encode("utf8")).hexdigest(),
    }, speech_policy=policy)


def _tutor_speech(result: dict, display: str) -> tuple[str, dict] | None:
    coverage = result.get("coverage") or {}
    mode = coverage.get("tutor_mode")
    if (result.get("intent") != "TUTOR_CONVERSATION"
            or result.get("route") != "local_tutor_conversation"
            or result.get("error") or result.get("evidence")
            or coverage.get("textbook_evidence") is not False
            or mode not in TUTOR_SPEECH_MODES):
        return None
    # In an English drill, speak the English question and show the translation.
    # A single voice then reads one language per turn.
    if mode == "practice":
        answer = str(result.get("answer_text") or "")
        question = re.search(r"(?m)^\*\*([A-Za-z][^*\r\n]*\?)\*\*$", answer)
        if question is None or question[1] not in display.splitlines():
            return None
        spoken, language = " ".join(question[1].split()), "en"
    else:
        spoken = " ".join(display.split())
        language = "en" if coverage.get("tutor_language") == "en" else "vi"
    # A cloze's blank is a learning instruction, not literal underscores to
    # pronounce. Preserve the displayed exercise and never fill the blank.
    activity = result.get("ollama_telemetry") or {}
    structured_quiz = (activity.get("activity") == "quiz" and activity.get("status") == "practice_question")
    if mode in {"practice", "coach"} or structured_quiz:
        spoken = re.sub(r"_{2,}", "blank" if language == "en" else "chỗ trống", spoken)
    if (not spoken or len(spoken) > MAX_TUTOR_SPOKEN_CHARS
            or not latin_only(spoken) or _UNSAFE.search(spoken) or re.search(r"[*`<>\[\]]", spoken)):
        return None
    return _signed(result, display, spoken, {
        "method": "vi_tutor_conversation",
        "source": "local_tutor_reply",
        "language": language,
        "tutor_mode": mode,
    }, speech_policy="tutor_conversation")


MAX_COMPARISON_SPOKEN_CHARS=900
MAX_COMPARISON_SEGMENTS=24

def verified_unit_comparison_speech(result: dict, display: str) -> tuple[str, dict] | None:
    """Use the Core's verified, visible comparison details; never invent a fact."""
    from .source_speech_v1 import clean, part
    if not isinstance(result,dict) or result.get("intent")!="COMPARE_UNITS" or result.get("error"):
        return None
    entries=[]; seen=set(); shown=clean(display)
    for proof in result.get("evidence") or []:
        row=proof.get("raw") if isinstance(proof,dict) else None
        if not isinstance(row,dict) or row.get("kind")!="source_unit_catalogue":return None
        try:
            grade,volume,unit,page=(int(row[k]) for k in ("grade","volume","unit_number","page"))
        except (ValueError,KeyError,TypeError):return None
        title=str(row.get("unit_title") or "").strip();graph=str(row.get("graph") or "")
        if (not 1<=grade<=12 or not 1<=volume<=2 or not 1<=unit<=30 or page<1
            or not re.fullmatch(r"[A-Za-z][A-Za-z0-9 '&!?,.\-]{1,90}",title)
            or not re.fullmatch(r"urn:alphamini:kb-v3:source:[a-f0-9]{64}",graph)
            or unit in seen or f"Unit {unit}" not in shown or title not in shown):return None
        if result.get("grade_scope") and int(result["grade_scope"])!=grade:return None
        seen.add(unit)
        oral=row.get("comparison_readout")
        if not isinstance(oral,dict) or oral.get("schema")!="unit-comparison-readout-v1":oral={}
        entries.append((grade,volume,unit,title,graph,oral))
    if not 2<=len(entries)<=3 or len({(g,v,graph) for g,v,_,_,graph,_ in entries})!=1:return None
    parts=[]; topics=[]; words=None; phonics=[]
    def add(text,lang):
        item=part(text,lang)
        if not item:return False
        if len(parts)>=MAX_COMPARISON_SEGMENTS or len(" ".join([*(p["text"] for p in parts),item["text"]]))>MAX_COMPARISON_SPOKEN_CHARS:return False
        parts.append(item);return True
    for _,_,unit,title,graph,oral in entries:
        add(f"Unit {unit}, "+title.rstrip(".")+".","en")
        topic=clean(oral.get("topic")).rstrip(".")
        if topic and topic in shown and part(topic,"vi"):
            topics.append((unit,topic))
            add("Chủ đề là "+topic[0].lower()+topic[1:]+".","vi")
        summary=clean(oral.get("summary"))
        if summary and summary in shown:
            # Remove only the standard derived-summary introduction, not
            # source learning goals.
            value=re.sub(r"^Qua các mẫu câu có nguồn trong bài, học sinh luyện ","Em luyện ",summary)
            add(value,"vi")
        pattern=oral.get("pattern")
        if isinstance(pattern,dict):
            value=clean(pattern.get("text"));proofs=pattern.get("evidence") or []
            def valid(p):
                if not isinstance(p,dict) or p.get("graph")!=graph:return False
                match=re.fullmatch(r"d([a-f0-9]{16,64})-p(\d+)-b\d+",str(p.get("block") or ""))
                try:return bool(match and graph.rsplit(":",1)[-1].startswith(match[1]) and int(match[2])==int(p["page"]))
                except (ValueError,TypeError,KeyError):return False
            if (value in shown and value.endswith((".","?","!")) and proofs and all(valid(p) for p in proofs)
                    and part(value,"en")):
                add("Một câu giao tiếp tiêu biểu là:","vi")
                add(value,"en")
        current={str(w) for w in oral.get("common_words",[]) if isinstance(w,str) and re.fullmatch(r"[A-Za-z][A-Za-z '\-]{0,45}",w) and w in shown}
        words=current if words is None else words&current
        ph=[str(w) for w in oral.get("phonics_words",[]) if isinstance(w,str) and re.fullmatch(r"[A-Za-z][A-Za-z '-]{0,40}",w) and w in shown]
        if ph:phonics.append((unit,ph[:2]))
    if len(topics)==len(entries):
        add("Điểm giống nhau là các bài đều luyện giao tiếp tiếng Anh.","vi")
        if words:
            add("Một số từ chung là:","vi");add(", ".join(sorted(words))+".","en")
        if len(topics)==2:
            (a,x),(b,y)=topics
            add(f"Điểm khác nhau là bài {a} tập trung vào {x.lower()}, còn bài {b} tập trung vào {y.lower()}.","vi")
        else:
            add("Mỗi bài có một chủ đề và mục tiêu giao tiếp riêng.","vi")
    for unit,ph in phonics:
        if len(parts)+2>=MAX_COMPARISON_SEGMENTS:break
        add(f"Từ luyện phát âm ở bài {unit}:","vi");add(", ".join(ph)+".","en")
    add("Em xem thêm từ vựng và ví dụ trên màn hình nhé.","vi")
    if not parts:return None
    spoken,telemetry=_signed_parts(result,display,parts,method="vi_source_unit_comparison_conversation",
        source="verified_core_unit_comparison_readout",policy="source_bound_conversation",source_count=len(entries))
    telemetry["source_unit_count"]=len(entries)
    return spoken,telemetry


def generate_vietnamese(result: dict, display: str) -> tuple[str, dict]:
    """Project permitted vocabulary, source summaries and tutor dialogue.

    This is the single policy shared by live QA, Web simulation and replay.
    No translation, IPA decoding, textbook inference or independent retrieval.
    """
    display = str(display or "")

    def silent(reason: str) -> tuple[str, dict]:
        return _signed(result if isinstance(result, dict) else {}, display, "", {
            "method": "vi_vocabulary_only_display",
            "language": "vi",
            "speech_policy": "vocabulary_only",
            "screen_only_reason": reason,
        })

    if not isinstance(result, dict):
        return silent("invalid_core_answer")
    if result.get("intent") == "TUTOR_CONVERSATION":
        return _tutor_speech(result, display) or silent("tutor_reply_not_playable")
    from .source_speech_v1 import grounded_parts, scope_parts, guarded_notice_parts
    scope=scope_parts(result,display)
    if scope:
        return _signed_parts(result,display,scope,method="vi_learning_scope_conversation",
                             source="core_scope_prompt",policy="learner_notice")
    notice=guarded_notice_parts(result)
    if notice:
        return _signed_parts(result,display,notice,method="vi_learning_scope_conversation",
                             source="core_guard_notice",policy="learner_notice")
    partial = (result.get("intent")=="LEARNER_COMPOSED_QA"
               and result.get("error") in {"partial_generated_examples","partial_lexical_evidence"})
    if (result.get("error") and not partial) or not result.get("evidence"):
        return silent("unverified_or_error")
    from .source_speech_v1 import coursework_notice_parts
    coursework=coursework_notice_parts(result,display)
    if coursework:
        return _signed_parts(result,display,coursework,method="vi_source_grounded_conversation",source="verified_core_learning_answer",policy="source_bound_conversation",source_count=len(result["evidence"]))
    parts=grounded_parts(result,display)
    if parts and partial:
        from .source_speech_v1 import part, bounded
        parts=bounded([part("Mình chỉ đọc những mục đã có căn cứ nhé.","vi"),*parts])
    if parts:
        return _signed_parts(result,display,parts,method="vi_source_grounded_conversation",
                             source="verified_core_learning_answer",policy="source_bound_conversation",
                             source_count=len(result["evidence"]))
    # A verified Unit comparison may now offer a concise conversational
    # response; missing or cross-book proof still falls back to screen-only.
    if result.get("intent") == "COMPARE_UNITS":
        conversational = verified_unit_comparison_speech(result, display)
        if conversational is not None:
            return conversational

    intent = str(result.get("intent") or "")
    body = _display_body(display)
    from .vocabulary_presentation import vocabulary_items, spoken_vocabulary

    if intent in {"GET_VOCAB", "GET_VOCAB_MEANING", "GET_VOCAB_PRONUNCIATION"}:
        # Exact, same-position source blocks are required for every list item.
        items = vocabulary_items(result)
        if not items:
            return silent("unverified_vocabulary_rows")
        spoken = spoken_vocabulary(result, items)
        if not spoken:
            return silent("empty_vocabulary_rows")
        return _signed(result, display, spoken, {
            "method": "vi_grounded_vocabulary_list",
            "language": "en", "speech_policy": "vocabulary_only",
            "source": "core_evidence", "entries": len(items),
        })

    if intent == "GET_UNIT_INFO":
        # Grammar, sample sentences, lyrics and exercises remain on screen.
        from .lesson_speech import select_unit_speech, MAX_UNIT_SPEECH_CHARS
        plan = select_unit_speech(result)
        if plan is None or not plan.selected_words:
            return silent("unit_has_no_verified_vocabulary")
        unit_words = ". ".join(plan.selected_words) + "."
        return _signed(result, display, unit_words, {
            "method": "vi_source_unit_vocabulary_only",
            "language": "en", "speech_policy": "vocabulary_only",
            "source": "core_unit_answer",
            "vocabulary_spoken_count": len(plan.selected_words),
            "example_spoken_count": 0,
            "screen_keeps_full_answer": True,
            "speech_budget_chars": MAX_UNIT_SPEECH_CHARS,
        })

    if intent in {"GET_WORD_MEANING", "GET_WORD_ENTRY"}:
        word = _headword(body)
        if not word and _verified_evidence_gloss(body, result["evidence"]):
            # Some legacy Core answers print "Từ book có nghĩa là ..."
            # without a separate headword heading; accept only if the exact
            # headword/meaning pair is corroborated by the Core evidence.
            match = _SIMPLE_GLOSS_LINE.search(body)
            word = match.group(1).strip() if match else ""
        if not word:
            return silent("missing_verified_word")
        # The meaning stays visible; the robot reads only the English headword.
        spoken = ("I" if word.casefold() == "i" else word) + "."
        return _signed(result, display, spoken, {
            "method": "vi_grounded_glossary_meaning",
            "language": "en", "speech_policy": "vocabulary_only",
            "source": "core_display",
        })

    if intent == "GET_WORD_PRONUNCIATION":
        # Do not attempt to pronounce IPA notation with unverified firmware.
        word = _headword(body)
        if not word:
            return silent("missing_verified_word")
        return _signed(result, display, ("I" if word.casefold() == "i" else word) + ".", {
            "method": "vi_grounded_headword_only",
            "language": "en", "speech_policy": "vocabulary_only",
            "source": "core_display",
        })

    # Unverified grammar rules, lyrics and unanchored answers remain screen-only.
    # Never narrate an OCR fragment as an established teaching rule.
    return silent("non_vocabulary_intent")
