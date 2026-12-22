"""Native robot APIs in the primary FastAPI application; no web gateway proxy."""
from __future__ import annotations
from typing import Literal
import threading, ipaddress, hashlib
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import JSONResponse, FileResponse
from pydantic import BaseModel, Field, SecretStr
from src.robot import provisioning
from src.robot import service as s
from src.robot import education_client, study_policy_v1 as study
from src.web.routes_upload import api_ontology_library
router=APIRouter(prefix="/api/robot",tags=["Robot"])
ORIGIN="http://127.0.0.1:8000"

def require_local(request:Request, content_type: str = "application/json"):
    if request.client is None or request.client.host != "127.0.0.1":
        raise HTTPException(403,"Robot chỉ phục vụ localhost")
    if request.headers.get("host") != "127.0.0.1:8000":
        raise HTTPException(403,"Host không hợp lệ")
    origin=request.headers.get("origin")
    site=request.headers.get("sec-fetch-site")
    if (origin is not None and origin != ORIGIN) or site in {"cross-site","same-site"}:
        raise HTTPException(403,"Origin không hợp lệ")
    if request.method not in {"GET","HEAD"} and request.headers.get("content-type","").split(";")[0].strip().lower() != content_type:
        raise HTTPException(415,"Định dạng nội dung không được hỗ trợ")
    try:s.start_runtime()
    except RuntimeError as exc:raise HTTPException(503,str(exc)) from exc

def require_auth(request:Request, content_type: str = "application/json"):
    require_local(request,content_type)
    if getattr(request.state,"robot_study",False):
        return
    if s._auth_required() and not s._auth_validate(request.cookies.get(s.AUTH_COOKIE_NAME,"")):
        raise HTTPException(401,"Cần nhập PIN điều khiển")


def guarded(fn,*args,**kwargs):
    try:return fn(*args,**kwargs)
    except HTTPException:raise
    except (ValueError,TypeError) as exc:raise HTTPException(400,str(exc)) from exc
    except RuntimeError as exc:raise HTTPException(409,str(exc)) from exc
    except Exception as exc:raise HTTPException(502,"Dịch vụ robot không sẵn sàng") from exc

class Login(BaseModel):
    pin:str=Field(max_length=32)
class Scope(BaseModel):
    robot_id:str="web"
    grade_scope:int|None=None
    all_grades:bool=False
    unit_scope:int|None=None
    library_source:str|None=None
    kb_enabled:bool=True
    rag_enabled:bool=True
    ollama_enabled:bool=True
    tutor_chat_enabled:bool|None=None
class TextQuestion(BaseModel):
    robot_id:str="web"
    question:str=Field(min_length=1,max_length=4000)
    speak:bool=False
class VoiceOptions(BaseModel):
    language:Literal["auto","vi","en"]="auto"
    review:bool=False
    listen_seconds:Literal[3,5,8,12]=12
class RobotId(BaseModel):
    robot_id:str="web"

class ReplayChatMessage(BaseModel):
    """Replay an authenticated assistant message from the current session only."""
    robot_id:str="web"
    message_id:int=Field(ge=1)
class Connect(BaseModel):
    ip:str
    name:str="Alpha Mini"
class Command(BaseModel):
    robot_ids:list[str]=Field(min_length=1,max_length=16)
    command:str=""
    direction:str=""
    step:int=Field(default=1,ge=1,le=3)
    text:str=Field(default="",max_length=1000)
    action:str=Field(default="",max_length=150)
class Sequence(BaseModel):
    sequence:int
class Order(BaseModel):
    sequence_order:list[int]
class Track(BaseModel):
    track_id:str
    volume:int=Field(default=75,ge=0,le=100)
class Volume(BaseModel):
    volume:int=Field(ge=0,le=100)

def _study(request):
    return bool(getattr(request.state,"robot_study",False))


@router.get("/study/session")
def study_session(request:Request):
    require_local(request)
    admin_ready=(s._auth_required() and s._auth_validate(request.cookies.get(s.AUTH_COOKIE_NAME,"")))
    return {"required":s._auth_required() and not admin_ready,
            "authenticated":study.session_ok(request.cookies.get(study.COOKIE,""))}


@router.post("/study/login")
def study_login(body:Login,request:Request):
    require_local(request)
    if s._auth_required() and not s._auth_validate(request.cookies.get(s.AUTH_COOKIE_NAME,"")):
        ok,unused,ttl,_=s._auth_login(body.pin,request.client.host)
        if not ok:
            return JSONResponse({"error":"Mã vào phiên học chưa đúng hoặc cần chờ thử lại."},
                                status_code=429 if ttl else 401)
        # PIN validation never gives this browser an admin credential.
        if unused:s._auth_logout(unused)
    else:
        ttl=getattr(s,"AUTH_SESSION_TTL",3600)
    study.close_session(request.cookies.get(study.COOKIE,""))
    response=JSONResponse({"ok":True,"authenticated":True})
    response.set_cookie(study.COOKIE,study.open_session(ttl),httponly=True,samesite="strict",path="/",
                        max_age=max(1,min(int(ttl),86400)))
    return response


