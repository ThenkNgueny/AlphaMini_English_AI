"""Canonical, bounded listening tools shared by Chat, robot, and MCP.
Only registered recordings are resolved; never invent a URL or a Track.
"""
from __future__ import annotations

import re
from typing import Any
from .library import catalog, entry_by_id, verified_transcript
from .recording_catalog import _load, info, open_recording
from src.question_answering.semantic_facets_v3 import fold

ID_PATTERN = r"gs-\d{2}-(?:unit|review|starter)-\d+-track-\d+"
_ID = re.compile(r"^" + ID_PATTERN + r"$")
_AUDIO = re.compile(r"\b(?:bai nghe|doan nghe|ban thu|audio|recording|listening|track|mp3)\b")
_ACTION = re.compile(r"\b(?:phat|mo|bat|play|listen to|muon nghe|cho(?:\s+(?:em|minh|toi|ban))?\s+nghe)\b|^nghe\s+(?:bai|track|audio|mp3|ban thu)\b")
# Not a vocabulary pronunciation or a question about how to use the feature.
_NEG = re.compile(r"\b(?:lam sao|cach nao|tai sao|co the nao|co phat duoc khong|how (?:do|to)|what is)\b")

def is_play_request(question: str) -> bool:
    q=fold(question)
    return bool(q and _AUDIO.search(q) and _ACTION.search(q) and not _NEG.search(q)
                and not re.search(r"\b(?:phien am|kiem tra phat am|cham phat am|pronunciation score)\b",q))

def volume_for(e):
    g=e["grade"]
    if g not in (3,4,5,6):return None
    if e["section_kind"]=="starter":return 1
    if e["section_kind"]=="review":return 1 if e["section_number"]<=2 else 2
    return 1 if e["section_number"]<=(6 if g==6 else 10) else 2

def _header_labels(entry):
    # These are spoken TXT header labels, not PDF page evidence.
    t=fold(verified_transcript(entry))[:250]
    return {k:int(m.group(1)) for k,p in (
        ("page",r"\bpage\s*(\d{1,3})\b"),
        ("lesson",r"\blesson\s*(\d{1,2})\b"),
        ("activity",r"\bactivity\s*(\d{1,2})\b")) if (m:=re.search(p,t))}

def label(e):
    kind={"unit":"Unit","review":"Review","starter":"Starter"}[e["section_kind"]]
    sec=f"{kind} {e['section_number']}" if e["section_number"] not in (None,0) else kind
    return f"Lớp {e['grade']} · {sec} · Track {e['track_number']}"

def _row(e,records):
    return {"track_id":e["id"],"grade":e["grade"],"volume":volume_for(e),"section_kind":e["section_kind"],
            "section_number":e["section_number"],"track":e["track_number"],"label":label(e),
            "audio_available":bool(info(e,records))}

def _integer(value,lo,hi):
    return value is None or (type(value) is int and lo<=value<=hi)

def find_listening(*,grade:int|None=None,volume:int|None=None,section_kind:str|None=None,
                   section_number:int|None=None,track:int|None=None,page:int|None=None,
                   lesson:int|None=None,activity:int|None=None,limit:int=30):
    if not all((_integer(grade,1,12),_integer(volume,1,2),_integer(section_number,0,30),
                _integer(track,0,9999),_integer(page,1,300),_integer(lesson,1,10),
                _integer(activity,1,40))) or section_kind not in (None,"unit","review","starter"):
        return {"status":"clarify","message":"Hãy chọn lớp, Unit/Review và số Track hợp lệ.","candidates":[]}
    if grade is None:
        return {"status":"clarify","message":"Em muốn nghe bài của lớp mấy?","candidates":[]}
    if volume is not None and grade not in (3,4,5,6):
        return {"status":"clarify","message":"Lớp này không dùng bộ lọc tập 1/2 trong kho nghe.","candidates":[]}
    if section_number is not None and section_kind is None:
        return {"status":"clarify","message":"Số phần này là Unit hay Review?","candidates":[]}
    if grade is not None and not any(x is not None for x in (section_kind,track,page,lesson,activity)):
        return {"status":"clarify","message":"Em muốn nghe Unit, Review hay Track nào?","candidates":[]}
    matches=[e for e in catalog() if e["grade"]==grade
             and (volume is None or volume_for(e)==volume)
             and (section_kind is None or e["section_kind"]==section_kind)
             and (section_number is None or e["section_number"]==section_number)
             and (track is None or e["track_number"]==track)]
    extra={k:v for k,v in (("page",page),("lesson",lesson),("activity",activity)) if v is not None}
    if extra:
        chosen=[]
        for e in matches:
            try:labels=_header_labels(e)
            except (ValueError,OSError,UnicodeError,KeyError):continue
            if all(labels.get(k)==v for k,v in extra.items()):chosen.append(e)
        matches=chosen
    records=_load()
    matches.sort(key=lambda e:(e["section_kind"],e["section_number"] or 0,e["track_number"]))
    rows=[_row(e,records) for e in matches[:max(1,min(limit,40))]]
    if not matches:return {"status":"not_found","message":"Không có Track đúng phạm vi đã chọn.","candidates":[]}
    if len(matches)!=1:
        return {"status":"clarify","message":"Có nhiều bài phù hợp. Hãy chọn đúng Track:\n"+"\n".join("- "+r["label"] for r in rows),
                "total":len(matches),"candidates":rows}
    return {"status":"selected","message":rows[0]["label"],"total":1,"candidates":rows}

