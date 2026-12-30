"""A missing/mismatched source is our uncertainty, never a learner fault."""
import json
from dataclasses import replace
import pytest
from fastapi.testclient import TestClient

from src.kb.source_assertion_contract_v1 import verify_assertion_rows
from src.kb.source_coverage_v1 import ROOT, current_coverage
from src.kb.fuseki_client import FusekiClient
from src.question_answering.entity_linker import link_entities
from src.question_answering.service import ConversationContext, QAResult
from src.question_answering.semantic_qa_v3 import SourceBackedV3QA
from src.robot import education_client as edu
from src.web import db, routes_robot
from src.web.app import app
from src.web.chat_verified_data_v1 import guard_kb_result, NOTICE
from src.web.chat_unit_typo_suggestions import clarification_text


@pytest.fixture(scope="module")
def original_row():
    slot=next(x for x in current_coverage()["slots"] if x.get("registered") and x["grade"]==1)
    physical=json.loads((ROOT/"data"/"datasets"/slot["dataset_id"]/"dataset.json").read_text(encoding="utf8"))
    page=next(p for p in physical["pages"] if p["blocks"])
    block=page["blocks"][0]
    return {
        "graph":"urn:alphamini:kb-v3:source:"+slot["source_sha256"],
        "grade":slot["grade"],"volume":slot["volume"],"page":page["page_number"],
        "block":block["block_id"],"label":block.get("normalized_text") or "test",
    }


def make_result(rows, context):
    return QAResult(question="Hỏi nội dung sách",intent="GET_WORD_ENTRY",
        entities=link_entities("Hỏi nội dung sách lớp 1"),planned=None,
        sparql_query=None,rows=rows,answer_text="UNVERIFIED CLAIM",
        graphs=[rows[0]["graph"]] if rows and rows[0].get("graph") else [],
        context=context)


@pytest.mark.parametrize("mutation",[
    {"page":9999},{"grade":12},{"block":"not_in_pdf"},
    {"graph":"urn:alphamini:kb-v3:source:broken"},
    {"source_graph":"urn:alphamini:kb-v3:source:"+"a"*64},
    {"gradeNum":12},
])
def test_reject_invalid_source_replace_prose_and_restore_memory(original_row,mutation):
    rows=[original_row,{**original_row,**mutation}]
    old=ConversationContext(grade=1,lexical_term="book")
    now=ConversationContext(grade=12,lexical_term="fabricated")
    guarded,report=guard_kb_result(make_result(rows,now), context=now,previous_context=old)
    assert report["status"]=="SOURCE_IDENTITY_ISSUES"
    assert not guarded.rows and not guarded.graphs and not guarded.source_queries
    assert guarded.error=="source_identity_unverified"
    assert guarded.answer_text==NOTICE and "UNVERIFIED CLAIM" not in guarded.answer_text
    assert now.grade==1 and now.lexical_term=="book"


@pytest.mark.parametrize("derived",[False,True])
def test_known_source_and_derived_are_not_rejected(original_row,derived):
    rows=[{"graph":"urn:alphamini:kb-v3:catalogue","label":"catalogue"}] if derived else [original_row]
    c=ConversationContext(grade=1)
    result=make_result(rows,c)
    guarded, report=guard_kb_result(result,context=c,previous_context=c)
    assert guarded is result
    assert report["status"]==("MIXED_OR_DERIVED_EVIDENCE" if derived else "ALL_DIRECT_SOURCE_IDS_VERIFIED")
    assert report["semantic_facts_teacher_approved"] is False


