"""Page selection normalization + fingerprint — Phase 11.6.

Mục đích: tách "đã xử lý 1-2" khỏi "đã xử lý 3-cuối" trong dedup logic.

User upload form hiện truyền `pages_from` + `pages_to` (int). Quy ước:
    - `pages_to == 0`       → nghĩa là "tất cả các trang" (ALL)
    - `pages_to >= 1`       → range inclusive [pages_from, pages_to]
    - `pages_from <= 0`     → coerce về 1

Identity của một lần chọn trang là chuỗi đã normalize (canonical form).
Hai lần chọn phải cho cùng fingerprint thì mới là cùng job.

Ví dụ:
    (1, 2)          -> "[1,2]"     fp="abcd…"
    (1, 3)          -> "[1,2,3]"   fp="…khác…"
    (3, 0)          -> "ALL"       fp="…khác nữa…"
    (1, 2, total=10) -> "[1,2]"    fp=giống (1,2) không có total
    (1, 12, total=10) -> "[1,2,...,10]" (cap bởi total) -> khác ALL

Note: `pages_from`/`pages_to` chỉ là field tiện cho UI; identity thật là
chuỗi `normalized`. Trong DB lưu cả hai: range (nullable) cho UI,
normalized (NOT NULL) + fingerprint (NOT NULL) cho dedup query.
"""
from __future__ import annotations

import hashlib
import json
from typing import Iterable

# Symbolic sentinel cho "xử lý tất cả trang". Bất biến theo total_pages
# vì user chọn như vậy là chủ ý — nếu sau này total_pages đổi (PDF bị
# re-scan, có trang thêm) thì một job ALL hôm nay vẫn là ALL cũ, KHÔNG
# merge với ALL tương lai.
ALL_PAGES = "ALL"

# Legacy marker cho các job đã tồn tại trước migration v2. Một job legacy
# KHÔNG bao giờ được coi là cache hit cho lần upload mới, vì thiếu cả
# page_selection lẫn pipeline_fingerprint — không đủ info để verify.
LEGACY_PAGES = "LEGACY"


def _canonicalize_range(pages_from: int, pages_to: int) -> str:
    """Chuẩn hoá range int -> chuỗi canonical."""
    if pages_to <= 0:
        return ALL_PAGES
    lo = max(1, pages_from)
    hi = max(lo, pages_to)
    # Expand range to list để (1,3) và (1,2,3) cùng fingerprint
    return json.dumps(list(range(lo, hi + 1)), separators=(",", ":"))


def normalize_page_selection(
    pages_from: int | None,
    pages_to: int | None,
) -> tuple[str, str]:
    """Trả về (normalized, fingerprint).

    - normalized: chuỗi canonical, dùng để lưu DB và hiển thị.
    - fingerprint: 16 hex chars SHA-256(normalized), dùng để dedup.

    Ví dụ:
        >>> normalize_page_selection(1, 2)
        ('[1,2]', '<16 hex chars>')
        >>> normalize_page_selection(1, 0)
        ('ALL', '<16 hex chars>')
        >>> normalize_page_selection(0, 0)
        ('ALL', '<16 hex chars>')
    """
    pf = pages_from if (pages_from and pages_from > 0) else 1
    pt = pages_to if pages_to else 0
    normalized = _canonicalize_range(pf, pt)
    return normalized, fingerprint_for(normalized)


def normalize_page_selection_list(pages: Iterable[int] | None) -> tuple[str, str]:
    """API mở rộng: nhận list literal như [1, 3, 5, 8].

    Dùng khi sau này UI cho phép chọn trang rời rạc. Hiện tại form chỉ
    truyền range, nhưng interface có sẵn để không phá schema khi mở rộng.
    """
    if pages is None:
        return ALL_PAGES, fingerprint_for(ALL_PAGES)
    plist = sorted({int(p) for p in pages if p and p > 0})
    if not plist:
        return ALL_PAGES, fingerprint_for(ALL_PAGES)
    normalized = json.dumps(plist, separators=(",", ":"))
    return normalized, fingerprint_for(normalized)


def fingerprint_for(normalized: str) -> str:
    """SHA-256 hex truncated — đủ uniqueness cho dedup, index gọn."""
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def normalize_page_range(
    pages_from: int,
    pages_to: int,
    total_pages: int | None = None,
) -> list[int] | None:
    """Single source of truth for page range normalization.

    Contract:
    - Input: pages_from, pages_to (UI form fields, 1-based)
    - Output: list of 1-based logical page numbers, OR None for "all pages"
    - pages_to == 0 means "all pages from pages_from to last page"
    - pages_from is clamped to >= 1
    - pages_to is clamped to >= pages_from (if pages_to > 0)

    Examples:
        normalize_page_range(73, 74, 100)   → [73, 74]
        normalize_page_range(10, 12, 100)    → [10, 11, 12]
        normalize_page_range(100, 100, 100)  → [100]
        normalize_page_range(10, 0, 100)     → [10, 11, ..., 100]
        normalize_page_range(1, 0, 100)      → [1, 2, ..., 100]
        normalize_page_range(1, 1, 100)     → [1]
        normalize_page_range(73, 74, None)  → [73, 74]  (total_pages not required for bounded range)
        normalize_page_range(10, 0, None)    → raises ValueError (can't expand without total_pages)

    No +1 off-by-one errors: range(lo, hi+1) gives [lo, lo+1, ..., hi].
    """
    lo = max(1, pages_from)
    if pages_to <= 0:
        # pages_to <= 0 means "all pages from lo to end".
        # If total_pages is not provided, return None and let the pipeline
        # decide (it will read the full PDF). Caller handles None.
        if total_pages is None:
            return None
        return list(range(lo, total_pages + 1))
    hi = max(lo, pages_to)
    return list(range(lo, hi + 1))


__all__ = [
    "ALL_PAGES",
    "LEGACY_PAGES",
    "normalize_page_selection",
    "normalize_page_selection_list",
    "normalize_page_range",
    "fingerprint_for",
]
