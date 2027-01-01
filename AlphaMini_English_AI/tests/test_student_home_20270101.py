from src.web import routes_pages
from pathlib import Path
from html.parser import HTMLParser
ROOT=Path(__file__).resolve().parents[1]
def test_student_home_actions_and_real_counts():
    html=routes_pages.index().body.decode("utf8")
    assert html.count('class="workbench-feature-link')==6
    assert "Hôm nay em muốn học gì?" in html
    assert "Luồng dữ liệu" not in html and "Kết nối Fuseki" not in html
    assert "homeListeningTextCount" in html and "homeListeningAudioCount" in html
    js=(ROOT/"src/web/static/js/dashboard.js").read_text(encoding="utf8")
    assert "/api/robot/listening/transcripts?" in js and "audio_binary_count" in js
    for url in ("/chat","/robot/chat","/robot/listening","/pronunciation","/mapping","/review/quiz","/upload","/status"):
        assert 'href="'+url+'"' in html
def test_student_listening_words_preserve_catalog_contract():
    html=routes_pages.robot_listening().body.decode("utf8")
    assert "Bài nghe Global Success lớp 1–12" in html
    assert "Từ commit nguồn" not in html and "SHA-256" not in html
    assert all('id="'+i+'"' in html for i in ("txtGrade","txtKind","txtTrack","txtText","txtRobotPlay","txtRobotStop"))
