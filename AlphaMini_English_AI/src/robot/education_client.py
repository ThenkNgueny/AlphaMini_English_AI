"""Local Core adapter. Core owns facts, history and retrieval; no cloud fallback."""
from __future__ import annotations
import json, re, os, uuid, threading, hashlib
import logging
import sqlite3
from pathlib import Path
from urllib.parse import urlencode

class EducationError(RuntimeError): pass

ROBOT_SPEECH_STATUSES = frozenset({
    "display_only", "not_requested", "sdk_ack_confirmed",
    "delivery_unconfirmed", "completion_unconfirmed", "error",
})


def record_speech_status(session_id, message_id, status):
    if not session_id or type(message_id) is not int or message_id <= 0 or status not in ROBOT_SPEECH_STATUSES:
        return
    from src.web.db import set_robot_speech_status
    try:
        set_robot_speech_status(session_id, message_id, status)
    except sqlite3.Error:
        logging.getLogger(__name__).warning("Could not store robot speech status", exc_info=True)


def request(path, body=None, timeout=90):
    # Same process, same Chat service and SQLite history. No network hop to another app.
    from src.web.routes_chat import ChatIn, api_chat, api_chat_history
    from urllib.parse import urlparse, parse_qs
    if path == "/api/chat" and body is not None:
        return api_chat(ChatIn(**body)).model_dump(mode="json")
    if path.startswith("/api/chat/history?"):
        q=parse_qs(urlparse(path).query)
        return api_chat_history(q["session_id"][0], int(q.get("limit",[100])[0]))
    raise ValueError("Unsupported Core API")

def normalize_scope(body):
    grade=body.get("grade_scope")
    library=body.get("library_source")
    unit=body.get("unit_scope")
    all_grades=body.get("all_grades",False)
    if type(all_grades) is not bool:
        raise ValueError("Tùy chọn tất cả các lớp phải là boolean")
    if all_grades and (grade is not None or library is not None or unit is not None):
        raise ValueError("Chọn tất cả lớp hoặc một lớp/tài liệu, không kết hợp")
    if grade is not None and (type(grade) is not int or not 1<=grade<=12):
        raise ValueError("Lớp phải từ 1 đến 12")
    if library is not None and (not isinstance(library,str) or not re.fullmatch("[a-f0-9]{64}",library) or grade is not None):
        raise ValueError("Nguồn thư viện không dùng chung phạm vi lớp")
    if unit is not None:
        if type(unit) is not int or not 1 <= unit <= 30 or grade is None or library is not None:
            raise ValueError("Chọn một lớp hợp lệ trước khi giới hạn theo Unit")
        from .learning_scope import registered_units
        if unit not in {row["unit"] for row in registered_units(grade)}:
            raise ValueError(f"Unit {unit} chưa có nguồn sách được đăng ký cho lớp {grade}")
    switches={}
    for key in ("kb_enabled","rag_enabled","ollama_enabled"):
        val=body.get(key,True)
        if type(val) is not bool: raise ValueError("Cấu hình nguồn phải là boolean")
        switches[key]=val
    tutor = body.get("tutor_chat_enabled")
    if tutor is None:
        # Textbook retrieval's optional wording model is a separate switch;
        # ordinary pupil dialogue must not be disabled just because KB-only
        # mode is used. Explicit tutor_chat_enabled=False still wins.
        tutor = True
    if type(tutor) is not bool:
        raise ValueError("Tutor configuration must be boolean")
    if not (switches["kb_enabled"] or switches["rag_enabled"]):
        raise ValueError("Bật ít nhất một nguồn KB hoặc RAG")
    if library: switches["ollama_enabled"]=False
    if unit is not None:
        # Unit-aware Core RAG now enforces source graph, page and Unit on every
        # citation. The optional language model remains off to avoid unsourced
        # generation while the lesson is locked.
        switches["ollama_enabled"]=False
    return dict(grade_scope=grade,unit_scope=unit,library_source=library,
                all_grades=all_grades,tutor_chat_enabled=tutor and not library,**switches)

def speech_text(result):
    from .chat_presentation import display_text
    from .vietnamese_reply import generate_vietnamese
    return generate_vietnamese(result, display_text(result))[0]

