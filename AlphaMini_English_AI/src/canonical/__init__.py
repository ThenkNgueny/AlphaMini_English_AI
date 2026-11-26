"""Canonical domain — lưu trữ chuẩn duy nhất cho downstream (Structured → RDF/RAG).

Phase 1 (2026-09-15):
- :class:`CanonicalService` — facade cho ``run_ingest`` + load từ store + render markdown.
- :func:`canonical_to_markdown` — pure function render payload thành Markdown.

Backward compatibility:
- ``CanonicalStore`` và ``IngestOptions/IngestResult`` vẫn ở
  ``src.ingestion.{storage, service}`` cho tới khi Phase 2 chuyển hoàn toàn.
- Import cũ (qua ``src.ingestion.storage``) vẫn hoạt động.
"""
from __future__ import annotations

from .markdown import canonical_to_markdown
from .service import CanonicalService

# Re-export từ ingestion để caller chỉ cần import 1 chỗ.
from src.ingestion.storage import CanonicalStore, CanonicalIntegrityError  # noqa: F401
from src.ingestion.service import IngestOptions, IngestResult  # noqa: F401

__all__ = [
    "CanonicalService",
    "canonical_to_markdown",
    "CanonicalStore",
    "CanonicalIntegrityError",
    "IngestOptions",
    "IngestResult",
]