def prepare_playback(track_id:str):
    if not isinstance(track_id,str) or not _ID.fullmatch(track_id):
        return {"status":"not_found","message":"Mã Track không hợp lệ."}
    try:e=entry_by_id(track_id)
    except KeyError:return {"status":"not_found","message":"Không có Track này trong kho."}
    try:
        path=open_recording(track_id)
        # The TXT and recording must be tied to the pinned catalog, not a guess.
        verified_transcript(e)
    except KeyError:
        return {"status":"no_mp3","track_id":track_id,"label":label(e),
                "message":label(e)+" chưa có MP3 đã xác minh. Có thể chọn đọc TXT hoặc nghe bản gốc trên Học Liệu."}
    except (OSError,ValueError,UnicodeError):
        return {"status":"integrity_error","track_id":track_id,"label":label(e),"message":"MP3 chưa vượt qua kiểm tra nguồn. Không phát."}
    rec=info(e)
    if not rec:return {"status":"integrity_error","message":"MP3 không còn trong danh mục."}
    return {"status":"ready","action":"play_audio","track_id":track_id,"label":label(e),
            "grade":e["grade"],"volume":volume_for(e),"section_kind":e["section_kind"],
            "section_number":e["section_number"],"track":e["track_number"],
            "preview_url":"/api/robot/listening/preview/"+track_id,
            "sha256":rec["sha256"],"verification":"asr_header_match",
            "message":"Đã tìm đúng "+label(e)+". Bản thu sẵn sàng phát."}

def checked_descriptor(value):
    """Re-resolve the id before any robot execution. Caller-supplied URL ignored."""
    if not isinstance(value,dict) or value.get("status")!="ready":return None
    result=prepare_playback(value.get("track_id"))
    if result.get("status")!="ready" or value.get("sha256")!=result["sha256"]:return None
    return result

def _normalize_slots(q):
    # Conservative number normalization after the explicit school-audio labels.
    from src.robot.spoken_numbers import _consume
    q=fold(q)
    labels=re.compile(r"\b(?:lop|grade|unit|review|on tap|track|tap|volume|page|trang|lesson|activity|hoat dong)\b\s+")
    for m in reversed(list(labels.finditer(q))):
        hit=_consume(q,m.end(),True)
        if hit:
            number,end=hit;q=q[:m.end()]+str(number)+q[end:]
    return q

def resolve_text(question:str,grade_scope=None,unit_scope=None):
    if not is_play_request(question):return None
    q=_normalize_slots(question)
    # Each field must be explicitly unique or inherited from locked scope.
    def pick(pattern):
        v={int(x) for x in re.findall(pattern,q)}
        return (next(iter(v)) if len(v)==1 else None,len(v)>1)
    g,gx=pick(r"\b(?:lop|grade)\s*(\d{1,2})\b")
    v,vx=pick(r"\b(?:tap|volume)\s*(\d{1,2})\b")
    u,ux=pick(r"\bunit\s*(\d{1,2})\b")
    r,rx=pick(r"\b(?:review|on tap)\s*(\d{1,2})\b")
    t,tx=pick(r"\btrack\s*(\d{1,4})\b")
    p,px=pick(r"\b(?:page|trang)\s*(\d{1,3})\b")
    l,lx=pick(r"\blesson\s*(\d{1,2})\b")
    a,ax=pick(r"\b(?:activity|hoat dong|bai tap)\s*(\d{1,2})\b")
    starter=bool(re.search(r"\bstarter\b",q))
    if any((gx,vx,ux,rx,tx,px,lx,ax)) or sum(x is not None for x in (u,r))+int(starter)>1:
        return {"status":"clarify","message":"Hãy chọn một lớp, một Unit/Review và một Track mỗi lượt.","candidates":[]}
    if grade_scope is not None and g is not None and g!=grade_scope:
        return {"status":"clarify","message":f"Đang học lớp {grade_scope}. Hãy đổi lớp trước khi phát bài của lớp {g}.","candidates":[]}
    if unit_scope is not None and (r is not None or starter or (u is not None and u!=unit_scope)):
        return {"status":"clarify","message":f"Đang khóa Unit {unit_scope}. Hãy chuyển bài học trước.","candidates":[]}
    g=g if g is not None else grade_scope
    u=u if u is not None else unit_scope
    k,n=("starter",0) if starter else ("review",r) if r is not None else ("unit",u) if u is not None else (None,None)
    # Starter may use null or zero; select its kind, not an inferred ordinal.
    found=find_listening(grade=g,volume=v,section_kind=k,section_number=None if starter else n,track=t,page=p,lesson=l,activity=a)
    if found["status"]=="selected":return prepare_playback(found["candidates"][0]["track_id"])
    return found
