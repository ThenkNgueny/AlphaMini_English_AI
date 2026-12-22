"""Verified, current-session context for explicit speech references only."""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata
from typing import Any

_REF = r"(?:no|(?:tu|cum tu) (?:nay|do|ay|vua hoi|vua tra|vua hoc|vua roi|luc nay|luc truoc))"
_POLITE = r"(?: (?:a|nhe|vay|nhi|vay a|the a))?"
_OPEN = r"(?:(?:da|vay|the|roi|con|cho em hoi|em muon hoi|cam on) ){0,2}"
_FRAMES = (
    ("pronunciation",rf"{_REF} (?:doc|phat am)(?: nhu)? (?:the nao|ra sao|sao)"),
    ("pronunciation",rf"(?:phien am|ipa|cach doc|cach phat am) (?:cua )?{_REF}(?: la gi| the nao)?"),
    ("pronunciation",rf"(?:doc|phat am) {_REF}(?: nhu)?(?: the nao| ra sao| sao)?"),
    ("meaning",rf"{_REF} (?:co )?nghia(?: la)? gi"),
    ("meaning",rf"(?:nghia|y nghia) (?:cua )?{_REF}(?: la gi)?"),
    ("usage",rf"{_REF} (?:thi )?(?:dung|su dung)(?: nhu)? (?:the nao|ra sao|sao)"),
    ("usage",rf"(?:cach dung|(?:(?:cho|lay|cho em) (?:mot )?)?vi du|dat (?:mot )?cau) (?:(?:cua|voi) )?{_REF}(?: la gi| the nao)?"),
)
_REFERENCE_PATTERNS=tuple((facet,re.compile(_OPEN+p+_POLITE)) for facet,p in _FRAMES)
_LEXICAL_AUTHORITIES=frozenset({
    "GET_WORD_ENTRY","GET_WORD_MEANING","GET_WORD_PRONUNCIATION","GET_WORD_USAGE",
    "SOURCE_VERIFIED_VOCABULARY_ORDINAL",
})
_SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def spoken_reference(text: str) -> str:
    # Whole turn only: a current term (even after a comma) must win over
    # an explicit pronoun. Never treat a headword-free vague cue as reference.
    if not isinstance(text,str) or not 0 < len(text) <= 180:
        return ""
    f=unicodedata.normalize("NFD",text.casefold().replace("đ","d"))
    f="".join(c for c in f if not unicodedata.combining(c))
    f=" ".join(re.sub(r"[^a-z0-9]+"," ",f).split())
    if not f:
        return ""
    return next((facet for facet,r in _REFERENCE_PATTERNS if r.fullmatch(f)),"")


def _one_edit(term: str, expected: str) -> bool:
    if term == expected:
        return True
    if abs(len(term)-len(expected)) > 1:
        return False
    if len(term)==len(expected):
        return sum(a!=b for a,b in zip(term,expected))<=1
    short,long=sorted((term,expected),key=len)
    return any(short==long[:i]+long[i+1:] for i in range(len(long)))


def ambiguous_spoken_reference(text: str) -> str:
    """Offer a *click*, never a rewrite, for close/malformed deictic cues."""
    if not isinstance(text,str) or not 0<len(text)<=140:
        return ""
    f=" ".join(re.sub(r"[^a-z0-9]+"," ",_fold_ack(text)).split())
    for facet,tail in (
        ("meaning",r"(?:co )?nghia(?: la)? gi"),
        ("pronunciation",r"(?:doc|phat am) (?:nhu )?(?:(?:the|tri|che) nao|ra sao|sao)"),
    ):
        m=re.fullmatch(_OPEN+rf"([a-z]{{2,4}}) ([a-z]{{2,4}}) {tail}"+_POLITE,f)
        if not m or not _one_edit(m[1],"tu"):
            continue
        if any(_one_edit(m[2],deictic) for deictic in ("ay","do","nay")):
            return facet
    return ""


def _fold_ack(text: str) -> str:
    text=unicodedata.normalize("NFD",text.casefold().replace("đ","d"))
    return "".join(c for c in text if not unicodedata.combining(c))


@dataclass(frozen=True)
class VoiceSnapshot:
    sid: str
    scope: tuple
    last_id: int | None


def _scope_key(scope: dict) -> tuple:
    return tuple(scope.get(key) for key in (
        "grade_scope","unit_scope","all_grades","library_source",
        "kb_enabled","rag_enabled","ollama_enabled","tutor_chat_enabled",
    ))


def take_snapshot(session, scope: dict) -> VoiceSnapshot | None:
    sid=getattr(session,"sid",None)
    if not isinstance(sid,str) or not _SESSION_ID.fullmatch(sid) or scope.get("library_source"):
        return None
    # Reading only the message id is enough to spot a new turn in flight.
    # Never copy conversation content to ASR.
    from src.web import db
    with db.connect() as con:
        rec=con.execute("SELECT id FROM chat_message WHERE session_id=? ORDER BY id DESC LIMIT 1",
                        (sid,)).fetchone()
    return VoiceSnapshot(sid,_scope_key(scope),int(rec["id"]) if rec else None)


