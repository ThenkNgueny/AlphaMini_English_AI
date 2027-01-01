"""Chat adapter for deterministic playback tool calls (not general QA)."""
from __future__ import annotations
import time,uuid
from src.audio_transcripts.listening_tools import is_play_request,resolve_text
from src.audio_transcripts.library import entry_by_id,evidence

def try_listening_playback_chat(body,ChatOut):
    if not is_play_request(body.question):return None
    began=time.monotonic()
    if body.library_source is not None:
        found={"status":"clarify","message":"Đang chọn tài liệu riêng. Hãy chọn kho Global Success trước khi phát bài nghe SGK.","candidates":[]}
    else:
        try:found=resolve_text(body.question,body.grade_scope,body.unit_scope)
        except (OSError,ValueError,KeyError,UnicodeError):
            found={"status":"integrity_error","message":"Kho nghe chưa sẵn sàng hoặc kiểm tra nguồn chưa đạt."}
    if found is None:return None
    ready=found.get("status")=="ready"
    clarification=found.get("status")=="clarify"
    rows=[];proof=[]
    if ready:
        e=entry_by_id(found["track_id"])
        item=evidence(e)
        item["raw"]={**item["raw"],"audio_file_available":True}
        if e["section_kind"]=="unit":item["raw"]["unit_number"]=e["section_number"]
        proof=[item]
        rows=[{"id":e["id"],"grade":e["grade"],"section_kind":e["section_kind"],"section_number":e["section_number"],"track_number":e["track_number"]}]
    sid=body.session_id or uuid.uuid4().hex
    result=ChatOut(session_id=sid,answer_text=found.get("message","Chưa tìm được bài nghe."),
        intent="GET_LISTENING_PLAYBACK" if ready else ("CLARIFICATION_NEEDED" if clarification else "LISTENING_UNAVAILABLE"),
        route="listening_mcp_playback" if ready else ("listening_mcp_clarification" if clarification else "listening_mcp_unavailable"),
        entities={"grades":[found["grade"]] if ready else [],"units":[found["section_number"]] if ready and found["section_kind"]=="unit" else [],"track_number":found.get("track")},
        sparql_query=None,rows=rows,evidence=proof,error=None if ready or clarification else found.get("status"),
        duration_ms=int((time.monotonic()-began)*1000),qa_backend="listening_mcp_tools",
        grade_scope=body.grade_scope,unit_scope=body.unit_scope,graph=body.graph,dataset=body.dataset or "AlphaminiEnglishAi",
        source_mode="verified_listening_catalog",kb_enabled=body.kb_enabled is not False,rag_enabled=body.rag_enabled is not False,
        qwen3_called=False,qwen3_used=False,ollama_enabled=False,
        coverage={"listening_status":found.get("status"),"listening_candidates":found.get("candidates",[])},
        audio_playback=found if ready else None)
    from . import db as webdb
    meta=result.model_dump(exclude={"session_id","answer_text","rows"})
    result.message_id=webdb.append_chat_turn(sid,body.original_question or body.question,result.answer_text,meta)
    return result
