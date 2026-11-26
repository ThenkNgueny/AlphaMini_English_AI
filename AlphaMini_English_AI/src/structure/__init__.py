"""Package marker cho ``src/structure``.

Chứa deterministic heading detector / class router chuyển đổi blocks
sang cấu trúc có ý nghĩa (Section/Unit/Lesson/Activity/…).

Facade ``StructureService`` (ghi ``data/structured/<book_id>/*.jsonl``) của
Phase 2 đã bị gỡ: live path hiện hành đọc canonical trực tiếp qua
``src/kb/pipeline.py`` nên không còn entry point nào gọi tới nó.
"""
from .class_router import ClassNode, route_headings
from .heading_detector import (
    ACTIVITY_NAMES,
    HeadingEvent,
    detect_headings,
    detect_headings_from_jsonl,
    group_by_classification,
)

__all__ = [
    "ACTIVITY_NAMES",
    "HeadingEvent",
    "ClassNode",
    "detect_headings",
    "detect_headings_from_jsonl",
    "group_by_classification",
    "route_headings",
]
