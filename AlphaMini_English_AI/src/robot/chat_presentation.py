"""Robot-only conversational projection of the authoritative Core answer.

Never mutate stored messages, evidence, or the workspace Chat presentation.
No additional retrieval, model calls, or lesson-specific answers.
"""
from __future__ import annotations
import re
import unicodedata

def plain(text):
    return re.sub(r"\*\*([^*\n]+)\*\*",r"\1",str(text or "")).strip()

def folded(text):
    return "".join(c for c in unicodedata.normalize("NFD",str(text).casefold()) if unicodedata.category(c)!="Mn").replace("đ","d")

def detailed(question):
    return bool(re.search(r"\b(?:chi tiet|day du|toan bo|tat ca|liet ke|tu vung|ngu phap|ky nang|mau cau|vi du|phan am|phat am|explain in detail|all vocabulary|grammar|examples|full list)\b",folded(question)))

def asks_location(question):
    return bool(re.search(r"\b(?:trang nao|trang may|o dau trong sach|nguon nao|page number|which page|what page|where in the book|(?:ghi|cho|neu|dan|kem)\s+(?:so\s+)?trang\s+(?:sach|pdf)|(?:cite|include|give)\s+(?:the\s+)?(?:pdf\s+)?page)\b",folded(question)))

def overview(result,question=""):
    """Return the actual Unit identity from a single Core overview heading."""
    if result.get("intent")!="GET_UNIT_INFO" or result.get("error") or not result.get("evidence") or detailed(question) or asks_location(question):
        return None
    answer=str(result.get("answer_text") or "")
    headings=re.findall(r"(?mi)^\s*\*\*Unit\s+(\d+)\s*[–—:-]\s*([^*\n]+)\*\*\s*\(Lớp\s+(\d+)(?:,\s*tập\s+\d+)?\)",answer)
    if len(headings)!=1:return None
    unit,title,grade=headings[0]
    title=title.strip()
    if not title or len(title)>120:return None
    # Recover spacing only from matching words actually shown in the same answer.
    # No dictionary guesses for OCR titles, and no specific Unit/title mapping.
    key=lambda v:re.sub(r"[^a-z0-9]","",folded(v))
    if " " not in title:
        for word in re.findall(r"(?m)^\s*[-•]\s*\*\*([^*\n]+)\*\*",answer):
            if key(word)==key(title) and " " in word:
                title=word.strip();break
    if title.isupper() or title.islower():title=title.title()
    return unit,grade,title

def unit_learning_content(result):
    """Read the Core's actual rendered teaching sections, not its audit fields."""
    words=[];examples=[];grammar=[];section=""
    for raw in str(result.get("answer_text") or "").splitlines():
        heading=re.match(r"^\s*\*\*([^*]+):\*\*(.*)$",raw)
        if heading:
            label=folded(heading[1]);tail=plain(heading[2])
            section=("words" if label.startswith("tu vung") else
                     "examples" if label.startswith("mau cau") else
                     "grammar" if label.startswith("ngu phap") else "")
            if section=="grammar" and tail:grammar.append(tail)
            continue
        if section=="words":
            match=re.match(r"^\s*[-•]\s*\*\*([^*\n]+)\*\*",raw)
            if match:
                word=plain(match[1])
                if word.casefold()=="i":word="I"
                if 0<len(word)<=80 and word not in words:words.append(word)
                continue
        if section in {"examples","grammar"}:
            match=re.match(r"^[-•]\s+(.+)$",raw)
            if match:
                value=plain(match[1])
                if 0<len(value)<=180 and not re.search(r"(?i)\b(?:PDF|OCR|SPARQL|KB/RAG)\b|https?://",value):
                    target=examples if section=="examples" else grammar
                    if value not in target:target.append(value)
                continue
        if raw.strip() and not raw.startswith((" ","\t")):section=""
    return words,grammar,examples

def observed_patterns(examples):
    """Describe only recognizable syntax in the existing lesson sentences.
    These are examples of usage, not a claim about the official syllabus.
    """
    patterns=[]
    for sentence in examples:
        text=sentence.strip()
        pattern=None
        if re.match(r"(?i)^how are you\b",text):
            pattern="How are you ...? (hỏi thăm)"
        elif re.match(r"(?i)^(?:I|you|we|they|he|she|it|[A-Z][a-z]+) can [a-z]+\b",text):
            pattern="Chủ ngữ + can + động từ nguyên mẫu."
        elif re.match(r"(?i)^(?:what|where|when|why|how) did (?:you|he|she|they|we|it) [a-z]+\b",text):
            pattern="Từ để hỏi + did + chủ ngữ + động từ nguyên mẫu?"
        elif re.match(r"(?i)^(?:I|you|we|they|he|she|it|our [a-z]+|my [a-z]+|the [a-z]+) [a-z]+ed\b",text) and re.search(r"(?i)\b(?:last|yesterday|ago)\b",text):
            pattern="Quá khứ đơn: chủ ngữ + động từ có đuôi -ed (trong câu này)."
        if pattern and pattern not in patterns:patterns.append(pattern)
        if len(patterns)==2:break
    return patterns

