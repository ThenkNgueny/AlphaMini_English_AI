"""Exact learner QA replay; use isolated local history and no physical robot."""
import json, os, uuid, re
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from fastapi.testclient import TestClient
from src.robot import education_client
from src.web import db,routes_robot
from src.web.app import app

CASES=[
 (5,None,("Cho tui 3 từ vựng lớp 5, mỗi từ cho 1 câu tiếng Anh có chứa đúng từ đó và ghi trang PDF.",)),
 (1,1,("Cho em meaning và IPA của book và bike trong Unit 1 lớp 1. Tách riêng từng từ và ghi nguồn.",)),
 (None,None,("Trong lớp 11 tập 1, “manage” ở Unit 7 và Unit 8 khác nghĩa thế nào? Cho IPA và dẫn nguồn từng nghĩa.",)),
 (None,None,("Unit 1 lớp 9 tập 1 tên gì? Trích 1 câu hỏi tiếng Anh hoàn chỉnh từ Unit đó, dịch nghĩa và ghi trang PDF.",)),
 (None,None,("Lớp 5 có tổng cộng bao nhiêu Unit? Tách số lượng theo từng tập rồi cho biết Unit 11 nằm ở tập nào.",)),
 (1,1,("Từ bike trong Unit 1 lớp 1 nghĩa là gì?","Dạ cảm ơn ạ.","Từ đó đọc thế nào?","Còn book nghĩa là gì, đọc thế nào?")),
 (3,None,("Unit 11 lớp 4 tên gì và từ live trong bài có nghĩa gì?","Chuyển sang lớp 4.","Unit 11 lớp 4 tên gì và từ live trong bài có nghĩa gì?")),
 (None,None,("Nghĩa và IPA của city đã được người duyệt độc lập xác nhận chưa? Có trong kho thì có tính là Gold không?",)),
]

def passes(row):
 a=row["answer"].casefold()
 cite=[x.get("raw") or x for x in row["evidence"]]
 n,j=row["case"],row["turn"]
 def has(*parts): return all(p.casefold() in a for p in parts)
 def proof(g,u,page=None):
  return [x for x in cite if str(x.get("grade"))==str(g)
          and str(x.get("unit_number") or x.get("unit"))==str(u)
          and (page is None or str(x.get("page") or x.get("pdf_page"))==str(page))
          and (x.get("block") or x.get("source_block_ids"))]
 if row["status"]!=200 or row["error"] or "word sense" in a or "sourceblock" in a:
  return False
 if n==1:
  items=re.findall(r"(?m)^\d+\. \*\*([^*\n]+)\*\*\s*\n\s*-\s+([^\n]+)",a)
  return len(items)==3 and len({w for w,_ in items})==3 and all(
      re.search(r"(?<!\w)"+re.escape(w)+r"(?!\w)",sent)
      and re.search(r"pdf trang \d+",sent) for w,sent in items) and bool(cite)
 if n==2:
  return (has("book","quyển sách","/bʊk/","bike","xe đạp","/baɪk/")
          and "quả bóng" not in a and len(proof(1,1,74))>=2)
 if n==3:
  return (has("unit 7","unit 8","cố gắng","quản lí","/ˈmænɪdʒ/","pdf 130")
          and bool(proof(11,7,130)) and bool(proof(11,8,130))
          and not {x.get("block") for x in proof(11,7,130)} & {x.get("block") for x in proof(11,8,130)})
 if n==4:
  return has("local community","who can you see in the pictures?","bạn có thể nhìn thấy ai","pdf 15") and bool(proof(9,1,15))
 if n==5:
  return has("20 unit","tập 1: 10 unit","tập 2: 10 unit","unit 11","family time") and bool(proof(5,11))
 if n==6:
  if j==1: return row["route"]=="local_tutor_conversation" and has("không có gì") and not cite
  if j==3: return has("book","quyển sách","/bʊk/") and "xe đạp" not in a
  return has("bike","/baɪk/") and "quyển sách" not in a
 if n==7:
  if j==0: return row["route"]=="learning_grade_conflict" and has("chuyển sang lớp 4","chưa đổi lớp") and not cite
  if j==1: return row["route"]=="learning_scope_selected" and has("đã chọn lớp 4")
  return has("my home","live","sống","/lɪv/","pdf 76") and bool(proof(4,11,76))
 return row["route"]=="lexical_review_status_no_attestation" and has("chưa xác minh","độc lập") and not cite


def run():
 rows=[]
 def never(*a,**kw): raise AssertionError("No physical robot")
 with TemporaryDirectory() as td, patch.object(db,"DEFAULT_DB_PATH",Path(td)/"qa.sqlite"), patch.object(routes_robot.s,"start_runtime"), patch.object(routes_robot.s,"_auth_required",return_value=False), patch.object(routes_robot.s,"_education_busy",return_value=False), patch.object(routes_robot,"_perform_education_tts",side_effect=never), TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as c:
  for i,(g,u,turns) in enumerate(CASES,1):
   if str(i) not in os.getenv("ALPHA_CASES","12345678"): continue
   for target in ("nlp","robot"):
    for label,kb,rag in (("mixed",True,True),("kb",True,False),("rag",False,True)):
     if label not in os.getenv("ALPHA_MODES","mixed").split(","): continue
     scope=dict(grade_scope=g,unit_scope=u,kb_enabled=kb,rag_enabled=rag,ollama_enabled=False)
     sid=uuid.uuid4().hex
     robot=education_client.Session(require_lesson_scope=True)
     with patch.object(routes_robot.s,"_education_session",return_value=robot):
      if target=="robot":
       rc=c.post("/api/robot/education/configure",json=dict(robot_id="web",all_grades=g is None,**scope))
       assert rc.is_success,rc.text
      for j,q in enumerate(turns):
       if target=="nlp":
        if i==7 and j==2:scope['grade_scope']=4
        re=c.post("/api/chat",json=dict(session_id=sid,question=q,use_qwen3=False,**scope))
       else:
        re=c.post("/api/robot/education/chat",json=dict(robot_id="web",question=q,speak=False))
       d=re.json(); a=d.get("answer_text") or d.get("display_text") or ""
       rows.append(dict(case=i,turn=j,target=target,mode=label,status=re.status_code,route=d.get("route"),error=d.get("error"),answer=a,evidence=d.get("evidence") or []))
       print(i,j,target,label,re.status_code,d.get("route"),d.get("error"),a[:430].replace("\n"," | "),flush=True)
 out=Path(os.getenv("ALPHA_OUTPUT",".runtime/qa_eight_baseline.json"))
 for row in rows: row["passed"]=passes(row)
 groups={(r["case"],r["target"],r["mode"]) for r in rows}
 failed=[(r["case"],r["turn"],r["target"],r["mode"],r["route"]) for r in rows if not r["passed"]]
 out.write_text(json.dumps({"scenario_runs":len(groups),"turns":len(rows),"passed_turns":len(rows)-len(failed),"failures":failed,"rows":rows},ensure_ascii=False,indent=2),"utf8")
 print("ASSERTIONS",len(rows)-len(failed),"/",len(rows),"failed",failed,flush=True)
 return int(bool(failed))
if __name__=="__main__":
 raise SystemExit(run())
