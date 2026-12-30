"""Keep existing Robot Chat navigation useful, without exposing admin links."""
from html.parser import HTMLParser

from src.robot.study_policy_v1 import learner_text
from src.web.routes_pages import page_chat, robot_chat


class _Anchors(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.links=[]
        self.ids=set()
        self.feed(page.body.decode("utf8"))

    def handle_starttag(self, tag, attrs):
        attrs=dict(attrs)
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if tag=="a" and "href" in attrs:
            self.links.append(attrs["href"])


def test_robot_chat_keeps_existing_sidebar_without_dead_workspace_links():
    student=_Anchors(robot_chat())
    # The user chose the shared workspace sidebar, not a separate learner
    # login shell. Keep that navigation while testing learner reply stripping
    # independently below; no dead resume-study control may return.
    assert {"workspaceSidebar","navToggle","navDrawerClose","navBackdrop","question","toggleSettings"} <= student.ids
    assert "resumeRobotStudy" not in student.ids
    desktop=_Anchors(page_chat())
    assert {"fusekiStatus","adminNav","workspaceSidebar","navToggle"} <= desktop.ids
    assert {"/mapping","/robot/control","/llm","/chat","/robot/chat"} <= set(student.links)&set(desktop.links)


def test_legacy_history_cleaned_without_hiding_definitions_examples_or_source():
    original=(
        "Tìm được 7 lần xuất hiện trong 7 block nguồn thuộc 1 tập sách.\n"
        "- Lớp 11, tập 1: 7 block có dẫn nguồn.\n"
        "- Lớp 11 tập 1, trang 130, block : manage (v)\n"
        "Kết luận về Word Sense: Chưa rõ; cần nhãn POS, Word Sense và đối chiếu ngữ cảnh.\n"
        "cool — Nghĩa: (không yêu cầu); IPA: (không yêu cầu).\n"
        "board — Nghĩa: tấm bảng; IPA: (không yêu cầu).\n"
        "Câu 1: They are beside the board. (Tập 1, Unit 8, PDF trang 59)\n"
        "a block of ice (một khối băng)"
    )
    projected=learner_text(original)
    assert "7 đoạn trích" in projected and "trang 130, manage (v)" in projected
    assert "Về nghĩa của từ" in projected and "từ loại" in projected
    assert "Word Sense" not in projected and "nhãn POS" not in projected and "(không yêu cầu)" not in projected
    assert "tấm bảng" in projected and "PDF trang 59" in projected and "a block of ice" in projected
    assert "Word Sense" in original and "(không yêu cầu)" in original