@router.post("/study/logout")
def study_logout(request:Request):
    require_local(request)
    study.close_session(request.cookies.get(study.COOKIE,""))
    response=JSONResponse({"ok":True})
    response.delete_cookie(study.COOKIE,path="/")
    return response


@router.get("/auth/session")
def auth_session(request:Request):
    require_local(request)
    return {"required":s._auth_required(),"authenticated":s._auth_validate(request.cookies.get(s.AUTH_COOKIE_NAME,"")),"mode":s.AUTH_MODE}
@router.post("/auth/login")
def auth_login(body:Login,request:Request):
    require_local(request)
    ok,token,ttl,error=s._auth_login(body.pin,request.client.host)
    if not ok:return JSONResponse({"error":error,"retry_after":ttl},status_code=429 if ttl else 401)
    response=JSONResponse({"ok":True,"authenticated":True})
    if token:
        response.set_cookie(s.AUTH_COOKIE_NAME,token,httponly=True,samesite="strict",path="/api/robot",max_age=ttl)
    return response
@router.post("/auth/logout")
def auth_logout(request:Request):
    require_auth(request);s._auth_logout(request.cookies.get(s.AUTH_COOKIE_NAME,""))
    r=JSONResponse({"ok":True});r.delete_cookie(s.AUTH_COOKIE_NAME,path="/api/robot");return r
@router.get("/health")
def health(request:Request):
    require_auth(request);return guarded(s._system_health_snapshot)
@router.get("/robots")
def robots(request:Request):
    require_auth(request);rows=guarded(s.robot_list)
    if _study(request):
        rows=[{"robot_id":row.get("robot_id"),"connected":bool(row.get("connected")),
               "name":study.learner_text(row.get("name"),fallback="Alpha Mini")}
              for row in rows if row.get("robot_id")]
    return {"robots":rows}
class BLETarget(BaseModel):
    address: str = Field(min_length=1,max_length=64)

class WiFiConfig(BLETarget):
    ssid: str = Field(min_length=1,max_length=128)
    bssid: str = Field(min_length=1,max_length=64)
    password: SecretStr

@router.post("/discover")
def discover(request:Request):
    require_auth(request);return {"robots":guarded(s.wifi_devices, fresh_only=True)}
@router.post("/bluetooth/scan")
def bluetooth_scan(request:Request):
    require_auth(request)
    rows=guarded(s.bluetooth_devices)
    provisioning.remember_scan(rows)
    return {"devices":rows}
@router.post("/bluetooth/wifi/scan")
def bluetooth_wifi_scan(body:BLETarget,request:Request):
    require_auth(request)
    return guarded(provisioning.scan_wifi, body.address)
@router.post("/bluetooth/wifi/config")
def bluetooth_wifi_config(body:WiFiConfig,request:Request):
    require_auth(request)
    return guarded(provisioning.configure_wifi, body.address, body.ssid, body.bssid, body.password.get_secret_value())
@router.post("/connect")
def connect(body:Connect,request:Request):
    require_auth(request)
    try:ip=ipaddress.IPv4Address(body.ip)
    except ValueError:raise HTTPException(400,"IP phải là IPv4 hợp lệ")
    if not ip.is_private or ip.is_loopback or ip.is_unspecified or ip.is_link_local:
        raise HTTPException(400,"Chỉ kết nối robot qua IPv4 LAN riêng")
    ok,row=guarded(s.connect_robot_by_ip,str(ip),8800,body.name[:100])
    if not ok:
        cause=str(row.get("last_health_error") or "")
        if "TCP " in cause and "không phản hồi" in cause:
            explanation=(f"Không thể liên lạc với robot tại {ip}:8800. "
                         "Hãy kiểm tra robot đang bật, đúng IP và cùng mạng LAN.")
        elif "worker" in cause.lower() or "service" in cause.lower():
            explanation="Dịch vụ điều khiển Alpha Mini trên Windows chưa sẵn sàng. " + cause[:200]
        else:
            explanation=("Robot có thể đã nhận TCP nhưng SDK chưa hoàn tất kết nối. "
                         "Kiểm tra chế độ kết nối và ứng dụng khác đang điều khiển robot."
                         + (f" Chi tiết: {cause[:200]}" if cause else ""))
        return JSONResponse({"connected":False,"robot":row,"error":explanation},status_code=502)
    return {"connected":True,"robot":row}
