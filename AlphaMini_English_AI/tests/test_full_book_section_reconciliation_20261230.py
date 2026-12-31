from pathlib import Path
import pytest
from uuid import uuid4
from fastapi.testclient import TestClient
from src.web import db,routes_robot
from src.web.app import app
from src.kb.fuseki_client import FusekiClient
from src.question_answering.curriculum_sections_v1 import section_index
from src.rag.kb_adapter import KBDataReader
from src.ingestion.grade_collections import runtime_collections
from src.robot import education_client as edu
CASES=[(6,2,8,"skills1"),(6,2,11,"skills1")]+[(g,1,u,"communication") for g,us in [(10,[6,7,8]),(11,[1,2,4,5,6,7,8,10]),(12,[1,2,5,6,7,10])] for u in us]
def test_all_expected_major_sections():
 r=KBDataReader()
 for group in runtime_collections()["collections"]:
  g=group["grade"]
  if g<6:continue
  for child in group["children"]:
   if child["status"]!="COMPLETE":continue
   v=child["volume"];s=r.registered_source(g,v);regions=section_index("urn:alphamini:kb-v3:source:"+s.source_sha256)["regions"]
   expected={int(f.stem.split("-")[-1]) for f in (r.profiles_root/s.source_sha256).glob("unit-*.json")}
   for k in (("skills1","skills2","communication") if g<=9 else ("communication",)):
    present={x["unit"] for x in regions if x["kind"]==k and x["blocks"]}
    assert expected<=present,(g,v,k,expected-present)

@pytest.fixture
def client(tmp_path,monkeypatch):
 monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"qa.sqlite")
 monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
 monkeypatch.setattr(FusekiClient,"update",lambda *a,**k:pytest.fail("No writes"))
 monkeypatch.setattr(routes_robot,"_perform_education_tts",lambda *a,**k:pytest.fail("No hardware"))
 with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",51123)) as c:yield c

@pytest.mark.parametrize("g,v,u,kind",CASES)
@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
def test_missing_section_recovers_source_correctly(client,g,v,u,kind,mode):
 title="Skills 1" if kind=="skills1" else "Communication"
 q=f"Nội dung phần {title} Unit {u} lớp {g} tập {v} học gì?"
 d=client.post("/api/chat",json=dict(question=q,session_id=uuid4().hex,grade_scope=g,unit_scope=u,kb_enabled=mode!="rag",rag_enabled=mode!="kb",ollama_enabled=False)).json()
 assert d["intent"]=="GET_CURRICULUM_SECTION" and not d.get("error") and d["evidence"],(g,v,u,kind,mode,d)
 if mode=="rag":
  assert d["rag_telemetry"]["route"]=="curriculum_exact_source",d
  assert title.casefold() in d["answer_text"].casefold(),d
  assert all(str(e["raw"]["grade"])==str(g) and str(e["raw"]["volume"])==str(v) and str(e["raw"]["unit_number"])==str(u) for e in d["evidence"]),d
 else:
  assert d["rows"] and all(str(x["grade"])==str(g) and str(x["volume"])==str(v) and str(x["unit"])==str(u) and x["curriculum_section"]==kind for x in d["rows"]),d