@pytest.fixture
def api(tmp_path,monkeypatch):
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"qa.sqlite")
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    monkeypatch.setattr(routes_robot.s,"_auth_required",lambda:False)
    monkeypatch.setattr(routes_robot.s,"_education_busy",lambda *a:False)
    monkeypatch.setattr(routes_robot,"_perform_education_tts",lambda *a:pytest.fail("No hardware"))
    monkeypatch.setattr(FusekiClient,"update",lambda *a,**kw:pytest.fail("No Fuseki write"))
    monkeypatch.setattr(FusekiClient,"upload_turtle",lambda *a,**kw:pytest.fail("No Fuseki write"))
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",51019)) as c:
        def choose(target,grade=1):
            session=edu.Session(require_lesson_scope=True)
            def core(path,body=None,timeout=60):
                r=c.post(path,json=body) if body is not None else c.get(path)
                assert r.is_success,r.text
                return r.json()
            monkeypatch.setattr(routes_robot.s,"_education_session",lambda *a:session)
            monkeypatch.setattr(edu,"request",core)
            scope=dict(grade_scope=grade,unit_scope=None,kb_enabled=True,
                       rag_enabled=False,ollama_enabled=False,tutor_chat_enabled=False)
            if target=="robot":
                r=c.post("/api/robot/education/configure",json=dict(robot_id="web",all_grades=False,**scope))
                assert r.is_success,r.text
            def ask(q):
                if target=="robot":
                    r=c.post("/api/robot/education/chat",json=dict(robot_id="web",question=q,speak=False))
                else:
                    r=c.post("/api/chat",json=dict(question=q,session_id=session.sid,**scope))
                assert r.is_success,r.text
                return r.json()
            ask.session_id=session.sid
            return ask
        yield choose


@pytest.mark.parametrize("target",["nlp","robot"])
def test_live_ambiguous_unit_neutral_and_original_requirements(api,target):
    ask=api(target,11)
    d=ask("Lấy Unit 1ă của lớp 11, giải thích bài học, từ vựng, ngữ pháp và 2 đoạn luyện đọc.")
    assert d["route"]=="unit_typo_clarification",d["answer_text"]
    assert d["intent"]=="CLARIFICATION_NEEDED" and not d["evidence"] and not d.get("rows")
    assert not d["error"]
    assert "chưa xác định chắc chắn" in d["answer_text"]
    assert not any(x in d["answer_text"].casefold() for x in ("lỗi nhập","gõ nhầm","hỏi sai","nhập sai"))
    assert d["coverage"]["question_suggestions"][0]["question"].endswith("2 đoạn luyện đọc.")


@pytest.mark.parametrize("target",["nlp","robot"])
def test_real_api_rejects_forged_page_before_display_and_memory(api,target,monkeypatch):
    ask=api(target)
    good=ask("Từ book có nghĩa là gì?")
    assert good["evidence"] and "sách" in good["answer_text"].casefold(),good["answer_text"]
    original=SourceBackedV3QA.ask
    injected=[]
    def corrupt(self, question):
        result=original(self,question)
        rows=[]
        for row in result.rows:
            if row.get("graph") and row.get("block") and row.get("page"):
                row={**row,"page":"9999"}
                injected.append(True)
            rows.append(row)
        # Deliberately contaminate the original rendered claim and the referent.
        if injected:
            self.context.lexical_term="fabricated"
        return replace(result,rows=rows,answer_text="UNVERIFIED CLAIM")
    monkeypatch.setattr(SourceBackedV3QA,"ask",corrupt)
    bad=ask("Từ bike có nghĩa là gì?")
    assert injected, bad["answer_text"]
    assert bad["error"]=="source_identity_unverified",bad
    assert "UNVERIFIED CLAIM" not in bad["answer_text"]
    assert not bad["evidence"] and not bad.get("rows")
    assert bad["kb_telemetry"]["assertion_evidence"]["status"]=="SOURCE_IDENTITY_ISSUES"
    # The contaminated answer and referent must never enter durable history.
    history=db.list_recent_chat_messages(ask.session_id)
    latest=next(item for item in reversed(history) if item["role"]=="assistant")
    assert "UNVERIFIED CLAIM" not in latest["content"]
    assert latest["meta"]["qa_context_v3"]["lexical_term"]!="fabricated"
    assert latest["meta"]["evidence"]==[]
    if target=="robot":
        assert "Mình cần đối chiếu thêm tài liệu" in bad["spoken_text"]
        assert bad["spoken_telemetry"]["source_count"]==0
    monkeypatch.setattr(SourceBackedV3QA,"ask",original)
    next_good=ask("Từ bike có nghĩa là gì?")
    assert next_good["error"] is None and next_good["evidence"],next_good["answer_text"]
    assert "xe đạp" in next_good["answer_text"].casefold()