def display_text(result,question=""):
    answer=str(result.get("answer_text") or "")
    if result.get("intent") == "LEARNER_COMPOSED_QA":
        # The Core keeps each requested Unit, IPA and human-readable PDF reference.
        # Do not flatten this as a vocabulary list or strip per-facet citations.
        return answer.strip() or "Chưa có câu trả lời phù hợp."
    # Lists are presented only from ordered, source-bound Core evidence.
    # The exact same projection is used for live messages and saved history.
    from .vocabulary_presentation import (
        vocabulary_items, format_vocabulary_display, is_scoped_vocabulary_answer, is_global_vocabulary_answer,
    )
    selected=vocabulary_items(result)
    if selected:
        # The same source-proofed projection now renders IPA and Vietnamese
        # glosses for legacy, Unit-scoped and global listings alike. Metadata
        # distinguishes textbook evidence from editorial reference additions.
        return format_vocabulary_display(result, selected)
    if result.get("intent") == "GET_UNIT_INFO":
        # The Core already supplied the entire Unit: goal, wordlist with
        # IPA/glosses, grammar, examples/reading and source references.
        # Never turn a full lesson into a short overview in the chat UI.
        # Speech is projected independently from the SAME unchanged Core answer.
        return answer.strip() or "Chưa có câu trả lời phù hợp."
    topic=overview(result,question)
    if topic:
        unit,grade,title=topic
        words,grammar,examples=unit_learning_content(result)
        parts=[f"Unit {unit} lớp {grade} học về chủ đề {title}."]
        if words:
            selected=words[:20]
            parts.append("Từ vựng ("+("tiêu biểu, "+str(len(selected))+"/"+str(len(words))+" từ" if len(words)>len(selected) else str(len(selected))+" từ")+"): "+", ".join(selected)+".")
        patterns=grammar[:3] or observed_patterns(examples)
        if patterns:
            parts.append("Ngữ pháp qua mẫu câu:\n"+"\n".join("- "+p for p in patterns))
        elif examples:
            parts.append("Ngữ pháp qua mẫu câu: "+examples[0])
        if examples:
            parts.append("Câu mẫu:\n"+"\n".join("- "+x for x in examples[:3]))
        return "\n\n".join(parts)
    lines=[]
    location=asks_location(question)
    intent=result.get("intent")
    # Preserve errors, clarification, requested quantities, examples and uncertainty.
    # Drop only explicit provenance labels, not arbitrary sentences or list items.
    for raw in answer.splitlines():
        line=plain(raw).strip()
        if not line:
            if lines and lines[-1]:lines.append("")
            continue
        if re.match(r"^Phạm vi tra cứu:",line,re.I):continue
        if not location and re.match(r"^\*?(?:Nguồn|Source|Nguồn tham khảo)\s*:",line,re.I):continue
        if not location and re.match(r"^\*?Nguồn và trạng thái KB/RAG/LLM",line,re.I):continue
        if not location:
            # Keep grade/volume distinctions for different senses, remove page citations.
            line=re.sub(r",\s*trang PDF\s+\d+(?:\s*[–-]\s*\d+)?(?=\s*[:;.)]|$)","",line,flags=re.I)
        if intent=="GET_WORD_MEANING" and not detailed(question) and re.match(r"^Phiên âm IPA:",line,re.I):continue
        if intent=="GET_WORD_PRONUNCIATION" and not detailed(question) and re.match(r"^Nghĩa tiếng Việt:",line,re.I):continue
        if intent in {"GET_WORD_MEANING","GET_WORD_PRONUNCIATION","GET_WORD_ENTRY"}:
            line=re.sub(r"^(Từ\s+[“\"].+?[”\"])\s+—\s+nghĩa và cách đọc theo bảng từ vựng.*\.$",r"\1:",line)
        line=re.sub(r"\s*\(đếm từ tiêu đề Unit có nguồn PDF\)","",line)
        line=line.replace("chưa đối chiếu PDF","chưa xác minh")
        # Explicit verification limitations still appear; don't claim OCR is correct.
        if not location and intent=="COUNT" and re.match(r"^Đã đối chiếu \d+ tập PDF với \d+ tiêu đề Unit riêng biệt\.",line):
            continue
        if intent=="GET_VOCAB":
            line=re.sub(r"(\d+ từ) có nguồn$|(?<=từ) có nguồn(?=\s*[:.]?$)",lambda m:m.group(1) or "",line)
        if intent=="GET_ENGLISH_SENTENCES":
            line=re.sub(r" có nguồn Global Success(?=[:.]?$)","",line)
        if line.startswith("*") and line.endswith("*") and not line.startswith("**"):
            line=line[1:-1]
        if line:lines.append(line)
    return "\n".join(lines).strip() or "Chưa có câu trả lời phù hợp."

