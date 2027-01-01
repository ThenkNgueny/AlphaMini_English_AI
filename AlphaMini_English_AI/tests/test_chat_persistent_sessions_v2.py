import json,sqlite3
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from src.web import db as webdb
from src.web.app import app

@pytest.fixture
def db(tmp_path,monkeypatch):
    monkeypatch.setattr(webdb,"DEFAULT_DB_PATH",tmp_path/"web.db")
    webdb.init_db()
    return webdb

def local_client():
    return TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",12345))

def meta(grade=None,unit=None,dataset="AlphaminiEnglishAi",graph=None,**extra):
    return {"dataset":dataset,"graph":graph,"grade_scope":grade,"unit_scope":unit,**extra}

def test_create_new_preserves_previous_and_restores_scope(db):
    with local_client() as client:
        old=client.post("/api/chat/session",json={"grade_scope":4,"unit_scope":2}).json()["session_id"]
        db.append_chat_turn(old,"Happy nghĩa là gì?","Vui vẻ",meta(4,2))
        new=client.post("/api/chat/session",json={"grade_scope":4}).json()["session_id"]
        assert old!=new
        assert len(client.get("/api/chat/history",params={"session_id":old}).json()["messages"])==2
        assert client.get("/api/chat/history",params={"session_id":new}).json()["messages"]==[]
        rows=client.get("/api/chat/sessions").json()["sessions"]
        assert len(rows)==1 and rows[0]["session_id"]==old
        assert rows[0]["title"]=="Happy nghĩa là gì?" and rows[0]["grade_scope"]==4 and rows[0]["unit_scope"]==2
        db.append_chat_turn(new,"Another topic","Another answer",meta(4))
        listed=client.get("/api/chat/sessions").json()["sessions"]
        assert {r["session_id"] for r in listed}=={old,new}

def test_exact_source_surface_isolation(db):
    for sid,source,surface in (
        ("web-official-00001",{},"web"),
        ("web-othergraph-001",{"graph":"urn:test:graph"},"web"),
        ("robot-private-001",{},"robot"),
        ("web-library-0001",{"library_source":"a"*64},"web"),
    ):
        db.remember_chat_session(sid,surface=surface,**source)
        actual=meta(dataset="library:"+"a"*64) if "library_source" in source else meta(graph=source.get("graph"))
        db.append_chat_turn(sid,"Hello","World",actual)
    assert [x["session_id"] for x in db.list_saved_chat_sessions()]==["web-official-00001"]
    assert [x["session_id"] for x in db.list_saved_chat_sessions(graph="urn:test:graph")]==["web-othergraph-001"]
    assert [x["session_id"] for x in db.list_saved_chat_sessions(library_source="a"*64)]==["web-library-0001"]
    assert [x["session_id"] for x in db.list_saved_chat_sessions(surface="robot")]==["robot-private-001"]

def test_catalog_refuses_remote_or_cross_origin(db):
    db.remember_chat_session("web-sensitive-123",surface="web")
    db.append_chat_turn("web-sensitive-123","Private question","Private response",meta())
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("192.168.1.10",12345)) as client:
        assert client.get("/api/chat/sessions").status_code==403
    with local_client() as client:
        assert client.get("/api/chat/sessions",headers={"Origin":"https://other.invalid","Sec-Fetch-Site":"cross-site"}).status_code==403
        result=client.get("/api/chat/sessions")
        assert result.status_code==200 and result.headers["Cache-Control"]=="no-store"
        assert "Private response" not in result.text

def test_explicit_reset_cascades_only_selected(db):
    for sid in ("web-keep-000001","web-delete-0001"):
        db.remember_chat_session(sid,surface="web");db.append_chat_turn(sid,"question","answer",meta())
    db.reset_chat_session("web-delete-0001","web-new-0000001")
    assert db.list_chat_messages("web-delete-0001")==[]
    assert len(db.list_chat_messages("web-keep-000001"))==2
    assert [r["session_id"] for r in db.list_saved_chat_sessions()]==["web-keep-000001"]

def test_pair_is_atomic_when_scope_write_fails(db,monkeypatch):
    db.remember_chat_session("web-atomic-00001",surface="web")
    def fail(*args):raise RuntimeError("simulated storage failure")
    monkeypatch.setattr(db,"_scope_from_assistant_meta",fail)
    with pytest.raises(RuntimeError):db.append_chat_turn("web-atomic-00001","question","answer",meta())
    assert db.list_chat_messages("web-atomic-00001")==[]

def test_migration_preserves_legacy_sessions(tmp_path,monkeypatch):
    p=tmp_path/"old.db"
    migrations=webdb.MIGRATIONS
    monkeypatch.setattr(webdb,"MIGRATIONS",[t for t in migrations if t[0]<8]);assert webdb.init_db(p)==7
    with sqlite3.connect(p) as con:
        for sid,m in [("legacy-user-0001",meta(5,3)),("legacy-robot-001",meta(robot_speech_status="done")),("test-regression-001",meta())]:
            con.execute("INSERT INTO chat_session(id,created_at,updated_at) VALUES (?,?,?)",(sid,"2026-12-30","2026-12-30"))
            con.execute("INSERT INTO chat_message(session_id,role,content,meta,created_at) VALUES (?,?,?,?,?)",(sid,"user","Old question",None,"2026-12-30"))
            con.execute("INSERT INTO chat_message(session_id,role,content,meta,created_at) VALUES (?,?,?,?,?)",(sid,"assistant","Old answer",json.dumps(m),"2026-12-30"))
    monkeypatch.setattr(webdb,"MIGRATIONS",migrations);monkeypatch.setattr(webdb,"DEFAULT_DB_PATH",p)
    assert webdb.init_db()==8 and webdb.init_db()==8
    with webdb.connect() as con:
        assert con.execute("select count(*) from chat_message").fetchone()[0]==6
        assert con.execute("pragma integrity_check").fetchone()[0]=="ok"
    rows=webdb.list_saved_chat_sessions()
    assert len(rows)==1 and rows[0]["session_id"]=="legacy-user-0001"
    assert rows[0]["title"]=="Old question" and rows[0]["grade_scope"]==5 and rows[0]["unit_scope"]==3

def test_ui_create_is_not_delete_and_history_controls_present():
    js=Path("src/web/static/js/chat.js").read_text(encoding="utf8")
    begin=js.index("async function newSession()")
    end=js.index("async function deleteCurrentSession()")
    assert 'fetch("/api/chat/session"' in js[begin:end]
    assert "/api/chat/session/reset" not in js[begin:end]
    assert 'fetch("/api/chat/session/reset"' in js[end:js.index("async function submitQuestion")]
    assert 'newButton?.addEventListener("click",()=>newSession())' in js
    template=Path("src/web/templates/chat.html").read_text(encoding="utf8")
    for id in ("historySessionsBtn","historySessionsDialog","historySessionsList","deleteSessionBtn"):
        assert f'id="{id}"' in template
