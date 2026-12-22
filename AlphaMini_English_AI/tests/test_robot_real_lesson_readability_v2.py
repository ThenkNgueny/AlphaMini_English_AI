"""Regression against the real grade-3 Unit-10 response causing broken screenshots.

Compact Wordlist: all ten words INLINE with IPA / verified meaning;
no word split across 3 rows, no lone '-' rows, no repeated OCR placeholders.
Reading lyrics: retain speaker/source and all 13 lines as grouped verses.
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
from pathlib import Path

import pytest

from src.robot.chat_presentation import speech_projection

ROOT=Path(__file__).resolve().parents[1]
WORDS=["badminton","basketball","break time","chat","chess",
       "football","play","table tennis","volleyball","word puzzles"]


def saved_real_lesson():
    db=ROOT/"data/web/app.db"
    if not db.exists():pytest.skip("History database is not accessible")
    con=sqlite3.connect(f"file:{db.as_posix()}?mode=ro",uri=True)
    try:
        row=con.execute(
            "SELECT content,meta FROM chat_message WHERE id=14283"
        ).fetchone()
    finally:
        con.close()
    if row is None:pytest.skip("Original Unit 10 grade 3 answer is not available")
    return row[0],json.loads(row[1] or "{}")


def displayed_lesson(text: str) -> dict:
    run=subprocess.run(
        ["node",str(ROOT/"tests/check_robot_real_lesson_readability_v2.cjs")],
        input=text,encoding="utf-8",check=True,
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=15,
    )
    return json.loads(run.stdout)


def test_real_wordlist_ten_items_each_on_a_single_inline_row():
    saved,_=saved_real_lesson()
    result=displayed_lesson(saved)
    assert "rb-readable-answer" in result["rootClass"]
    assert result["vocabCount"]==10
    assert [row["strong"][0] for row in result["vocab"]]==WORDS
    assert all(row["tag"]=="div" and "rb-vocab-compact-row" in row["cls"]
               for row in result["vocab"])
    assert not result["strayDash"]
    assert "OCR chưa đối chiếu" not in "\n".join(x["text"] for x in result["vocab"])
    assert "IPA: chưa có nguồn đối chiếu" not in "\n".join(x["text"] for x in result["vocab"])
    assert any(row["text"].startswith("play") and "chơi" in row["text"]
               for row in result["vocab"])
    assert result["missingNotices"]==[]
    assert "Thông tin cần đối chiếu" not in str(result["allLines"])
    assert result["headingCount"]==2  # Empty grammar section is omitted.
    assert not result["legacyGrid"] and not result["wroteHTML"]


def test_reading_and_song_are_compact_and_keep_attribution():
    saved,_=saved_real_lesson()
    result=displayed_lesson(saved)
    assert result["readingCount"]==13
    assert result["readingHeadingCount"]==2
    assert "Bài đọc theo nhịp" in result["readingHeadings"][0]
    assert "Lời bài hát luyện đọc và nói" in result["readingHeadings"][1]
    assert len(result["readingRoles"])==2  # Only verified Track references remain.
    assert all(role.startswith("Bài nghe: Track") for role in result["readingRoles"])
    assert sum("Track 106" in x or "Track 100" in x
               for x in result["readingRoles"])==2
    assert any(row["text"]=="1. What do you doat break time?"
               for row in result["reading"])
    assert any(row["text"]=="7. Badminton, badminton, badminton."
               for row in result["reading"])
    assert any("Nguồn:" in x and "trang PDF" in x for x in result["sourceLines"])


def test_ui_fixes_root_cause_block_strong_and_no_excessive_song_spacing():
    css=(ROOT/"src/web/static/css/robot-chat-focus.css").read_text("utf-8")
    assert "strong.rb-chat-bold" in css
    assert "display: inline !important" in css
    assert "font-size: inherit !important" in css
    assert "rb-vocab-compact-row" in css
    assert "rb-reading-compact-row" in css
    assert "height: 8px" in css
    # The source text is unchanged; this is strictly a presentation fix.


def test_vocabulary_only_robot_audio_kept_separate_from_full_chat_content():
    text,meta=saved_real_lesson()
    projected={**meta,"answer_text":text}
    display,spoken,telemetry=speech_projection(projected,"Unit 10 lớp 3 học những gì?")
    assert "Bài đọc theo nhịp" in display
    assert "Người hát" in display
    assert "chess" in spoken and "word puzzles" in spoken
    assert "It's break time" not in spoken
    assert "OCR chưa đối chiếu" not in spoken
    assert "Người hát" not in spoken
    assert telemetry["speech_policy"]=="vocabulary_only"
