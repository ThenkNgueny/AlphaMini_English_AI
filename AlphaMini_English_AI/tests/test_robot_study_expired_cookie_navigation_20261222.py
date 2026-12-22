"""Expired learner cookie must not block the local owner UI after reload."""
from fastapi.testclient import TestClient
from src.web.app import app
from src.robot import study_policy_v1 as study


def test_stale_study_cookie_recovered_for_owner_pages():
    with TestClient(app) as client:
        client.cookies.set(study.COOKIE, "stale-from-previous-uvicorn-process")
        response=client.get("/")
        assert response.status_code==200
        assert "text/html" in response.headers.get("content-type","")
        assert study.COOKIE+"=" in response.headers.get("set-cookie","")
        assert "Max-Age=0" in response.headers.get("set-cookie","")
        # The HTTP response asks the browser to expire the cookie. TestClient
        # does not retire manually-injected domainless cookies automatically.
        client.cookies.clear()
        assert client.get("/chat").status_code==200


def test_stale_cookie_still_blocks_restricted_learner_api():
    with TestClient(app) as client:
        client.cookies.set(study.COOKIE, "stale-from-reload")
        response=client.get("/api/robot/education/state")
        assert response.status_code==401
        assert study.COOKIE in client.cookies


def test_valid_learner_cookie_cannot_escape_to_owner_pages():
    token=study.open_session(180)
    try:
        with TestClient(app) as client:
            client.cookies.set(study.COOKIE, token)
            response=client.get("/")
            assert response.status_code==403
            assert study.COOKIE in client.cookies
            assert client.get("/robot/chat").status_code==200
    finally:
        study.close_session(token)


def test_explicit_learner_header_cannot_bypass_expiry():
    with TestClient(app) as client:
        response=client.get("/",headers={"x-alphamini-study":"1"})
        assert response.status_code==401