@router.post("/robots/{rid}/disconnect")
def disconnect(rid:str,request:Request):
    require_auth(request);guarded(s._education_id,rid)
    return {"ok":guarded(s.disconnect_robot,rid)}
@router.get("/actions")
def actions(request:Request):
    require_auth(request)
    for row in guarded(s.robot_list):
        if row.get("connected"):
            slot=s._slot_for_robot(row["robot_id"])
            if slot:return {"actions":guarded(s.worker_request_at,slot["base_url"],"/api/actions",timeout=10).get("actions",[])}
    return {"actions":[]}
@router.post("/command")
def command(body:Command,request:Request):
    require_auth(request)
    # Require explicit, connected recipients; never implicitly broadcast.
    rows={r["robot_id"]:r for r in guarded(s.robot_list)}
    if any(not rows.get(r,{}).get("connected") for r in body.robot_ids):
        raise HTTPException(409,"Robot chưa kết nối")
    if any(s._education_busy(r) for r in body.robot_ids) and body.command not in {"stop_tts","stop","stop_action","stop_move"}:
        raise HTTPException(409,"Dừng chế độ nghe trước khi điều khiển")
    if body.direction and body.direction not in {"FORWARD","BACKWARD","LEFTWARD","RIGHTWARD"}:
        raise HTTPException(400,"Hướng không hợp lệ")
    if body.command not in {"","stop","stop_tts","stop_action","stop_move"}:
        raise HTTPException(400,"Lệnh không được hỗ trợ")
    if sum(bool(x) for x in (body.command,body.direction,body.text,body.action))!=1:
        raise HTTPException(400,"Chọn đúng một hành động")
    targets=list(dict.fromkeys(body.robot_ids))
    if body.command:
        # Stop only explicitly selected robots; pause queued actions so they
        # cannot immediately restart motion. TTS-only stop leaves queue alone.
        if body.command != "stop_tts":
            s._set_fleet_action_paused(True)
        endpoint="/api/stop-tts" if body.command=="stop_tts" else "/api/stop-all" if body.command=="stop" else "/api/stop-action"
        results=[]
        for rid in targets:
            try:
                if s._education_busy(rid):
                    s._assistant_stop(rid,wait=False)
                slot=s._slot_for_robot(rid,verify=False)
                if not slot:
                    results.append({"robot_id":rid,"ok":False,"error":"Robot chưa kết nối"});continue
                response=s.worker_request_at(slot["base_url"],endpoint,method="POST",payload={},timeout=6)
                results.append({"robot_id":rid,"ok":bool(response.get("ok")),"response":response})
            except Exception:
                results.append({"robot_id":rid,"ok":False,"error":"Chưa xác nhận dừng robot"})
    else:
        results=guarded(s.broadcast_robot_command,targets,body.model_dump())
    return {"ok":bool(results) and all(r.get("ok") for r in results),"results":results}
@router.get("/queue")
def queue_status(request:Request):
    require_auth(request);return s._fleet_action_queue_snapshot()
@router.post("/queue/pause")
def pause(request:Request):
    require_auth(request);return {"paused":s._set_fleet_action_paused(True)}
@router.post("/queue/resume")
def resume(request:Request):
    require_auth(request);return {"paused":s._set_fleet_action_paused(False)}
@router.post("/queue/remove")
def remove(body:Sequence,request:Request):
    require_auth(request);return {"ok":s._remove_pending_fleet_action(body.sequence)}
@router.post("/queue/reorder")
def reorder(body:Order,request:Request):
    require_auth(request);return {"sequence_order":guarded(s._reorder_pending_fleet_actions,body.sequence_order)}
@router.post("/robots/{rid}/volume")
def volume(rid:str,body:Volume,request:Request):
    require_auth(request);guarded(s._education_id,rid)
    slot=s._slot_for_robot(rid)
    if not slot:raise HTTPException(409,"Robot chưa kết nối")
    return guarded(s.worker_request_at,slot["base_url"],"/api/volume",method="POST",payload={"volume":body.volume},timeout=10)
@router.get("/education/state")
def state(request:Request,robot_id:str="web"):
    require_auth(request)
    value=guarded(s._education_state,guarded(s._education_id,robot_id))
    return study.state_payload(value) if _study(request) else value
