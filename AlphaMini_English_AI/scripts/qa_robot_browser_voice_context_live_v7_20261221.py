"""Exercise real loopback Whisper with isolated local Chat DB and synthetic audio."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json,subprocess
from fastapi.testclient import TestClient
from src.robot import education_client
from src.web import db,routes_robot
from src.web.app import app
from src.kb.fuseki_client import FusekiClient

DIR=Path(".runtime/qa_voice_reference_v7_20261221")
OUT=Path("data/reports/qa/alpha_mixed_voice_context_v7_live_20261221.json")
def wav(name):
 return subprocess.check_output(["ffmpeg","-v","error","-i",str(DIR/(name+".wav")),
                                "-f","s16le","-ac","1","-ar","32000","-"])
def main():
  def fail(*a,**kw):raise AssertionError("no hardware or publication")
  results=[]
  session=education_client.Session(require_lesson_scope=True)
  with TemporaryDirectory(prefix="qa-alpha-vctx-") as tmp,patch.object(db,"DEFAULT_DB_PATH",Path(tmp)/"context.sqlite"),patch.object(routes_robot.s,"start_runtime"),patch.object(routes_robot.s,"_auth_required",return_value=False),patch.object(routes_robot.s,"_education_busy",return_value=False),patch.object(routes_robot.s,"_education_session",return_value=session),patch.object(routes_robot,"_perform_education_tts",side_effect=fail),patch.object(FusekiClient,"update",side_effect=fail),patch.object(FusekiClient,"upload_turtle",side_effect=fail),TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as c:
    def configure(**changes):
      base=dict(robot_id="web",grade_scope=1,unit_scope=1,kb_enabled=True,rag_enabled=True,ollama_enabled=False)
      r=c.post("/api/robot/education/configure",json=dict(base,**changes))
      assert r.status_code==200,r.text
    def ask(question):
      r=c.post("/api/robot/education/chat",json=dict(robot_id="web",question=question,speak=False))
      assert r.status_code==200,r.text
      return r.json()
    def preview(label,pcm,expected,facet=None,confirm=False,expected_state='verified'):
      old=db.list_recent_chat_messages(session.sid)
      r=c.post("/api/robot/education/browser-transcript",content=pcm,headers={"Content-Type":"application/x-alphamini-pcm"})
      assert r.status_code==200,r.text
      d=r.json(); ref=d.get("voice_reference") or {}
      untouched=old==db.list_recent_chat_messages(session.sid)
      correct=(ref.get("word")==expected and ref.get("facet")==facet and ref.get("state")==expected_state) if expected else not ref.get("word")
      row=dict(case=label,ok=bool(correct and untouched and d["review_required"]),pure_preview=untouched,
               text=d["text"],word=ref.get("word"),facet=ref.get("facet"),state=ref.get("state"),draft=ref.get("suggested_text"))
      if confirm and row["ok"]:
        answered=ask(ref["suggested_text"])
        row["source_ok"]=any((p.get("raw") or {}).get("word")==expected for p in (answered.get("evidence") or []))
        row["answer_matches"]="/baɪk/" in answered.get("answer_text","")
        row["ok"]=row["ok"] and row["source_ok"] and row["answer_matches"]
      results.append(row)
      print(json.dumps(row,ensure_ascii=False),flush=True)
    configure()
    assert "xe đạp" in ask("Từ bike có nghĩa là gì?")["answer_text"]
    preview("explicit-reference-reads-bike",wav("voice-ref-read"),"bike","pronunciation",True)
    preview("explicit-reference-asks-for-ipa",wav("voice-ref-ipa"),"bike","pronunciation")
    preview("bare-followup-does-not-assume-bike",wav("voice-ref-ambiguous"),None)
    preview("new-explicit-book-not-overridden",
            Path(".runtime/mixed_slot_20261221/natural_natural.pcm").read_bytes(),None)
    assert "quả bóng" in ask("Từ ball có nghĩa là gì?")["answer_text"]
    preview("new-word-replaces-old-context-with-confirmation",wav("voice-ref-meaning"),
            "ball","meaning",expected_state="confirm")
    configure(unit_scope=2)
    preview("unit-change-cannot-leak-ball",wav("voice-ref-read"),None)
    configure(grade_scope=2,unit_scope=1)
    preview("grade-change-cannot-leak-ball",wav("voice-ref-read"),None)
  OUT.write_text(json.dumps(dict(passed=sum(x["ok"] for x in results),total=len(results),rows=results),
                            ensure_ascii=False,indent=2)+chr(10),encoding="utf8")
  print("SUMMARY",sum(x["ok"] for x in results),len(results),flush=True)

if __name__=="__main__":main()