def history_projection(history):
    """Return shallow copies only; old and new turns use the same renderer."""
    from .education_client import ROBOT_SPEECH_STATUSES

    question=""
    messages=[]
    for item in history.get("messages",[]):
        if not isinstance(item,dict):continue
        m=dict(item)
        if m.get("role")=="user":question=str(m.get("content") or "")
        elif m.get("role")=="assistant":
            meta=m.get("meta") if isinstance(m.get("meta"),dict) else {}
            original={**meta,"answer_text":m.get("content","")}
            m["content"], spoken, _policy = speech_projection(original, question)
            # A visible assistant answer is not necessarily suitable for speech.
            # Expose only this boolean, not raw Core evidence or technical metadata.
            m["speech_available"]=bool(spoken)
            playback=meta.get("audio_playback")
            if isinstance(playback,dict) and playback.get("status")=="ready" and playback.get("action")=="play_audio":
                from src.audio_transcripts.listening_tools import ID_PATTERN
                if re.fullmatch(ID_PATTERN,str(playback.get("track_id",""))):
                    m["audio_playback"]={k:playback.get(k) for k in ("status","action","track_id","label","grade","section_kind","section_number","track")}
            speech_status = meta.get("robot_speech_status")
            if isinstance(speech_status, str) and speech_status in ROBOT_SPEECH_STATUSES:
                m["speech_status"] = speech_status
            # Keep only the vetted action data for this UI; never expose Core traces.
            target = (meta.get("coverage") or {}).get("requested_grade") if meta.get("route") == "learning_grade_conflict" else None
            current = meta.get("grade_scope")
            if type(target) is int and type(current) is int and 1 <= target <= 12 and 1 <= current <= 12 and target != current:
                m["scope_choice"] = {"current_grade": current, "requested_grade": target, "unit": meta.get("unit_scope")}
            # Robot UI never needs the technical metadata. Core history retains it.
            m.pop("meta",None)
        messages.append(m)
    return {**history,"messages":messages}


def speech_projection(result: dict, question: str = "") -> tuple[str, str, dict]:
    """One source-bound speech contract shared by live QA, previews and SDK.

    Never run another QA/LLM query to prepare or replay speech. The Core
    answer and its evidence metadata are the only allowed input.
    """
    from .vietnamese_reply import generate_vietnamese
    from .study_policy_v1 import learner_text, NO_ANSWER
    if result.get("intent")=="GET_LISTENING_PLAYBACK" and result.get("route")=="listening_mcp_playback" and not result.get("error"):
        from hashlib import sha256
        from src.audio_transcripts.listening_tools import ID_PATTERN
        desc=result.get("audio_playback")
        if isinstance(desc,dict) and desc.get("status")=="ready" and desc.get("action")=="play_audio" and re.fullmatch(ID_PATTERN,str(desc.get("track_id",""))):
            displayed=learner_text(result.get("answer_text"),fallback=NO_ANSWER)
            return displayed,"",{"method":"verified_audio_playback_only","speech_policy":"verified_audio_playback","speech_available":False,"spoken_sha256":sha256(b"").hexdigest()}
    if (result.get("intent") == "GET_AUDIO_TRANSCRIPT"
            and not result.get("error") and result.get("evidence")):
        from hashlib import sha256
        from src.audio_transcripts.library import source_from_evidence, COMMIT
        transcript = source_from_evidence(result["evidence"])
        if transcript is not None:
            # Text remains the exact committed TXT. Do not read the PDF/LLM
            # warning, infer missing text, or require a source audio binary.
            displayed = str(result.get("answer_text") or "").strip()
            spoken = " ".join(transcript.split())
            safe_display=learner_text(displayed,fallback=NO_ANSWER)
            if spoken and displayed and learner_text(spoken)==spoken:
                displayed=safe_display
                digest = lambda value: sha256(str(value).encode("utf8")).hexdigest()
                return displayed, spoken, {
                    "method": "source_verified_audio_transcript",
                    "speech_policy": "verified_audio_transcript_only",
                    "speech_contract_version": 2,
                    "language": "en",
                    "source": "git_commit_txt_not_pdf_verified",
                    "source_commit": COMMIT,
                    "core_answer_sha256": digest(result.get("answer_text")),
                    "display_sha256": digest(displayed),
                    "spoken_sha256": digest(spoken),
                    "transcript_sha256": digest(spoken),
                    "speech_available": True,
                }
    displayed = learner_text(display_text(result, question),fallback=NO_ANSWER)
    spoken, telemetry = generate_vietnamese(result, displayed)
    if spoken and learner_text(spoken)!=" ".join(spoken.split()):
        # Never rewrite a signed quote; non-learner content stays silent.
        spoken, telemetry=generate_vietnamese({**result,"error":"invalid_speech_projection"},displayed)
    spoken = " ".join(spoken.split())  # Canonical text, also used for SDK chunks.
    # All projections use the same signed Vietnamese rendering function.
    return displayed, spoken, telemetry