def speech_chunks(text, limit=48):
    """Preserve every word/punctuation mark; use short, natural SDK utterances.

    Prefer sentence endings, then punctuation, then word boundaries.
    Do not shorten the response or remove any words to fit the firmware.
    """
    value=" ".join(str(text or "").split())
    if not value:return []
    if not isinstance(limit,int) or limit<1:raise ValueError("Invalid TTS chunk limit")
    if any(len(word)>limit for word in value.split()):
        raise EducationError("Speech token exceeds safe SDK utterance size")
    chunks=[]
    while value:
        if len(value)<=limit:
            chunks.append(value);break
        window=value[:limit+1]
        boundaries=[m.start() for m in re.finditer(r" ",window)]
        if not boundaries:raise EducationError("Cannot split SDK utterance safely")
        sentence=[i for i in boundaries if value[i-1] in ".?!"]
        punctuation=[i for i in boundaries if value[i-1] in ",;:" and i>=limit//2]
        cut=(sentence or punctuation or boundaries)[-1]
        chunks.append(value[:cut])
        value=value[cut+1:]
    return chunks



class Session:
    def __init__(self, identity=None, state_root=None, *, require_lesson_scope=False):
        self.sid=uuid.uuid4().hex
        self.require_lesson_scope=bool(require_lesson_scope)
        self.scope=normalize_scope({})
        self.lock=threading.RLock()
        self.state_path=None
        if identity is not None:
            root=Path(state_root) if state_root is not None else Path(__file__).resolve().parents[2]/".runtime"/"robot"/"runtime"/"education_sessions"
            self.state_path=root/(hashlib.sha256(str(identity).encode()).hexdigest()+".json")
            if self.state_path.is_file():
                saved=json.loads(self.state_path.read_text(encoding="utf8"))
                if not re.fullmatch("[a-f0-9]{32}",saved["sid"]):
                    raise EducationError("Invalid saved session")
                self.sid=saved["sid"]
                saved_scope = dict(saved["scope"])
                if saved_scope.get("unit_scope") and "tutor_chat_enabled" not in saved_scope:
                    # Older clients forced textbook AI off under Unit lock.
                    saved_scope["tutor_chat_enabled"] = True
                self.scope=normalize_scope(saved_scope)
            else:self.save()
    def save(self):
        if self.state_path is not None:
            self.state_path.parent.mkdir(parents=True,exist_ok=True)
            tmp=self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"sid":self.sid,"scope":self.scope},ensure_ascii=False),encoding="utf8")
            os.replace(tmp,self.state_path)
    def configure(self,body,*,preserve_session=False):
        scope=normalize_scope(body)
        if self.require_lesson_scope and not (scope["grade_scope"] or scope["library_source"] or scope["all_grades"]):
            raise ValueError("Hãy chọn Tất cả các lớp, một lớp hoặc tài liệu trước khi cho robot học")
        with self.lock:
            if scope==self.scope:
                return
            previous_sid,previous_scope=self.sid,self.scope
            # Scope filters and processing switches belong to the next turn.
            # A different immutable library identity (including None for the
            # official curriculum) is the only implicit session boundary.
            if (scope["library_source"]!=self.scope["library_source"]
                or self.require_lesson_scope and not preserve_session and (
                    scope["grade_scope"]!=self.scope["grade_scope"]
                    or scope["unit_scope"]!=self.scope["unit_scope"]
                    or scope["all_grades"]!=self.scope["all_grades"]
                )):
                self.sid=uuid.uuid4().hex
            self.scope=scope
            try:
                self.save()
            except Exception:
                self.sid,self.scope=previous_sid,previous_scope
                raise
    def reset(self):
        self.sid=uuid.uuid4().hex
        self.save()
    def _blocked_turn(self, question: str, *, core_saved: bool) -> dict:
        """One visible safe refusal. Replace any disallowed Core answer in SQLite."""
        from .learning_scope import scope_refusal
        from src.web import db as webdb
        message = scope_refusal(self.scope)
        response = {
            "session_id": self.sid, "answer_text": message,
            "intent": "ROBOT_SCOPE_BLOCKED", "error": "robot_scope_blocked",
            "evidence": [], "rows": [],
            "grade_scope": self.scope["grade_scope"],
            "scope_guard": {
                "grade": self.scope["grade_scope"], "unit": self.scope["unit_scope"],
                "enforced": True, "allowed": False,
            },
        }
        meta = {key: value for key, value in response.items()
                if key not in ("session_id", "answer_text", "rows")}
        if core_saved:
            # The Core has just persisted this assistant turn. Replace it
            # atomically: no out-of-scope answer remains in the Chat history.
            with webdb.connect() as con:
                rows = con.execute(
                    "SELECT id,role FROM chat_message WHERE session_id=? "
                    "ORDER BY id DESC LIMIT 1", (self.sid,)
                ).fetchall()
                if not rows or rows[0]["role"] != "assistant":
                    raise EducationError("Không xác nhận được lượt trả lời trong lịch sử")
                con.execute(
                    "UPDATE chat_message SET content=?,meta=? WHERE id=? AND session_id=?",
                    (message, json.dumps(meta, ensure_ascii=False),
                     rows[0]["id"], self.sid)
                )
        else:
            webdb.append_chat_message(self.sid, role="user", content=question)
            webdb.append_chat_message(self.sid, role="assistant",
                                      content=message, meta=meta)
        return response

    def lesson_ready(self) -> bool:
        return bool(self.scope.get("grade_scope") or self.scope.get("library_source")
                    or self.scope.get("all_grades"))

    def ask(self,question):
        original_question=question if isinstance(question,str) else ""
        question=original_question.strip()
        if not question or len(original_question)>4000: raise ValueError("Tin nhắn phải từ 1 đến 4000 ký tự")
        from . import study_policy_v1 as learner
        technical=learner.technical_request(question)
        safe_lookup=learner.safe_lookup_from_mixed(question) if technical else None
        if technical and safe_lookup is None:
            from src.web import db as webdb
            from .chat_presentation import speech_projection
            result={"session_id":self.sid,"answer_text":learner.NOTICE,
                    "intent":"ROBOT_STUDY_ONLY","route":"robot_study_only",
                    "grade_scope":self.scope.get("grade_scope"),"unit_scope":self.scope.get("unit_scope"),
                    "error":None,"evidence":[],"rows":[]}
            webdb.append_chat_message(self.sid,role="user",content=original_question)
            meta={k:v for k,v in result.items() if k not in ("session_id","answer_text","rows")}
            result["message_id"]=webdb.append_chat_message(self.sid,role="assistant",content=learner.NOTICE,meta=meta)
            displayed,spoken,telemetry=speech_projection(result,question)
            return dict(result,display_text=displayed,spoken_text=spoken,spoken_telemetry=telemetry)
        if safe_lookup is not None:
            question=safe_lookup
        from src.question_answering.learning_selection_v1 import parse_selection
        scope_request = not self.scope.get("library_source") and parse_selection(question) is not None
        tutor_only = self.require_lesson_scope and not self.lesson_ready()
        from .learning_scope import explicitly_other_unit, evidence_matches_unit
        from .spoken_numbers import normalize_education_numbers
        # Typed questions may express the same book/Unit numbers as speech.
        # Normalize before the scope check so a spelled Unit cannot avoid it.
        question, _ = normalize_education_numbers(question, allow_unaccented_scope=True)
        selected_unit = self.scope.get("unit_scope") if self.require_lesson_scope else None
        # If both filters differ, explain the grade conflict in Core first.
        # Its guard must persist the user's text and never fetch foreign data.
        grade_conflict = False
        if selected_unit is not None and not scope_request and explicitly_other_unit(question, selected_unit):
            from src.web.chat_grade_scope import grade_request
            grades, multiple = grade_request(question)
            grade_conflict = multiple or bool(grades - {self.scope["grade_scope"]})
        if (not scope_request and not grade_conflict and selected_unit is not None
                and explicitly_other_unit(question, selected_unit)):
            result=self._blocked_turn(original_question,core_saved=False)
        else:
            core_scope={key:value for key,value in self.scope.items()
                        if key!="all_grades"}
            result=request("/api/chat",dict(question=question,original_question=original_question,session_id=self.sid,session_surface="robot",tutor_only=tutor_only,**core_scope))
            if not isinstance(result,dict) or result.get("session_id")!=self.sid or not isinstance(result.get("answer_text"),str) or not isinstance(result.get("evidence"),list):
                raise EducationError("Phản hồi Chat API sai hợp đồng")
            clarification_only = (
                result.get("intent") == "CLARIFICATION_NEEDED"
                and result.get("route") in {
                    "replay_without_verified_answer",
                    "verified_followup_scope_clarification",
                    "deictic_without_verified_word",
                    "unit_typo_clarification",
                    "vocab_ordinal_clarification",
                    "learning_scope_prompt",
                    "learning_grade_conflict",
                    "source_bound_grammar_unverified",
                    "source_bound_unit_title",
                    "listening_mcp_clarification",
                }
                and not result["evidence"] and not result.get("rows")
            )
            retained_scope = (
                result.get("intent") == "LEARNING_SCOPE_RETAINED"
                and result.get("route") == "learning_grade_retained"
                and result.get("grade_scope") == self.scope["grade_scope"]
                and result.get("unit_scope") == self.scope["unit_scope"]
                and not result.get("error") and not result["evidence"] and not result.get("rows")
            )
            changed_scope = (
                scope_request and result.get("intent") == "LEARNING_SCOPE_SELECTED"
                and result.get("route") == "learning_scope_selected"
                and (result.get("coverage") or {}).get("scope_applied") is True
                and not result.get("error") and not result["evidence"] and not result.get("rows")
            )
            if changed_scope:
                all_selected = bool((result.get("coverage") or {}).get("all_grades"))
                self.configure(dict(
                    self.scope,
                    grade_scope=None if all_selected else result.get("grade_scope"),
                    unit_scope=None if all_selected else result.get("unit_scope"),
                    all_grades=all_selected,
                ), preserve_session=True)
            tutor_conversation = (
                result.get("intent") == "TUTOR_CONVERSATION"
                and result.get("route") == "local_tutor_conversation"
                and not result["evidence"] and not result.get("rows")
            )
            from src.question_answering.lexical_review_status_v1 import lexical_review_status_answer
            status_notice = lexical_review_status_answer(question)
            lexical_status_only = (
                status_notice is not None
                and result.get("intent") == "LEXICAL_REVIEW_STATUS"
                and result.get("route") == "lexical_review_status_no_attestation"
                and result["answer_text"] == status_notice
                and not result["evidence"] and not result.get("rows")
            )
            scope_status_only=(
                result.get("intent")=="LEARNING_SCOPE_STATUS"
                and result.get("route")=="learning_scope_status"
                and result.get("grade_scope")==self.scope["grade_scope"]
                and result.get("unit_scope")==self.scope["unit_scope"]
                and result["answer_text"]==f"Em đang học Lớp {self.scope['grade_scope']}"+(f", Unit {self.scope['unit_scope']}" if self.scope["unit_scope"] is not None else "")+"."
                and not result.get("error") and not result["evidence"] and not result.get("rows")
            )
            from src.audio_transcripts.listening_tools import checked_descriptor
            listening = checked_descriptor(result.get("audio_playback")) if result.get("route")=="listening_mcp_playback" else None
            listening_in_scope = bool(listening and listening["grade"]==self.scope["grade_scope"] and listening["section_kind"]=="unit" and listening["section_number"]==selected_unit)
            if (selected_unit is not None and not result.get("error")
                    and not (clarification_only or retained_scope or tutor_conversation or changed_scope or lexical_status_only or scope_status_only or listening_in_scope)
                    and not evidence_matches_unit(result,selected_unit,
                                                   grade=self.scope["grade_scope"])):
                result=self._blocked_turn(question,core_saved=True)
        # Core owns facts and citations. The Robot's hard scope gate decides
        # whether to show/speak that answer, including on history replay.
        from .chat_presentation import speech_projection
        displayed, spoken, telemetry = speech_projection(result, question)
        if safe_lookup is not None:
            # Display the study-only notice separately; it is not part of the
            # source answer or the robot's reading aloud.
            displayed=displayed.rstrip()+"\\n\\n"+learner.MIXED_NOTICE
        return dict(result, spoken_text=spoken, spoken_telemetry=telemetry,
                    display_text=displayed)

    def history(self):
        result=request("/api/chat/history?"+urlencode({"session_id":self.sid,"limit":200}),timeout=10)
        if not isinstance(result,dict) or result.get("session_id")!=self.sid or not isinstance(result.get("messages"),list):
            raise EducationError("Lịch sử Chat API sai hợp đồng")
        return result

    def display_history(self):
        from .chat_presentation import history_projection
        return history_projection(self.history())