@router.get("/education/history")
def history(request:Request,robot_id:str="web"):
    require_auth(request);e=s._education_session(guarded(s._education_id,robot_id))
    value=guarded(e.display_history)
    if not _study(request):
        return value
    messages=[]
    has_mixed_lookup=False
    for row in value.get("messages",[]):
        if not isinstance(row,dict) or row.get("role") not in {"user","assistant"}:
            continue
        turn=study.subset(row,("id","message_id","role","content","created_at","scope_choice","speech_available"))
        if turn["role"]=="user":
            text=str(turn.get("content") or "")
            technical=study.technical_request(text)
            safe=study.safe_lookup_from_mixed(text) if technical else None
            has_mixed_lookup=bool(safe)
            turn["content"]=((safe or "Yêu cầu ngoài nội dung học") if technical
                             else study.learner_text(text,fallback="Tin nhắn"))
        else:
            turn["content"]=study.learner_text(turn.get("content"),fallback=study.NO_ANSWER)
            if has_mixed_lookup and turn["content"] != study.NOTICE:
                turn["content"]+="\n\n"+study.MIXED_NOTICE
            has_mixed_lookup=False
        messages.append(turn)
    return {"session_id":value.get("session_id"),"messages":messages}
@router.get("/education/library")
def library(request:Request):
    require_auth(request)
    rows=api_ontology_library()
    if _study(request) and isinstance(rows,list):
        return [{**study.subset(x,("source_sha256",)),
                 "domain_name":study.learner_text(x.get("domain_name"),fallback="Thư viện"),
                 "filename":study.learner_text(x.get("filename") or x.get("source_filename"),fallback="Tài liệu học")}
                for x in rows if isinstance(x,dict)]
    return rows
@router.get("/education/units")
def available_units(request:Request,grade:int):
    require_auth(request)
    from src.robot.learning_scope import registered_units
    return {"grade":grade,"units":guarded(registered_units,grade)}

@router.post("/education/configure")
def configure(body:Scope,request:Request):
    require_auth(request);rid=guarded(s._education_id,body.robot_id);e=s._education_session(rid)
    with e.lock:
        if s._education_busy(rid):raise HTTPException(409,"Dừng nghe trước khi đổi phạm vi")
        payload=body.model_dump()
        if _study(request):
            if body.model_fields_set.intersection(study.TECH_SCOPE):
                raise HTTPException(403,study.NOTICE)
            payload.update({k:e.scope.get(k,True) for k in study.TECH_SCOPE})
        guarded(e.configure,payload)
        value=s._education_state(rid)
        return study.state_payload(value) if _study(request) else value
@router.post("/education/reset")
def reset(body:RobotId,request:Request):
    require_auth(request);rid=guarded(s._education_id,body.robot_id);e=s._education_session(rid)
    with e.lock:
        if s._education_busy(rid):raise HTTPException(409,"Dừng nghe trước khi đổi phiên")
        e.reset()
        value=s._education_state(rid)
        return study.state_payload(value) if _study(request) else value
