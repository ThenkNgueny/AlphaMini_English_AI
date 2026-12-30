"""Workbench-style QA Markdown shared by /chat and /robot/chat.

Test the REAL Markdown code path rather than the legacy no-browser fallback.
Preserve source contents, show compact Wordlist and reading/lyrics, and keep
the user's independently signed vocabulary-only speech contract untouched.
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
from pathlib import Path

import pytest

from src.rag.pipeline_adapter import run_rag_from_kb
from src.robot.chat_presentation import speech_projection

ROOT=Path(__file__).resolve().parents[1]
JS=ROOT/"tests/check_robot_workbench_markdown_v3.cjs"


def rendered(raw: str) -> dict:
    result=subprocess.run(
        ["node",str(JS)],input=raw,encoding="utf8",stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,check=True,timeout=15,
    )
    return json.loads(result.stdout)


def history(mid: int) -> tuple[str,dict]:
    file=ROOT/"data/web/app.db"
    if not file.exists():
        pytest.skip("Saved answer database not available")
    conn=sqlite3.connect(f"file:{file.as_posix()}?mode=ro",uri=True)
    try:
        row=conn.execute(
            "SELECT content,meta FROM chat_message WHERE id=?",(mid,)
        ).fetchone()
    finally:
        conn.close()
    if not row:
        pytest.skip(f"Saved answer {mid} not available")
    return row[0],json.loads(row[1] or "{}")


def test_robot_and_workspace_use_exact_same_qa_markdown_renderer():
    template=(ROOT/"src/web/templates/robot_chat.html").read_text("utf8")
    scripts=(ROOT/"src/web/static/js/robot-chat.js").read_text("utf8")
    shared=(ROOT/"src/web/static/js/qa-markdown.js").read_text("utf8")
    assert "window.AlphaMiniQAMarkdown" in scripts
    assert "renderer.render(robotWorkspaceMarkdown(raw))" in scripts
    assert 'root.AlphaMiniQAMarkdown = api' in shared
    assert template.index('src="/static/js/qa-markdown.js') < template.index(
        'src="/static/js/robot-chat.js'
    )
    assert 'insertAdjacentHTML("beforeend"' in scripts


def test_grade3_unit10_uses_semantic_headings_bullets_and_lyrics_lists():
    raw,_=history(14283)
    doc=rendered(raw)
    assert doc["container"]=="rb-msg-text rb-workspace-answer"
    assert doc["hasMarkup"]
    assert doc["h2"]==[
        "Unit 10 – Break time activities (Hoạt động giờ ra chơi) — Lớp 3, tập 1",
        "1. Từ vựng cần học",
        "2. Một đến hai đoạn luyện đọc từ sách",
    ]
    assert doc["h3"]==[
        "Từ vựng trong Wordlist của Unit:",
        "Đoạn 1 — Bài đọc theo nhịp (trang PDF 72)",
        "Đoạn 2 — Lời bài hát luyện đọc và nói (trang PDF 69)",
    ]
    assert doc["ul"]==1
    assert doc["ol"]==2
    assert doc["li"]==23
    assert doc["liText"][:10]==[
        "badminton · /ˈbæˌdmɪntən/",
        "basketball · /ˈbæskəˌtbɔl/",
        "break time · /bɹeɪk taɪm/",
        "chat · /tʃæt/",
        "chess · /tʃɛs/",
        "football · /ˈfʊtbɔːl/",
        "play · /pleɪ/ — chơi",
        "table tennis",
        "volleyball · /ˈvɒlibɔːl/",
        "word puzzles · /wɝd ˈpʌzəlz/",
    ]
    assert doc["liText"][10].startswith("What do you doat break time?")
    assert doc["liText"][-1]=="Badminton, badminton, badminton."
    assert doc["summaryCount"]==0
    assert "thông tin cần đối chiếu" not in doc["normalizedMarkdown"].casefold()
    assert "Sách tập trung vào nghe" not in doc["normalizedMarkdown"]
    assert "OCR chưa đối chiếu" not in "\n".join(doc["liText"][:10])
    assert "Người đọc:" not in doc["html"] and "Người hát:" not in doc["html"]
    assert "Track 106" in doc["html"] and "Track 100" in doc["html"]
    assert "Nguồn:" in doc["html"] and "trang PDF" in doc["html"]
    assert "<li><strong>chess</strong>" in doc["html"]
    assert not doc["hadRawHtml"]


def test_grade9_unit9_keep_thirteen_words_meanings_grammar_reading_sources():
    raw,_=history(14269)
    doc=rendered(raw)
    assert doc["hasMarkup"] and doc["ul"]>=1
    assert doc["h2"]==[
        "Unit 9 – WORLD ENGLISHES (Lớp 9, tập 1)",
        "1. Từ vựng","2. Ngữ pháp","3. Luyện đọc",
    ]
    assert len([x for x in doc["liText"] if " · /" in x])==13
    assert "bilingual · /baɪˈlɪŋɡwəl/ — sử dụng được hai ngôn ngữ" in doc["liText"]
    assert "mệnh đề quan hệ" in doc["html"]
    assert "Braj Kachru" in doc["html"]
    assert "Nguồn sách:" in doc["html"]
    assert doc["summaryCount"]==0


def test_rag_tenses_keep_four_groups_and_all_42_formulas():
    response=run_rag_from_kb("Cho công thức 12 thì tiếng Anh")
    assert response.status=="answered"
    doc=rendered(response.answer)
    assert doc["hasMarkup"]
    assert "Nhóm thì đơn (Simple)" in doc["h2"]
    assert "Nhóm thì tiếp diễn (Continuous)" in doc["h2"]
    assert "Nhóm thì hoàn thành (Perfect)" in doc["h2"]
    assert "Nhóm thì hoàn thành tiếp diễn (Perfect Continuous)" in doc["h2"]
    assert len([h for h in doc["h3"] if "Present " in h or "Past " in h or "Future " in h])==12
    assert doc["html"].count("<strong>Khẳng định:</strong>")==14
    assert doc["html"].count("<strong>Phủ định:</strong>")==14
    assert doc["html"].count("<strong>Nghi vấn:</strong>")==14
    assert "S + will + have + been + V-ing" in doc["html"]


def test_shared_markdown_escapes_all_raw_html_and_keeps_source_literals():
    text=(
        "**Bài học từ sách:** <img src=x onerror=alert(1)>\n\n"
        "### Từ vựng\n\n"
        "- **<script>alert(1)</script>** — không kiểm chứng\n"
        "- **hello** — /həˈloʊ/ — xin chào"
    )
    doc=rendered(text)
    assert doc["hasMarkup"]
    assert not doc["hadRawHtml"]
    assert doc["escapedAttack"]
    assert "<script>" not in doc["html"]
    assert "&lt;script&gt;" in doc["html"]


def test_robot_audio_still_uses_only_verified_english_vocabulary():
    raw,meta=history(14283)
    shown,spoken,telemetry=speech_projection(
        {**meta,"answer_text":raw},"Unit 10 lớp 3 học những gì?"
    )
    # Learner display replaces diagnostic OCR jargon, but must otherwise
    # preserve the saved answer verbatim (including textbook citations).
    expected=raw.replace("bản OCR","bản nhận dạng chữ").replace("OCR","bản nhận dạng chữ")
    assert "OCR" in raw and shown==expected
    assert "OCR" not in shown and "bản bản nhận dạng chữ" not in shown
    assert shown.count("bản nhận dạng chữ")==raw.count("OCR")
    assert "badminton" in spoken and "word puzzles" in spoken
    assert "Track 100" not in spoken and "Dòng" not in spoken
    assert "It's break time" not in spoken
    assert "Người hát" not in spoken
    assert telemetry["speech_policy"]=="vocabulary_only"


def test_workbench_visual_styles_are_scoped_without_changing_chat_workspace():
    css=(ROOT/"src/web/static/css/robot-chat-focus.css").read_text("utf8")
    original=(ROOT/"src/web/static/css/chat-plain-answer.css").read_text("utf8")
    assert ".rb-workspace-answer .qa-markdown" in css
    assert ".rb-workspace-answer .qa-markdown ul" in css
    assert ".rb-workspace-answer .qa-markdown strong" in css
    assert "display:inline!important" in css
    assert "font-size:16px" in css and "line-height:1.76" in css
    assert 'body[data-page="robot_chat"]' in css
    assert 'body[data-page="chat"]' in original
    assert "body[data-page=\"robot_chat\"]" not in original
