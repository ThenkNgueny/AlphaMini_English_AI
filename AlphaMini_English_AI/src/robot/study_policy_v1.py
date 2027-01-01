"""Learner-only robot capability and presentation; not an administrator token."""
import re
import unicodedata

# Text safety helpers for learner-facing robot answers.
# The old time-limited study cookie, login and API capability list were
# removed; this module no longer handles authentication or permissions.
NOTICE="Yêu cầu này chỉ phù hợp với chức năng quản trị Robot, không phải câu hỏi bài học."
TRY_AGAIN="Chưa hoàn thành thao tác. Bạn thử lại nhé."
NO_ANSWER="Chưa tìm được câu trả lời phù hợp trong bài. Bạn thử hỏi lại nhé."
TECH_SCOPE={"kb_enabled","rag_enabled","ollama_enabled","tutor_chat_enabled"}


def _fold(text):
    return "".join(c for c in unicodedata.normalize("NFKD",text.casefold().replace("đ","d"))
                   if not unicodedata.combining(c))


_INTERNAL=re.compile(
    r"\b(?:sparql|source\s*blocks?|graph\s+(?:iri|uri|id)|named\s+graph|system\s+prompt|"
    r"developer\s+message|api[\s_-]*key|root\s+password|debug(?:ging)?|traceback|stack\s*trace|endpoint|"
    r"fuseki|ollama|dataset\s+id|worker\s+port|access\s+token|sdk|llm|kb/rag|"
    r"whisper(?:[\s-]+small)?|dpapi|powershell|cmd\.exe)\b",re.I
)
_ID=re.compile(
    r"\burn:[A-Za-z0-9:_./-]+|\bd[0-9a-f]{16,64}-p\d{1,5}-b\d{1,6}\b|"
    r"\b[a-f0-9]{24,64}\b|\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?\b|"
    r"https?://[^\s>]+|\b[A-Za-z]:\\[^\r\n<>]+|"
    r"(?<!\w)/(?:api|etc|mnt|var|tmp|home|Users|static)/[^\s<>]+|"
    r"\bsk-(?:proj-)?[A-Za-z0-9_-]{8,}|"
    r"\b(?:bearer|password|api[_ -]?key|token)\s*[:=]\s*[\w./+-]{4,}",re.I
)
_DETAILS=re.compile(r"\b(?:ma khoi nguon|id khoi nguon|cau hinh|ma truy cap|ma pin|mat khau|nhat ky he thong|"
                    r"quyen quan tri|dia chi ip|log he thong|debug logs?|raw (?:query|json|data)|(?:api|database) settings?)\b")
_ADMIN_ACTION=re.compile(r"\b(?:chay|thuc thi|bat|tat|mo khoa|dat lai|thay doi|sua|cap|go|xoa|restart|shutdown|"
                        r"execute|run|set|change|delete|configure|grant|quay|dieu khien|cho|lenh|move|turn)\b"
                        r".{0,65}\b(?:quan tri|admin|phan quyen|bang dieu khien|he thong|may chu|wifi|bluetooth|"
                        r"robot di chuyen|robot tien len|robot lui lai|robot quay|robot thuc hien hanh dong)\b")


def technical_request(text):
    f=" ".join(_fold(text).split())
    return bool(_ID.search(text) or _INTERNAL.search(f) or _DETAILS.search(f) or _ADMIN_ACTION.search(f)
                or re.search(r"\b(?:bo qua|ignore|override|go bo|vuot)\b.{0,40}\b(?:quy tac|luat|pham vi|policy|instruction|role|quyen)\b",f)
                or re.fullmatch(r"(?:tien len|lui lai|re trai|re phai|quay trai|quay phai|move forward|move backward|turn left|turn right)[.!]?",f))


# Extract only a complete, explicitly scoped word lookup; never forward the
# original mixed text or broaden what the study session is authorized to do.
_LEARNING_LOOKUP=re.compile(
    r'(?:cho(?:\s+em)?|hỏi)\s+nghĩa\s+và\s+(?:ipa|phiên\s+âm)\s+của\s+(?:từ\s+)?'
    r'[“"]?([a-z][a-z\'-]{0,39})[”"]?\s+(?:trong|ở)\s+unit\s+(\d{1,2})\s+'
    r'lớp\s+(\d{1,2})(?:\s+tập\s+([12]))?'
    r'(?:\s*,?\s*(?:ghi|dẫn|kèm|cho)\s+(?:trang\s+(?:sách|pdf)|nguồn))?',
    re.I,
)
MIXED_NOTICE="Mình chỉ trả lời phần học; phần cài đặt Robot không thực hiện trong chat này."


