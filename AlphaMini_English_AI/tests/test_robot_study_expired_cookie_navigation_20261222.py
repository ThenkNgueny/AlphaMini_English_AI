"""No Chat login cookie; physical robot PIN is a separate trust boundary."""
from unittest.mock import patch
from fastapi.testclient import TestClient
from src.web.app import app
from src.robot import service as robot_s


def test_every_normal_page_opens_with_or_without_legacy_cookie():
    with TestClient(app) as client:
        for legacy_cookie in ("", "alpha_mini_study_session=old-token"):
            if legacy_cookie:
                client.cookies.set("alpha_mini_study_session","old-token")
            for path in ("/", "/chat", "/robot/chat", "/mapping"):
                r=client.get(path)
                assert r.status_code==200,(path,r.text[:160])
                assert "text/html" in r.headers.get("content-type","")
                if legacy_cookie:
                    assert "Max-Age=0" in r.headers.get("set-cookie","")
            client.cookies.clear()


def test_old_study_routes_are_gone():
    with TestClient(app) as client:
        for path in ("/api/robot/study/session",):
            assert client.get(path).status_code==404
        for path in ("/api/robot/study/login","/api/robot/study/logout"):
            assert client.post(path,json={}).status_code==404


def test_simulated_chat_does_not_require_robot_pin():
    with patch.object(robot_s,"start_runtime",lambda *a,**k:None),patch.object(
        robot_s,"_auth_required",return_value=True
    ),patch.object(robot_s,"_auth_validate",return_value=False),patch.object(
        robot_s,"_education_state",return_value={"robot_id":"web","session_id":"demo","scope":{}}
    ),patch.object(robot_s,"_education_id",side_effect=lambda x:x):
        with TestClient(app,base_url="http://127.0.0.1:8000",
                        client=("127.0.0.1",50801)) as client:
            for path in ("/","/robot/chat","/chat",
                         "/api/robot/education/state?robot_id=web"):
                assert client.get(path).status_code==200,path
            # Physical device still requires its own PIN.
            assert client.get("/api/robot/robots").status_code==401
            assert client.get("/api/robot/education/state?robot_id=physical").status_code==401


def test_old_header_is_not_privilege_credential():
    with patch.object(robot_s,"start_runtime",lambda *a,**k:None),patch.object(
        robot_s,"_auth_required",return_value=True
    ),patch.object(robot_s,"_auth_validate",return_value=False):
        with TestClient(app,base_url="http://127.0.0.1:8000",
                        client=("127.0.0.1",50802)) as client:
            header={"X-AlphaMini-Study":"1"}
            assert client.get("/",headers=header).status_code==200
            assert client.get("/api/robot/robots",headers=header).status_code==401


def test_no_study_login_or_auth_header_in_chat_frontend():
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    js=(root/"src/web/static/js/robot-chat.js").read_text("utf8")
    assert 'api("/api/robot/study/session")' not in js
    assert 'api("/api/robot/study/login"' not in js
    assert 'api("/api/robot/study/logout"' not in js
    assert "X-AlphaMini-Study" not in js
    assert "await robots()" in js