def _bound_word(last: dict, scope: dict, anchor=None) -> dict[str,Any] | None:
    from src.kb.publication_guard import PRODUCTION_DATASET
    from src.web.chat_context_v3 import scoped_chat_history
    from src.web.chat_vocab_ordinal_memory import anchored_physical_row
    from .asr_lexical_preview_v6 import english_headword

    kb=scope.get("kb_enabled") is not False
    rag=scope.get("rag_enabled") is not False
    mode="kb_rag" if kb and rag else "kb_only" if kb else "rag_only" if rag else "off"
    grade=scope.get("grade_scope"); unit=scope.get("unit_scope")
    if scope.get("library_source") or mode=="off" or last.get("role")!="assistant":
        return None
    if scoped_chat_history([last],dataset=PRODUCTION_DATASET,graph=None,source_mode=mode,
                           default_dataset=PRODUCTION_DATASET,grade_scope=grade,unit_scope=unit)!=[last]:
        return None
    meta=last.get("meta") or {}
    if meta.get("error") or meta.get("intent") not in _LEXICAL_AUTHORITIES:
        return None
    state=meta.get("qa_context_v3") or {}
    if not isinstance(state,dict) or not english_headword(str(state.get("lexical_term") or "")):
        return None
    ordinal=meta.get("vocab_ordinal_navigation")
    selected_ordinal=(meta.get("route")=="source_vocab_ordinal_followup"
        and isinstance(ordinal,dict) and type(ordinal.get("position")) is int
        and ordinal["position"]>0)
    if state.get("lexical_pending_spelling") or (len(state.get("lexical_batch") or [])>1 and not selected_ordinal):
        return None
    term=english_headword(state["lexical_term"])
    rows=meta.get("evidence") or []
    if not isinstance(rows,list):
        return None
    keys={}
    for item in rows[:24]:
        raw=(item.get("raw") or {}) if isinstance(item,dict) else {}
        if not isinstance(raw,dict):
            continue
        row=raw.get("unit_vocab_row") or raw
        if not isinstance(row,dict):
            continue
        if english_headword(str(row.get("word") or "")) != term:
            continue
        try:
            g=int(row["grade"]);u=int(row.get("unit_number") or row["unit"]);v=int(row["volume"])
            if (not 1<=g<=12 or not 1<=u<=30 or v not in (1,2)
                    or (grade is not None and g!=grade) or (unit is not None and u!=unit)):
                continue
        except (ValueError,TypeError,KeyError):
            continue
        key=(row.get("graph"),g,v,u)
        if key in keys:
            continue
        try:
            if (anchor or anchored_physical_row)(row):
                keys[key]={"word":term,"grade":g,"unit":u,"volume":v}
        except (OSError,ValueError,TypeError,KeyError):
            pass
    return next(iter(keys.values())) if len(keys)==1 else None


def resolve_reference(snapshot: VoiceSnapshot | None, live_sid: str | None,
                      live_scope: dict, facet: str) -> dict:
    from src.web import db
    missing={"state":"needs_word","facet":facet}
    if facet not in {"meaning","pronunciation","usage"} or snapshot is None or live_sid!=snapshot.sid:
        return missing
    if snapshot.scope!=_scope_key(live_scope) or snapshot.last_id is None:
        return missing
    messages=db.list_recent_chat_messages(snapshot.sid,limit=4)
    if not messages or messages[-1].get("id")!=snapshot.last_id:
        return missing
    last=messages[-1]
    word=_bound_word(last,live_scope)
    # Permit one pure acknowledgement, not an unrelated educational or
    # open-ended tutor turn. The scope and source switches must match exactly.
    if not word and len(messages)>=3:
        meta=last.get("meta") or {}
        previous=messages[-2]
        old_meta=messages[-3].get("meta") or {}
        a=str(previous.get("content") or "")
        a=" ".join(re.sub(r"[^a-z0-9]+"," ",_fold_ack(a)).split())
        keys=("dataset","graph","grade_scope","unit_scope","source_mode")
        if (last.get("role")=="assistant" and previous.get("role")=="user"
                and meta.get("intent")=="TUTOR_CONVERSATION" and not meta.get("error")
                and meta.get("route")=="local_tutor_conversation" and not meta.get("evidence")
                and all(meta.get(k)==old_meta.get(k) for k in keys)
                and re.fullmatch(r"(?:da )?(?:cam on(?: ban| anh| chi| co| thay| a| nhe)?|ok|okay|vang|duoc roi|hieu roi)(?: a)?",a)):
            word=_bound_word(messages[-3],live_scope)
    if not word:
        return missing
    head=word["word"]
    where=f"trong Unit {word['unit']} lớp {word['grade']} tập {word['volume']}"
    if facet=="usage":
        draft=f'Cho 1 câu ví dụ tiếng Anh có từ "{head}" {where}'
    elif facet=="pronunciation":
        draft=f"Từ {head} đọc thế nào {where}?"
    else:
        draft=f"Từ {head} có nghĩa là gì {where}?"
    return {"state":"verified","facet":facet,"suggested_text":draft,**word}