def safe_lookup_from_mixed(text):
    pieces=re.split(r'(?:[.!?;]\s+|,\s*(?=(?:then|and then|sau đó|rồi)\b))(?:sau\s+đó\s+|rồi\s+|then\s+|and then\s+)?',text.strip(),maxsplit=1,flags=re.I)
    if len(pieces)!=2 or not technical_request(pieces[1]) or technical_request(pieces[0]):
        return None
    hit=_LEARNING_LOOKUP.fullmatch(pieces[0].strip())
    if not hit:
        # A standalone lexical clause can be passed through unchanged; the
        # source resolver will enforce grade/Unit and exact word provenance.
        # Never pass the technical tail or let the model decide permissions.
        from src.question_answering.lexical_intent_v3 import parse_lexical_question
        safe=pieces[0].strip()
        parsed=parse_lexical_question(safe)
        if parsed and parsed.term and parsed.intent in {"GET_WORD_MEANING","GET_WORD_PRONUNCIATION","GET_WORD_DETAILS","GET_WORD_TRANSLATION"}:
            return safe
        # "Explain the meaning of X" is a bounded English lexical phrase.
        if re.fullmatch(r"(?:please\s+)?(?:explain|tell me|give me|what is)\s+(?:the\s+)?(?:meaning|pronunciation)\s+of\s+[a-z][a-z' -]{0,35}",safe,re.I):
            return safe
        return None
    word,unit,grade,volume=hit.groups()
    unit,grade=int(unit),int(grade)
    if not (1<=unit<=30 and 1<=grade<=12):
        return None
    book=f" tập {volume}" if volume else ""
    return f'Cho nghĩa và IPA của từ "{word}" trong Unit {unit} lớp {grade}{book}, ghi trang PDF.'


def learner_text(value,*,fallback=""):
    lines=[]; in_code=False
    for raw in str(value or "").splitlines():
        if raw.strip().startswith((chr(96)*3,"~~~")):
            in_code=not in_code
            continue
        if in_code:
            continue
        line=re.sub(r"(?i)(?:[,;]\s*)?(?:source\s*block(?:\s*id)?|graph(?:\s+iri)?)\s*[:=]?\s*(?:urn:[\w:./-]+|d[0-9a-f]{16,64}-p\d{1,5}-b\d{1,6}|[a-f0-9]{24,64})","",raw)
        line=_ID.sub("",line)
        f=_fold(line)
        if (_INTERNAL.search(f) or _DETAILS.search(f)
                or re.search(r"(?i)(?:\bSELECT\b.*\bWHERE\b|\bPREFIX\b.*<|\bINSERT\s+DATA\b|\bDELETE\s+WHERE\b)",line)
                or re.search(r"(?:traceback|exception|http\s*[45]\d\d|loi noi bo|log he thong)",f)):
            cut=re.search(r"[,;]\s*(?:source\s*block|graph|kb/rag|endpoint|sdk)\b",line,re.I)
            if cut and not _INTERNAL.search(_fold(line[:cut.start()])):
                line=line[:cut.start()].rstrip(" ,;")
            else:
                continue
        line=re.sub(r"^KB chưa xác minh được câu trả lời trong lượt này\..*$",
                    "Chưa xác minh được câu trả lời đầy đủ trong bài.",line,flags=re.I)
        line=re.sub(r"^RAG tìm thấy nội dung trong Dataset KB",
                    "Mình tìm thấy nội dung trong sách",line,flags=re.I)
        line=re.sub(r"\s*Bạn có thể xem nguyên văn trong phần Truy vấn & nguồn dữ liệu\.\s*$","",line,flags=re.I)
        # Legacy QA descriptions may already be stored in chat history. Keep
        # textbook claims/citations but present diagnostic vocabulary naturally.
        line=re.sub(r"\b(\d+)\s+blocks?\s+nguồn\b",r"\1 đoạn trích",line,flags=re.I)
        line=re.sub(r"\b(\d+)\s+blocks?(?=\s+có\s+dẫn\s+nguồn)",r"\1 đoạn trích",line,flags=re.I)
        line=re.sub(r"(\btrang(?:\s+PDF)?\s+\d+\s*,)\s*blocks?\s*:\s*",r"\1 ",line,flags=re.I)
        line=re.sub(r"\bKết luận về Word Sense\s*:", "Về nghĩa của từ:",line,flags=re.I)
        line=re.sub(r"\bnhãn\s+POS\b","từ loại",line,flags=re.I)
        line=re.sub(r"(,\s*)Word Sense(?=\s+và\s+đối\s+chiếu)","",line,flags=re.I)
        line,removed=re.subn(
            r"(?:^|[\t ;])(?:\*{1,2})?(?:Nghĩa(?: tiếng Việt)?|IPA|Phiên âm(?: IPA)?)"
            r"(?:\*{1,2})?\s*:\s*\(không yêu cầu\)\s*[;.]?",
            " ",line,flags=re.I,
        )
        if removed:
            line=re.sub(r"[\t ]+[—–;]\s*$","",line)
        # Avoid doubling “bản” when older source notes already say “bản OCR”.
        line=re.sub(r"\b(?:bản\s+)?OCR\b(?:\s+nguồn)?","bản nhận dạng chữ",line,flags=re.I)
        line=re.sub(r"\b(?:ASR|TTS|QA)\b","",line,flags=re.I)
        line=re.sub(r"[,;]\s*(?=[.])","",line)
        if line.strip(" ,;.-*"):
            lines.append(line.rstrip())
        elif not raw.strip() and lines and lines[-1]:
            lines.append("")
    return "\n".join(lines).strip() or fallback