@router.post("/education/browser-transcript")
async def browser_transcript(request:Request, mode: Literal["sentence", "english-word"] = "sentence"):
    """Explicit simulator-only preview: no robot, chat turn, or audio storage."""
    from starlette.concurrency import run_in_threadpool
    from src.robot.voice_runtime import PREVIEW_MAX_BYTES, transcribe_browser_pcm

    require_auth(request,"application/x-alphamini-pcm")
    try:
        size = int(request.headers.get("content-length", ""))
    except ValueError:
        size = 0
    limit = 6 * 32000 * 2 if mode == "english-word" else PREVIEW_MAX_BYTES
    if not 6400 <= size <= limit or size % 2:
        raise HTTPException(413,"Chỉ nói từ tiếng Anh, tối đa 6 giây." if mode == "english-word"
                            else "Âm thanh phải dài từ 0,1 đến 15 giây.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > size:
            raise HTTPException(413,"Âm thanh vượt kích thước cho phép.")
        data.extend(chunk)
    if len(data) != size:
        raise HTTPException(400,"Âm thanh không đầy đủ.")
    reference = {}
    if mode == "english-word":
        preview = await run_in_threadpool(guarded, transcribe_browser_pcm, bytes(data), "", english_word_only=True)
    else:
        from src.robot.asr_context import scoped_asr_hotwords
        from src.robot.browser_voice_context_v7 import (
            ambiguous_spoken_reference, resolve_reference, spoken_reference, take_snapshot,
        )
        e = s._education_session("web")
        def capture_voice_scope():
            with e.lock:
                scope = dict(e.scope)
                return scope, take_snapshot(e, scope)
        scope, snapshot = await run_in_threadpool(capture_voice_scope)
        hints = await run_in_threadpool(scoped_asr_hotwords, scope)
        preview = await run_in_threadpool(guarded, transcribe_browser_pcm, bytes(data), hints)
        spoken = preview.get("text") if preview.get("ok") else None
        facet = spoken_reference(spoken)
        ambiguous = "" if facet else ambiguous_spoken_reference(spoken)
        if facet or ambiguous:
            def current_voice_reference():
                with e.lock:
                    return resolve_reference(snapshot, getattr(e,"sid",None), dict(e.scope), facet or ambiguous)
            reference = await run_in_threadpool(current_voice_reference)
            if ambiguous and reference.get("state")=="verified":
                reference["state"]="confirm"

    transcript = str(preview.get("text") or "")[:3800]
    lexical = {}
    if mode == "sentence" and preview.get("ok"):
        from src.robot.asr_lexical_preview_v6 import infer_spoken_lexical_draft
        lexical = infer_spoken_lexical_draft(transcript, str(preview.get("mixed_candidate") or ""),
                                              str(preview.get("language") or ""))
        if lexical.get("suggested_text"):
            lexical["original_text"] = transcript
    return {"ok": bool(preview.get("ok")), "text": transcript,
            "language": str(preview.get("language") or ""), "audio_source": "browser_mic_pcm",
            **({"lexical_review": lexical} if lexical else {}),
            **({"voice_reference": reference} if reference else {}),
            "review_required": True,
            **({"mixed_candidate": str(preview.get("mixed_candidate"))[:40]} if preview.get("mixed_candidate") else {}),
            **({"mixed_original": str(preview.get("mixed_original"))[:380]} if preview.get("mixed_original") else {})}

@router.post("/education/chat")
def chat(body:TextQuestion,request:Request):
    require_auth(request);rid=guarded(s._education_id,body.robot_id);e=s._education_session(rid)
    with e.lock:
        if s._education_busy(rid):raise HTTPException(409,"Dừng nghe trước khi gửi text")
        slot=s._slot_for_robot(rid) if body.speak and rid!="web" else None
        if body.speak and slot is None:raise HTTPException(409,"Chưa kết nối robot")
        if rid!="web":
            s._assistant_update(rid,phase="thinking",voice_mode="text",last_user_text=body.question,
                                last_error=None,last_qa_seconds=None,last_tts_seconds=None,
                                last_tts_status=None,turn_started_at=s.time.time())
        qa_start=s.time.monotonic()
        try:
            result=guarded(e.ask,body.question)
        except Exception:
            if rid!="web":s._assistant_update(rid,phase="idle",last_error="Không hoàn thành QA.")
            raise
        _speech_proof(result["spoken_text"], result.get("spoken_telemetry") or {})
        has_vocabulary_audio=bool(result["spoken_text"])
        result["tts_status"]="not_requested" if has_vocabulary_audio else "display_only"
        result["tts_error"]=None
        if rid!="web":
            s._assistant_update(rid,phase="idle",education_session_id=e.sid,
                                last_spoken_text=result["spoken_text"],
                                last_qa_seconds=round(s.time.monotonic()-qa_start,2),
                                last_tts_status=result["tts_status"],last_tts_error=None)
        if body.speak and has_vocabulary_audio:
            result.update(_perform_education_tts(rid,slot,result["spoken_text"]))
        return study.turn_payload(result) if _study(request) else result


def _speech_proof(text: str, telemetry: dict) -> str:
    """Reject a mismatch between the Core speech projection and its SDK payload."""
    text = " ".join(str(text or "").split())
    claimed = str((telemetry or {}).get("spoken_sha256") or "")
    actual = hashlib.sha256(text.encode("utf-8")).hexdigest()
    allowed_speech_methods = {
        "vi_grounded_vocabulary_list", "vi_source_unit_vocabulary_only",
        "vi_grounded_glossary_meaning", "vi_grounded_headword_only",
    }
    is_screen_only=(not text and telemetry.get("method")=="vi_vocabulary_only_display"
                    and telemetry.get("speech_available") is False)
    valid_vocabulary_audio=(bool(text) and telemetry.get("speech_available") is True
                            and telemetry.get("method") in allowed_speech_methods)
    from src.audio_transcripts.library import COMMIT as AUDIO_TRANSCRIPT_COMMIT
    valid_transcript_audio = (
        bool(text) and telemetry.get("speech_available") is True
        and telemetry.get("method") == "source_verified_audio_transcript"
        and telemetry.get("speech_policy") == "verified_audio_transcript_only"
        and telemetry.get("source_commit") == AUDIO_TRANSCRIPT_COMMIT
        and telemetry.get("transcript_sha256") == actual
        and telemetry.get("language") == "en"
    )
    if (claimed != actual
            or not (is_screen_only and telemetry.get("speech_policy") == "vocabulary_only"
                    or valid_vocabulary_audio and telemetry.get("speech_policy") == "vocabulary_only"
                    or valid_transcript_audio)):
        raise HTTPException(409, "Lời nói không khớp nội dung từ vựng đã kiểm chứng")
    return actual


def _perform_education_tts(rid:str,slot:dict,text:str)->dict:
    """Distinguish a speech preview from an SDK-confirmed TTS command."""
    started=s.time.monotonic()
    status="error"
    reason=None
    s._assistant_update(rid,phase="speaking",last_tts_status="pending",last_tts_error=None)
    try:
        confirmed=s.speak_education_answer(slot,text,threading.Event())
        if confirmed:
            status="sdk_ack_confirmed"
        else:
            status="completion_unconfirmed"
            reason="SDK chưa xác nhận phát xong lời nói. Có thể robot từ chối hoặc bị gián đoạn; hãy thử Đọc lại."
            try:
                last=(s.worker_request_at(slot["base_url"],"/api/metrics",timeout=2).get("last_command") or {})
                if last.get("name")=="tts" and last.get("result") is False:
                    reason="SDK báo phát lời nói không thành công. Hãy bấm Đọc lại và kiểm tra âm lượng robot."
                elif last.get("name")=="tts" and last.get("error"):
                    reason="SDK phát âm thanh lỗi: "+str(last["error"])[:180]
            except Exception:
                pass
    except Exception as exc:
        reason="Không gửi được lời nói tới robot: "+str(exc)[:180]
    finally:
        s._assistant_update(rid,phase="idle",last_tts_status=status,
                            last_tts_error=reason,
                            last_tts_seconds=round(s.time.monotonic()-started,2))
    return {"tts_status":status,"tts_error":reason}


@router.post("/education/speak-last")
def speak_last(body:RobotId,request:Request):
    """Replay the last source-grounded speech without another QA query."""
    require_auth(request)
    rid=guarded(s._education_id,body.robot_id)
    if rid=="web":raise HTTPException(409,"Chọn robot đã kết nối để đọc thành tiếng")
    e=s._education_session(rid)
    with e.lock:
        if s._education_busy(rid):
            raise HTTPException(409,"Hãy dừng chế độ nghe trước khi đọc lại")
        slot=s._slot_for_robot(rid)
        if slot is None:raise HTTPException(409,"Robot chưa kết nối")
        snapshot=s._assistant_status(rid)
        text=str(snapshot.get("last_spoken_text") or "").strip()
        if not text or snapshot.get("education_session_id")!=e.sid:
            raise HTTPException(409,"Chưa có lời nói trong phiên học hiện tại để đọc lại")
        # Never replay an unverified old SDK cache. Recompute the CURRENT
        # vocabulary-only projection from the latest saved Core answer; a
        # grammar turn (including one cached by an older process) stays silent.
        history=guarded(e.history)
        if not isinstance(history,dict) or history.get("session_id")!=e.sid:
            raise HTTPException(409,"Phiên hội thoại đã thay đổi")
        saved=next((row for row in reversed(history.get("messages") or [])
                    if isinstance(row,dict) and row.get("role")=="assistant"),None)
        if saved is None:
            raise HTTPException(409,"Chưa có câu trả lời được kiểm chứng để phát lại")
        meta=saved.get("meta") if isinstance(saved.get("meta"),dict) else {}
        from src.robot.chat_presentation import speech_projection
        _,safe_text,telemetry=speech_projection(
            {**meta,"answer_text":str(saved.get("content") or "")})
        _speech_proof(safe_text,telemetry)
        if not safe_text or safe_text!=text:
            raise HTTPException(409,"Lời phát lại không thuộc từ vựng đã được kiểm chứng")
        value={"spoken_text":safe_text,**_perform_education_tts(rid,slot,safe_text)}
        return study.speech_payload(value) if _study(request) else value

def _saved_assistant_speech(e, message_id: int) -> tuple[str, dict]:
    """Read a verified assistant turn in THIS session; never accept client text."""
    history=guarded(e.history)
    if not isinstance(history,dict) or history.get("session_id")!=e.sid:
        raise HTTPException(409,"Phiên hội thoại đã thay đổi")
    question=""
    for message in history.get("messages") or []:
        if not isinstance(message,dict):
            continue
        if message.get("role")=="user":
            question=str(message.get("content") or "")
            continue
        if message.get("role")!="assistant":
            continue
        key=message.get("id",message.get("message_id"))
        if str(key)!=str(message_id):
            continue
        meta=message.get("meta") if isinstance(message.get("meta"),dict) else {}
        from src.robot.chat_presentation import speech_projection
        _,spoken,telemetry=speech_projection({**meta,"answer_text":str(message.get("content") or "")},question)
        if len(spoken)>3000:
            raise HTTPException(409,"Lời nói vượt độ dài được phép")
        return spoken,telemetry
    raise HTTPException(404,"Không tìm thấy câu trả lời trong hội thoại này")


@router.post("/education/preview-message")
def preview_message(body:ReplayChatMessage,request:Request):
    """Exact robot speech text, no device calls, no model calls, no TTS claim.

    Only the local 'web' education session is allowed in simulator mode.
    A saved assistant id must belong to its current Core chat session.
    """
    require_auth(request)
    rid=guarded(s._education_id,body.robot_id)
    if rid!="web":
        raise HTTPException(409,"Chế độ mô phỏng chỉ dùng phiên Web")
    e=s._education_session(rid)
    with e.lock:
        spoken,telemetry=_saved_assistant_speech(e,body.message_id)
        _speech_proof(spoken,telemetry)
        playable=bool(spoken)
        value={"robot_id":"web","session_id":e.sid,"message_id":body.message_id,
               "spoken_text":spoken,"spoken_telemetry":telemetry,
               "tts_status":"preview_only" if playable else "display_only",
               "delivery":"browser_simulation_only" if playable else "screen_only"}
        return study.speech_payload(value) if _study(request) else value


@router.post("/education/speak-message")
def speak_message(body:ReplayChatMessage,request:Request):
    """Read the selected saved assistant answer, not arbitrary client-supplied text.

    The core chat SQLite session is authoritative. The client supplies only a
    message id; old sessions, user messages and cross-robot ids cannot be
    replayed. No new QA/LLM query is issued on playback.
    """
    require_auth(request)
    rid=guarded(s._education_id,body.robot_id)
    if rid=="web":
        raise HTTPException(409,"Chọn robot Alpha Mini đã kết nối để robot đọc")
    e=s._education_session(rid)
    with e.lock:
        if s._education_busy(rid):
            raise HTTPException(409,"Dừng chế độ nghe trước khi robot đọc lại")
        slot=s._slot_for_robot(rid)
        if slot is None:
            raise HTTPException(409,"Robot chưa kết nối")
        # Reuse the EXACT short Vietnamese projection used in live QA and
        # browser previews. Replaying must not replace source-verified speech
        # with the complete screen answer or make a new LLM/KB request.
        spoken,_telemetry=_saved_assistant_speech(e,body.message_id)
        _speech_proof(spoken,_telemetry)
        if not spoken:
            return {"spoken_text":"","message_id":body.message_id,
                    "tts_status":"display_only","tts_error":None}
        s._assistant_update(rid,education_session_id=e.sid,last_spoken_text=spoken)
        value={"spoken_text":spoken,"message_id":body.message_id,
               **_perform_education_tts(rid,slot,spoken)}
        return study.speech_payload(value) if _study(request) else value


@router.post("/robots/{rid}/assistant/start")
def voice_start(rid:str,request:Request,body:VoiceOptions=VoiceOptions()):
    require_auth(request);guarded(s._education_id,rid)
    if rid=="web":raise HTTPException(409,"Chưa chọn robot")
    if not s._education_session(rid).lesson_ready():
        raise HTTPException(409,"Giáo viên chưa chọn khối lớp hoặc bài học cho robot")
    value=guarded(s._assistant_start,rid,language=body.language,review=body.review,listen_seconds=body.listen_seconds)
    return {"ok":True} if _study(request) else value
@router.post("/robots/{rid}/assistant/listen-once")
def voice_listen_once(rid:str,request:Request,body:VoiceOptions=VoiceOptions()):
    require_auth(request);guarded(s._education_id,rid)
    if rid=="web":raise HTTPException(409,"Chưa chọn robot")
    if not s._education_session(rid).lesson_ready():
        raise HTTPException(409,"Giáo viên chưa chọn khối lớp hoặc bài học cho robot")
    value=guarded(s._assistant_start,rid,direct=True,language=body.language,review=body.review,listen_seconds=body.listen_seconds)
    return {"ok":True} if _study(request) else value
@router.post("/robots/{rid}/assistant/stop")
def voice_stop(rid:str,request:Request):
    require_auth(request);guarded(s._education_id,rid)
    if rid=="web":raise HTTPException(409,"Chưa chọn robot")
    value=guarded(s._assistant_stop,rid)
    return {"ok":True} if _study(request) else value
@router.get("/listening/tracks")
def tracks(request:Request):
    require_auth(request)
    return {"tracks":[dict(track_id=k,grade=v["grade"],name="Đề ôn HK2 – Lớp "+str(v["grade"]),available=(s.LISTENING_DIR/v["filename"]).is_file(),duration_seconds=v["duration_seconds"]) for k,v in s.LISTENING_TRACKS.items()]}
# Text transcript library is independent of the 5 offline MP3 samples.
# The browser fetches a SHA-checked transcript only when a Track is selected;
# scrolling/filtering exposes names and PDF-source metadata, not full TXT.
class TranscriptPlayback(BaseModel):
    track_id:str=Field(min_length=3,max_length=120)

@router.get("/listening/transcripts")
def transcript_library(request:Request, grade:int|None=None,volume:int|None=None,
                       section_kind:str|None=None,section_number:int|None=None,
                       track_no:int|None=None,page:int=1,page_size:int=24):
    require_auth(request)
    from src.audio_transcripts.verified_catalog import listing
    return guarded(listing,grade=grade,volume=volume,section_kind=section_kind,
                   section_number=section_number,track_no=track_no,
                   page=page,page_size=page_size)

@router.get("/listening/transcripts/{track_id}")
def transcript_detail(track_id:str,request:Request):
    require_auth(request)
    from src.audio_transcripts.verified_catalog import open_track
    try:
        return open_track(track_id)
    except KeyError:
        raise HTTPException(404,"Track TXT không tồn tại")
    except (OSError,ValueError,UnicodeError):
        raise HTTPException(409,"Track TXT chưa vượt qua kiểm tra SHA-256/nguồn")

@router.post("/robots/{rid}/listening/speak-transcript")
def speak_transcript(rid:str,body:TranscriptPlayback,request:Request):
    """Explicit, robot-bound TTS of exactly the registered UTF-8 TXT.

    No user text/URL is accepted, and no robot connects implicitly.
    """
    require_auth(request)
    rid=guarded(s._education_id,rid)
    if rid=="web":
        raise HTTPException(409,"Hãy kết nối Alpha Mini trước khi phát TTS robot")
    if s._education_busy(rid):
        raise HTTPException(409,"Dừng chế độ nghe trước khi robot đọc bài")
    slot=s._slot_for_robot(rid)
    if slot is None:
        raise HTTPException(409,"Robot chưa kết nối SDK")
    from src.audio_transcripts.verified_catalog import open_track
    try:
        payload=open_track(body.track_id)
    except KeyError:
        raise HTTPException(404,"Track TXT không tồn tại")
    except (OSError,ValueError,UnicodeError):
        raise HTTPException(409,"TXT không khớp mã SHA-256 nguồn")
    text=" ".join(payload["transcript"].split())
    if not text:
        raise HTTPException(409,"TXT không có nội dung để đọc")
    if len(text)>4800:
        raise HTTPException(
            413,"Track dài hơn 4.800 ký tự; hãy nghe đầy đủ bằng TTS máy tính. "
                "Không gửi bài quá dài vào một lượt TTS robot."
        )
    # Existing TTS implementation segments/awaits SDK ACK before next chunk.
    # The response never claims an acoustic success without an SDK report.
    outcome=_perform_education_tts(rid,slot,text)
    return {
        "track_id":body.track_id,"source_sha256":payload["transcript_sha256"],
        "source_commit":payload["source_commit"],
        "sent_chars":len(text),**outcome,
    }

@router.get("/listening/preview/{track_id}")
def preview(track_id:str,request:Request):
    require_auth(request)
    track=s.LISTENING_TRACKS.get(track_id)
    if not track or not (s.LISTENING_DIR/track["filename"]).is_file():raise HTTPException(404,"Chưa có MP3")
    return FileResponse(s.LISTENING_DIR/track["filename"],media_type="audio/mpeg")
@router.post("/robots/{rid}/listening/play")
def play(rid:str,body:Track,request:Request):
    require_auth(request);guarded(s._education_id,rid)
    track=s.LISTENING_TRACKS.get(body.track_id)
    if not track or not (s.LISTENING_DIR/track["filename"]).is_file():raise HTTPException(404,"Chưa có MP3")
    # The Base is intentionally loopback-only. LAN media transport is a separate,
    # explicit hardware configuration, not a second web UI.
    raise HTTPException(503,"Cần cấu hình đường truyền audio LAN tin cậy trước khi phát trên robot")
@router.post("/robots/{rid}/listening/stop")
def stop_audio(rid:str,request:Request):
    require_auth(request);guarded(s._education_id,rid)
    slot=s._slot_for_robot(rid)
    if not slot:raise HTTPException(409,"Robot chưa kết nối")
    return guarded(s.worker_request_at,slot["base_url"],"/api/audio/stop",method="POST",payload={},timeout=8)
