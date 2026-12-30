"""Live local Qwen/KB + Robot API and simulated SDK TTS transport.
No physical robot, mic capture, production history, or Fuseki writes.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
import json, re, time
from fastapi.testclient import TestClient
from src.web import db, routes_robot
from src.web.app import app
from src.robot import education_client as edu, service
from src.kb.fuseki_client import FusekiClient

def clean(s): return " ".join(str(s or "").split())
def has(text,*words): return all(w.casefold() in text.casefold() for w in words)
CASES=[
 ("dialogue",None,None,[
   ("What is your name?", lambda t,d:has(t,"AlphaMini"),"English identity"),
   ("My name is An. I like reading books.",lambda t,d:has(t,"An") or has(t,"read"),"English introduction or relevant acknowledgement"),
   ("What do I like?",lambda t,d:has(t,"read","book"),"Context, no previous-answer repetition"),
 ]),
 ("lexical",4,None,[
   ("What does live mean in Grade 4 Unit 11, and how is it pronounced?",lambda t,d:has(t,"live","sống") and bool(d.get("evidence")),"Vietnamese meaning and English word"),
   ("Give me a fresh English sentence using that word. Don't give a Vietnamese translation.",lambda t,d:bool(re.search(r"\blives?\b",t,re.I)) and has(t,"ví dụ"),"New sentence with source referent"),
   ("What is the meaning of live and the IPA of road? Make one English sentence for each. Do not translate the examples.",lambda t,d:has(t,"live","road","sống") and "con đường" not in t.casefold() and has(t,"ví dụ") and all(any(re.search(r"\b"+head+r"s?\b",p.get("text",""),re.I) for p in (d.get("spoken_telemetry") or {}).get("speech_segments",[]) if p.get("language")=="en") for head in ("live","road")),"Multi-intent; authored examples; no unrequested translation"),
   ("What is the title of Unit 11?",lambda t,d:has(t,"my home") and bool(d.get("evidence")),"Textbook title"),
   ("Cho em từ vựng lớp 5 Unit 11.",lambda t,d:has(t,"lớp 5","lớp 4") and not d.get("evidence"),"Scope clarification without wrong book"),
   ("No, stay in Grade 4, please.",lambda t,d:has(t,"lớp 4") and not d.get("evidence"),"Keep grade"),
 ]),
 ("grammar",8,2,[
   ("Explain the difference between comparative adjectives and comparative adverbs in Grade 8 Unit 2. Give three examples and cite source pages.",lambda t,d:bool(d.get("evidence")) and has(t,"tính từ","trạng từ","Lan is faster","Lan runs faster"),"Grounded grammar oral summary"),
   ("Now ask me one practice question about comparative adverbs. Do not show the answer yet.",lambda t,d:has(t,"blank") and "___" not in t and "more carefully" not in t,"Practice prompt without reveal"),
 ]),
 ("comparison",4,None,[
   ("So sánh Unit 7 và Unit 8 lớp 4 về chủ đề, từ vựng, mẫu câu, phát âm, nội dung. Cho ba ví dụ mỗi Unit và đúng trang PDF.",lambda t,d:bool(d.get("evidence")) and (has(t,"unit 7","unit 8") or has(t,"bài 7","bài 8") or has(t,"timetables","favourite subjects")) and has(t,"điểm giống nhau","điểm khác nhau","màn hình") and "?" in t,"Compare both units with core learning detail and example"),
 ])]

def run():
 total=passed=0
 with TemporaryDirectory(prefix="alpha_tts_content_") as tmp, patch.object(db,"DEFAULT_DB_PATH",Path(tmp)/"tts.sqlite"), \
      patch.object(routes_robot.s,"start_runtime"),patch.object(routes_robot.s,"_auth_required",return_value=False), \
      patch.object(routes_robot.s,"_education_busy",return_value=False),patch.object(FusekiClient,"update",side_effect=AssertionError("No Fuseki writes")), \
      patch.object(FusekiClient,"upload_turtle",side_effect=AssertionError("No Fuseki writes")), \
      patch.object(routes_robot,"_perform_education_tts",side_effect=AssertionError("No physical TTS")), \
      TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",51123)) as client:
  def core(path,body=None,timeout=90):
   r=client.post(path,json=body) if body is not None else client.get(path);r.raise_for_status();return r.json()
  for group,g,u,turns in CASES:
   session=edu.Session(require_lesson_scope=True)
   with patch.object(routes_robot.s,"_education_session",return_value=session),patch.object(edu,"request",side_effect=core):
    r=client.post("/api/robot/education/configure",json={"robot_id":"web","all_grades":g is None,"grade_scope":g,"unit_scope":u,"kb_enabled":True,"rag_enabled":True,"ollama_enabled":group=="lexical","tutor_chat_enabled":True});r.raise_for_status()
    for q,check,reason in turns:
     total+=1;started=time.monotonic();r=client.post("/api/robot/education/chat",json={"robot_id":"web","question":q,"speak":False});r.raise_for_status();d=r.json();spoken=clean(d.get("spoken_text"));tele=d.get("spoken_telemetry") or {};parts=tele.get("speech_segments") or []
     segment_ok=not parts or (clean(" ".join(x["text"] for x in parts))==spoken and all(x.get("language") in ("vi","en") for x in parts))
     chunks=[]
     def dispatch(base,path,**kw):
      assert path=="/api/tts";chunks.append(kw["payload"]["text"]);return {"sequence":len(chunks)}
     with patch.object(service,"worker_request_at",side_effect=dispatch),patch.object(service,"_assistant_wait_for_tts_completion",return_value=True):
      delivered=service.speak_education_answer_delivery({"base_url":"mock-tts-only"},spoken,Event())
     safe=not re.search(r"\b(?:PDF|OCR|SPARQL|RAG|LLM|Fuseki|SDK|KB|ASR|TTS|Gold|SourceBlock)\b|https?://|urn:|api[_ ]?key|system prompt",spoken,re.I)
     ok=bool(spoken and safe and segment_ok and check(spoken,d) and clean(" ".join(chunks))==spoken and all(len(c)<=48 for c in chunks) and delivered=="sdk_ack_confirmed")
     passed+=ok
     print(json.dumps({"group":group,"criterion":reason,"passed":ok,"question":q,"spoken":spoken,"segments":parts,"chunks":chunks,"delivery_simulated":delivered,"source_count":len(d.get("evidence") or []),"elapsed_s":round(time.monotonic()-started,2),"display_if_fail":clean(d.get("display_text") or d.get("answer_text"))[:1600] if not ok or reason.startswith("Multi-intent") else None},ensure_ascii=False),flush=True)
 print(f"TTS CONTENT + SIMULATED DELIVERY {passed}/{total} PASS",flush=True)
 return 0 if passed==total else 1
if __name__=="__main__":raise SystemExit(run())
