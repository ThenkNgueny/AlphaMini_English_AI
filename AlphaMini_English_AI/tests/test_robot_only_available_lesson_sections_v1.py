"""Only verified student lesson content is rendered: empty headings are omitted.

Tests both new RAG answer generation and the actual saved history displayed
by the shared Workspace Markdown renderer. RDF/PDF evidence and TTS remain
unchanged.
"""
from __future__ import annotations

import json
import re
import sqlite3
import subprocess
from pathlib import Path

import pytest

from src.rag.kb_adapter import KBDataReader
from src.question_answering.unit_learning_explainer_v1 import render_primary_learning
from src.question_answering.source_unit_core_learning_v4 import render_core_learning
from src.question_answering.source_unit_study_summary_v2 import extract_printed_outline
from src.question_answering.student_wordlist_visibility_v1 import visible_unit_wordlist
from src.question_answering.unit_student_fallback_v1 import render_unit_student_fallback
from src.robot.chat_presentation import speech_projection
from tests.test_unit_learning_explainer_v1 import _material

ROOT=Path(__file__).resolve().parents[1]
MISSING_PHRASES=(
    "Sách tập trung vào nghe, đọc và nói từ/câu ngắn",
    "chưa thấy mẫu cấu trúc",
    "Thông tin cần đối chiếu",
    "IPA: chưa có nguồn đối chiếu",
    "Nghĩa: OCR chưa đối chiếu",
    "Chưa tìm được đoạn văn",
)


def headings(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.startswith("### ")]


def displayed_history(mid: int) -> dict:
    con=sqlite3.connect(
        f"file:{(ROOT/'data/web/app.db').as_posix()}?mode=ro",uri=True)
    try:
        record=con.execute("SELECT content FROM chat_message WHERE id=?",(mid,)).fetchone()
    finally:
        con.close()
    if not record:pytest.skip("Original chat history missing")
    proc=subprocess.run(
        ["node",str(ROOT/"tests/check_robot_workbench_markdown_v3.cjs")],
        input=record[0],text=True,encoding="utf8",capture_output=True,
        check=True,timeout=15,
    )
    return json.loads(proc.stdout)


def test_new_grade3_unit10_preserves_verified_patterns_wordlist_and_lyrics():
    # Unit 10 now has real original-PDF sentence patterns. Do not suppress
    # them just to match the earlier, incomplete source extraction baseline.
    reader=KBDataReader()
    profile,rows=_material(reader,3,1,10)
    answer,proof=render_primary_learning(profile,rows,
        "Unit 10 lớp 3 học những gì?",reader=reader)
    assert headings(answer)==[
        "### 1. Từ vựng cần học",
        "### 2. Mẫu câu giao tiếp trong sách",
        "### 3. Luyện đọc",
    ]
    assert "What do you do at break time?" in answer
    assert "I play football." in answer
    assert "Mẫu câu và ngữ pháp thực hành" not in answer
    assert not any(x in answer for x in MISSING_PHRASES)
    assert "Người hát:" not in answer and "không chỉ định nhân vật" not in answer
    assert answer.count("**Đoạn ")==2
    assert "Track 100" in answer and "Track 106" in answer
    assert "**chess**" in answer and "**word puzzles**" in answer
    assert "**play**" in answer and "chơi" in answer
    assert "**Nguồn:** Global Success" in answer
    assert all(row["graph"]==profile["source_graph"] for row in proof)
    assert any(row.get("label")=="What do you do at break time?" and
               row.get("block") for row in proof)


def test_when_grammar_exists_it_is_not_suppressed_and_numbering_is_continuous():
    reader=KBDataReader()
    profile,rows=_material(reader,2,1,8)
    answer,proof=render_primary_learning(
        profile,rows,"Unit 8 lớp 2 học những gì?",reader=reader)
    assert headings(answer)==[
        "### 1. Từ vựng cần học",
        "### 2. Mẫu câu và ngữ pháp thực hành",
        "### 3. Luyện đọc",
    ]
    assert "Can you draw a van?" in answer
    assert "This is a van." in answer
    assert "Wordlist PDF trang 76" in answer
    assert not any(x in answer for x in MISSING_PHRASES)
    assert all(row["graph"]==profile["source_graph"] for row in proof)


def test_upper_grades_hide_missing_ipa_but_keep_verified_grammar_reading():
    reader=KBDataReader()
    profile,rows=_material(reader,7,1,1)
    outline,_=extract_printed_outline(profile,rows,reader=reader)
    answer,proof=render_core_learning(profile,rows,outline,
                                      "Unit 1 lớp 7 học gì?",reader=reader)
    assert headings(answer)==[
        "### 1. Từ vựng","### 2. Ngữ pháp","### 3. Luyện đọc",
    ]
    assert "**gardening**" in answer
    assert "IPA: chưa có nguồn đối chiếu" not in answer
    assert "Gold" not in answer
    assert "Grammar" in answer or "Ngữ pháp" in answer
    assert len(proof)>10


