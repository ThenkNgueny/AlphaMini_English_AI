"""Publication guard for physical textbook assertions.

A bad physical source identity must never become an answer or a memory
anchor. Derived catalogue/ontology rows retain their existing semantics;
source identity is not a semantic review, and does not imply teacher Gold.
"""
from __future__ import annotations

from dataclasses import replace
import logging

from src.kb.source_assertion_contract_v1 import verify_assertion_rows

log = logging.getLogger(__name__)
NOTICE = (
    "Mình chưa xác minh được nguồn cho nội dung này nên chưa thể trả lời "
    "chắc chắn. Bạn có thể hỏi lại hoặc cho mình biết thêm sách, lớp hay Unit "
    "để mình đối chiếu đúng tài liệu nhé."
)


def guard_kb_result(result, *, context, previous_context):
    """Reject the whole affected KB composition, not just its citations.

    Discarding only the disputed evidence while keeping the composed prose
    is unsafe. The caller may independently compose from validated RAG.
    """
    try:
        report = verify_assertion_rows(result.rows)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        log.warning("Physical source identity verification unavailable", exc_info=True)
        # Empty results cannot introduce a physical source claim.
        if not result.rows:
            return result, {"status": "NO_ROWS_NO_ABSENCE_PROOF"}
        report = {"status": "SOURCE_IDENTITY_CHECK_UNAVAILABLE",
                  "rows_checked": len(result.rows)}
    if report.get("status") not in {
        "SOURCE_IDENTITY_ISSUES", "SOURCE_IDENTITY_CHECK_UNAVAILABLE",
    }:
        return result, report
    context.__dict__.update(previous_context.__dict__)
    return replace(
        result, rows=[], graphs=[], sparql_query=None, raw_bindings=None,
        source_queries=[], source_coverage={}, answer_text=NOTICE,
        error="source_identity_unverified",
    ), report
