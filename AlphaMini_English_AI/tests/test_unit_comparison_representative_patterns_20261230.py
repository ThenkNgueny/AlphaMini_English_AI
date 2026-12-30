"""Actual source pattern selection; no arbitrary example or duplicated facet."""
from pathlib import Path
import json,re
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from src.rag.kb_adapter import KBDataReader
from src.question_answering.source_unit_comparison_v1 import _physical_examples,_representative_patterns,_comparison_example_count
from src.web import db,routes_robot
from src.web.app import app
from src.kb.fuseki_client import FusekiClient
from src.robot.chat_presentation import display_text

@pytest.mark.parametrize("q,count",[("so sanh unit 7 va unit 8 lop 4",0),("cho 3 vi du moi unit. khong dich vi du",3),("cho hai vi du tieng anh",2),("give three english examples per unit",3),("compare, no examples",0),("khong can vi du",0),("give 20 examples",5)])
def test_explicit_example_facets(q,count):assert _comparison_example_count(q)==count

def test_170_unit_patterns_physically_pinned():
 reader=KBDataReader();total=0
 for p in sorted(Path("data/working/unit_profiles_v1").glob("*/unit-*.json")):
  q=json.loads(p.read_text(encoding="utf8"));row={"graph":q["source_graph"],"grade":q["grade"],"volume":q["volume"],"unit_number":q["unit"],"unit_title":q["title"]};ex=_physical_examples(q,row,reader);chosen=_representative_patterns(ex)
  assert chosen,(q["grade"],q["volume"],q["unit"])
  assert len(chosen)<=3 and len({e["text"].casefold() for e in chosen})==len(chosen)
  assert all(e["evidence"][0]["graph"]==q["source_graph"] and q["pdf_pages"]["start"]<=e["evidence"][0]["page"]<q["pdf_pages"]["exclusive_end"] for e in chosen)
  total+=1
 assert total==170

def test_comparison_plain_and_explicit_examples_separated():
 with TemporaryDirectory() as tmp, patch.object(db,"DEFAULT_DB_PATH",Path(tmp)/"qa.sqlite"),patch.object(routes_robot.s,"start_runtime"),patch.object(FusekiClient,"update",side_effect=AssertionError("No writes")),TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",51123)) as c:
  for query,expected in [("So sánh Unit 7 và Unit 8 lớp 4 về mẫu câu.",False),("So sánh Unit 7 và Unit 8 lớp 4. Cho 3 ví dụ mỗi Unit. Không dịch ví dụ.",True)]:
   r=c.post("/api/chat",json={"question":query,"session_id":uuid4().hex,"grade_scope":4,"kb_enabled":True,"rag_enabled":False,"ollama_enabled":False});assert r.status_code==200,r.text;d=r.json();assert d["intent"]=="COMPARE_UNITS" and not d["error"]
   text=d["answer_text"];assert ("Ba ví dụ tiếng Anh từ sách" in text)==expected
   parts=re.split(r"(?m)^### Unit \d+\s+[–-]\s+",text)[1:];assert len(parts)==2
   for block in parts:
    block=block.split("### Điểm giống nhau")[0]
    patterns=block.split("**4. Mẫu câu tiêu biểu:**",1)[1].split("**5.",1)[0]
    assert "Mục tiêu:" not in patterns and "Mẫu câu:" not in patterns
    assert 1<=len(re.findall(r"(?m)^- [A-Za-z]",patterns))<=3
    if expected:
     examples=block.split("**5. Ba ví dụ tiếng Anh từ sách:**",1)[1].split("**6. Phát âm",1)[0]
     ex=re.findall(r"(?m)^\d+\. (.+)$",examples);assert len(ex)==3
     assert not any(x in patterns for x in ex)
   assert "Ví dụ giao tiếp tiêu biểu" not in text
   assert display_text(d,query)
