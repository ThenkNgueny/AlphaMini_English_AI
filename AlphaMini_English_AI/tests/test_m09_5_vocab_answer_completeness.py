"""M09.5 — a page-vocabulary answer must not contradict its own header.

Vấn đề
------
``QAService._format_answer`` dựng câu trả lời cho template
``LIST_VOCAB_BY_PAGE`` theo dạng::

    Trang {page} co cac tu vung ({len(vocab)} tu): <vocab[:20]>

Nghĩa là **header** nói có bao nhiêu từ, nhưng **thân** câu chỉ liệt kê
tối đa 20 từ.  Khi một trang có nhiều hơn 20 từ (ví dụ trang glossary ở
cuối sách) thì câu trả lời tự mâu thuẫn: "35 tu" nhưng chỉ in 20 từ.

Bộ đánh giá M09.5 đo đúng lỗi này: 2/44 case (``vocab_p74``,
``vocab_p75``) fail vì 15–16 từ bị cắt khỏi câu trả lời, dù graph **đã**
chứa đủ các từ đó.

Nguyên tắc
----------
* Số từ trong header và số từ **thực sự in ra** phải bằng nhau.
* Không hard-code số 20/35/36 trong test: test dựng số lượng từ tự thân
  (ví dụ 25) và kiểm tra tính nhất quán.
* Không được "giảm kỳ vọng" của bộ đánh giá để cho eval xanh — lỗi nằm
  ở chỗ cắt, không nằm ở nhãn.

Layer: src/question_answering/service.py
"""

from __future__ import annotations

import pytest

from src.question_answering.service import QAService


def _rows(n: int) -> list[dict[str, str]]:
    """n dòng bằng chứng giả, mỗi dòng một từ vựng."""
    return [{"label": f"word{i:03d}"} for i in range(n)]


def _plan(page: int):
    """Một PlannedQuery giả cho template LIST_VOCAB_BY_PAGE."""
    from src.question_answering.query_planner import PlannedQuery

    return PlannedQuery(
        sparql="SELECT ?label WHERE { ?s ?p ?o }",
        template_id="LIST_VOCAB_BY_PAGE",
        confidence=1.0,
        params={"page": page},
        description="vocab by page",
    )


def _format(rows: list[dict[str, str]], page: int = 74) -> str:
    from src.question_answering.graph_scope import ScopeResolution

    scope = ScopeResolution()
    return QAService._format_answer(_plan(page), rows, None, scope)


def test_a_page_with_more_than_twenty_words_lists_all_of_them():
    """Mọi từ mà header nói là có đều phải xuất hiện trong câu trả lời."""
    n = 25
    text = _format(_rows(n))

    assert all(f"word{i:03d}" in text for i in range(n))


def test_the_header_count_matches_the_number_of_words_actually_printed():
    """Header "(N tu)" và thân câu phải cùng số — không tự mâu thuẫn."""
    import re

    n = 25
    text = _format(_rows(n))

    m = re.search(r"\((\d+) tu\)", text)
    assert m is not None, text
    declared = int(m.group(1))

    body = text.split("):", 1)[1]
    printed = [w for w in body.split(", ") if w.strip()]

    assert declared == n
    assert len(printed) == declared


def test_a_small_page_is_unchanged():
    """Trang ít từ thì câu trả lời phải y như cũ."""
    text = _format(_rows(4))

    assert "word000" in text
    assert "word003" in text
    assert "word004" not in text
