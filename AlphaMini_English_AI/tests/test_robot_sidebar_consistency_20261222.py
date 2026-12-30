"""The Robot Chat page must never replace the regular site sidebar."""
from html.parser import HTMLParser
from fastapi.testclient import TestClient
from src.web.app import app

class Navigation(HTMLParser):
    def __init__(self):
        super().__init__();self.links=set();self.ids=set()
    def handle_starttag(self,tag,attrs):
        d=dict(attrs)
        if d.get("id"):self.ids.add(d["id"])
        if tag=="a" and d.get("href"):self.links.add(d["href"])


def test_full_sidebar_identical_for_home_global_chat_and_robot_chat():
    with TestClient(app) as client:
        found={}
        for path in ("/", "/chat", "/robot/chat"):
            reply=client.get(path)
            assert reply.status_code==200
            parsed=Navigation();parsed.feed(reply.text)
            assert {"navToggle","workspaceSidebar","navBackdrop"} <= parsed.ids
            expected={"/","/chat","/upload","/mapping","/library",
                      "/robot","/robot/chat","/robot/control","/status","/llm"}
            assert expected <= parsed.links,(path,expected-parsed.links)
            found[path]=parsed.links
        assert found["/"]==found["/robot/chat"]==found["/chat"]


def test_robot_chat_sidebar_uses_workspace_navigation_without_session_lock():
    with TestClient(app) as client:
        client.cookies.set("alpha_mini_study_session","old-expired-token")
        response=client.get("/robot/chat")
        assert response.status_code==200
        assert 'id="navToggle"' in response.text
        assert 'data-page="robot_chat"' in response.text
        assert 'data-nav-group="workspace"' in response.text
        assert 'data-nav-group="robot"' in response.text
        assert 'Rời phiên học</button>' not in response.text.replace('hidden style="display:none"','') or 'id="exitRobotStudy"' in response.text