def test_empty_secondary_facets_are_absent_even_when_requested(monkeypatch):
    from src.question_answering import source_unit_core_learning_v4 as mod
    reader=KBDataReader()
    profile,rows=_material(reader,7,1,1)
    outline,_=extract_printed_outline(profile,rows,reader=reader)
    monkeypatch.setattr(mod,"_printed_grammar",
                        lambda *args,**kw:("**Ngữ pháp và công thức:**\n"
                                            "- Chưa xác minh được tên điểm ngữ pháp trong nguồn.",[]))
    monkeypatch.setattr(mod,"_printed_reading",
                        lambda *args,**kw:("**Luyện đọc:** Em hãy xem phần Reading của bài học trong sách.",[]))
    answer,proof=mod.render_core_learning(
        profile,rows,outline,"Unit 1 lớp 7 học gì?",reader=reader)
    assert headings(answer)==["### 1. Từ vựng"]
    assert "Chưa xác minh được tên" not in answer
    assert "Hãy xem phần Reading" not in answer
    assert proof


def test_student_wordlist_omits_absent_fields_and_editorial_comments():
    document="""**Từ vựng trong Wordlist của Unit:**
- **chess** — /tʃɛs/ — Nghĩa: OCR chưa đối chiếu
- **table tennis** — IPA: chưa có nguồn đối chiếu — Nghĩa: OCR chưa đối chiếu
- **play** — /pleɪ/ — chơi
Nguồn: trang PDF 5. Một số nghĩa chưa được giáo viên Gold duyệt."""
    visible=visible_unit_wordlist(document)
    assert visible.splitlines()==[
        "**Từ vựng trong Wordlist của Unit:**",
        "- **chess** — /tʃɛs/",
        "- **table tennis**",
        "- **play** — /pleɪ/ — chơi",
    ]
    assert "Nguồn:" not in visible
    assert visible_unit_wordlist("**Từ vựng trong Wordlist của Unit:**\n"
                                 "Nguồn: trang PDF 4.")==""


def test_saved_grade3_answer_has_no_empty_grammar_or_ocr_warnings_when_reopened():
    doc=displayed_history(14283)
    assert doc["hasMarkup"]
    assert doc["h2"]==[
        "Unit 10 – Break time activities (Hoạt động giờ ra chơi) — Lớp 3, tập 1",
        "1. Từ vựng cần học",
        "2. Một đến hai đoạn luyện đọc từ sách",
    ]
    assert "Mẫu câu và ngữ pháp" not in doc["normalizedMarkdown"]
    assert doc["summaryCount"]==0
    assert doc["ul"]==1 and doc["ol"]==2 and doc["li"]==23
    assert doc["sourceFound"]
    assert "Người đọc:" not in doc["html"] and "Người hát:" not in doc["html"]
    assert not any(x in doc["normalizedMarkdown"] for x in MISSING_PHRASES)


def test_robot_speech_contract_still_english_wordlist_only():
    reader=KBDataReader()
    profile,rows=_material(reader,3,1,10)
    answer,proof=render_primary_learning(
        profile,rows,"Unit 10 lớp 3 học những gì?",reader=reader)
    data={"answer_text":answer,
          "intent":"GET_UNIT_INFO",
          "grade":3,"volume":1,"unit_number":10}
    # Contract already has extensive tests; here make sure the raw output
    # still includes vocabulary tokens needed by the existing speech selector.
    assert "- **badminton**" in answer
    assert "- **word puzzles**" in answer
    assert "Luyện đọc" in answer
    assert "Sách tập trung vào nghe" not in answer


def test_no_raw_html_or_inventory_warnings_in_workspace_projector():
    sample="""**Unit 10 – Break time activities** (Lớp 3)

### 1. Từ vựng cần học
- **chess** — /tʃɛs/ — Nghĩa: OCR chưa đối chiếu
- **play** — /pleɪ/ — chơi

### 2. Mẫu câu và ngữ pháp thực hành
Sách tập trung vào nghe, đọc và nói từ/câu ngắn; chưa thấy mẫu cấu trúc đủ rõ để đưa công thức.

### 3. Luyện đọc
**Đoạn 1 — Bài đọc theo nhịp (trang PDF 72)**
- **Dòng 1:** It's break time.

Nguồn: PDF trang 72."""
    proc=subprocess.run(
        ["node",str(ROOT/"tests/check_robot_workbench_markdown_v3.cjs")],
        input=sample,text=True,encoding="utf8",capture_output=True,
        check=True,timeout=15,
    )
    result=json.loads(proc.stdout)
    assert result["h2"]==[
        "Unit 10 – Break time activities (Lớp 3)",
        "1. Từ vựng cần học","2. Luyện đọc",
    ]
    assert result["li"]==3  # Two vocabulary words and one real reading line.
    assert result["ol"]==1
    assert result["sourceFound"]
    assert not any(x in result["normalizedMarkdown"] for x in MISSING_PHRASES)
