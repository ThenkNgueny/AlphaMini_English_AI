"""Regression for the chosen long-form AlphaMini Unit answer contract.

Rules apply to any Unit; no fixture answers for particular Unit numbers.
"""
from __future__ import annotations

import re
from uuid import uuid4

from fastapi.testclient import TestClient

from src.question_answering.unit_answer_layout_v1 import SectionSources, verified_example_set
from src.robot.chat_presentation import display_text
from src.web.app import app


def test_sources_are_deduplicated_and_at_section_end():
    notes = SectionSources()
    notes.add("Ví dụ", 15, 13, 15)
    notes.add("Mẫu câu", 12)
    assert notes.footer() == "**Dẫn chứng PDF:** Ví dụ: trang 13, 15; Mẫu câu: trang 12."


def test_examples_are_unique_and_source_anchored():
    rows = [
        {"text": "Do you play chess?", "evidence": [{"page": 30}]},
        {"text": "Do you play chess?", "evidence": [{"page": 31}]},
        {"text": "I play chess.", "evidence": [{"page": 32}]},
        {"text": "Missing source.", "evidence": []},
        {"text": "I play football.", "evidence": [{"page": 33}]},
        {"text": "I play tennis.", "evidence": [{"page": 34}]},
    ]
    selected = verified_example_set(rows)
    assert [e["text"] for e in selected] == [
        "Do you play chess?", "I play chess.", "I play football."
    ]


def test_long_form_web_and_robot_share_same_source_grounded_answer():
    q = ("So sánh Unit 7 và Unit 8 lớp 4 tập 1 về chủ đề, từ vựng, "
         "mẫu câu, phát âm, ví dụ. Cho 3 ví dụ mỗi Unit. "
         "Dẫn chứng cuối từng phần. Không dịch ví dụ.")
    with TestClient(app, base_url="http://127.0.0.1:8000",
                    client=("127.0.0.1", 50101)) as client:
        r = client.post("/api/chat", json={
            "question": q, "session_id": uuid4().hex,
            "kb_enabled": True, "rag_enabled": False,
            "ollama_enabled": False,
        })
    assert r.status_code == 200, r.text
    data = r.json()
    assert not data["error"], data
    assert data["intent"] == "COMPARE_UNITS"
    answer = data["answer_text"]
    unit_blocks = re.split(r"(?m)^### Unit \d+\s+[–-]\s+", answer)[1:]
    assert len(unit_blocks) == 2
    for block in unit_blocks:
        before_comparison = block.split("### Điểm giống nhau")[0]
        assert before_comparison.count("**Dẫn chứng cuối phần:**") == 1
        assert before_comparison.index("**Dẫn chứng cuối phần:**") > before_comparison.index("**5. Ba ví dụ tiếng Anh từ sách:**")
        between_examples = before_comparison.split("**5. Ba ví dụ tiếng Anh từ sách:**", 1)[1].split("**6. Phát âm:**", 1)[0]
        assert len(re.findall(r"(?m)^\d+\. [A-Za-z]", between_examples)) == 3
        assert "Nghĩa tiếng Việt của ví dụ" not in before_comparison
        assert re.search(r"\btrang\s+\d+", before_comparison)
    assert answer.count("### Điểm khác nhau") == 1
    assert all(f"{i}. **" in answer.split("### Điểm khác nhau",1)[1] for i in range(1,5))
    # Robot display uses the same Core answer, not a second lookup or altered scope.
    presented = display_text({
        "intent": data["intent"], "answer_text": answer, "error": data["error"],
        "evidence": data.get("evidence") or [],
    }, q)
    for title in ("Unit 7", "Unit 8"):
        assert title in presented
    assert "Dẫn chứng cuối phần" in presented
    assert all(str((e.get("raw") or {}).get("grade")) == "4" for e in data["evidence"])
