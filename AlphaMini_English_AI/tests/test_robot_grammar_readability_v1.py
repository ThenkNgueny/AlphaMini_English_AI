"""Readable old-style typography for the full 12-tense answer, no cards or lost facts."""
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.rag.pipeline_adapter import run_rag_from_kb
from src.web.chat_source_modes import run_sources

ROOT=Path(__file__).resolve().parents[1]


def _render(text):
    output=subprocess.run(
        ["node",str(ROOT/"tests/check_robot_readable_grammar_v1.cjs")],
        input=text,encoding="utf8",check=True,
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=15,
    )
    return json.loads(output.stdout)


@pytest.mark.skipif(not shutil.which("node"),reason="Node.js required")
def test_all_12_tenses_are_strong_emphasized_with_clear_white_space():
    answer=run_rag_from_kb("Cho công thức 12 thì tiếng Anh").answer
    actual=_render(
        "**Phạm vi tra cứu:** Tất cả các lớp (1–12)\n\n"
        "KB chưa xác minh được câu trả lời trong lượt này. "
        "Đây chỉ là nội dung đối chiếu từ Dataset sách:\n\n"+answer
    )
    assert actual["classicBubble"] and actual["noCards"] and actual["noInnerHtml"]
    assert actual["badLegacyWarningVisible"] is False
    assert actual["headingCount"]==12
    assert actual["formulaCount"]==42
    assert actual["variantCount"]==14
    assert actual["gapCount"]>=13
    assert actual["boldCount"]>=12+14+42
    assert any("Present Simple" in title for title in actual["tenses"])
    assert any("Future Perfect Continuous" in title for title in actual["tenses"])
    assert actual["title"] and "Công thức các thì tiếng Anh" in actual["title"][0]
    assert any("S + will + have + been + V-ing" in f
               for f in actual["formulas"])
    assert all(row["bold"] for row in actual["preview"]
               if row["type"] in ("rb-answer-title","rb-grammar-tense",
                                 "rb-grammar-variant","rb-grammar-formula"))


@pytest.mark.skipif(not shutil.which("node"),reason="Node.js required")
def test_rendering_user_formulas_retains_semantics_and_blocks_html_injection():
    text=(
        "**1. Hiện tại đơn (Present Simple)**\n"
        "**Động từ thường:**\n"
        "- **Khẳng định (+):** S + V(s/es)\n"
        "- **Phủ định (-):** S + do/does + not + V\n"
        "- **Nghi vấn (?):** Do/Does + S + V?\n\n"
        "**Lưu ý:** <img src=x onerror=alert(1)>"
    )
    result=_render(text)
    assert result["headingCount"]==1
    assert result["formulaCount"]==3
    assert result["variantCount"]==1
    assert result["noteCount"]==1
    assert result["noInnerHtml"] is True


def test_curated_fuseki_answer_is_not_falsely_described_as_textbook_dataset():
    question="Cho công thức 12 thì tiếng Anh"
    rag=run_rag_from_kb(question)
    stub=SimpleNamespace(error="unsupported",answer_text="")
    combined=run_sources(
        question,kb_enabled=True,rag_enabled=True,
        kb_fetch=lambda:(stub,None,None),
        rag_fetch=lambda:rag,
        kb_evidence_builder=lambda kb:[],
    )
    assert combined.status["composition"]["status"]=="curated_fuseki_grammar_reference"
    assert combined.status["composition"]["textbook_verified"] is False
    assert "Công thức các thì tiếng Anh" in combined.answer_text
    assert "Đây chỉ là nội dung đối chiếu từ Dataset sách" not in combined.answer_text
    assert "KB chưa xác minh được câu trả lời trong lượt này" not in combined.answer_text
    assert "không phải công thức trích nguyên văn global success" in combined.answer_text.casefold()
    assert combined.evidence==[]


def test_font_and_spacing_rules_are_scoped_to_robot_chat_and_cache_busted():
    css=(ROOT/"src/web/static/css/robot-chat-focus.css").read_text("utf8")
    page=(ROOT/"src/web/templates/robot_chat.html").read_text("utf8")
    base=(ROOT/"src/web/templates/base.html").read_text("utf8")
    assert ".rb-readable-answer" in css
    assert 'font-family: "Segoe UI"' in css
    assert ".rb-grammar-tense" in css
    assert ".rb-grammar-variant" in css
    assert ".rb-grammar-formula" in css
    assert "font-weight: 750 !important" in css
    assert "height: 12px" in css
    assert "layout=readable-grammar-20261214" in page
    assert "vocab=20261214-readable-grammar-2" in base
    assert ".rb-unit-vocab-items" not in css
