"""Do not steal PDF Skills/Language questions for ambiguous audio TXT tracks."""
from types import SimpleNamespace
import pytest

from src.web.chat_audio_transcripts_v1 import try_audio_transcript_chat
from src.audio_transcripts.library import parse_request
from src.question_answering.curriculum_sections_v1 import parse_section


@pytest.mark.parametrize("question,expected_section", [
    ("Lấy 1 bài nghe trong Skills 2 Unit 1 lớp 6","skills2"),
    ("Cho 2 bài nghe Skills 1 Unit 1 lớp 6","skills1"),
    ("Tìm bài nghe trong Language Unit 2 lớp 8","language"),
])
def test_named_pdf_section_is_not_misrouted_into_all_unit_tracks(question,expected_section):
    assert expected_section in parse_section(question)["kinds"]
    request=SimpleNamespace(question=question,grade_scope=None,unit_scope=None)
    assert try_audio_transcript_chat(request,None) is None


def test_explicit_track_keeps_dedicated_audio_index():
    req=parse_request("Cho em Track 10 Unit 1 lớp 6")
    assert req.grade==6 and req.track==10
    assert parse_section("Cho em Track 10 Unit 1 lớp 6") is None


def test_explicit_txt_keeps_catalog_route():
    q="Đọc transcript TXT Skills 2 Unit 1 lớp 6"
    assert parse_request(q) is not None