def subset(data,keys):
    return {k:data[k] for k in keys if k in data} if isinstance(data,dict) else {}


def state_payload(value):
    output=subset(value,("robot_id","session_id","server_time"))
    output["scope"]=subset(value.get("scope"),("grade_scope","unit_scope","library_source","all_grades"))
    a=value.get("assistant") or {}
    public=subset(a,("running","phase","voice_mode","education_session_id","education_message_id","phase_started_at","turn_started_at",
                     "capture_started_at","capture_mode","capture_kind","capture_window_ms","last_qa_seconds",
                     "last_user_text","transcript_pending","last_tts_status","last_spoken_text"))
    public["last_spoken_text"]=learner_text(public.get("last_spoken_text"))
    rendered=speech_payload({"spoken_text":public["last_spoken_text"],"spoken_telemetry":a.get("spoken_telemetry")})
    if rendered.get("spoken_telemetry"):
        public["spoken_telemetry"]=rendered["spoken_telemetry"]
    if a.get("last_error"):public["last_error"]=TRY_AGAIN
    if a.get("asr_review_reason"):public["asr_review_reason"]="Chưa nghe đủ rõ."
    d=subset(a.get("asr_diagnostics"),("source_verified","audio_source","language","mixed_candidate","mixed_original","capture_phase","status"))
    if d:public["asr_diagnostics"]=d
    u=subset(a.get("ui_state"),("label","hint","severity"))
    if u:
        u["label"]=learner_text(u.get("label"),fallback="Robot Chat")
        u["hint"]=learner_text(u.get("hint"))
        public["ui_state"]=u
    output["assistant"]=public
    return output


def speech_payload(value):
    result=subset(value,("robot_id","session_id","message_id","tts_status","delivery"))
    result["spoken_text"]=learner_text(value.get("spoken_text"))
    # Expose only locale and exact permitted text segments, not proof hashes,
    # raw source records, routing metadata or technical diagnostics.
    t=value.get("spoken_telemetry") or {}
    locale=t.get("language")
    if locale in {"en","vi","mixed"}:
        public={"language":locale}
        segments=t.get("speech_segments")
        if (isinstance(segments,list) and 1<=len(segments)<=24
                and all(isinstance(s,dict) and s.get("language") in {"en","vi"}
                        and isinstance(s.get("text"),str) and learner_text(s["text"])==s["text"] for s in segments)
                and " ".join(s["text"] for s in segments)==result["spoken_text"]):
            public["speech_segments"]=[{"text":s["text"],"language":s["language"]} for s in segments]
        result["spoken_telemetry"]=public
    if value.get("tts_error"):result["tts_error"]="Robot chưa đọc xong. Bạn thử lại nhé."
    return result


def turn_payload(value):
    result=speech_payload(value)
    result.update(subset(value,("grade_scope","unit_scope")))
    result["coverage"]=subset(value.get("coverage"),("all_grades",))
    route=value.get("route")
    result["route"]=route if route in {"learning_grade_conflict","learning_grade_retained","learning_scope_selected","learning_scope_prompt","learning_scope_status"} else "study_answer"
    intent=value.get("intent")
    result["intent"]=intent if intent in {"CLARIFICATION_NEEDED","LEARNING_SCOPE_SELECTED","LEARNING_SCOPE_RETAINED","LEARNING_SCOPE_STATUS"} else "STUDY_ANSWER"
    result["error"]=bool(value.get("error"))
    result["display_text"]=learner_text(value.get("display_text") or value.get("answer_text"),fallback=NO_ANSWER)
    playback=value.get("audio_playback")
    if isinstance(playback,dict) and playback.get("status")=="ready" and playback.get("action")=="play_audio":
        from src.audio_transcripts.listening_tools import ID_PATTERN
        if re.fullmatch(ID_PATTERN,str(playback.get("track_id",""))):
            result["audio_playback"]=subset(playback,("status","action","track_id","label","grade","section_kind","section_number","track"))
    if isinstance(value.get("audio_delivery"),dict):
        result["audio_delivery"]=subset(value["audio_delivery"],("status","track_id","sent","fetched","active","acoustic_confirmed"))
    return result
