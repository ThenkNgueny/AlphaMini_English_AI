"""Full Unit answer on screen, English vocabulary words only in robot audio."""
import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

from src.robot.chat_presentation import display_text, history_projection, speech_projection
from src.robot.lesson_speech import _safe_words
from src.web.routes_robot import _speech_proof

ROOT=Path(__file__).resolve().parents[1]
WORDS=(
    "bilingual","borrowed word","concentric","consist","copy","establish",
    "exchange student","expanding circle","fluent","go over",
    "inner circle","mean","model"
)


def saved_unit9():
    path=ROOT/"data/web/app.db"
    if not path.exists():
        pytest.skip("Core database unavailable")
    con=sqlite3.connect(f"file:{path.as_posix()}?mode=ro",uri=True)
    try:
        row=con.execute(
            "SELECT content,meta FROM chat_message WHERE id=?",(14269,)
        ).fetchone()
    finally:
        con.close()
    if not row:
        pytest.skip("Source-backed World Englishes answer unavailable")
    return {**json.loads(row[1]),"answer_text":row[0]}


def test_unit9_chat_preserves_every_authoritative_core_section():
    result=saved_unit9()
    original=result["answer_text"]
    display,spoken,telemetry=speech_projection(
        result,"unit 9 lớp 9 dạy học về cái gì"
    )
    assert result["intent"]=="GET_UNIT_INFO"
    assert display==original  # No summary, truncation, unverified rewrite.
    assert "Unit 9 – WORLD ENGLISHES" in display
    assert "**Trọng tâm bài học:**" in display
    assert "**Mục tiêu:**" in display
    assert "### 1. Từ vựng" in display
    assert "### 2. Ngữ pháp" in display
    assert "### 3. Luyện đọc" in display
    assert "mệnh đề quan hệ" in display
    assert "Braj Kachru" in display
    assert "PDF trang 97" in display
    assert "Nguồn sách:" in display
    for word in WORDS:
        assert "**"+word+"**" in display
    assert all(item in spoken for item in WORDS)
    assert spoken == ". ".join(WORDS)+"."
    assert telemetry["language"]=="en"
    assert telemetry["vocabulary_spoken_count"]==len(WORDS)
    assert telemetry["speech_policy"]=="vocabulary_only"
    assert telemetry["speech_available"] is True
    assert telemetry["spoken_sha256"]==hashlib.sha256(spoken.encode()).hexdigest()
    assert _speech_proof(spoken,telemetry)==telemetry["spoken_sha256"]
    for forbidden in ("World Englishes", "mệnh đề", "Braj Kachru","Nguồn",
                      "trang PDF","Mục tiêu", "ngữ pháp", "sử dụng được hai ngôn ngữ"):
        assert forbidden.casefold() not in spoken.casefold()


def test_unit9_saved_history_has_same_full_display_and_speech_available():
    core=saved_unit9()
    history={"session_id":"unit9-proof","messages":[
        {"id":1,"role":"user","content":"unit 9 lớp 9 dạy học về cái gì"},
        {"id":2,"role":"assistant","content":core["answer_text"],
         "meta":{k:v for k,v in core.items() if k!="answer_text"}},
    ]}
    projected=history_projection(history)
    assistant=projected["messages"][1]
    assert assistant["content"]==core["answer_text"]
    assert assistant["speech_available"] is True
    assert "meta" not in assistant


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js unavailable")
def test_unit9_chat_is_one_unrearranged_text_bubble_with_full_lesson():
    display, spoken, _ = speech_projection(saved_unit9())
    completed = subprocess.run(
        ["node", str(ROOT / "tests/check_robot_classic_chat_v1.cjs")],
        input=display, encoding="utf-8", stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, check=True, timeout=12,
    )
    result = json.loads(completed.stdout)
    text = result["text"]
    assert result["isSingleBubble"] and result["createsNoCards"]
    assert result["noInjectedHtml"]
    assert "Unit 9 – WORLD ENGLISHES" in text
    assert "1. Từ vựng" in text
    assert "2. Ngữ pháp" in text
    assert "3. Luyện đọc" in text
    # Compact Wordlist: no extra Markdown dash or split vocabulary rows.
    assert len([row for row in result["rows"] if "rb-vocab-compact-row" in row["className"]]) == 13
    assert "\n- bilingual" not in text and "\n- borrowed word" not in text
    assert "bilingual  /baɪˈlɪŋɡwəl/— sử dụng được hai ngôn ngữ" in text
    assert "borrowed word" in text and "từ mượn" in text
    assert "mệnh đề quan hệ" in text
    assert "Braj Kachru" in text
    assert "Nguồn sách:" in text
    assert "**" not in text and "###" not in text
    assert result["titles"] and "Unit 9" in result["titles"][0]
    assert ["1. Từ vựng", "2. Ngữ pháp", "3. Luyện đọc"] == result["headings"]
    assert "Từ vựng trong Wordlist của Unit:" in result["subheadings"]
    assert result["blankLines"] >= 3
    word_row = next(row for row in result["rows"] if "rb-vocab-compact-row" in row["className"] and "bilingual" in row["text"])
    assert "bilingual" in word_row["bold"]


def test_full_unit_is_not_dropped_when_question_is_generic():
    result=saved_unit9()
    questions=[
        "unit 9 lớp 9 dạy học về cái gì",
        "Unit 9 lớp 9 học gì?",
        "hãy tóm tắt Unit 9",
        "",
    ]
    for question in questions:
        assert display_text(result, question)==result["answer_text"]
        assert speech_projection(result,question)[1]==". ".join(WORDS)+"."


def test_lesson_speech_stops_at_grammar_even_if_bold_heading_is_not_markdown_title():
    base=saved_unit9()
    original=base["answer_text"]
    base["answer_text"]=original.replace(
        "### 2. Ngữ pháp", "**Ngữ pháp:**"
    ).replace(
        "**Ngữ pháp và công thức:**",
        "**Ngữ pháp và công thức:**\n- **Present Simple** — not a vocabulary entry"
    )
    assert _safe_words(base["answer_text"])==WORDS
    assert "Present Simple" not in speech_projection(base)[1]


def test_classic_chat_layout_does_not_add_cards_or_grid():
    css=(ROOT/"src/web/static/css/robot-chat-focus.css").read_text("utf8")
    script=(ROOT/"src/web/static/js/robot-chat.js").read_text("utf8")
    page=(ROOT/"src/web/templates/robot_chat.html").read_text("utf8")
    assert ".rb-unit-answer" not in css
    assert ".rb-vocab-items" not in css
    assert "function robotUnitAnswerContent" not in script
    assert 'const wrap=make("div",undefined,"rb-msg-text rb-readable-answer")' in script
    assert "rb-chat-heading" in script and "rb-chat-bold" in script
    assert ".rb-chat-heading" in css and ".rb-chat-gap" in css
    assert "layout=readable-grammar-20261214" in page
